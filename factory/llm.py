"""Running one agent turn as a fresh, headless `claude -p` session.

Every call is a new session (fresh context, no compaction): the repo on disk is
the memory between nodes. Output is forced into a JSON schema so the graph can
route on it.
"""
from __future__ import annotations

import dataclasses
import json
import math
import os
import re
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

from . import egress, harnesses, procio, safefs
from . import sandbox as sb
from .graph import MachineStopped
from .harnesses import schema as schema_mod
from .sandbox import SESSION_ENV_KEEP, Policy, wrap


@dataclass
class LLMResult:
    ok: bool
    structured: dict | None = None
    cost_usd: float = 0.0
    denials: list = field(default_factory=list)
    error: str = ""
    ran: bool = False   # a trustworthy result was parsed (see `parse_result`); an ok result always has
    infra: bool = False   # transient: nothing trustworthy came back, or the result carries a retryable API error status
    models: tuple = ()    # names of the models the result says answered (`modelUsage` keys); informational only
    meta: dict = field(default_factory=dict)   # sanitised turns and token counts (`session_meta`); informational only
    idle: bool = False   # the session did nothing that proves a model worked: no readable output, or an error document with no cost and no ending of the model's own (`parse_result`); only such a failure may be the environment's
    env: bool = False   # the session's command never started because the sandbox's memory scope could not be made (`sandbox.scope_failed`): the machine's, not the build's
    egress: object = None   # what the egress proxy refused during this session (`egress.Report`); None when the session had no allow-list
    fault: str = ""   # what the API failure was (`classify_fault`): "", "login", "credit", "limit" or "outage"; never set on a success
    retry_after_s: float | None = None   # optional provider Retry-After / reset delay in seconds
    raw_text: str = ""   # the answer of a non-Claude session that ended well and does not match the schema: what its one repair turn is given; "" in every other result
    assumed: bool = False   # `cost_usd` is not what the session reported (or its tokens cost) but the most it may have spent: it counts in full, and prices no later session

    def __post_init__(self) -> None:
        if self.ok:
            self.ran = True
            self.fault = ""


# API error statuses (`api_error_status` in the result document) worth waiting out: request timeout, rate limit and
# every server-side error (500-599, which includes 529 "overloaded"). Client errors (400, 401, 403, 404 ...) are
# not: waiting does not fix them.
TRANSIENT_STATUSES = frozenset({408, 429, *range(500, 600)})


def transient_status(value: object) -> bool:
    return type(value) is int and value in TRANSIENT_STATUSES   # a bool, float or string from the session is not a status


FAULTS = ("login", "credit", "limit", "outage")
FAULT_WORDS = {"login": "the API refused the login", "credit": "the API reports that the account has no credit left",
               "limit": "the API reports a usage or rate limit", "outage": "the API or the connection was down"}   # fixed words: a session's own text is never quoted
AGENT_ENDINGS = ("error_max_turns", "error_max_budget_usd", "error_during_execution", "error_max_structured_output_retries")   # the model's own last words are in `result`
_FAULT_WORDS_IN_TEXT = (   # in the order they are tried: what is said about the account before what is said about the load
    ("credit", ("credit balance", "insufficient credit", "payment required")),
    ("login", ("invalid api key", "api key not valid", "rejected your api key", "please run /login", "oauth token has expired",
               "token has expired", "authentication_error", "invalid authentication", "not logged in", "oauth refresh failed",
               "refresh token not found", "invalid_grant")),
    ("limit", re.compile(r"(?:hit|reached|exceeded) your (?:[a-z0-9-]{1,12} ){0,2}limit"                    # "You've hit your weekly limit", "hit your session limit"
                         r"|\b(?:usage|rate|weekly|daily|monthly|session|opus|sonnet|\d{1,2}-hour|five-hour)[ _]limit[ _]?(?:reached|exceeded|hit|error)"   # "5-hour limit reached", "usage_limit_reached"; not "the session limit is enforced"
                         r"|\btoo many requests\b")),
    ("outage", ("overloaded", "unable to connect", "connection error", "econnrefused", "econnreset", "etimedout", "enotfound",
                "fetch failed", "socket hang up", "service unavailable", "internal server error", "bad gateway",
                "connection_failed", "eai_again", "enetunreach", "ehostunreach", "econnaborted", "epipe",   # the CLI's own word for "no connection", and the codes DNS and a dead network give
                "can't reach the api", "cannot reach the api", "check your internet", "network is unreachable", "name resolution")),
)
_FAULT_BY_STATUS = {401: "login", 402: "credit", 429: "limit"}


def _fault_in(text: str) -> str:
    low = text.lower()
    return next((fault for fault, words in _FAULT_WORDS_IN_TEXT
                 if (words.search(low) if hasattr(words, "search") else any(w in low for w in words))), "")


API_HOST, API_PORT, PROBE_TIMEOUT_S = "api.anthropic.com", 443, 5.0


