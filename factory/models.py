"""What a model name in the configuration means. The `claude` CLI takes a family alias (`opus`, `sonnet`, `haiku`), a full id
(`claude-sonnet-5-5`; the families are the keys of `LATEST`), a dated id (`claude-sonnet-5-5-20261001`), the old order (`claude-3-5-haiku-20241022`), a `-latest` id and a
`[1m]` context suffix; the factory only compares and prices names, so every check and the budget guard go through `resolve` and
`weight` and judge the model, not the spelling. Another provider's model is written `provider/model` (`deepseek/deepseek-flash`,
`moonshot/kimi-k3.1-pro`, `zhipu/glm-4.7`, `openrouter/deepseek/deepseek-flash`): the provider is always named, so a bare `deepseek-flash` is not a name the factory can
place. A name that is none of those forms is unknown: `resolve` says None.

A model has a provider (who serves it: `provider`), a lineage (who trained it, which is what "a judge is not the model it judges" can mean across providers:
`family`) and, for Claude, a tier (`tier`: haiku, sonnet, opus, fable). Prices: the built-in `WEIGHT` of a Claude tier, and what a configuration adds
(`[model_weights]`, `[model_prices]`, both passed as the configuration; this module keeps no table of its own that a configuration could change)."""
from __future__ import annotations

import math
import re

LATEST = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5", "opus": "claude-opus-5-5", "fable": "claude-fable-5-2"}   # the tiers the factory knows, and what each alias names today. A newer tier is one entry here: a name of any other Claude tier is refused at load, typos included
WEIGHT = {"haiku": 1.0, "sonnet": 3.0, "opus": 5.0}   # the price of a Claude tier's session, relative (input and output prices of the tiers; the budget guard uses ratios only). A tier in LATEST with no entry here is priced as the dearest known one (`weight`)
PRICE_UNIT_IN, PRICE_UNIT_OUT = 1.0, 5.0   # weight 1.0 stands for $1 per million input tokens and $5 per million output tokens (haiku's prices, from which the built-in 1 : 3 : 5 ratios were taken): `weight` of a `[model_prices]` entry is the mean of its input and output prices in these units
MAX_SPEC = 100   # characters of a `provider/model` spec
MAX_WEIGHT, MAX_PRICE = 10_000, 100_000   # the largest weight and the largest price per million tokens a configuration may state
MAX_TOKENS = 10 ** 15   # a count above this is not a count of tokens (`cost` keeps the sum finite)
UNKNOWN_HELP = "a Claude alias (opus, sonnet, haiku) or an id such as claude-sonnet-5-5, with an optional date or [1m], or provider/model such as deepseek/deepseek-flash"
PRICE_KEYS = ("input", "output", "cache_read", "cache_write")
_TIER = "|".join(LATEST)
_NEW = re.compile(rf"claude-({_TIER})-(\d{{1,2}})(?:-(\d{{1,2}}))?(?:-(?:\d{{8}}|latest))?")
_OLD = re.compile(rf"claude-(\d{{1,2}})(?:-(\d{{1,2}}))?-({_TIER})(?:-(?:\d{{8}}|latest))?")
_PROVIDER = re.compile(r"[a-z0-9][a-z0-9._-]*")
_O_SERIES = re.compile(r"o[134](?![a-z0-9])")   # o1, o3-mini, o4-mini: not "orca"
_CLAUDE_SEGMENT = re.compile(r"(?:^|\.)claude(?![a-z])")   # `claude-sonnet-5.5`, and a cloud's `anthropic.claude-3-5-sonnet`
# Lineage by the start of the LAST path segment of a spec (the model's own name, whatever route reaches it).
_LINEAGE = (("deepseek", "deepseek"), ("kimi", "kimi"), ("moonshot", "kimi"), ("chatglm", "glm"), ("glm", "glm"), ("gpt", "gpt"), ("gemini", "gemini"), ("qwen", "qwen"),
            ("qwq", "qwen"), ("grok", "grok"), ("mistral", "mistral"), ("codestral", "mistral"), ("devstral", "mistral"), ("ministral", "mistral"),
            ("mixtral", "mistral"), ("llama", "llama"), ("minimax", "minimax"))
# The vendor segments of a route (`provider` or the segment before the model: `openrouter/z-ai/glm-4.6`), used only when the model's own name does not say who trained it (`deepseek/chat`).
_VENDORS = {"anthropic": "claude", "deepseek": "deepseek", "moonshot": "kimi", "moonshotai": "kimi", "zhipu": "glm", "zhipuai": "glm", "zai": "glm", "z-ai": "glm",
            "openai": "gpt", "google": "gemini", "qwen": "qwen", "alibaba": "qwen", "xai": "grok", "x-ai": "grok", "mistral": "mistral", "mistralai": "mistral",
            "meta-llama": "llama", "meta": "llama", "minimax": "minimax"}
_notes: list[str] = []   # what the log is to say once (`take_notes`)
_said: set[str] = set()


