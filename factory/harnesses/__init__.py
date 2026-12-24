"""Multi-harness adapter registry (`claude`, `opencode`, `hermes`, `pi`): which CLI runs which node, and what a configuration may ask of one."""
from __future__ import annotations

import os

from .. import models
from . import guards, skills  # noqa: F401
from .base import (  # noqa: F401
    PROFILES,
    PROVIDER_ENV_KEYS,
    PROVIDERS,
    READ_ONLY_PROFILES,
    Harness,
    Launch,
    Outcome,
    SessionSpec,
    Unavailable,
    aliases,
    base_url,
    capability_profile,
    clean_env,
    compute_cost,
    egress_entry,
    key_words,
    on_loopback,
    parse_retry_after,
    provider_key,
    provider_of,
    url_problem,
)
from .claude import ClaudeHarness
from .hermes import HermesHarness
from .opencode import OpenCodeHarness
from .pi import PiHarness

DEFAULT_HARNESS = "claude"

HARNESSES: dict[str, Harness] = {
    "claude": ClaudeHarness(),
    "opencode": OpenCodeHarness(),
    "hermes": HermesHarness(),
    "pi": PiHarness(),
}
# Every kind of session a run can start (the `node` of `nodes.call`; a test compares it with the calls).
NODES = ("research", "decide", "prd", "amend", "amend_judge", "plan_review", "issues", "scaffold", "implement", "review", "survey", "diagnose", "ship", "holdout", "holdout_arbiter",
         "holdout_support", "issue_prune", "retro")


def known(name: object) -> bool:
    return isinstance(name, str) and name in HARNESSES


def get(name: str = DEFAULT_HARNESS) -> Harness:
    if name not in HARNESSES:
        raise ValueError(f"unknown harness {name!r} (have: {', '.join(HARNESSES)})")
    return HARNESSES[name]


def name_for(cfg: dict | None, node: str = "") -> str:
    """Resolve the harness name for `node` from `cfg`: `[harnesses] <node>` -> `[harnesses] default` -> `harness` -> `"claude"`."""
    cfg = cfg or {}
    table = cfg.get("harnesses")
    if isinstance(table, dict):
        if node and isinstance(table.get(node), str):
            return table[node]
        if isinstance(table.get("default"), str):
            return table["default"]
    top = cfg.get("harness")
    return top if isinstance(top, str) and top else DEFAULT_HARNESS


def for_node(cfg: dict | None, node: str = "") -> Harness:
    return get(name_for(cfg, node))


def any_uses_claude(cfg: dict | None) -> bool:
    """Whether any session a run can start is Claude Code's (and needs its login)."""
    return any(name_for(cfg, node) == "claude" for node in NODES)


def _table(cfg: dict, name: str) -> dict:
    return cfg[name] if isinstance(cfg.get(name), dict) else {}


def _models_of(cfg: dict, node: str) -> list[str]:
    """Every model a session of `node` may be asked for: its own, the steps of its escalation, the review panel's."""
    table = _table(cfg, "models")
    got = [table.get(node, table.get("default"))]
    if isinstance(steps := _table(cfg, "escalation").get(node), list):
        got += steps
    if node == "holdout_arbiter" and got[0]:   # its second ask may take a step of the one ladder there is
        from .. import escalation
        got.append(escalation.reask_choice({**cfg, "models": {"default": got[0], **table}})[0])
    if node == "review" and cfg.get("review_panel") in (True, "auto"):
        got += _table(cfg, "review_panel_models").values()
    return [m for m in got if isinstance(m, str) and m]


def reaches(h: Harness, model: str) -> bool:
    return (prov := provider_of(model)) in PROVIDERS and h.name in PROVIDERS[prov].cli


