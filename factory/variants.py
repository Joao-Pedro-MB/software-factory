"""Bench variants: a small overlay on the factory's configuration, so that one sweep can build the same ideas under two
configurations, prompts or skills and compare them.

A variant is `<bench_dir>/variants/<name>.toml` (the bench directory is hidden from every sandboxed process, and so is
the variant: a build never reads it). `base` is the name of the configuration as it is and has no file.

What a variant may set is a short list, not "any key", because a variant is written by hand and a typo or a copied
snippet must not be able to weaken a guarantee, or to put the owner's scenarios within reach of a build:

    models, effort, fallback_models, node_budget_usd, timeouts_s    tables, merged key by key into the config's own
    max_node_retries, max_infra_retries, infra_backoff_s, max_plan_revisions, max_issues, max_attempts_per_issue,
    max_implement_runs, max_review_rounds, max_prd_amendments, test_timeout_s   whole numbers
    use_plugin                                                      true or false
    budget_stop                                                     "first" or "whole" (what a budget that cannot pay all the
                                                                    work after a review does: `config.toml`)
    experiments                                                     a table of the flags `experiments.FLAGS` names (true or
                                                                    false), merged key by key into the config's own
    session_isolation                                               "project" or "bare" (never "inherit": it would load
                                                                    the operator's own settings, hooks and servers)
    prompts_dir, plugin_dir                                         a directory of prompts / of the plugin, relative to
                                                                    the factory's own directory or absolute

Everything else is refused, and the sweep does not start: `sandbox` (G1, G3, G5), `holdout_dir`, `use_holdouts`,
`max_holdout_scenarios`, `holdout_batch_criteria`, `max_holdout_total`, `holdout_scenario_timeout_s` (G4, and the grading of every variant must be the same),
`bench_dir`, `bench_max_spend_usd`, `builds_dir`, `total_budget_usd` (G6: one per-trial budget for the whole sweep, so that
the spend ceiling is ideas x trials x variants x that budget; a per-node cap in `node_budget_usd` is still clamped to what
is left of it), `supply_chain`, `mcp`, `gates` (a trial never stops for an operator: the bench forces every gate to `auto`), `retro` (a trial never runs a retro). A key that is not on the list at all is refused as unknown.

`prompts_dir` and `plugin_dir` are resolved and checked before anything is spent: the directory must exist, hold what the
factory's own would (every prompt file the factory has, and while `[quality] stacks` lists a stack the block `stack/<node>.md`
of each node that has one: the blocks of a build with a stack are read from this directory, never from the factory's own;
`.claude-plugin/plugin.json`), contain no symlink, and neither
lie inside nor contain the bench directory, the holdout store, the sandbox state directory or the builds directory. A
variant whose directory is missing is refused with its name; there is no fallback to the factory's own directory."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tomllib
from pathlib import Path

from . import escalation, experiments, harnesses, safefs, sandbox, stacks
from .sandbox import ROOT

NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,29}")   # no dot: a slug is `bench.<sweep>.<idea>.<variant>.t<k>`
BASE = "base"
MAX_FILE = 64 * 1024
MAX_FILES, MAX_BYTES = 2000, 16 << 20
TABLES = {"models": str, "effort": str, "fallback_models": list, "node_budget_usd": float, "timeouts_s": int,
          "harnesses": str, "max_completion_tokens": int, "max_turns": int}
COUNTS = ("max_node_retries", "max_infra_retries", "infra_backoff_s", "max_plan_revisions", "max_issues",
          "max_attempts_per_issue", "max_implement_runs", "max_review_rounds", "max_prd_amendments", "test_timeout_s")
DIRS = ("prompts_dir", "plugin_dir")
KEYS = (*TABLES, *COUNTS, "use_plugin", "budget_stop", "harness", "session_isolation", "experiments", *DIRS)
PROTECTED = {
    "sandbox": "the sandbox is G1, G3 and G5",
    "holdout_dir": "the holdout store is secret from builds (G4)",
    "use_holdouts": "holdouts are part of the factory's own verdict (G4)",
    "max_holdout_scenarios": "holdouts are part of the factory's own verdict (G4)",
    "holdout_batch_criteria": "holdouts are part of the factory's own verdict (G4)",
    "max_holdout_total": "holdouts are part of the factory's own verdict (G4)",
    "holdout_scenario_timeout_s": "every variant is graded the same way",
    "bench_dir": "the bench directory is secret and is where the variant itself lives",
    "bench_max_spend_usd": "the limit is the owner's, set by --max-spend or the config",
    "builds_dir": "a sweep's workspaces live in one place",
    "total_budget_usd": "G6: one per-trial budget for the whole sweep, so the spend ceiling holds",
    "supply_chain": "the install guard is G3",
    "quality": "the stacks and their minimums are the factory's own definition of a passing build, as `supply_chain` is of an install",
    "stacks_dir": "a variant may not point the gate at other stacks",
    "toolbox_dir": "the judges a stack's stages run are installed there: a variant may not point the gate at others",
    "services": "a service's image and limits are the operator's: a variant may not choose the engine the gate judges against",
    "mcp": "an MCP server is outside the factory's own checks",
    "gates": "a bench trial runs unattended: a gate may not stop it",
    "retro": "a bench trial never runs a retro, and a variant may not turn one on behind the owner's back",
    "change_max_issues": "the size of a change run is the owner's choice, and a bench variant builds products, not changes",
    "change_max_criteria": "the size of a change run is the owner's choice, and a bench variant builds products, not changes",
    "change_max_plan_revisions": "how often a change plan is sent back is the owner's choice, and a bench variant builds products, not changes",
    "change_budget_usd": "the budget of a change run is the owner's; a bench trial has the one budget of the sweep (G6)",
    "prevent_sleep": "whether this machine may sleep under a run is the owner's and the machine's: it is no part of what a variant compares",
    "infra_wait_s": "how long a dead network is waited out is the owner's choice and the machine's, not something a variant compares (a wait is hours)",
    "login_wait": "whether a run waits out the lapse of the stored login is about this machine's login, not about what is built",
    "judge_separation": "who may judge whom is the owner's rule, not something a variant compares (the rule is worked out again from the variant's own models and held for it)",
    "model_weights": "the prices the budget guard and the ceilings go by are the owner's: a variant may not change what a model costs",
    "model_prices": "the prices the budget guard and the ceilings go by are the owner's: a variant may not change what a model costs",
    "usage_limit_wait_s": "how long the owner's account is waited for is the owner's choice and the machine's, not something a variant compares (its numbers go to 10000, a wait is hours)",
}


class VariantError(ValueError):
    """The variant is not usable; the message names it and says why, and never quotes a scenario."""


def variants_dir(cfg: dict) -> Path:
    return sandbox.bench_path(cfg) / "variants"


def _num(v: object, kind: type) -> bool:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
        return False
    return isinstance(v, int) if kind is int else True


def _check_tables(name: str, cfg: dict, over: dict) -> dict:
    out: dict = {}
    for key, kind in TABLES.items():
        if key not in over:
            continue
        table = over[key]
        if not isinstance(table, dict):
            raise VariantError(f"variant {name}: {key} must be a table")
        known = set(cfg.get("models", {})) | {"default"} if key == "fallback_models" else set(cfg.get(key, {}))
        for node, val in table.items():
            if node not in known:
                raise VariantError(f"variant {name}: {key}.{node}: not a node this configuration names "
                                   f"(have: {', '.join(sorted(known))})")
            ok = (isinstance(val, list) and all(isinstance(x, str) and x for x in val)) if kind is list else \
                 (isinstance(val, str) and bool(val)) if kind is str else _num(val, kind)
            if key == "effort" and val is None:
                ok = True
            if not ok:
                raise VariantError(f"variant {name}: {key}.{node} has a value of the wrong kind")
        out[key] = {**cfg.get(key, {}), **table}
    return out


def _tree_hash(name: str, key: str, root: Path) -> str:
    """A hash of every file below `root` (names and bytes); refuses a symlink, too many files or too many bytes."""
    h, files, size = hashlib.sha256(), 0, 0
    for here, dirs, names in os.walk(root, followlinks=False):
        dirs.sort()
        for n in sorted(names + [d for d in dirs if (Path(here) / d).is_symlink()]):
            p = Path(here) / n
            if p.is_symlink() or not p.is_file():
                raise VariantError(f"variant {name}: {key} holds something that is not a plain file or directory: {p.relative_to(root)}")
            files += 1
            data = p.read_bytes()
            size += len(data)
            if files > MAX_FILES or size > MAX_BYTES:
                raise VariantError(f"variant {name}: {key} is larger than {MAX_FILES} files or {MAX_BYTES >> 20} MB")
            h.update(f"{p.relative_to(root)}\0{len(data)}\0".encode() + data)
    return h.hexdigest()


def _resolve_dir(name: str, key: str, raw: object, cfg: dict) -> tuple[str, str]:
    if not isinstance(raw, str) or not raw or "\0" in raw:
        raise VariantError(f"variant {name}: {key} must be a path")
    path = (ROOT / Path(raw).expanduser()).resolve()
    if not path.is_dir():
        raise VariantError(f"variant {name}: {key} {raw!r} is not a directory (resolved against {ROOT}); "
                           f"the factory's own is not used in its place")
    keep_out = [("the bench directory", sandbox.bench_path(cfg)),
                ("the sandbox state directory", Path((cfg.get("sandbox") or {}).get("state_dir", sandbox.DEFAULT_STATE_DIR)).expanduser().resolve()),
                ("the builds directory", Path(cfg.get("builds_dir", "")).expanduser().resolve())]
    if cfg.get("holdout_dir"):
        keep_out.append(("the holdout store", Path(cfg["holdout_dir"]).expanduser().resolve()))
    for what, other in keep_out:
        if safefs.covers(other, path) or safefs.covers(path, other):
            raise VariantError(f"variant {name}: {key} may not lie inside or contain {what}")
    if key == "prompts_dir":
        missing = sorted(p.name for p in (ROOT / "prompts").glob("*.md") if not (path / p.name).is_file())
        if (cfg.get("quality") or {}).get("stacks"):   # a build may have a stack: the blocks are read from this directory, not from the factory's
            missing += [f"stack/{n}.md" for n in stacks.BLOCK_NODES if not (path / "stack" / f"{n}.md").is_file()]
        if (cfg.get("quality") or {}).get("stacks") and cfg.get("services"):   # a build may have a service: its lines are read from this directory too
            missing += [f"services/{svc}/{n}.md" for svc in cfg["services"] for n in stacks.SERVICE_BLOCK_NODES
                        if not (path / "services" / svc / f"{n}.md").is_file()]
        if missing:
            raise VariantError(f"variant {name}: prompts_dir lacks {', '.join(missing)}: it must hold every prompt the factory has "
                               "(and, while [quality] stacks lists a stack, every block in stack/, and while [services] configures one, "
                               "its lines in services/<name>/)")
    elif not (path / ".claude-plugin" / "plugin.json").is_file():
        raise VariantError(f"variant {name}: plugin_dir has no .claude-plugin/plugin.json: it is not a plugin")
    return str(path), _tree_hash(name, key, path)


def load(cfg: dict, name: str) -> dict:
    """{name, overlay, print} of `bench/variants/<name>.toml`, checked. `overlay` is what `apply` merges: tables already
    merged with the config's own, directories resolved. `print` is a hash of the overlay and of the content of the
    directories it names, so that a resumed sweep can tell the variant changed. VariantError when it is not usable."""
    if not NAME_RE.fullmatch(name) or name == BASE:
        raise VariantError(f"variant name {name!r} must match {NAME_RE.pattern} ({BASE!r} is the configuration as it is)")
    try:
        raw = tomllib.loads(safefs.read(variants_dir(cfg), f"{name}.toml", MAX_FILE).decode("utf-8"))
    except FileNotFoundError:
        raise VariantError(f"no variant {name!r}: {variants_dir(cfg) / (name + '.toml')} does not exist") from None
    except tomllib.TOMLDecodeError as e:
        raise VariantError(f"variant {name}: {name}.toml is not valid TOML: {e}") from None
    except (OSError, UnicodeDecodeError):
        raise VariantError(f"variant {name}: {name}.toml is not a plain UTF-8 file of at most 64 KB") from None
    for key in raw:
        if key in PROTECTED:
            raise VariantError(f"variant {name}: {key} may not be overridden: {PROTECTED[key]}")
        if key not in KEYS:
            raise VariantError(f"variant {name}: unknown key {key!r}; a variant may set: {', '.join(KEYS)}")
    overlay = _check_tables(name, cfg, raw)
    for key in COUNTS:
        if key in raw:
            v = raw[key]
            if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 10_000:
                raise VariantError(f"variant {name}: {key} must be a whole number from 0 to 10000")
            overlay[key] = v
    if "use_plugin" in raw:
        if not isinstance(raw["use_plugin"], bool):
            raise VariantError(f"variant {name}: use_plugin must be true or false")
        overlay["use_plugin"] = raw["use_plugin"]
    if "budget_stop" in raw:
        if raw["budget_stop"] not in ("first", "whole"):
            raise VariantError(f"variant {name}: budget_stop must be \"first\" or \"whole\"")
        overlay["budget_stop"] = raw["budget_stop"]
    if "harness" in raw:
        if not harnesses.known(raw["harness"]):
            raise VariantError(f"variant {name}: unknown harness {raw['harness']!r} (have: {', '.join(harnesses.HARNESSES)})")
        overlay["harness"] = raw["harness"]
    if "session_isolation" in raw:
        if raw["session_isolation"] not in ("project", "bare"):
            raise VariantError(f"variant {name}: session_isolation must be \"project\" or \"bare\"")
        overlay["session_isolation"] = raw["session_isolation"]
    if "experiments" in raw:
        if problem := experiments.check_config(raw["experiments"], cfg):
            raise VariantError(f"variant {name}: {problem}")
        overlay["experiments"] = {**(cfg.get("experiments") or {}), **raw["experiments"]}
    trees = {}
    for key in DIRS:
        if key in raw:
            overlay[key], trees[key] = _resolve_dir(name, key, raw[key], cfg)
    merged = apply(cfg, {"name": name, "overlay": overlay})
    if problem := harnesses.check_config(merged):
        raise VariantError(f"variant {name}: {problem}")
    from .cli import check_escalation, check_fallbacks   # cli imports bench, which imports this module
    try:
        check_fallbacks(merged)
        check_escalation(merged)   # the variant's models against the configuration's own `[escalation]` list (a variant cannot set the list): a judge may not be a step of it
    except SystemExit as e:
        raise VariantError(f"variant {name}: {e.code}") from None
    rule = escalation.separation_rule(merged)   # the variant's own models may name other lineages than the configuration's: the rule is worked out again, and held for the variant
    if problem := escalation.separation_problem({**merged, "judge_separation_rule": rule}):
        raise VariantError(f"variant {name}: {problem}")
    print_of = hashlib.sha256(json.dumps([overlay, trees], sort_keys=True).encode()).hexdigest()   # of what the variant file says: the rule is worked out from it, so it adds nothing (and a sweep started before it existed still resumes)
    if rule != cfg.get("judge_separation_rule", "model"):   # only when the variant changes it, so the overlay of a variant that does not is what it always was
        overlay["judge_separation_rule"] = rule
    return {"name": name, "overlay": overlay, "print": print_of}


def apply(cfg: dict, variant: dict | None) -> dict:
    """The configuration a trial of `variant` runs with; `cfg` itself is not changed."""
    return {**cfg, **variant["overlay"]} if variant else dict(cfg)
