"""Per-node limits a session's CLI is configured with: the operator's `[max_completion_tokens]` and `[max_turns]`, and defaults for Kimi, whose API reserves the whole
output limit against the account's rate limit and which goes on for hundreds of tool calls when nothing stops it. Pure functions."""
from __future__ import annotations

from dataclasses import dataclass

from .. import models

KIMI_MAX_TOKENS = {True: 32768, False: 16384}   # by whether the node writes code
KIMI_MAX_TURNS = {True: 150, False: 60}
CODE_NODES = frozenset({"scaffold", "implement", "ship"})
TABLES = {"max_completion_tokens": 1_000_000, "max_turns": 10_000}   # the largest value of each


@dataclass(frozen=True)
class Limits:
    max_completion_tokens: int | None = None
    max_turns: int | None = None


def configured(cfg: dict | None, table: str, node: str) -> int | None:
    """The operator's own value for `node` (its entry, else `default`), None when there is none."""
    entries = (cfg or {}).get(table)
    if isinstance(entries, dict):
        for key in (node, "default"):
            val = entries.get(key)
            if isinstance(val, int) and not isinstance(val, bool) and val > 0:
                return val
    return None


def limits_for(model: str, node: str = "", cfg: dict | None = None) -> Limits:
    tokens, turns = configured(cfg, "max_completion_tokens", node), configured(cfg, "max_turns", node)
    if models.family(model) == "kimi":
        code = node in CODE_NODES
        tokens, turns = tokens or KIMI_MAX_TOKENS[code], turns or KIMI_MAX_TURNS[code]
    return Limits(tokens, turns)


def check_config(cfg: dict) -> str | None:
    """Validate optional `[max_completion_tokens]` and `[max_turns]` tables in `config.toml`."""
    for key, hi in TABLES.items():
        table = cfg.get(key)
        if table is None:
            continue
        if not isinstance(table, dict):
            return f"[{key}] must be a table of node = positive integer"
        for k, v in table.items():
            if not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= hi:
                return f"[{key}] {k}: must be an integer from 1 to {hi:,} (got {v!r})"
    return None
