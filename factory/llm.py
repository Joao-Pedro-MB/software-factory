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
import signal
import socket
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

from . import procio, safefs
from . import sandbox as sb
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

    def __post_init__(self) -> None:
        if self.ok:
            self.ran = True


# API error statuses (`api_error_status` in the result document) worth waiting out: request timeout, rate limit and
# every server-side error (500-599, which includes 529 "overloaded"). Client errors (400, 401, 403, 404 ...) are
# not: waiting does not fix them.
TRANSIENT_STATUSES = frozenset({408, 429, *range(500, 600)})


def transient_status(value: object) -> bool:
    return type(value) is int and value in TRANSIENT_STATUSES   # a bool, float or string from the session is not a status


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


def session_meta(data: dict) -> dict:
    """What the result says about the session's use: turns and token counts. Data written by the session, so only
    known keys with bounded whole numbers are kept; anything else (nested, negative, non-finite, oversized) is dropped.
    Informational only: nothing routes or budgets on it."""
    out: dict = {}
    if not isinstance(data, dict):
        return out
    if (turns := _count(data.get("num_turns"))) is not None:
        out["turns"] = turns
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


ISOLATION_FLAGS = {
    "inherit": [],                                              # operator's CLAUDE.md, plugins, hooks, MCP
    "project": ["--setting-sources", "project", "--strict-mcp-config"],  # build-repo settings only
    "bare": ["--bare"],                                         # nothing; needs ANTHROPIC_API_KEY
    # A change run (`nodes.isolation_of`; never a value `session_isolation` may have): the project is an existing repository whose own
    # `.claude/settings.json` (hooks that run at session start and at every tool call, `permissions`, `env`, `apiKeyHelper`) and CLAUDE.md
    # are data written by others, never configuration. In the sandbox the home is the session's private one, so the `user` source holds only
    # what the orchestrator put there (the login copy; no settings file).
    "change": ["--setting-sources", "user", "--strict-mcp-config"],
}
CONFIGURABLE_ISOLATION = ("inherit", "project", "bare")   # what `session_isolation` of config.toml may say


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
        "--disallowedTools", *DISALLOWED, *(DISALLOWED_NO_ALLOWLIST if "Bash" in allowed else []),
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
    """None means inherit the orchestrator's environment (no sandbox)."""
    return None if policy is None else sb.env(policy, dict(os.environ), keep=SESSION_ENV_KEEP)


def claude_runner(prompt: str, *, model: str, schema: dict | None, tools: list[str],
                  allowed: list[str], cwd: Path, timeout: int, budget: float,
                  log_path: Path, effort: str | None = None, isolation: str = "inherit",
                  plugin_dir: Path | Sequence[Path] | None = None, mcp_config: Path | None = None,
                  sandbox: Policy | None = None, persist: bool = True,
                  fallback: list[str] | None = None, output_format: str = "json",
                  parse: Callable = None, settings: str | None = None, path_first: Path | None = None,
                  extra_env: dict[str, str] | None = None) -> LLMResult:
    """One session. `output_format` and `parse` are for the session self-check only: with them the result of `parse`
    (given stdout, the exit code, the budget and stderr) is returned instead of an `LLMResult`, apart from a timeout.
    `path_first`: a directory put first on the PATH of a session that has no sandbox (a stack's toolbox `bin`; with a sandbox the
    policy's `toolbox_bin` does it). `extra_env`: a stack's `env`, likewise for a session that has no sandbox."""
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
    try:
        res = _run(cmd, prompt, cwd=cwd, timeout=timeout, log_path=log_path, sandbox=sandbox, env=env, budget=budget,
                   parse=parse or parse_result)
    finally:
        if config is not None:
            try:
                sb.clear_session_home(config)
            except Exception as e:   # whatever it is, it must never replace the session's result (and its cost); the next prepare removes what is left
                note = log_path.with_name(log_path.stem + "-cleanup.txt")
                safefs.write_quiet(cwd if safefs.covers(cwd.resolve(), note.parent.resolve()) else note.parent, note,
                                   f"session config not fully cleared: {getattr(e, 'strerror', None) or type(e).__name__}\n")
    return res


