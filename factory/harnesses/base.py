"""What the coding-agent CLIs have in common: the provider table, the capability profiles, what a session is launched with, and how its stream becomes a result.

An adapter does two things. `launch` says how its CLI is started: the command, the variables, the configuration it writes into a state directory that is made for that one
session, and the exact paths of the CLI's own installation the sandbox must show it. `read` turns the CLI's event stream into an `Outcome`; what an outcome is worth (believed,
retried, charged) is decided here, once, for all of them (`result`)."""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator, Sequence
from urllib.parse import urlsplit

from .. import models
from ..graph import MachineStopped
from . import schema as schema_mod

# Coarse capability profiles translated per harness; `bwrap` and the egress proxy remain the security boundary.
PROFILES = ("none", "read_only", "plan_write", "review_exec", "code_exec")
READ_ONLY_PROFILES = ("none", "read_only", "review_exec")   # a session of these is given its workspace read-only (`llm._other_runner`), whatever its CLI allows


@dataclass(frozen=True)
class Provider:
    """Who serves a model: the variables the operator may keep its key in (the first one set is used), its API's base URL, and for each CLI that can reach it the name
    the CLI has for it and the variable the CLI reads the key from."""
    keys: tuple[str, ...]
    url: str
    cli: dict[str, tuple[str, str]] = field(default_factory=dict)


_MOONSHOT = Provider(("MOONSHOT_API_KEY", "KIMI_API_KEY"), "https://api.moonshot.ai/v1",
                     {"pi": ("moonshotai", "MOONSHOT_API_KEY"), "opencode": ("moonshotai", "MOONSHOT_API_KEY"), "hermes": ("kimi-coding", "KIMI_API_KEY")})
_ZHIPU = Provider(("ZHIPU_API_KEY", "ZHIPUAI_API_KEY"), "https://open.bigmodel.cn/api/paas/v4",
                  {"pi": ("zai", "ZAI_API_KEY"), "opencode": ("zhipuai", "ZHIPU_API_KEY"), "hermes": ("zai", "GLM_API_KEY")})
_ZAI = Provider(("ZAI_API_KEY",), "https://api.z.ai/api/paas/v4",
                {"pi": ("zai", "ZAI_API_KEY"), "opencode": ("zai", "ZHIPU_API_KEY"), "hermes": ("zai", "GLM_API_KEY")})

PROVIDERS: dict[str, Provider] = {
    "deepseek": Provider(("DEEPSEEK_API_KEY",), "https://api.deepseek.com/v1", {h: ("deepseek", "DEEPSEEK_API_KEY") for h in ("pi", "opencode", "hermes")}),
    "moonshot": _MOONSHOT, "moonshotai": _MOONSHOT,
    "zhipu": _ZHIPU, "zhipuai": _ZHIPU,
    "zai": _ZAI, "z-ai": _ZAI,
    "openrouter": Provider(("OPENROUTER_API_KEY",), "https://openrouter.ai/api/v1", {h: ("openrouter", "OPENROUTER_API_KEY") for h in ("pi", "opencode", "hermes")}),
    "anthropic": Provider(("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"), "https://api.anthropic.com"),   # only the `claude` harness: the others were never proved on its API
}
PROVIDER_ENV_KEYS: dict[str, tuple[str, ...]] = {name: p.keys for name, p in PROVIDERS.items()}


def provider_of(model: str) -> str:
    return models.provider(model) or ""


def model_id(model: str) -> str:
    """The provider's own name of a `provider/model` spec."""
    return model.strip().split("/", 1)[1] if "/" in model else model.strip()


def aliases(provider: str) -> list[str]:
    """The other names of the same provider (`moonshot` and `moonshotai`): one key, so one address too."""
    return [name for name, p in PROVIDERS.items() if name != provider and p is PROVIDERS.get(provider)]


def base_url(provider: str, cfg: dict | None = None) -> str:
    """The provider's API: `[provider_urls]` of the configuration (a regional host, a company gateway), else the table's."""
    table = (cfg or {}).get("provider_urls")
    own = next((table[name] for name in (provider, *aliases(provider)) if table.get(name)), None) if isinstance(table, dict) else None
    return own.rstrip("/") if isinstance(own, str) and own else PROVIDERS[provider].url


LOOPBACK = ("127.0.0.1", "localhost")


