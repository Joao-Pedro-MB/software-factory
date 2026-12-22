"""Base Harness protocol, capability profiles, provider env/egress mappings, and hybrid cost accounting."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from .. import models

# Coarse capability profiles translated per harness; `bwrap` + egress proxy remain the OS security boundary.
PROFILES = ("none", "read_only", "plan_write", "review_exec", "code_exec")

# Provider -> environment variables to keep inside sandboxed sessions.
PROVIDER_ENV_KEYS: dict[str, tuple[str, ...]] = {
    "anthropic": ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"),
    "deepseek": ("DEEPSEEK_API_KEY",),
    "moonshot": ("MOONSHOT_API_KEY", "KIMI_API_KEY"),
    "moonshotai": ("MOONSHOT_API_KEY", "KIMI_API_KEY"),
    "zhipu": ("ZHIPU_API_KEY", "ZHIPUAI_API_KEY", "ZAI_API_KEY"),
    "zhipuai": ("ZHIPU_API_KEY", "ZHIPUAI_API_KEY", "ZAI_API_KEY"),
    "zai": ("ZAI_API_KEY", "ZHIPU_API_KEY"),
    "z-ai": ("ZAI_API_KEY", "ZHIPU_API_KEY"),
    "openai": ("OPENAI_API_KEY",),
    "openrouter": ("OPENROUTER_API_KEY",),
    "google": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "xai": ("XAI_API_KEY",),
    "mistral": ("MISTRAL_API_KEY",),
}

# Provider -> default API destination hosts (for `[sandbox] egress` allow-lists).
PROVIDER_EGRESS_HOSTS: dict[str, tuple[str, ...]] = {
    "anthropic": ("api.anthropic.com",),
    "deepseek": ("api.deepseek.com",),
    "moonshot": ("api.moonshot.ai", "api.moonshot.cn"),
    "moonshotai": ("api.moonshot.ai", "api.moonshot.cn"),
    "zhipu": ("open.bigmodel.cn", "api.z.ai"),
    "zhipuai": ("open.bigmodel.cn", "api.z.ai"),
    "zai": ("api.z.ai", "open.bigmodel.cn"),
    "z-ai": ("api.z.ai", "open.bigmodel.cn"),
    "openai": ("api.openai.com",),
    "openrouter": ("openrouter.ai",),
    "google": ("generativelanguage.googleapis.com",),
    "xai": ("api.x.ai",),
    "mistral": ("api.mistral.ai",),
}

ALL_PROVIDER_ENV_KEYS: tuple[str, ...] = tuple(dict.fromkeys(
    k for keys in PROVIDER_ENV_KEYS.values() for k in keys
))

_RETRY_AFTER_RE = re.compile(
    r"(?:retry[-_ ]?after|x-ratelimit-reset(?:-requests|-tokens)?)\s*[:=]\s*(\d+(?:\.\d+)?)\s*(ms|s|m)?"
    r"|(?:retry|try again)\s+in\s+(\d+(?:\.\d+)?)\s*(ms|s|sec|seconds|m|min|minutes)?\b",
    re.IGNORECASE,
)


def capability_profile(tools: Sequence[str], allowed: Sequence[str] = ()) -> str:
    """Map the factory's tool list into one of `PROFILES`."""
    tset = set(tools or ())
    if not tset:
        return "none"
    has_write = bool(tset & {"Write", "Edit"})
    has_bash = "Bash" in tset or any(a == "Bash" or a.startswith("Bash(") for a in (allowed or ()))
    if has_write and has_bash:
        return "code_exec"
    if has_write:
        return "plan_write"
    if has_bash:
        return "review_exec"
    return "read_only"


def env_keep_for(harness_name: str, model: str = "") -> tuple[str, ...]:
    """Environment variable names to pass through into a sandboxed session for `(harness_name, model)`."""
    prov = models.provider(model) if model else None
    keys: list[str] = []
    if prov and prov in PROVIDER_ENV_KEYS:
        keys.extend(PROVIDER_ENV_KEYS[prov])
    if harness_name == "claude":
        keys.extend(PROVIDER_ENV_KEYS["anthropic"])
    elif not keys:
        keys.extend(ALL_PROVIDER_ENV_KEYS)
    return tuple(dict.fromkeys(keys))