EXIT_GRACE = procio.EXIT_GRACE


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
         sandbox: Policy | None, env: dict | None, budget: float, parse: Callable = None) -> LLMResult:
    """Run one session. Its stdout and stderr are ends of socket pairs, not pipes: a process the session starts can
    open `/proc/<claude pid>/fd/1` of a pipe for reading and writing (read the real result, write a forged one), but
    it cannot open a socket that way (ENXIO). No thread is started, so nothing is alive at any later fork."""
    root = cwd if safefs.covers(cwd.resolve(), log_path.parent.resolve()) else log_path.parent   # state_dir is the orchestrator's
    (out_p, out_c), (err_p, err_c) = socket.socketpair(), socket.socketpair()
    try:
        try:
            proc = subprocess.Popen(
                session_argv(cmd, cwd, sandbox), cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=out_c.fileno(),
                stderr=err_c.fileno(), start_new_session=True, preexec_fn=sb.preexec() if sandbox else None,
            )
        finally:
            out_c.close()   # the child's ends: only the session holds them now
            err_c.close()
        data = safefs.text(prompt).encode("utf-8", errors="backslashreplace")
        try:
            out, err = _talk(proc, out_p, err_p, data, timeout)
        except subprocess.TimeoutExpired as e:
            os.killpg(proc.pid, signal.SIGKILL)  # kill claude *and* any test processes it spawned
            def text(b: bytes | str | None) -> str:
                return b if isinstance(b, str) else (b or b"").decode("utf-8", errors="backslashreplace")
            out, err = text(e.output), text(e.stderr)
            try:
                more_out, more_err = _talk(proc, out_p, err_p, None, EXIT_GRACE)
            except subprocess.TimeoutExpired as e2:
                more_out, more_err = text(e2.output), text(e2.stderr)
            out, err = out + more_out, err + more_err
            safefs.write_quiet(root, log_path, f"TIMEOUT after {timeout}s\n--- stdout\n{out}\n--- stderr\n{err}")
            return LLMResult(ok=False, cost_usd=budget, error=f"timed out after {timeout}s", infra=True)   # it may have spent all of it
    finally:
        out_p.close()
        err_p.close()

    safefs.write_quiet(root, log_path, out + ("\n--- stderr\n" + err if err.strip() else ""))
    return (parse or parse_result)(out, proc.returncode, budget, stderr=err)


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
    def failed(why: str, cost: float, **kw) -> LLMResult:
        if returncode != 0:
            tail = _stderr_tail(stderr)
            why = f"{why}; stderr: {tail}" if tail else why
        kw.setdefault("infra", True)   # nothing trustworthy came back
        return LLMResult(ok=False, cost_usd=cost, error=why, **kw)
    try:
        data = json.loads(stdout)
    except ValueError:
        return failed(f"non-JSON output (exit {returncode}): {(stderr or stdout)[-800:]}" if returncode == 0
                      else f"non-JSON output (exit {returncode})", budget)
    if not isinstance(data, dict):
        return failed("untrusted session result (not a single JSON object)", budget)
    if returncode not in (0, 1):
        return failed(f"untrusted session result (exit {returncode})", budget)
    cost = data.get("total_cost_usd")
    if isinstance(cost, bool) or not isinstance(cost, (int, float)) or not math.isfinite(cost) or cost < 0:
        return failed("untrusted session result (no usable cost)", budget)
    charge = min(float(cost), budget)
    if returncode != 0:   # claude's own error exit: its document is not believed, but its API status says whether waiting helps
        return failed(f"untrusted session result (exit {returncode})", charge, infra=transient_status(data.get("api_error_status")))
    if cost <= 0:
        return failed("untrusted session result (no usable cost)", charge)
    denials = data.get("permission_denials") or []
    structured = data.get("structured_output")
    if data.get("is_error") or data.get("subtype") != "success" or structured is None:
        reason = data.get("subtype") or "unknown"
        if structured is None and not data.get("is_error"):
            reason = f"no structured output ({reason}; hit budget or turn limit?)"
        return LLMResult(ok=False, cost_usd=charge, denials=denials, ran=True, models=used_models(data),
                         meta=session_meta(data),
                         infra=bool(data.get("is_error")) and transient_status(data.get("api_error_status")),
                         error=f"{reason}: {str(data.get('result', ''))[-800:]}")
    return LLMResult(ok=True, structured=structured, cost_usd=charge, denials=denials, models=used_models(data),
                     meta=session_meta(data))