def _claude(text: str) -> str | None:
    """The canonical id (`claude-<tier>-<major>[-<minor>]`) of a Claude name in any of the old forms (already stripped and lower-cased), else None."""
    text = text.removesuffix("[1m]")
    if text in LATEST:
        return LATEST[text]
    if m := _NEW.fullmatch(text):
        tier, major, minor = m.groups()
    elif m := _OLD.fullmatch(text):
        major, minor, tier = m.groups()
    else:
        return None
    return f"claude-{tier}-{int(major)}" + (f"-{int(minor)}" if minor else "")


def _spec(text: str) -> bool:
    """Whether a lower-cased text is a well-formed `provider/model`: a provider (letters, digits, `.`, `_`, `-`, starting with a letter or a digit), then a model that may
    hold more `/`, with no empty part, no whitespace, printable, at most `MAX_SPEC` characters in all. Nothing of what follows the model's name is parsed (`#variant`, `:high`)."""
    provider, sep, rest = text.partition("/")
    return (bool(sep) and len(text) <= MAX_SPEC and _PROVIDER.fullmatch(provider) is not None and text.isprintable() and not any(c.isspace() for c in text)
            and all(rest.split("/")))


def resolve(name: object) -> str | None:
    """The canonical id of a model name, or None when the factory cannot tell which model it is: `claude-<tier>-<major>[-<minor>]` for a Claude name (bare or as
    `anthropic/<name>`), else for a well-formed `provider/model` the spec as written, lower-cased."""
    if not isinstance(name, str):
        return None
    text = name.strip().lower()
    if (r := _claude(text)) is not None:
        return r
    if text.startswith("anthropic/") and (r := _claude(text.removeprefix("anthropic/"))) is not None:
        return r
    return text if _spec(text) else None


def provider(name: object) -> str | None:
    """Who serves the model: `anthropic` for every Claude form (bare or `anthropic/`-prefixed), else the first segment of the spec; None when unresolved."""
    if (r := resolve(name)) is None:
        return None
    return "anthropic" if r.startswith("claude-") and "/" not in r else r.split("/")[0]


def tier(name: object) -> str | None:
    """The Claude tier (`haiku`, `sonnet`, `opus`, `fable`) of a name, None for a model that is not Claude's or a name that is not resolved."""
    return r.split("-")[1] if (r := resolve(name)) is not None and r.startswith("claude-") and "/" not in r else None


def family(name: object) -> str | None:
    """The lineage of a model, who trained it, whatever route reaches it: `claude` for every Claude model (bare, `anthropic/...`, `openrouter/anthropic/claude-...`),
    `deepseek`, `kimi`, `glm`, `gpt`, `gemini`, `qwen`, `grok`, `mistral`, `llama`, `minimax` by the start of the model's own name (the last path segment), else the vendor
    segment of the route when it is a known one, else the leading letters of the last segment, else the provider. None when the name is not resolved."""
    if (r := resolve(name)) is None:
        return None
    if tier(r) is not None:
        return "claude"
    parts = r.split("/")
    last = parts[-1]
    if _CLAUDE_SEGMENT.search(last):
        return "claude"
    if _O_SERIES.match(last):
        return "gpt"
    for start, fam in _LINEAGE:
        if last.startswith(start):
            return fam
    for vendor in parts[:-1]:
        if vendor in _VENDORS:
            return _VENDORS[vendor]
    return m.group() if (m := re.match(r"[a-z]+", last)) else parts[0]


def kin(a: object, b: object) -> bool:
    """Whether two names are models of one lineage (`family`); a name that is not resolved is nobody's kin."""
    fa, fb = family(a), family(b)
    return fa is not None and fa == fb


def _entry(table: object, rid: str) -> object:
    """The value of the entry of a `[model_weights]` / `[model_prices]` table whose key names the model `rid` (in any spelling), None when there is none."""
    if isinstance(table, dict):
        for key, value in table.items():
            if resolve(key) == rid:
                return value
    return None


def _number(v: object, top: float) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0 <= v <= top else None


def price(name: object, cfg: dict | None = None) -> dict | None:
    """The four figures (`input`, `output`, `cache_read`, `cache_write`; US dollars per million tokens) of the `[model_prices]` entry of the model, or None. A cache price the entry lacks is
    the input price, never cheaper than the truth."""
    if (rid := resolve(name)) is None or not isinstance(entry := _entry((cfg or {}).get("model_prices"), rid), dict):
        return None
    got = {k: _number(entry.get(k), MAX_PRICE) for k in PRICE_KEYS}
    if got["input"] is None or got["output"] is None:
        return None
    return {"input": got["input"], "output": got["output"], "cache_read": got["input"] if got["cache_read"] is None else got["cache_read"],
            "cache_write": got["input"] if got["cache_write"] is None else got["cache_write"]}


def _derived(p: dict) -> float:
    return (p["input"] / PRICE_UNIT_IN + p["output"] / PRICE_UNIT_OUT) / 2


