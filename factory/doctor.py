"""AFK readiness diagnostics (`factory doctor`) and starter `config.local.toml` generator (`factory init`)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

from . import escalation, harnesses, models, sandbox, skills_config, stacks, toolbox

ROOT = Path(__file__).resolve().parent.parent
PRESETS = ("claude", "deepseek-kimi", "glm-kimi")
MIN_GIT = (2, 41)   # `git --attr-source`, which every git call of the orchestrator passes
MIN_GIT_NOTE = "git 2.41 or later is needed"
NO_LOGIN = "no Claude login found: run `claude` once and log in, or set CLAUDE_CODE_OAUTH_TOKEN (from `claude setup-token`)"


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


def _start_problem(cfg: dict, name: str) -> str:
    """Why the adapter could not start the CLI `name` the way the configuration asks for it ("" when it could, and when no node names a model for it):
    its own `launch`, which checks how the CLI is installed and starts nothing."""
    h = harnesses.get(name)
    for node in harnesses.NODES:
        if harnesses.name_for(cfg, node) != name:
            continue
        for model in harnesses._models_of(cfg, node):
            if not harnesses.reaches(h, model):
                continue
            spec = harnesses.SessionSpec(model=model, effort=None, schema=None, tools=[], allowed=[], budget=0, node=node, cfg=cfg)
            with tempfile.TemporaryDirectory() as state:
                try:
                    h.launch(spec, Path(state), "doctor")
                except (harnesses.Unavailable, OSError) as e:
                    return str(e)[:300]
            return ""
    return ""


def run_doctor(cfg: dict, root: Path = ROOT) -> list[Check]:
    """Run non-destructive AFK readiness diagnostics over the host environment and configuration."""
    checks: list[Check] = []
    # 1. Python & git
    py_ok = sys.version_info >= (3, 11)
    checks.append(Check("python", "ok" if py_ok else "fail",
                        f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"))
    git_ver = _cmd_version("git")
    m = re.search(r"(\d+)\.(\d+)", git_ver)
    git_bad = not git_ver or (m is not None and (int(m.group(1)), int(m.group(2))) < MIN_GIT)
    checks.append(Check("git", "fail" if git_bad else "ok", (git_ver or "git not found on PATH") + (f": {MIN_GIT_NOTE}" if git_bad else "")))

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
        if is_active and name != "claude" and (problem := _start_problem(cfg, name)):
            checks.append(Check(f"harness:{name}", "fail", f"the factory cannot start it: {problem} [REQUIRED by config]"))
        elif ver:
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
                prob = sandbox.login_problem(within=300) or (NO_LOGIN if sandbox.login_expiry() is None else None)
                checks.append(Check("auth:claude", "warn" if prob else "ok", prob or "stored Claude OAuth login valid"))
        else:
            problem = harnesses.key_problem(cfg)   # a login the CLI keeps under the home directory is never shown to a session, so only the environment counts
            checks.append(Check(f"auth:{name}", "fail" if problem else "ok", problem or "the key of each provider in use is set"))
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
    return "\n".join([*lines, *_next_step(checks)])


def _next_step(checks: list[Check]) -> list[str]:
    """What to do after reading the list, the first thing first."""
    stack_lines = {c.name.removeprefix("stack:"): c.status for c in checks if c.name.startswith("stack:")}
    ready = [s for s, status in stack_lines.items() if status == "ok"]
    if any(c.status == "fail" for c in checks):
        return ["Next: put the FAIL lines right (docs/getting-started.md has the usual causes)."]
    if any(c.name == "auth:claude" and c.status == "warn" for c in checks):
        return ["Next: put the login right (the auth:claude line); no session can start without it."]
    if stack_lines and not ready:
        return [f"Next: install the tools of one language: bin/factory stacks install {next(iter(stack_lines))}"]
    stack = f" --stack {ready[0]}" if ready else ""
    return [f'Next: a small first build, which spends real money, at most $4: bin/factory new --profile cheap{stack} "A CLI that counts words in text files"']


JUDGING = ("plan_review", "amend_judge", "review", "holdout", "holdout_arbiter", "holdout_support")   # the nodes that judge or check what another wrote
PAIRS = {   # preset: (who writes, who implements, who judges, the writer's harness, the judge's harness); the families differ, which is the point
    "deepseek-kimi": ("deepseek/deepseek-flash", "deepseek/deepseek-v4-pro", "moonshot/kimi-k3.1-pro", "opencode", "pi"),
    "glm-kimi": ("zhipu/glm-5", "zhipu/glm-5", "moonshot/kimi-k3.1-pro", "hermes", "pi"),
}
PRICES = {   # US dollars per million tokens: input, output, cached input (DeepSeek's at its peak hours, twice the others). Starting values to be checked against the provider's page: the budget guard counts with them
    "deepseek/deepseek-flash": (0.30, 1.20, 0.006), "deepseek/deepseek-v4-pro": (1.32, 3.96, 0.044), "zhipu/glm-5": (1.00, 3.20, 0.20), "moonshot/kimi-k3.1-pro": (2.00, 10.00, 0.20),
}


def _nodes(root: Path = ROOT) -> list[str]:
    """Every node that `config.toml` names a model for. A local file is laid over that table key by key, so a preset for other models must name each one: a node it
    leaves out would keep its Claude model on a harness that has no login for it."""
    return list(tomllib.loads((root / "config.toml").read_text())["models"])


def _claude_blocks(harness: str | None) -> tuple[str, str]:
    return f'harness = "{harness or "claude"}"', "# The models are config.toml's; name here only what this machine changes.\n# [models]\n# implement = \"opus\""


def _pair_blocks(preset: str, harness: str | None) -> tuple[str, str]:
    writer, implementer, judge, writes_on, judges_on = PAIRS[preset]
    nodes = _nodes()
    judging = [n for n in nodes if n in JUDGING]
    top = f'harness = "{harness or writes_on}"\njudge_separation = "family"'
    tables = ["[harnesses]", *(f'{n} = "{judges_on}"' for n in judging), "", "# every node is named: one that is not would keep config.toml's Claude model", "[models]",
              *(f'{n} = "{judge if n in JUDGING else implementer if n == "implement" else writer}"' for n in nodes), "", "# USD per million tokens: check them, the budget guard counts with them"]
    for m in dict.fromkeys((writer, implementer, judge)):
        i, o, c = PRICES[m]
        tables += [f'[model_prices."{m}"]', f"input = {i:.2f}", f"output = {o:.2f}", f"cache_read = {c:g}", ""]
    return top, "\n".join(tables).rstrip()


def generate_local_config(*, preset: str = "claude", stack: str = "python",
                          harness: str | None = None, skills_dir: str = "") -> str:
    """Generate a ready-to-edit `config.local.toml` for AFK runs in Python, Go, or Kotlin."""
    if preset not in PRESETS:
        raise ValueError(f"unknown preset {preset!r} (have: {', '.join(PRESETS)})")
    if stack not in ("python", "go", "kotlin"):
        raise ValueError(f"unknown stack {stack!r} (have: python, go, kotlin)")
    stack_skill = f"{stack}-afk"
    dirs_line = f"dirs = [{json.dumps(skills_dir)}]" if skills_dir else '# dirs = ["~/my-project-skills"]'
    harness_block, model_block = _claude_blocks(harness) if preset == "claude" else _pair_blocks(preset, harness)

    return f"""# Local machine configuration for software-factory (git-ignored).
# Generated by `bin/factory init --preset {preset} --stack {stack}`.
# Run `bin/factory doctor` to verify harnesses, sandbox, credentials, stacks, and skills.

# Keys without a table come first: below a [table] line they would belong to that table.
{harness_block}
budget_stop = "first"
usage_limit_wait_s = 21600
prevent_sleep = true

{model_block}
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
