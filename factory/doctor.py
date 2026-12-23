"""AFK readiness diagnostics (`factory doctor`) and starter `config.local.toml` generator (`factory init`)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from . import escalation, harnesses, models, sandbox, skills_config, stacks, toolbox

ROOT = Path(__file__).resolve().parent.parent
PRESETS = ("claude", "deepseek-kimi", "glm-kimi")

_HARNESS_AUTH_FILES = {
    "opencode": (Path("~/.config/opencode/opencode.json"), Path("~/.local/share/opencode/auth.json")),
    "hermes": (Path("~/.hermes/.env"), Path("~/.hermes/config.yaml")),
    "pi": (Path("~/.pi/agent/auth.json"),),
}


@dataclass(frozen=True)
class Check:
    name: str
    status: str   # "ok", "warn", or "fail"
    detail: str


def _cmd_version(binary: str) -> str:
    path = shutil.which(binary)
    if not path:
        return ""
    try:
        r = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=5)
        first = (r.stdout or r.stderr or "").strip().splitlines()
        return first[0][:80] if first else "installed"
    except (OSError, subprocess.TimeoutExpired):
        return "installed"


def _active_harnesses(cfg: dict) -> set[str]:
    names = {harnesses.name_for(cfg, "")}
    table = cfg.get("harnesses")
    if isinstance(table, dict):
        names.update(v for v in table.values() if isinstance(v, str))
    return names


def _active_models(cfg: dict) -> set[str]:
    table = cfg.get("models")
    if not isinstance(table, dict):
        return set()
    return {v for v in table.values() if isinstance(v, str) and v}


def run_doctor(cfg: dict, root: Path = ROOT) -> list[Check]:
    """Run non-destructive AFK readiness diagnostics over the host environment and configuration."""
    checks: list[Check] = []
    # 1. Python & git
    py_ok = sys.version_info >= (3, 11)
    checks.append(Check("python", "ok" if py_ok else "fail",
                        f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"))
    git_ver = _cmd_version("git")
    git_ok = bool(git_ver)
    git_warn = False
    if git_ver:
        import re as _re
        if m := _re.search(r"(\d+)\.(\d+)", git_ver):
            if (int(m.group(1)), int(m.group(2))) < (2, 38):
                git_warn = True
    checks.append(Check("git", "fail" if not git_ok else "warn" if git_warn else "ok",
                        f"{git_ver} (recommend >= 2.38 for in-memory merge-tree)" if git_warn else (git_ver or "git not found on PATH")))

    # 2. Sandbox & host hardening
    sb_mode = (cfg.get("sandbox") or {}).get("mode", "off")
    if sb_mode == "bwrap":
        avail_err = sandbox.available()
        checks.append(Check("sandbox:bwrap", "fail" if avail_err else "ok", avail_err or "bubblewrap usable"))
        ptrace = sandbox.ptrace_scope_problem()
        checks.append(Check("sandbox:ptrace", "warn" if ptrace else "ok", ptrace or "ptrace_scope >= 1"))
        mech, desc = sandbox.memory_mechanism()
        checks.append(Check("sandbox:memory", "warn" if mech == "none" else "ok", f"{mech} ({desc})"))
    else:
        checks.append(Check("sandbox", "warn", f"mode = {sb_mode!r} (set [sandbox] mode = \"bwrap\" for AFK isolation)"))
    inhibit = shutil.which("systemd-inhibit")
    checks.append(Check("prevent_sleep", "ok" if inhibit else "warn",
                        inhibit or "systemd-inhibit not found (machine may sleep during long AFK runs)"))

    # 3. Harnesses
    active_h = _active_harnesses(cfg)
    for name in harnesses.HARNESSES:
        ver = _cmd_version(harnesses.get(name).binary)
        is_active = name in active_h
        if ver:
            checks.append(Check(f"harness:{name}", "ok", f"{ver}" + (" [active]" if is_active else "")))
        else:
            checks.append(Check(f"harness:{name}", "fail" if is_active else "warn",
                                "not installed" + (" [REQUIRED by config]" if is_active else " (optional)")))

    # 4. Credentials / auth presence (never prints secrets)
    for name in sorted(active_h):
        if name == "claude":
            env_keys = [k for k in sandbox.SESSION_ENV_KEEP if os.environ.get(k)]
            if env_keys:
                checks.append(Check("auth:claude", "ok", f"env var set ({', '.join(env_keys)})"))
            else:
                prob = sandbox.login_problem(within=300)
                checks.append(Check("auth:claude", "warn" if prob else "ok", prob or "stored Claude OAuth login valid"))
        else:
            provs = {models.provider(m) for m in _active_models(cfg) if models.provider(m)}
            missing_provs = [p for p in sorted(provs) if not any(os.environ.get(k) for k in harnesses.PROVIDER_ENV_KEYS.get(p, ()))]
            env_hits = [k for p in provs for k in harnesses.PROVIDER_ENV_KEYS.get(p, ()) if os.environ.get(k)]
            auth_files = [str(f) for f in _HARNESS_AUTH_FILES.get(name, ()) if f.expanduser().exists()]
            if env_hits and not missing_provs:
                checks.append(Check(f"auth:{name}", "ok", f"env var set ({', '.join(dict.fromkeys(env_hits))})"))
            elif auth_files and sb_mode != "bwrap":
                checks.append(Check(f"auth:{name}", "ok", f"harness auth file present ({auth_files[0]})"))
            elif auth_files and sb_mode == "bwrap":
                checks.append(Check(f"auth:{name}", "warn",
                                    f"host auth file exists ({auth_files[0]}) but bwrap isolates $HOME — set env var(s) for {missing_provs or sorted(provs)}"))
            else:
                checks.append(Check(f"auth:{name}", "warn",
                                    f"no provider API key in env for {missing_provs or sorted(provs) or ['default']}"))
            unpriced = [m for m in sorted(_active_models(cfg)) if models.provider(m) != "anthropic" and models.price(m, cfg) is None]
            if unpriced:
                checks.append(Check(f"prices:{name}", "warn",
                                    f"no [model_prices] entry for {', '.join(unpriced[:3])} (cost fallback will charge full node budget)"))

    # 5. Judge separation
    sep_err = escalation.separation_problem(cfg)
    rule = cfg.get("judge_separation_rule") or escalation.separation_rule(cfg)
    checks.append(Check("judge_separation", "fail" if sep_err else "ok", sep_err or f"rule = {rule!r}"))

    # 6. Language stacks
    q = cfg.get("quality") or {}
    sdir = Path(cfg.get("stacks_dir", root / "stacks")).expanduser()
    if not sdir.is_absolute():
        sdir = (root / sdir).resolve()
    for sname in q.get("stacks") or ("python", "go", "kotlin"):
        try:
            st = stacks.load(sdir, sname)
            box = toolbox.path_of(cfg, st) if st.toolbox else None
            box_ok = box is None or box.is_dir()
            checks.append(Check(f"stack:{sname}", "ok" if box_ok else "warn",
                                f"toolbox ready ({box})" if box and box_ok else f"run `bin/factory stacks install {sname}`" if box else "loaded"))
        except Exception as e:
            checks.append(Check(f"stack:{sname}", "warn", f"not loaded: {e}"))

    # 7. Skills
    sk_err = skills_config.check_config(cfg, root)
    all_skills = skills_config.discover_all(cfg, root)
    checks.append(Check("skills", "fail" if sk_err else "ok",
                        sk_err or f"{len(all_skills)} discoverable ({sum(s.source == 'custom' for s in all_skills)} custom, "
                                  f"{sum(s.source == 'curated' for s in all_skills)} curated, "
                                  f"{sum(s.source == 'plugin' for s in all_skills)} plugin)"))
    return checks


def format_doctor(checks: list[Check]) -> str:
    width = max((len(c.name) for c in checks), default=12)
    lines = [f"{c.status.upper():<4}  {c.name:<{width}}  {c.detail}" for c in checks]
    fails = sum(c.status == "fail" for c in checks)
    warns = sum(c.status == "warn" for c in checks)
    lines.append(f"\nSummary: {len(checks) - fails - warns} ok, {warns} warn, {fails} fail")
    return "\n".join(lines)


def generate_local_config(*, preset: str = "deepseek-kimi", stack: str = "python",
                          harness: str | None = None, skills_dir: str = "") -> str:
    """Generate a ready-to-edit `config.local.toml` for AFK runs in Python, Go, or Kotlin."""
    if preset not in PRESETS:
        raise ValueError(f"unknown preset {preset!r} (have: {', '.join(PRESETS)})")
    if stack not in ("python", "go", "kotlin"):
        raise ValueError(f"unknown stack {stack!r} (have: python, go, kotlin)")
    import json
    stack_skill = f"{stack}-afk"
    dirs_line = f"dirs = [{json.dumps(skills_dir)}]" if skills_dir else '# dirs = ["~/my-project-skills"]'

    if preset == "claude":
        h = harness or "claude"
        model_block = f"""harness = "{h}"