def egress_hosts_for(model: str = "") -> tuple[str, ...]:
    """Default API hosts for `model`'s provider."""
    prov = models.provider(model) if model else "anthropic"
    return PROVIDER_EGRESS_HOSTS.get(prov or "anthropic", ())


def parse_retry_after(text: str) -> float | None:
    """Extract a `Retry-After`, `x-ratelimit-reset-*`, or `retry in Ns` delay in seconds from error text/stderr, or None."""
    if not text:
        return None
    m = _RETRY_AFTER_RE.search(text)
    if not m:
        return None
    num_s = m.group(1) or m.group(3)
    unit = (m.group(2) or m.group(4) or "s").lower()
    val = float(num_s)
    if unit == "ms":
        val /= 1000.0
    elif unit in ("m", "min", "minutes"):
        val *= 60.0
    if not math.isfinite(val) or val < 0 or val > 7 * 86400:
        return None
    return val


def safe_int(value: object) -> int:
    """Bounded non-negative int from untrusted JSON token fields; 0 on invalid/bool/non-finite."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    if isinstance(value, float) and not math.isfinite(value):
        return 0
    n = int(value)
    return n if 0 <= n <= 10 ** 12 else 0


def safe_float(value: object) -> float:
    """Finite non-negative float from untrusted JSON cost fields; 0.0 on invalid/bool/NaN/Inf."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    f = float(value)
    return f if math.isfinite(f) and f >= 0 else 0.0


def compute_cost(reported: object, meta: dict, model: str, budget: float, cfg: dict | None = None) -> tuple[float, bool]:
    """Hybrid cost calculation for non-Claude harnesses:
    1. Trust finite `reported > 0` (clamped to `budget`).
    2. Otherwise compute from `meta` token counts × `[model_prices]` (clamped to `budget`).
    3. If tokens were reported (`tokens_in` or `tokens_out` > 0) and no price table is configured,
       fall back conservatively to `budget` and return `(budget, True)` (note_fallback=True).
    4. If neither cost nor tokens were reported, return `(budget, True)`."""
    if isinstance(reported, (int, float)) and not isinstance(reported, bool) and math.isfinite(reported) and reported > 0:
        return min(float(reported), budget), False
    has_tokens = any(isinstance(meta.get(k), int) and meta[k] > 0 for k in ("tokens_in", "tokens_out", "cache_read", "cache_write"))
    if has_tokens and (p := models.price(model, cfg)) is not None:
        calc = models.cost(meta, p)
        if calc > 0:
            return min(calc, budget), False
    return budget, True


@dataclass(frozen=True)
class SessionSpec:
    model: str
    effort: str | None
    schema: dict | None
    tools: list[str]
    allowed: list[str]
    budget: float
    isolation: str = "inherit"
    plugin_dir: Any = None
    mcp_config: Path | None = None
    persist: bool = True
    fallback: list[str] | None = None
    output_format: str = "json"
    settings: str | None = None
    node: str = ""
    cfg: dict | None = None
    usage_file: Path | None = None


class Harness:
    """Protocol implemented by each coding-agent CLI adapter."""
    name: str = ""
    binary: str = ""
    needs_claude_login: bool = False
    native_schema: bool = False
    supports_plugins: bool = False

    def build_cmd(self, spec: SessionSpec) -> list[str]:
        raise NotImplementedError

    def extra_env(self, spec: SessionSpec) -> dict[str, str]:
        return {}

    def prepare_prompt(self, prompt: str, spec: SessionSpec) -> str:
        return prompt

    def parse_output(self, stdout: str, returncode: int, budget: float, *,
                     stderr: str = "", spec: SessionSpec | None = None):
        raise NotImplementedError
