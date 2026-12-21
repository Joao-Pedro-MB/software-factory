"""Model-specific reliability guards for DeepSeek, Kimi (Moonshot), and GLM (Zhipu/Z.ai).

Pure functions over model name, node name, and config: no I/O, no global state."""
from __future__ import annotations

from dataclasses import dataclass

from .. import models

# Default per-node max_completion_tokens for Kimi (Moonshot reserves max_completion_tokens up front
# against its TPM quota, while thinking models need enough headroom for reasoning_content + content).
KIMI_DEFAULT_MAX_TOKENS_PLAN = 16384
KIMI_DEFAULT_MAX_TOKENS_CODE = 32768
KIMI_DEFAULT_MAX_TURNS_PLAN = 60
KIMI_DEFAULT_MAX_TURNS_CODE = 150

CODE_NODES = frozenset({"scaffold", "implement", "ship"})


@dataclass(frozen=True)
class ModelGuards:
    family: str
    retry_empty_json: bool = False          # DeepSeek: whitespace-only JSON with finish_reason="stop"
    no_thinking_with_json_object: bool = False  # DeepSeek: never combine thinking + response_format=json_object
    no_tools_with_json_object: bool = False     # GLM: never combine tools + response_format=json_object
    preserve_reasoning_content: bool = False    # DeepSeek, Kimi, GLM: echo reasoning_content in multi-turn tool loops
    clear_thinking: bool | None = None          # GLM: pass clear_thinking=false across agent turns
    tool_stream: bool = False                   # GLM: pass tool_stream=true when streaming tool calls
    temperature_lock: bool = False              # Kimi: thinking mode locks temperature=1.0, rejects penalty overrides
    max_completion_tokens: int | None = None    # Kimi: sized per node to avoid TPM reservation starvation
    max_turns: int | None = None                # Kimi: external turn cap (trained for 200-300+ tool calls)
    prompt_cache_tail: bool = True              # Keep static prompt prefix at top, volatile context at tail


def _configured_int(table: object, node: str, default: int | None) -> int | None:
    if isinstance(table, dict):
        for key in (node, "default"):
            val = table.get(key)
            if isinstance(val, int) and not isinstance(val, bool) and val > 0:
                return val
    return default


def for_model(model: str, node: str = "", cfg: dict | None = None) -> ModelGuards:
    """Return the reliability guards for `model` on `node`."""
    fam = models.family(model) or ""
    cfg = cfg or {}
    is_code = node in CODE_NODES
    max_tok_cfg = _configured_int(cfg.get("max_completion_tokens"), node, None)
    max_turns_cfg = _configured_int(cfg.get("max_turns"), node, None)

    if fam == "deepseek":
        return ModelGuards(
            family=fam,
            retry_empty_json=True,
            no_thinking_with_json_object=True,
            preserve_reasoning_content=True,
            max_completion_tokens=max_tok_cfg,
            max_turns=max_turns_cfg,
        )
    if fam == "kimi":
        return ModelGuards(
            family=fam,
            preserve_reasoning_content=True,
            temperature_lock=True,
            max_completion_tokens=max_tok_cfg or (KIMI_DEFAULT_MAX_TOKENS_CODE if is_code else KIMI_DEFAULT_MAX_TOKENS_PLAN),
            max_turns=max_turns_cfg or (KIMI_DEFAULT_MAX_TURNS_CODE if is_code else KIMI_DEFAULT_MAX_TURNS_PLAN),
        )
    if fam == "glm":
        return ModelGuards(
            family=fam,
            no_tools_with_json_object=True,
            preserve_reasoning_content=True,
            clear_thinking=False,
            tool_stream=True,
            max_completion_tokens=max_tok_cfg,
            max_turns=max_turns_cfg,
        )
    return ModelGuards(
        family=fam,
        max_completion_tokens=max_tok_cfg,
        max_turns=max_turns_cfg,
    )


def is_empty_json_glitch(text: str, finish_reason: str = "", guards: ModelGuards | None = None) -> bool:
    """True when DeepSeek returns empty or whitespace-only text with finish_reason=='stop' (known JSON failure mode)."""
    if guards is None or not guards.retry_empty_json:
        return False
    return (not text or not text.strip()) and finish_reason in ("", "stop", "end_turn")


def check_config(cfg: dict) -> str | None:
    """Validate optional `[max_completion_tokens]` and `[max_turns]` tables in `config.toml`."""
    for key, hi in (("max_completion_tokens", 1_000_000), ("max_turns", 10_000)):
        table = cfg.get(key)
        if table is None:
            continue
        if not isinstance(table, dict):
            return f"[{key}] must be a table of node = positive integer"
        for k, v in table.items():
            if not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= hi:
                return f"[{key}] {k}: must be an integer from 1 to {hi:,} (got {v!r})"
    return None