def url_problem(url: object) -> str:
    """Why a `[provider_urls]` value cannot be used, else "". Plain http is for this machine only: the key would be sent in the clear."""
    try:
        parts = urlsplit(url) if isinstance(url, str) else None
        port = parts.port if parts else None   # noqa: F841 (an unusable port raises here)
    except ValueError:
        parts = None
    if parts is None or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        return "must be a URL such as https://api.example.com/v1 (no user, query or fragment)"
    if ":" in parts.hostname:
        return "must name its host: an IPv6 address is not supported"
    if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in LOOPBACK):
        return "must be https"
    return ""


def on_loopback(url: str) -> bool:
    return urlsplit(url).hostname in LOOPBACK


def egress_entry(model: str, cfg: dict | None = None) -> str:
    """The one `host:port` a session on `model` must reach."""
    parts = urlsplit(base_url(provider_of(model), cfg))
    return f"{parts.hostname}:{parts.port or (443 if parts.scheme == 'https' else 80)}"


def provider_key(model: str, environ: dict) -> str:
    """The value of the operator's key for the provider of `model`, "" when none is set."""
    p = PROVIDERS.get(provider_of(model))
    return next((environ[k] for k in p.keys if environ.get(k)), "") if p else ""


def key_words(model: str) -> str:
    """The variable names an operator sets for the provider of `model`."""
    p = PROVIDERS.get(provider_of(model))
    return " or ".join(p.keys) if p else "the provider's key"


# What the operator's shell may say about these CLIs or about where an API is, and Claude Code's own variables (its account's among them, when the factory is started from inside it):
# none of it reaches a session, which is told by its launch alone.
_DROPPED_PREFIXES = ("PI_", "HERMES_", "OPENCODE_", "CLAUDE", "ANTHROPIC_", "XDG_CONFIG", "XDG_DATA", "XDG_STATE", "XDG_CACHE")   # (not XDG_RUNTIME_DIR: the memory scope is asked for through it)


def clean_env(env: dict[str, str]) -> dict[str, str]:
    known = {k for p in PROVIDERS.values() for k in (*p.keys, *(var for _, var in p.cli.values()))}
    return {k: v for k, v in env.items() if k not in known and not k.startswith(_DROPPED_PREFIXES) and not k.endswith("_BASE_URL")}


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


_RETRY_AFTER_RE = re.compile(
    r"(?:retry[-_ ]?after|x-ratelimit-reset(?:-requests|-tokens)?)\s*[:=]\s*(\d+(?:\.\d+)?)\s*(ms|s|m)?"
    r"|(?:retry|try again)\s+in\s+(\d+(?:\.\d+)?)\s*(ms|s|sec|seconds|m|min|minutes)?\b",
    re.IGNORECASE,
)


def parse_retry_after(text: str) -> float | None:
    """Extract a `Retry-After`, `x-ratelimit-reset-*`, or `retry in Ns` delay in seconds from error text, or None."""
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
    try:
        f = float(value)
    except OverflowError:   # an integer of hundreds of digits
        return 0.0
    return f if math.isfinite(f) and f >= 0 else 0.0


def events(stdout: str) -> Iterator[dict]:
    """The JSON objects of a stream of lines; a line that is not one (a cut-off last line, a warning) is skipped."""
    for raw in (stdout or "").split("\n"):   # not `splitlines`, which also cuts at U+2028 and the like, that JSON allows inside a string
        try:
            ev = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        if isinstance(ev, dict):
            yield ev


TOKEN_KEYS = ("tokens_in", "tokens_out", "cache_read", "cache_write")


def compute_cost(reported: object, meta: dict, model: str, budget: float, cfg: dict | None = None) -> tuple[float, bool]:
    """(dollars, guessed) of a session of a non-Claude CLI: what the CLI reported when it is a finite number above zero; else its tokens at the model's `[model_prices]`;
    else the node's budget, which is a guess (said once per model in the run's log). What was really spent is what is charged, also when it is more than the budget: none of
    these CLIs stops at one."""
    if (got := safe_float(reported)) > 0:
        return got, False
    p = models.price(model, cfg)
    if p is not None and any(meta.get(k) for k in TOKEN_KEYS):
        return models.cost(meta, p), False
    if p is None and (said := f"cost of {model}") not in models._said:
        models._said.add(said)
        models._notes.append(f"{model}: its sessions report no cost and [model_prices] has no entry for it: each is charged its node's whole budget")
    return budget, True