judge_separation = "auto"

[models]
default = "sonnet"
implement = "sonnet"
review = "opus"
holdout = "opus"
plan_review = "opus"
"""
    elif preset == "glm-kimi":
        h = harness or "hermes"
        model_block = f"""harness = "{h}"
judge_separation = "family"
review_panel = "auto"

[harnesses]
implement = "{h}"
review = "pi"
holdout = "pi"
plan_review = "pi"

[models]
default = "zhipu/glm-5"
implement = "zhipu/glm-5"
review = "moonshot/kimi-k2.5"
holdout = "moonshot/kimi-k2.5"
plan_review = "moonshot/kimi-k2.5"
holdout_arbiter = "moonshot/kimi-k2.5"

[model_prices."zhipu/glm-5"]
input = 0.50
output = 2.00
cache_read = 0.10

[model_prices."moonshot/kimi-k2.5"]
input = 0.60
output = 2.50
cache_read = 0.15
"""
    else:  # deepseek-kimi
        h = harness or "opencode"
        model_block = f"""harness = "{h}"
judge_separation = "family"
review_panel = "auto"

[harnesses]
implement = "{h}"
review = "pi"
holdout = "pi"
plan_review = "pi"

[models]
default = "deepseek/deepseek-chat"
implement = "deepseek/deepseek-reasoner"
review = "moonshot/kimi-k2.5"
holdout = "moonshot/kimi-k2.5"
plan_review = "moonshot/kimi-k2.5"
holdout_arbiter = "moonshot/kimi-k2.5"

[model_prices."deepseek/deepseek-chat"]
input = 0.27
output = 1.10
cache_read = 0.07

[model_prices."deepseek/deepseek-reasoner"]
input = 0.55
output = 2.19
cache_read = 0.14

[model_prices."moonshot/kimi-k2.5"]
input = 0.60
output = 2.50
cache_read = 0.15
"""

    return f"""# Local machine configuration for software-factory (git-ignored).
# Generated by `bin/factory init --preset {preset} --stack {stack}`.
# Run `bin/factory doctor` to verify harnesses, sandbox, credentials, stacks, and skills.

{model_block}
budget_stop = "first"
usage_limit_wait_s = 21600
prevent_sleep = true
max_parallel_issues = 1

[quality]
require_stack = true
# require_pbt = true   # enforce Hypothesis (Python) / rapid (Go) / Kotest (Kotlin) property tests

[skills]
{dirs_line}
{stack} = ["{stack_skill}"]
# default = ["my-company-standards"]
# review = ["security-checklist"]

[gates]
# notify_webhook = "https://hooks.example.com/software-factory"
"""
