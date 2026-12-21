"""Multi-harness adapter registry (`claude`, `opencode`, `hermes`, `pi`)."""
from __future__ import annotations

from . import guards, skills  # noqa: F401
from .base import (  # noqa: F401
    ALL_PROVIDER_ENV_KEYS,
    PROFILES,
    PROVIDER_EGRESS_HOSTS,
    PROVIDER_ENV_KEYS,
    Harness,
    SessionSpec,
    capability_profile,
    compute_cost,
    egress_hosts_for,
    env_keep_for,
    parse_retry_after,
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
    """True when at least one configured node (or default) uses the `claude` harness."""
    cfg = cfg or {}
    if name_for(cfg, "") == "claude":
        return True
    table = cfg.get("harnesses")
    if isinstance(table, dict) and any(v == "claude" for v in table.values()):
        return True
    return False


def check_config(cfg: dict) -> str | None:
    """Validate `harness`, `[harnesses]`, `[max_completion_tokens]`, and `[max_turns]` in `config.toml`."""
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
    return guards.check_config(cfg)