@dataclass
class Outcome:
    """What a CLI's stream said. `ended`: its own end marker was there and nothing in it reports a failure: without that no answer is believed, whatever the exit status is."""
    text: str = ""            # the final answer: the text of the last assistant message only
    ended: bool = False
    error: str = ""           # the CLI's words for what went wrong; matched against known faults, never routed on otherwise
    status: int | None = None   # the HTTP status of the API failure, when the CLI told it
    retry_after: float | None = None
    waits_until: float | None = None   # for a refusal the CLI said it would try again after: when (epoch seconds). Past that moment nothing tells whether the new try was served
    stopped: str = ""         # the session ended on a limit of its own (turns, output length): the work's failure, not an outage
    cost: float = 0.0         # dollars, as reported
    claimed: bool = False     # that report came through a file the session could write: the stream's tokens at the operator's own price are believed before it
    tokens: dict = field(default_factory=lambda: dict.fromkeys(TOKEN_KEYS, 0))
    turns: int = 0
    model: str = ""           # the model the CLI says answered (the provider's own name)

    def count(self, **tokens: object) -> None:
        for k, v in tokens.items():
            self.tokens[k] += safe_int(v)


_STATUS_RE = re.compile(r"(?:^|\bHTTP )([45]\d\d)\b")
_NO_CREDIT = re.compile(r"insufficient[ _](?:balance|credit|quota)|exceeded_current_quota", re.I)   # some providers answer 429 to an empty account: no wait mends that


def fault_of(o: Outcome) -> tuple[str, int | None]:
    """(fault, HTTP status) of a failed outcome (`llm.FAULTS`)."""
    from .. import llm
    status = o.status
    if status is None and (m := _STATUS_RE.search(o.error[:200])):
        status = int(m.group(1))
    if status is not None and 400 <= status < 500 and _NO_CREDIT.search(o.error[:2000]):
        return "credit", status
    if status in llm._FAULT_BY_STATUS:
        return llm._FAULT_BY_STATUS[status], status
    if status in llm.TRANSIENT_STATUSES:
        return "outage", status
    if status == 403 and not re.search(r"moderat|flagged", o.error[:2000], re.I):   # (a refused text is about this request, not about the account)
        return llm._fault_in(o.error[:2000]) or "login", status
    return ("" if status is not None or o.stopped else llm._fault_in(o.error[:2000])), status


def result(o: Outcome, returncode: int, budget: float, *, stderr: str, spec: "SessionSpec", name: str):
    """The `LLMResult` of a session. Nothing is charged only when the API refused it before any token was used; a failure that says nothing about its use is charged the node's
    budget, the most the factory allowed it. `idle` stays false: that word sends the factory to look whether Anthropic's API can be reached, which says nothing about this provider."""
    from .. import llm, sandbox as sb
    meta = {k: v for k, v in o.tokens.items() if v}
    used = bool(meta)
    if o.turns:
        meta["turns"] = o.turns
    asked = model_id(spec.model)
    kw: dict[str, Any] = {"meta": meta,
                          "models": ((spec.model if o.model in ("", asked) else f"{provider_of(spec.model)}/{o.model}"),) if used or o.text else ()}
    fault, status = fault_of(o) if not o.ended else ("", None)
    refused = bool(fault) or status is not None
    reported = 0.0 if o.claimed and used and models.price(spec.model, spec.cfg) is not None else o.cost
    cost, assumed = (0.0, False) if refused and not used and not o.cost else compute_cost(reported, meta, spec.model, budget, spec.cfg)
    if cost and (returncode < 0 or returncode >= 128) and budget > cost:   # killed: a request may have been under way that nothing reports
        cost, assumed = budget, True
    kw["assumed"] = assumed and cost > 0   # a process that died as it started (`most_spent`: no budget) is charged nothing, and marks no repair turn's sum

    def failed(why: str, **more):
        return llm.LLMResult(ok=False, cost_usd=cost, error=why, **{"ran": used or bool(o.text), **kw, **more})

    if returncode != 0 and (note := sb.memory_note(stderr)):   # the memory ceiling killed it: the attempt's own failure, not an outage to wait out
        return failed(f"{note}; the previous attempt was killed for using more memory than the limit (the program or test it ran most likely did it, not the machine)", ran=False)
    if not o.ended or returncode != 0:
        if o.stopped:
            return failed(f"{name}: {o.stopped}")
        if fault:
            return failed(llm.FAULT_WORDS[fault], fault=fault, infra=fault in ("limit", "outage"), retry_after_s=o.retry_after if o.retry_after is not None else parse_retry_after(o.error))
        if status is not None:
            return failed(f"{name}: the API refused the request (HTTP {status}): {o.error[-300:]}")
        tail = o.error[-300:] or llm._stderr_tail(stderr)
        return failed(f"{name} ended without its end marker (exit {returncode})" + (f": {tail}" if tail else ""), infra=True, ran=False)
    if not o.text.strip():
        return failed(f"{name}: the model's final answer was empty", infra=True)
    if spec.schema is None:
        return llm.LLMResult(ok=True, structured={"text": o.text.strip()}, cost_usd=cost, **kw)
    # Only an answer whose session ended well may be put right by a repair turn (`raw_text`): the words of one that was cut off would make unfinished work look done.
    parsed = schema_mod.extract_json(o.text)
    if parsed is None:
        return failed(f"no JSON object found in {name}'s answer", raw_text=o.text)
    if err := schema_mod.validate_schema(parsed, spec.schema):
        return failed(f"schema validation failed: {err}", raw_text=o.text)
    return llm.LLMResult(ok=True, structured=parsed, cost_usd=cost, **kw)