def _node_problem(cfg: dict, node: str, h: Harness) -> str | None:
    """Why a session of `node` could not run on the non-Claude CLI `h`, or None."""
    where = f"{node} runs on the `{h.name}` harness"
    if _table(cfg, "sandbox").get("mode", "off") != "bwrap":
        return f'{where}, which needs [sandbox] mode = "bwrap": nothing else would hold what it may read, write and reach'
    if cfg.get("session_isolation") == "bare":
        return f'{where}: session_isolation = "bare" is Claude Code\'s own'
    if _table(cfg, "mcp").get(node):
        return f"{where}, which is given no MCP servers: remove [mcp] {node}"
    fallbacks = _table(cfg, "fallback_models")
    if fallbacks.get(node, fallbacks.get("default")):
        return f"{where}, which has no fallback models: remove its [fallback_models] entry (or set {node} = [])"
    for table in guards.TABLES:
        if table not in h.limits and guards.configured(cfg, table, node) is not None:
            return f"{where}, which cannot be held to [{table}]: remove the entry that covers {node}"
    for model in _models_of(cfg, node):
        prov = provider_of(model)
        if not prov:
            return f"{where}: its model {model!r} is not one the factory can resolve ({models.UNKNOWN_HELP})"
        if not reaches(h, model):
            have = ", ".join(p for p, v in PROVIDERS.items() if h.name in v.cli)
            hint = "; Claude models run on the `claude` harness" if prov == "anthropic" else ""
            return f"{where}, which the factory cannot use with {model!r} (providers: {have}{hint})"
    return None


def check_config(cfg: dict) -> str | None:
    """What is wrong with `harness`, `[harnesses]`, `[provider_urls]`, `[max_completion_tokens]` and `[max_turns]`, or with a node that is given to a CLI that cannot
    run it, in one sentence; None when nothing is. Reads the configuration only: whether the CLI is installed is found when a session starts."""
    if "harness" in cfg:
        h = cfg["harness"]
        if not known(h):
            return f"harness must be one of {', '.join(HARNESSES)} (got {h!r})"
    if "harnesses" in cfg:
        table = cfg["harnesses"]
        if not isinstance(table, dict):
            return "[harnesses] must be a table of node = harness name"
        for k, v in table.items():
            if not known(v):
                return f"[harnesses] {k}: unknown harness {v!r} (have: {', '.join(HARNESSES)})"
            if k not in (*NODES, "default"):
                return f"[harnesses] {k}: no such node (have: default, {', '.join(NODES)})"
    if "provider_urls" in cfg:
        if not isinstance(cfg["provider_urls"], dict):
            return "[provider_urls] must be a table of provider = base URL"
        for k, v in cfg["provider_urls"].items():
            if not (k in PROVIDERS and PROVIDERS[k].cli):
                return f"[provider_urls] {k}: no such provider (have: {', '.join(p for p, d in PROVIDERS.items() if d.cli)})"
            if problem := url_problem(v):
                return f"[provider_urls] {k}: {problem}"
            if other := next((a for a in aliases(k) if cfg["provider_urls"].get(a, v) != v), None):
                return f"[provider_urls] {k} and {other} are one provider with one key: give one of them, or both the same URL"
            if on_loopback(v) and (cfg.get("sandbox") or {}).get("egress"):
                return (f"[provider_urls] {k}: a session with `[sandbox] egress` has a network of its own, where {v} is not this machine: leave `egress` out, or give the "
                        "provider a name that is not loopback")
    if problem := guards.check_config(cfg):
        return problem
    for node in NODES:
        if (h := for_node(cfg, node)).name != "claude" and (problem := _node_problem(cfg, node, h)):
            return problem
    return None


def key_problem(cfg: dict, environ: dict | None = None) -> str | None:
    """The sentence for a provider whose key is missing from the environment while a node on a non-Claude harness needs it, or None. A stored login of such a CLI is never
    used (its home is not shown to a session), so there is nothing else to look for."""
    environ = dict(os.environ) if environ is None else environ
    for node in NODES:
        if (h := for_node(cfg, node)).name == "claude":
            continue
        for model in _models_of(cfg, node):
            if provider_of(model) in PROVIDERS and not provider_key(model, environ):
                return f"{node} runs {model} on the `{h.name}` harness and its key is not set: export {key_words(model)}"
    return None