def api_unreachable(env: dict | None = None, connect: Callable | None = None) -> str:
    """"" when the API's host can be reached (a TCP connection opens: nothing is sent, so nothing about the project leaves), else one fixed-words line
    on why not. The host is the one `ANTHROPIC_BASE_URL` names when it is set. Used only for a session that ended with no result the factory could read
    and no fault it knew: the environment's failure when this says so, the session's own when it does not."""
    import socket
    from urllib.parse import urlsplit
    env = os.environ if env is None else env
    if routed_elsewhere(env):
        return ""   # a proxy or another provider route is set: a direct connection to the API host says nothing about the sessions' own route
    host, port = API_HOST, API_PORT
    if base := env.get("ANTHROPIC_BASE_URL"):
        try:
            parts = urlsplit(base)
            host = parts.hostname or host
            port = parts.port or (80 if parts.scheme == "http" else 443)
        except ValueError:
            pass
    if connect is None:
        return _probe_in_child(host, port)
    try:
        connect((host, port), PROBE_TIMEOUT_S).close()
    except socket.gaierror:
        return "the API's name does not resolve (DNS)"
    except OSError as e:
        return f"the API cannot be reached ({type(e).__name__})"
    return ""


ROUTE_VARIABLES = ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "ANTHROPIC_BEDROCK_BASE_URL", "ANTHROPIC_VERTEX_BASE_URL", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX",
                   "CLAUDE_CODE_USE_FOUNDRY", "ANTHROPIC_FOUNDRY_BASE_URL")   # a proxy, or another provider's route: a session does not connect to the API host directly


def routed_elsewhere(env: dict) -> bool:
    return any(env.get(k) or env.get(k.lower()) for k in ROUTE_VARIABLES)


_PROBE_SRC = ("import socket, sys\n"
              "try:\n    socket.create_connection((sys.argv[1], int(sys.argv[2])), float(sys.argv[3])).close()\n"
              "except socket.gaierror:\n    print('dns')\nexcept OSError as e:\n    print(type(e).__name__)\n")