@dataclass(frozen=True)
class SessionSpec:
    model: str
    effort: str | None
    schema: dict | None
    tools: list[str]
    allowed: list[str]
    budget: float
    node: str = ""
    cfg: dict | None = None

    @property
    def profile(self) -> str:
        return capability_profile(self.tools, self.allowed)


@dataclass(frozen=True)
class Launch:
    """How one session of a CLI is started. `state`: (directory, its place below $HOME): bound read-write there; made for this session and gone with it, so nothing one session
    leaves in a CLI's configuration, credentials or history reaches another. `runtime`: the CLI's own files, bound read-only over that; `overlays`: directories of it that the
    CLI insists on writing to, given a throwaway layer."""
    cmd: list[str]
    env: dict[str, str]
    state: tuple[tuple[Path, str], ...]
    runtime: tuple[Path, ...]
    overlays: tuple[Path, ...] = ()


class Unavailable(MachineStopped):
    """A CLI the configuration asks for is not installed here, or not in a way the sandbox can show it: the run stops, resumable."""


def installed(binary: str, fallback: Path) -> Path:
    """The CLI's command on PATH (as found, links not followed), else at its installer's usual place."""
    if found := shutil.which(binary):
        return Path(found)
    if os.access(fallback, os.X_OK):
        return fallback
    raise Unavailable(f"the `{binary}` CLI is not installed (not on PATH, not at {fallback})")


def under_home(*paths: Path) -> tuple[Path, ...]:
    """Those of `paths` the private home would hide: only they have to be shown again."""
    home = Path.home().resolve()
    return tuple(p for p in paths if home in p.resolve().parents)


KILL_GRACE_S = 5.0   # between a session's timeout and the moment its output is read


class Harness:
    """Protocol implemented by each coding-agent CLI adapter."""
    name: str = ""
    binary: str = ""
    needs_claude_login: bool = False
    limits: tuple[str, ...] = ("max_turns", "max_completion_tokens")   # the per-node tables this CLI can be made to keep; one it cannot is refused at load

    def launch(self, spec: SessionSpec, state: Path, key: str) -> Launch:
        raise NotImplementedError

    def read(self, stdout: str, returncode: int, state: Path) -> Outcome:
        raise NotImplementedError

    def prompt(self, prompt: str, spec: SessionSpec) -> str:
        return prompt if spec.schema is None else prompt.rstrip() + schema_mod.schema_instruction(spec.schema)

    def finished(self, stdout: str, returncode: int, budget: float, *, stderr: str, spec: SessionSpec, state: Path):
        return result(self.read(stdout, returncode, state), returncode, budget, stderr=stderr, spec=spec, name=self.name)

    def timed_out(self, stdout: str, budget: float, why: str, *, spec: SessionSpec, state: Path):
        """A session that was killed at its timeout. One that did no work because the API kept refusing it (a CLI that waits out a long `Retry-After` by itself) is that
        refusal; any other is charged what it reported and never less than its budget, for a request may have been under way."""
        from .. import llm
        o = self.read(stdout, -9, state)
        if o.waits_until is not None and o.waits_until < time.time() - KILL_GRACE_S:   # it had tried again since, and may have been served: that refusal is not why it was killed
            o.error, o.status, o.retry_after = "", None, None
        fault, _ = fault_of(o)
        if fault and not any(o.tokens.values()):
            return llm.LLMResult(ok=False, error=f"{why}: {llm.FAULT_WORDS[fault]}", infra=fault in ("limit", "outage"), fault=fault, retry_after_s=o.retry_after)
        cost, guessed = compute_cost(o.cost, o.tokens, spec.model, budget, spec.cfg)
        return llm.LLMResult(ok=False, cost_usd=max(cost, budget), assumed=guessed or budget > cost, error=f"{why}: {llm.FAULT_WORDS[fault]}" if fault else why, infra=True, fault=fault if fault in ("limit", "outage") else "",
                             retry_after_s=o.retry_after, meta={k: v for k, v in o.tokens.items() if v})