def weight(name: object, cfg: dict | None = None) -> float | None:
    """The relative price of a session on this model, None for a name that is not resolved. In this order: the `[model_weights]` entry of the model (`cfg`); for a
    Claude model the built-in weight of its tier; for a model with a `[model_prices]` entry the weight derived from it; else the dearest known weight (never cheaper), said once."""
    if (rid := resolve(name)) is None:
        return None
    table = (cfg or {}).get("model_weights")
    if (own := _number(_entry(table, rid), MAX_WEIGHT)) is not None:
        return own
    t = tier(rid)
    if t in WEIGHT:
        return WEIGHT[t]
    if (p := price(rid, cfg)) is not None:
        return _derived(p)
    configured = [w for v in table.values() if (w := _number(v, MAX_WEIGHT)) is not None] if isinstance(table, dict) else []
    prices = (cfg or {}).get("model_prices")
    priced = [_derived(q) for k in prices if (q := price(k, cfg)) is not None] if isinstance(prices, dict) else []
    top = max([*WEIGHT.values(), *configured, *priced])   # the dearest weight this configuration knows, so an unpriced model is never cheaper than a priced one
    said = t or rid   # a Claude tier is said once for the tier, any other model once for itself
    if said not in _said:
        _said.add(said)
        what = f"model family {t!r}" if t else f"model {rid!r}"
        _notes.append(f"{what} has no known relative price: priced as the dearest known one ({max(WEIGHT, key=WEIGHT.get) if top == max(WEIGHT.values()) else format(top, 'g')}) in the budget guard")
    return top


def cost(tokens: object, price: object) -> float:
    """The dollars of a session that used `tokens` (a dict with any of `tokens_in`, `tokens_out`, `cache_read`, `cache_write`, as `llm.session_meta` makes them) at `price` (a dict
    as `price` returns, `input` and `output` and optionally the cache prices, which are the input price when absent). A missing or unusable count or price is 0; the result is finite and not negative. Pure."""
    if not isinstance(tokens, dict) or not isinstance(price, dict):
        return 0.0
    inp = _number(price.get("input"), MAX_PRICE) or 0.0
    rates = {"tokens_in": inp, "tokens_out": _number(price.get("output"), MAX_PRICE) or 0.0}
    for count, key in (("cache_read", "cache_read"), ("cache_write", "cache_write")):
        got = _number(price.get(key), MAX_PRICE)
        rates[count] = inp if got is None else got
    total = sum((_number(tokens.get(k), MAX_TOKENS) or 0.0) * rate for k, rate in rates.items()) / 1_000_000
    return total if math.isfinite(total) and total > 0 else 0.0


def check_config(cfg: dict) -> str | None:
    """The problem with `[model_weights]` and `[model_prices]` in plain words, or None: each is a table; each key a model name the factory can resolve (and not two spellings of one
    model); each number finite, not a boolean, from 0 to `MAX_WEIGHT` (a weight) or `MAX_PRICE` (a price); a price entry a table with `input` and `output` and at most the cache prices besides."""
    for name, top in (("model_weights", MAX_WEIGHT), ("model_prices", MAX_PRICE)):
        table = cfg.get(name)
        if table is None:
            continue
        if not isinstance(table, dict):
            return f"[{name}] must be a table of model name = {'a number' if name == 'model_weights' else 'a table of prices'}"
        seen: dict[str, str] = {}
        for key, value in table.items():
            rid = resolve(key)
            if rid is None:
                return f"[{name}] {key!r} is not a model the factory can resolve ({UNKNOWN_HELP})"
            if rid in seen:
                return f"[{name}] {key!r} and {seen[rid]!r} are the same model ({rid}); name it once"
            seen[rid] = key
            if name == "model_weights":
                if _number(value, top) is None:
                    return f"[{name}] {key}: must be a number from 0 to {top:,} (got {value!r})"
                continue
            if not isinstance(value, dict):
                return f"[{name}] {key}: must be a table of prices in US dollars per million tokens ({', '.join(PRICE_KEYS)}; input and output are required)"
            if extra := [k for k in value if k not in PRICE_KEYS]:
                return f"[{name}] {key}: unknown key {extra[0]!r} (have: {', '.join(PRICE_KEYS)})"
            if missing := [k for k in ("input", "output") if k not in value]:
                return f"[{name}] {key}: {missing[0]} is required"
            for k, v in value.items():
                if _number(v, top) is None:
                    return f"[{name}] {key}: {k} must be a number from 0 to {top:,} (got {v!r})"
    return None



def take_notes() -> list[str]:
    """The notices of `weight` not yet logged (each model, or Claude tier, once), emptied."""
    out = list(_notes)
    _notes.clear()
    return out


def same(a: object, b: object) -> bool:
    """Whether two names are the same model: by canonical id when both resolve, else by the exact text."""
    ra, rb = resolve(a), resolve(b)
    return ra == rb if ra is not None and rb is not None else a == b


def contains(names: list, name: object) -> bool:
    return any(same(n, name) for n in names)


def unknown(names: list) -> list[str]:
    """The names of a list that `resolve` cannot place."""
    return [n for n in names if resolve(n) is None]