def _probe_in_child(host: str, port: int) -> str:
    """The connection attempt in a process of its own, so that name resolution (which the socket timeout does not bound) is bounded too, and the
    orchestrator is never blocked in it."""
    try:
        r = subprocess.run([sys.executable, "-I", "-c", _PROBE_SRC, host, str(port), str(PROBE_TIMEOUT_S)], capture_output=True, text=True,
                           timeout=PROBE_TIMEOUT_S * 2, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return "the API cannot be reached (the check did not finish)"
    said = r.stdout.strip()
    if not said:
        return ""
    return "the API's name does not resolve (DNS)" if said == "dns" else f"the API cannot be reached ({safefs.text(said)[:40]})"


def classify_fault(data: dict) -> str:
    """What an API failure was, from the result document of a session that ended in an error: "login" (401), "credit" (402), "limit"
    (429, or the CLI's `usage_limit_reached`), "outage" (408, any 5xx, a connection error) or "" (anything else, an ordinary failure). Pure.
    The status wins; then the `api_error` word; then the words of `result`, unless the session ended by its own limits (`AGENT_ENDINGS`),
    when `result` is the model's last message. The caller reads this from an error document only, never from a success."""
    status = data.get("api_error_status")
    if type(status) is int:
        if status in _FAULT_BY_STATUS:
            return _FAULT_BY_STATUS[status]
        if status in TRANSIENT_STATUSES:
            return "outage"
    api_error = data.get("api_error")
    if isinstance(api_error, str) and (fault := _fault_in(api_error[:200])):
        return fault
    result = data.get("result")
    if isinstance(result, str) and data.get("subtype") not in AGENT_ENDINGS:
        return _fault_in(result[:2000])
    return ""


MAX_MODELS, MAX_MODEL_NAME = 8, 100


def used_models(data: dict) -> tuple:
    """The model names in the result's `modelUsage`: data written by the session, so only a few short single-line
    strings are kept."""
    usage = data.get("modelUsage")
    if not isinstance(usage, dict):
        return ()
    names = [k for k in usage if isinstance(k, str) and 0 < len(k) <= MAX_MODEL_NAME and k.isprintable()]
    return tuple(names[:MAX_MODELS])


MAX_COUNT = 10 ** 12   # a larger number of turns or tokens is not believed
_USAGE_KEYS = {"input_tokens": "tokens_in", "output_tokens": "tokens_out",
               "cache_read_input_tokens": "cache_read", "cache_creation_input_tokens": "cache_write"}


def _count(value: object) -> int | None:
    """A whole, finite, non-negative number below `MAX_COUNT`, or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return int(value) if 0 <= value <= MAX_COUNT else None


MAX_USAGE_MODELS = 64   # more models than this in `modelUsage` and the object is not believed
_MODEL_USAGE_KEYS = {"inputTokens": "tokens_in", "outputTokens": "tokens_out",
                     "cacheReadInputTokens": "cache_read", "cacheCreationInputTokens": "cache_write"}


def _model_tokens(usage: object) -> dict | None:
    """The tokens of the whole session (the main thread and every subagent) from the result's `modelUsage`: the four
    figures summed over its models. All or nothing, for the whole object: when it is empty, has more than
    `MAX_USAGE_MODELS` entries, or one entry or one of its four figures is missing or not a bounded whole number (or a
    sum is over `MAX_COUNT`), None. A sum over only the models that could be read would look complete and be short, and
    taking some fields from here and the rest from `usage` would mix two sources, so the caller falls back to `usage`
    for all four."""
    if not isinstance(usage, dict) or not 0 < len(usage) <= MAX_USAGE_MODELS:
        return None
    total = dict.fromkeys(_MODEL_USAGE_KEYS.values(), 0)
    for entry in usage.values():
        if not isinstance(entry, dict):
            return None
        for src, dst in _MODEL_USAGE_KEYS.items():
            if (n := _count(entry.get(src))) is None:
                return None
            total[dst] += n
    return total if all(v <= MAX_COUNT for v in total.values()) else None


def session_meta(data: dict) -> dict:
    """What the result says about the session's use: turns and token counts (those of every model, subagents included,
    when `modelUsage` is whole, else the main thread's from `usage`). Data written by the session, so only
    known keys with bounded whole numbers are kept; anything else (nested, negative, non-finite, oversized) is dropped.
    Informational only: nothing routes or budgets on it."""
    out: dict = {}
    if not isinstance(data, dict):
        return out
    if (turns := _count(data.get("num_turns"))) is not None:
        out["turns"] = turns
    # `usage` counts the main thread only; `modelUsage` counts the subagents too (several times as much in a review)
    if (tokens := _model_tokens(data.get("modelUsage"))) is not None:
        out.update(tokens)
        return out
    usage = data.get("usage")
    if isinstance(usage, dict):
        for src, dst in _USAGE_KEYS.items():
            if (n := _count(usage.get(src))) is not None:
                out[dst] = n
    return out


# Never let an agent do these; git history and releases belong to the orchestrator.
DISALLOWED = [
    "Bash(git commit*)", "Bash(git push*)", "Bash(git reset*)", "Bash(git tag*)",
    "Bash(git checkout*)", "Bash(git clean*)", "Bash(rm -rf /*)", "Bash(sudo *)",
    "Bash(curl *)", "Bash(wget *)",
]

# `rm`, for the sessions that write code, when the sandbox is on (`nodes.rm_allowed`): the sandbox's write bounds are what contain it (the workspace and the
# session's private home and /tmp; `.git` and everything else read-only), and these sessions can delete files through `find -delete` or `os.remove` already.
# `rm -rf /*` stays denied above (`DISALLOWED`); the `rm *.git` lines keep `.git` out of the session's reach by name as well.
RM_ALLOW = "Bash(rm *)"
DISALLOWED_WITH_RM = ["Bash(rm *.git)", "Bash(rm *.git *)", "Bash(rm *.git/*)"]   # `.git` itself and what is under it, however it is addressed; `.gitignore` and `.github` are not `.git`

# Denied as well when a session is allowed Bash as a whole (`--allowedTools Bash`, the `deny_list_shell` experiment): with
# no allowlist, whatever was only absent from it must be named. The CLI evaluates deny rules before allow rules, so
# these win over the bare `Bash`; a deny rule matches the command as written, not the same program by path or in `sh -c`
# (the sandbox is what holds then: `.git` is read-only and the build's home is private).
DISALLOWED_NO_ALLOWLIST = [
    "Bash(git -*)", "Bash(git add*)", "Bash(git rm*)", "Bash(git mv*)", "Bash(git branch*)", "Bash(git merge*)",
    "Bash(git rebase*)", "Bash(git cherry-pick*)", "Bash(git revert*)", "Bash(git restore*)", "Bash(git switch*)",
    "Bash(git stash*)", "Bash(git am*)", "Bash(git update-ref*)", "Bash(git config*)", "Bash(git remote*)",
    "Bash(git fetch*)", "Bash(git pull*)", "Bash(git clone*)", "Bash(git worktree*)", "Bash(git submodule*)",
    "Bash(git filter-branch*)", "Bash(git gc*)", "Bash(git reflog*)", "Bash(git replace*)", "Bash(git notes*)",
    "Bash(rm -r*)", "Bash(rm -fr*)", "Bash(rm *.git*)", "Bash(gh *)", "Bash(ssh *)", "Bash(scp *)", "Bash(sftp *)",
    "Bash(rsync *)", "Bash(nc *)", "Bash(ncat *)", "Bash(telnet *)", "Bash(ftp *)", "Bash(twine *)",
    "Bash(npm publish*)", "Bash(cargo publish*)", "Bash(docker *)", "Bash(su *)", "Bash(doas *)",
    # installers the release-age cut-off (uv, pip, npm only) does not reach: kept out of a run by the allowlist alone
    "Bash(yarn *)", "Bash(pnpm *)", "Bash(bun *)", "Bash(bunx *)", "Bash(poetry *)", "Bash(pipx *)", "Bash(gem *)",
    "Bash(conda *)", "Bash(brew *)", "Bash(apt *)", "Bash(apt-get *)", "Bash(dpkg *)", "Bash(snap *)",
    "Bash(cargo add*)", "Bash(cargo install*)", "Bash(go get*)", "Bash(go install*)",
    "Bash(composer require*)", "Bash(composer install*)", "Bash(composer update*)",
]


# Built-in plugins of the CLI that a `project` session must not load: `--setting-sources project` does not stop them, and this one reads an
# `AGENTS.md` of the build repository into the session as instructions (seen on Claude Code 2.1.334 and 2.1.337). `sandbox-check --session`
# is the check that a CLI upgrade has not added another way in.
ISOLATED_OFF = ("cc-plugin-agents-md@builtin",)


def isolated_settings(settings: str | None) -> str:
    """The `--settings` JSON of a `project` session: `settings` (a JSON object, or None) with the plugins of `ISOLATED_OFF` switched off."""
    doc = json.loads(settings) if settings else {}
    if not isinstance(doc, dict):
        raise ValueError("session settings must be a JSON object")
    plugins = doc.get("enabledPlugins") if isinstance(doc.get("enabledPlugins"), dict) else {}
    return json.dumps({**doc, "enabledPlugins": {**plugins, **{name: False for name in ISOLATED_OFF}}})


ISOLATION_FLAGS = {
    "inherit": [],                                              # operator's CLAUDE.md, plugins, hooks, MCP
    "project": ["--setting-sources", "project", "--strict-mcp-config"],  # build-repo settings only
    "bare": ["--bare"],                                         # nothing; needs ANTHROPIC_API_KEY
}


def build_cmd(*, model: str, effort: str | None, schema: dict | None, tools: list[str],
              allowed: list[str], budget: float, isolation: str = "inherit",
              plugin_dir: Path | Sequence[Path] | None = None, mcp_config: Path | None = None,
              persist: bool = True, fallback: list[str] | None = None,
              output_format: str = "json", settings: str | None = None) -> list[str]:
    """The exact `claude -p` command line for one session. Pure, so it can be tested. `stream-json` (the session
    self-check only) prints the start-up report too, and needs `--verbose`; a run's sessions use `json`."""
    cmd = [
        "claude", "-p",
        "--output-format", output_format,
        "--model", model,
        "--permission-mode", "acceptEdits",
        "--permission-prompts", "none",   # nobody answers prompts: a call that would prompt is denied at once
        "--max-budget-usd", f"{budget:.2f}",
        "--tools", ",".join(tools),
        "--disallowedTools", *DISALLOWED, *(DISALLOWED_NO_ALLOWLIST if "Bash" in allowed else []), *(DISALLOWED_WITH_RM if RM_ALLOW in allowed else []),
    ]
    if schema is not None:
        cmd += ["--json-schema", json.dumps(schema)]
    if output_format == "stream-json":
        cmd += ["--verbose"]
    if not persist:
        cmd += ["--no-session-persistence"]   # no transcript on disk for a later session to find
    if allowed:
        cmd += ["--allowedTools", *allowed]
    if effort:
        cmd += ["--effort", effort]
    if fallback:
        cmd += ["--fallback-model", ",".join(fallback)]   # tried in this order when `model` is busy or unavailable
    cmd += ISOLATION_FLAGS[isolation]
    plugins = [plugin_dir] if isinstance(plugin_dir, (str, Path)) else list(plugin_dir or ())
    for directory in plugins:   # `--plugin-dir` is repeatable: the factory's own skills and subagents, then a stack's
        cmd += ["--plugin-dir", str(directory)]
    if not plugins:
        cmd += ["--disable-slash-commands"]
    if isolation == "project":
        settings = isolated_settings(settings)   # the build repository's AGENTS.md is no instruction source (`ISOLATED_OFF`)
    if settings:
        cmd += ["--settings", settings]   # the stop hook of the `stop_hook_tests` experiment (experiments.stop_hook_settings)
    if mcp_config:
        cmd += ["--mcp-config", str(mcp_config)]
        if "--strict-mcp-config" not in cmd:
            cmd += ["--strict-mcp-config"]
    return cmd


def session_argv(cmd: list[str], cwd: Path, policy: Policy | None) -> list[str]:
    return cmd if policy is None else wrap(cmd, cwd=cwd, policy=policy)


def session_env(policy: Policy | None) -> dict | None:
    """The environment of a Claude session. None means inherit the orchestrator's environment (no sandbox)."""
    if policy is None:
        return None
    return sb.env(policy, dict(os.environ), keep=SESSION_ENV_KEEP)


def root_of(cwd: Path, log_path: Path) -> Path:
    return cwd if safefs.covers(cwd.resolve(), log_path.parent.resolve()) else log_path.parent   # state_dir is the orchestrator's


def _cleanup_note(cwd: Path, log_path: Path, text: str) -> None:
    """Say, beside the session's log, what its teardown could not do (`<log>-cleanup.txt`). Never raises."""
    note = log_path.with_name(log_path.stem + "-cleanup.txt")
    safefs.write_quiet(cwd if safefs.covers(cwd.resolve(), note.parent.resolve()) else note.parent, note, text + "\n", append=True)


def claude_runner(prompt: str, *, model: str, schema: dict | None, tools: list[str],
                  allowed: list[str], cwd: Path, timeout: int, budget: float,
                  log_path: Path, effort: str | None = None, isolation: str = "inherit",
                  plugin_dir: Path | Sequence[Path] | None = None, mcp_config: Path | None = None,
                  sandbox: Policy | None = None, persist: bool = True,
                  fallback: list[str] | None = None, output_format: str = "json",
                  parse: Callable = None, settings: str | None = None, path_first: Path | None = None,
                  extra_env: dict[str, str] | None = None, harness: str = "claude",
                  cfg: dict | None = None, node: str = "") -> LLMResult:
    """One Claude Code session, or, when `harness` names another registered CLI (`opencode`, `hermes`, `pi`), one of that CLI (`_other_runner`, for which `cfg` and `node`
    are). `output_format` and `parse` are for the session self-check and limit probe. `path_first` and `extra_env` apply when there is no sandbox."""
    if harnesses.get(harness).name != "claude":
        return _other_runner(harnesses.get(harness), prompt, harnesses.SessionSpec(model=model, effort=effort, schema=schema, tools=tools, allowed=allowed, budget=budget, node=node, cfg=cfg),
                             cwd=cwd, timeout=timeout, log_path=log_path, sandbox=sandbox)
    cmd = build_cmd(model=model, effort=effort, schema=schema, tools=tools, allowed=allowed,
                    budget=budget, isolation=isolation, plugin_dir=plugin_dir, mcp_config=mcp_config, persist=persist,
                    fallback=fallback, output_format=output_format, settings=settings)
    env = session_env(sandbox)
    if env is None and (path_first is not None or extra_env):
        env = dict(os.environ)
        if path_first is not None:
            env["PATH"] = ":".join([str(path_first), *(e for e in env.get("PATH", "").split(":") if e and e != str(path_first))])
        env = {**sb.service_free(env, extra_env), **(extra_env or {})}
    config = None
    if sandbox:   # a fresh login copy for this session only, outside the home an agent can write; removed again below
        try:
            config = sb.prepare_session_home(sandbox.home, env, policy=sandbox, cwd=cwd,
                                             valid_for=timeout + sb.LOGIN_MARGIN_S)   # LoginExpiring stops the run
        except (ValueError, OSError) as e:   # a home that cannot be prepared fails this session, not the run
            return LLMResult(ok=False, error=safefs.text(e))
        sandbox = dataclasses.replace(sandbox, session_config=config)
    return _contained(cmd, prompt, cwd=cwd, timeout=timeout, log_path=log_path, sandbox=sandbox, env=env, budget=budget, parse=parse or parse_result, config=config)


REPAIR_MIN_USD, REPAIR_TIMEOUT_S = 0.05, 120   # a repair turn starts only with this much of the node's budget left


def _other_runner(adapter: harnesses.Harness, prompt: str, spec: harnesses.SessionSpec, *, cwd: Path, timeout: int, log_path: Path, sandbox: Policy | None) -> LLMResult:
    """One session of a CLI other than Claude Code, and, when it did its work and only its answer does not match the schema, one more that is given that answer and no tools to
    put it right. Both are charged. Refused, before anything is started, without a sandbox or without the provider's key."""
    if sandbox is None or sandbox.home is None:
        raise MachineStopped(f'the `{adapter.name}` harness runs only in the sandbox: set [sandbox] mode = "bwrap"')
    if not harnesses.reaches(adapter, spec.model):   # (a model chosen while the run goes on: the configured ones were checked at load)
        raise MachineStopped(f"the `{adapter.name}` harness cannot use {spec.model}")
    if not (key := harnesses.provider_key(spec.model, dict(os.environ))):
        raise MachineStopped(f"no key for {spec.model} on the `{adapter.name}` harness: export {harnesses.key_words(spec.model)}")
    how = {"cwd": cwd, "sandbox": sandbox, "key": key}
    res = _other_session(adapter, adapter.prompt(prompt, spec), spec, timeout=timeout, log_path=log_path, **how)
    left = spec.budget - res.cost_usd
    if res.ok or not res.raw_text or left < REPAIR_MIN_USD:
        return res
    try:
        fixed = _other_session(adapter, schema_mod.repair_prompt(spec.schema, res.error, res.raw_text), dataclasses.replace(spec, tools=[], allowed=[], budget=left),
                               timeout=min(timeout, REPAIR_TIMEOUT_S), log_path=log_path.with_name(log_path.stem + "-repair.json"), **how)
    except Exception as e:   # the first session is paid for: its cost must reach the run. What is wrong with the machine stops the next session
        return dataclasses.replace(res, error=f"{res.error}; the repair turn could not be run: {safefs.text(e)[:300]}", raw_text="")
    cost, assumed = res.cost_usd + fixed.cost_usd, res.assumed or fixed.assumed   # a sum with an assumed part is no price of a session either
    meta = {k: res.meta.get(k, 0) + fixed.meta.get(k, 0) for k in {**res.meta, **fixed.meta}}
    if fixed.ok:
        return dataclasses.replace(fixed, cost_usd=cost, assumed=assumed, meta=meta, egress=res.egress)
    # a refusal of the API during the repair is the API's, and is waited out or reported as any
    return dataclasses.replace(res, cost_usd=cost, assumed=assumed, meta=meta, error=f"{res.error}; the repair turn failed: {fixed.error}", raw_text="",
                               **({"fault": fixed.fault, "infra": fixed.infra, "retry_after_s": fixed.retry_after_s} if fixed.fault else {}))


def _other_session(adapter: harnesses.Harness, prompt: str, spec: harnesses.SessionSpec, *, cwd: Path, timeout: int, log_path: Path, sandbox: Policy, key: str) -> LLMResult:
    """One process of the CLI. What it reads as its own configuration, login and history is a directory made for it here, beside the private home and hidden from every
    session but this one, and removed after; its program is shown read-only and nothing else of the operator's installation is. Its environment holds one key, the
    provider's. A profile that may not write gets the workspace read-only, whatever the CLI's own tool limits do."""
    try:
        config = sb.prepare_session_home(sandbox.home, {}, policy=sandbox, cwd=cwd, require_claude_login=False)
    except (ValueError, OSError) as e:
        return LLMResult(ok=False, error=safefs.text(e))
    try:
        state = config / "state"
        state.mkdir(mode=0o700)
        launch = adapter.launch(spec, state, key)
        env = harnesses.clean_env(sb.env(sandbox, dict(os.environ)))
        env.update(launch.env)
        policy = dataclasses.replace(
            sandbox, session_config=config, session_state=launch.state, home_readable=(*sandbox.home_readable, *launch.runtime), overlays=(*sandbox.overlays, *launch.overlays),
            egress=(*sandbox.egress, harnesses.egress_entry(spec.model, spec.cfg)) if sandbox.egress else (),
            workspace_ro=sandbox.workspace_ro or (not sandbox.ephemeral and spec.profile in harnesses.READ_ONLY_PROFILES))
        sb.clear_mount_parents(sandbox.home, policy, cwd)
    except BaseException as e:
        sb.clear_session_home(config)
        if isinstance(e, (ValueError, OSError)):
            return LLMResult(ok=False, error=safefs.text(e))
        raise
    return _contained(launch.cmd, prompt, cwd=cwd, timeout=timeout, log_path=log_path, sandbox=policy, env=env, budget=spec.budget, config=config,
                      parse=lambda out, code, b, stderr="": adapter.finished(out, code, b, stderr=stderr, spec=spec, state=state),
                      on_timeout=lambda out, why: adapter.timed_out(out, spec.budget, why, spec=spec, state=state))


def _contained(cmd: list[str], prompt: str, *, cwd: Path, timeout: int, log_path: Path, sandbox: Policy | None, env: dict | None, budget: float, parse: Callable,
               config: Path | None, on_timeout: Callable | None = None) -> LLMResult:
    """`_run` between the start and the end of what surrounds a session: its egress proxy, and its config directory, which is removed however it ends."""
    proxy, seen = None, None
    try:
        if sandbox and sandbox.egress:   # an allow-list: the session has no network of its own; its proxy runs until it ends, however it ends
            proxy, sandbox, cmd = egress.begin(sandbox, cmd)
        res = _run(cmd, prompt, cwd=cwd, timeout=timeout, log_path=log_path, sandbox=sandbox, env=env, budget=budget,
                   parse=parse, **({"on_timeout": on_timeout} if on_timeout else {}))
    finally:
        try:   # the proxy's end may fail; the directory that holds the copied login is cleared whatever happens to it
            if proxy is not None:
                try:
                    seen = proxy.stop()
                except Exception as e:   # like the clearing below: it must neither replace the session's result (and its cost) nor its error
                    try:   # what it refused before it failed to stop is still in its log: reported, not lost with the failure
                        seen = proxy.report()
                        seen = seen if isinstance(seen, egress.Report) else None
                    except Exception:   # noqa: BLE001 (nothing here may replace the session's result)
                        seen = None
                    _cleanup_note(cwd, log_path, f"egress proxy did not stop cleanly: {getattr(e, 'strerror', None) or type(e).__name__}")
                if seen is not None and seen.refused:   # kept even when the session raised: what a failed session was refused
                    safefs.write_quiet(root_of(cwd, log_path), log_path.with_name(log_path.stem + "-egress.json"), json.dumps({"refused": [{"host": h, "port": p, "count": n} for h, p, n in seen.refused], "other": seen.other, "tunnels": seen.tunnels}) + "\n")
        finally:
            if config is not None:
                try:
                    sb.clear_session_home(config)
                except Exception as e:   # whatever it is, it must never replace the session's result (and its cost); the next prepare removes what is left
                    _cleanup_note(cwd, log_path, f"session config not fully cleared: {getattr(e, 'strerror', None) or type(e).__name__}")
    if seen is not None and isinstance(res, LLMResult):
        res.egress = seen
    return res


EXIT_GRACE = procio.EXIT_GRACE
STILLBORN_S = 1.0   # the crashes seen came 0.2 to 0.4 s after the start; the fastest refusal of a request took 0.9 s


def most_spent(budget: float, stdout: str, returncode: int | None, seconds: float) -> float:
    """What a session that has ended is charged when it reports no cost: its whole budget, the most it may have spent, or nothing when it died as it started (the CLI, its
    loader or a name lookup aborts). The time is what tells the two apart: within it at most one request was sent, and no tool call of a model can have been run. That nothing
    was printed only excludes a session that did report something: `claude` prints its one document at the end, so a session killed at any time looks the same."""
    return 0.0 if returncode != 0 and not stdout.strip() and seconds < STILLBORN_S else budget


def _talk(proc: subprocess.Popen, out_sock: socket.socket, err_sock: socket.socket, prompt: bytes | None,
          timeout: float) -> tuple[str, str]:
    """Feed `prompt` to the process and read its stdout and stderr (the parent ends of two socket pairs) to the end,
    without threads (see `procio.pump`). Raises `TimeoutExpired`, carrying what was read as bytes, when the process
    runs longer than `timeout`."""
    out, err = [], []
    try:
        procio.pump(proc, [out_sock, err_sock], [out.append, err.append], prompt, timeout, EXIT_GRACE)
    except subprocess.TimeoutExpired as e:
        raise subprocess.TimeoutExpired(e.cmd, timeout, output=b"".join(out), stderr=b"".join(err)) from None
    return tuple(b"".join(x).decode("utf-8", errors="backslashreplace") for x in (out, err))


def _run(cmd: list[str], prompt: str, *, cwd: Path, timeout: int, log_path: Path,
         sandbox: Policy | None, env: dict | None, budget: float, parse: Callable = None, on_timeout: Callable = None) -> LLMResult:
    """Run one session. Its stdout and stderr are ends of socket pairs, not pipes: a process the session starts can
    open `/proc/<claude pid>/fd/1` of a pipe for reading and writing (read the real result, write a forged one), but
    it cannot open a socket that way (ENXIO). No thread is started, so nothing is alive at any later fork."""
    root = cwd if safefs.covers(cwd.resolve(), log_path.parent.resolve()) else log_path.parent   # state_dir is the orchestrator's
    data = safefs.text(prompt).encode("utf-8", errors="backslashreplace")
    (out_p, out_c), (err_p, err_c) = socket.socketpair(), socket.socketpair()
    began = time.monotonic()
    try:
        try:
            argv = session_argv(cmd, cwd, sandbox)
            proc = subprocess.Popen(
                argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=out_c.fileno(),
                stderr=err_c.fileno(), start_new_session=True, preexec_fn=sb.preexec() if sandbox else None,
            )
        finally:
            out_c.close()   # the child's ends: only the session holds them now
            err_c.close()
        try:
            out, err = _talk(proc, out_p, err_p, data, timeout)
            lasted = time.monotonic() - began
        except subprocess.TimeoutExpired as e:
            procio.kill_group(proc)   # claude *and* any test processes it spawned; quiet when it is already gone; the child is reaped, within a bound
            def text(b: bytes | str | None) -> str:
                return b if isinstance(b, str) else (b or b"").decode("utf-8", errors="backslashreplace")
            out, err = text(e.output), text(e.stderr)
            try:
                more_out, more_err = _talk(proc, out_p, err_p, None, EXIT_GRACE)
            except subprocess.TimeoutExpired as e2:
                more_out, more_err = text(e2.output), text(e2.stderr)
            out, err = out + more_out, err + more_err
            safefs.write_quiet(root, log_path, f"TIMEOUT after {timeout}s\n--- stdout\n{out}\n--- stderr\n{err}")
            if on_timeout is not None:   # a CLI whose stream says what it had used, or that the API was refusing it all along
                return on_timeout(out, f"timed out after {timeout}s")
            return LLMResult(ok=False, cost_usd=budget, assumed=budget > 0, error=f"timed out after {timeout}s", infra=True)   # it may have spent all of it
        except BaseException:   # Ctrl-C, SIGTERM or an error of ours: the session must not go on working (and spending) without the orchestrator
            procio.kill_group(proc)
            raise
    finally:
        out_p.close()
        err_p.close()

    safefs.write_quiet(root, log_path, out + ("\n--- stderr\n" + err if err.strip() else ""))
    if sb.scope_failed(proc.returncode, err, out, argv):   # only a session that was run in a scope, and only systemd-run's own whole lines
        sb.scope_lost()   # the user's systemd manager is gone: the session never started, nothing was spent, and the next one is built from what works now
        return LLMResult(ok=False, cost_usd=0.0, error="the sandbox could not start the session's memory scope", infra=True, idle=True, env=True)
    if sandbox and sandbox.egress and egress.relay_failed(err, proc.returncode):   # the launcher could not set the relay up: the machine's failure, not the session's
        raise sb.EnvironmentFailed("the egress relay could not be started in the session's sandbox")
    return (parse or parse_result)(out, proc.returncode, most_spent(budget, out, proc.returncode, lasted), stderr=err)


def _stderr_tail(stderr: str) -> str:
    """The last 300 characters of a session's stderr, sandbox-wrapper lines dropped."""
    lines = [ln for ln in safefs.text(stderr or "").splitlines() if "bwrap" not in ln]
    return "\n".join(lines)[-300:]


def parse_result(stdout: str, returncode: int, budget: float, *, stderr: str = "") -> LLMResult:
    """The session's result from its stdout and the wrapped process's exit code. The output travels over a socket a
    process the session starts cannot reopen, and with `kernel.yama.ptrace_scope` >= 1 such a process cannot attach
    to the session's own, so a forged result needs a child that the session process itself handed its stdout to. The
    checks stay as the last line: a result is believed (`ok`) only when the process exited 0, stdout is exactly one
    JSON document, and its cost is a finite number above zero. Anything else is a failed session (`ran` false unless
    the document is a trusted error result). A cost the session reported is believed only when the process ended by
    itself, with exit status 0 or 1 (claude's own success and error exits): then it is charged as reported
    (clamped to [0, budget]) when stdout is one JSON document with a finite, non-negative `total_cost_usd`. After
    a signal (a negative status, or 128 and more from the wrapper) or any other status, a document in stdout may
    have been written by a tool process that then killed the session, so it is charged the whole `budget`, as
    when there is no cost to trust: that is the most it could have spent."""
    def failed(why: str, cost: float, assumed: bool = False, **kw) -> LLMResult:
        if returncode != 0:
            if note := sb.memory_note(stderr):   # the memory ceiling killed it: the build's own failure, said in the factory's words
                why = (f"{note}; the previous attempt was killed for using more memory than the limit (the program or test it ran most likely did it, "
                       f"not the machine); {why}")
                kw["infra"] = False   # not an outage to wait out and try again: it counts as the attempt that it was
                kw["idle"] = False
            tail = _stderr_tail(stderr)
            why = f"{why}; stderr: {tail}" if tail else why
        kw.setdefault("infra", True)   # nothing trustworthy came back
        return LLMResult(ok=False, cost_usd=cost, assumed=assumed and cost > 0, error=why, **kw)   # nothing is assumed of a session charged nothing (`most_spent`)
    try:
        data = json.loads(stdout)
    except ValueError:
        return failed(f"non-JSON output (exit {returncode}): {(stderr or stdout)[-800:]}" if returncode == 0
                      else f"non-JSON output (exit {returncode})", budget, assumed=True, idle=returncode in (0, 1))
    if not isinstance(data, dict):
        return failed("untrusted session result (not a single JSON object)", budget, assumed=True, idle=returncode in (0, 1))
    if returncode not in (0, 1):
        return failed(f"untrusted session result (exit {returncode})", budget, assumed=True)
    cost = data.get("total_cost_usd")
    if isinstance(cost, bool) or not isinstance(cost, (int, float)) or not math.isfinite(cost) or cost < 0:
        return failed("untrusted session result (no usable cost)", budget, assumed=True)
    charge = min(float(cost), budget)
    if returncode != 0:   # claude's own error exit: its document is not believed, but what its API failure was (a fault) says whether waiting helps
        fault = classify_fault(data)
        if fault:
            return LLMResult(ok=False, cost_usd=charge, error=f"session failed (exit {returncode}): {FAULT_WORDS[fault]}", fault=fault,
                             infra=fault in ("limit", "outage") or transient_status(data.get("api_error_status")))
        return failed(f"untrusted session result (exit {returncode})", charge, infra=transient_status(data.get("api_error_status")),
                      idle=returncode == 1 and cost == 0 and data.get("subtype") not in AGENT_ENDINGS)
    if cost <= 0:
        return failed("untrusted session result (no usable cost)", charge, idle=cost == 0 and data.get("subtype") not in AGENT_ENDINGS)
    denials = data.get("permission_denials") or []
    structured = data.get("structured_output")
    if data.get("is_error") or data.get("subtype") != "success" or structured is None:
        fault = classify_fault(data) if data.get("is_error") else ""   # only an error document: a model's own words earn nothing
        if fault:
            return LLMResult(ok=False, cost_usd=charge, denials=denials, ran=True, models=used_models(data), meta=session_meta(data),
                             infra=fault in ("limit", "outage") or transient_status(data.get("api_error_status")),
                             error=f"session ended in an error: {FAULT_WORDS[fault]}", fault=fault)
        reason = data.get("subtype") or "unknown"
        if structured is None and not data.get("is_error"):
            reason = f"no structured output ({reason}; hit budget or turn limit?)"
        return LLMResult(ok=False, cost_usd=charge, denials=denials, ran=True, models=used_models(data),
                         meta=session_meta(data),
                         infra=bool(data.get("is_error")) and transient_status(data.get("api_error_status")),
                         error=f"{reason}: {str(data.get('result', ''))[-800:]}")
    return LLMResult(ok=True, structured=structured, cost_usd=charge, denials=denials, models=used_models(data),
                     meta=session_meta(data))
