"""Hidden acceptance scenarios: declarative shell checks written from the PRD by a separate
session, stored outside the build repo and run by the orchestrator. Agents only ever see
a scenario's id, title and pass/fail."""
from __future__ import annotations

import codecs
import dataclasses
import json
import os
import re
import signal
import subprocess
import resource
import tempfile
import unicodedata
from pathlib import Path
from typing import Callable

from . import gate, procio, safefs, services
from . import sandbox as sb
from .graph import RunStopped
from .sandbox import Policy, wrap

ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,39}")
MAX_FILE = 1_000_000  # bytes of scenarios.json that are even parsed
FSIZE = 64 * 1024 * 1024  # largest file a scenario may write itself
KEYS = {"id", "title", "cmd", "stdin", "files", "expect"}
EXPECT_KEYS = {"exit_code", "stdout", "stdout_contains", "stdout_json", "stderr_contains", "files",
               "stdout_not_contains", "stderr_not_contains", "files_absent"}
MAX_ABSENT = 100       # entries in one of the negative lists
MAX_ABSENT_TEXT = 2000  # characters in one absent text
MAX_ABSENT_PATH = 1024  # characters in one absent path


def _word(k: object) -> str:
    """A key name safe to echo in an error that ends up in state.json."""
    return k if isinstance(k, str) and re.fullmatch(r"\w{1,40}", k) else "<invalid>"


def _utf8(x: object, what: str) -> None:
    try:
        x.encode("utf-8")  # type: ignore[union-attr]
    except UnicodeEncodeError:
        raise ValueError(f"{what}: text must be encodable as UTF-8") from None


def _line(x: object, what: str, limit: int) -> str:
    """A stripped single line of 1..limit characters, free of control characters."""
    t = x.strip() if isinstance(x, str) else ""
    if not t or len(t) > limit or any(unicodedata.category(c)[0] == "C" or unicodedata.category(c) in ("Zl", "Zp") for c in t):
        raise ValueError(f"{what} must be a single line of 1-{limit} characters without control characters")
    _utf8(t, what)
    return t


def _rel(name: object, what: str) -> None:
    if not isinstance(name, str) or not name or name.startswith("/") or ".." in name.split("/"):
        raise ValueError(f"{what}: every path must be relative and free of '..'")
    _utf8(name, what)


def _str_map(v: object, what: str) -> dict:
    if not isinstance(v, dict):
        raise ValueError(f"{what} must be an object of path: content")
    for k, c in v.items():
        _rel(k, what)
        if not isinstance(c, str):
            raise ValueError(f"{what}: every content must be a string")
        _utf8(c, what)
    return dict(v)


def _scenario(s: object, n: int) -> dict:
    if not isinstance(s, dict):
        raise ValueError(f"scenario {n} must be an object")
    sid = s.get("id")
    if not isinstance(sid, str) or not ID_RE.fullmatch(sid):
        raise ValueError(f"scenario {n}: id must match {ID_RE.pattern}")
    if extra := sorted(set(s) - KEYS):
        raise ValueError(f"scenario {sid}: unknown key(s) {', '.join(_word(k) for k in extra)}")
    title = _line(s.get("title"), f"scenario {sid}: title", 120)
    if not isinstance(s.get("cmd"), str) or not s["cmd"].strip():
        raise ValueError(f"scenario {sid}: cmd must be a non-empty string")
    _utf8(s["cmd"], f"scenario {sid}: cmd")
    stdin = s.get("stdin", "")
    if not isinstance(stdin, str):
        raise ValueError(f"scenario {sid}: stdin must be a string")
    _utf8(stdin, f"scenario {sid}: stdin")
    files = _str_map(s.get("files", {}), f"scenario {sid}: files")
    exp = s.get("expect")
    if not isinstance(exp, dict) or not exp:
        raise ValueError(f"scenario {sid}: expect must be a non-empty object")
    if bad := sorted(set(exp) - EXPECT_KEYS):
        raise ValueError(f"scenario {sid}: unknown expect key {_word(bad[0])}")
    if "exit_code" in exp and (type(exp["exit_code"]) is not int):
        raise ValueError(f"scenario {sid}: expect.exit_code must be an integer")
    if "stdout" in exp:
        if not isinstance(exp["stdout"], str):
            raise ValueError(f"scenario {sid}: expect.stdout must be a string")
        _utf8(exp["stdout"], f"scenario {sid}: expect.stdout")
    for k in ("stdout_contains", "stderr_contains"):
        if k in exp:
            if not (isinstance(exp[k], list) and exp[k] and all(isinstance(x, str) and x for x in exp[k])):
                raise ValueError(f"scenario {sid}: expect.{k} must be a non-empty list of non-empty strings")
            for x in exp[k]:
                _utf8(x, f"scenario {sid}: expect.{k}")
    for k, limit in (("stdout_not_contains", MAX_ABSENT_TEXT), ("stderr_not_contains", MAX_ABSENT_TEXT),
                     ("files_absent", MAX_ABSENT_PATH)):
        if k in exp:
            v = exp[k]
            if not (isinstance(v, list) and v and len(v) <= MAX_ABSENT and all(isinstance(x, str) and x for x in v)):
                raise ValueError(f"scenario {sid}: expect.{k} must be a list of 1-{MAX_ABSENT} non-empty strings")
            for x in v:
                if len(x) > limit:
                    raise ValueError(f"scenario {sid}: expect.{k}: every entry must be at most {limit} characters")
                _utf8(x, f"scenario {sid}: expect.{k}")
                if k == "files_absent":
                    _rel(x, f"scenario {sid}: expect.{k}")
    if "files" in exp:
        if not _str_map(exp["files"], f"scenario {sid}: expect.files"):
            raise ValueError(f"scenario {sid}: expect.files must not be empty")
    return {"id": sid, "title": title, "cmd": s["cmd"], "stdin": stdin, "files": files, "expect": exp}


def validate(data: object, max_scenarios: int) -> dict:
    if not isinstance(data, dict):
        raise ValueError("top level must be an object with 'scenarios'")
    raw = data.get("scenarios")
    if not isinstance(raw, list) or not raw:
        raise ValueError("'scenarios' must be a list with at least one scenario")
    unc = data.get("uncovered", [])
    if not isinstance(unc, list):
        raise ValueError("'uncovered' must be a list of strings")
    unc = [_line(x, "'uncovered' entry", 200) for x in unc[:40]]
    out, seen = [], set()
    for i, s in enumerate(raw):
        sc = _scenario(s, i + 1)
        if sc["id"] in seen:
            raise ValueError(f"duplicate id {sc['id']}")
        seen.add(sc["id"])
        out.append(sc)
    return {"scenarios": out[:max_scenarios], "uncovered": unc}


# What a scenario's command may not use: it runs under `sh -c`, which is dash on a Debian or Ubuntu host. There `printf` does not read
# `\xHH` (the writer meant a byte and the scenario failed for that), and `[[`, here-strings, `$'...'`, process substitution and
# `echo -e` are bash's. Found outside of quotes (a `[[` inside a python program in single quotes is python's), except `printf`, whose
# format is a quoted string by nature.
_PRINTF_HEX = re.compile(r"\bprintf\b[^\n;|&]*\\x[0-9A-Fa-f]")
_BASHISMS = (("`[[`", re.compile(r"(?:^|[\s;&|(])\[\[(?:\s|$)")), ("a here-string (`<<<`)", re.compile(r"<<<")),
             ("process substitution", re.compile(r"[<>]\(")), ("`$'...'` quoting", re.compile(r"\$'")),
             ("`echo -e`", re.compile(r"\becho\s+-[A-Za-z]*e")))


def _unquoted(cmd: str) -> str:
    """`cmd` with what is inside single or double quotes (and a backslash-escaped character) blanked, so that a pattern for shell
    syntax does not see program text that is only quoted. The `$'` of bash's quoting stays visible."""
    out, quote, i = [], "", 0
    while i < len(cmd):
        c = cmd[i]
        if quote:
            if c == "\\" and quote == '"':
                i += 1
            elif c == quote:
                quote = ""
            out.append(" ")
        elif c == "\\":
            i += 1
            out.append(" ")
        elif c == "$" and cmd.startswith("$'", i):
            out.append("$'")
            quote = "'"
            i += 1
        elif c in "'\"":
            quote = c
            out.append(" ")
        else:
            out.append(c)
        i += 1
    return "".join(out)


def shell_problem(cmd: str) -> str:
    """What in a scenario command does not work under POSIX `sh` ("" when nothing): a `printf` with a `\\x` escape, or a bashism
    outside quotes. The wording tells the writer what to write instead; it never quotes the command."""
    if _PRINTF_HEX.search(cmd):
        return "a printf with a \\x escape (dash's printf does not read it: write the byte in octal, `printf '\\377'`)"
    bare = _unquoted(cmd)
    for what, pattern in _BASHISMS:
        if pattern.search(bare):
            return f"{what}, which is bash's and not POSIX sh (test with `[ ]`, write a byte with `printf '\\377'`, text with `printf`)"
    return ""


def shell_problems(data: dict) -> str:
    """The first scenario of validated `data` whose command is not POSIX sh, as a message ("" when none). Never quotes a command."""
    for sc in data["scenarios"]:
        if why := shell_problem(sc["cmd"]):
            return f"scenario {sc['id']}: the command uses {why}; commands run under `sh`"
    return ""


CAP = 1_000_000
PROBE_TEXT = 3000   # characters of stdout, and of stderr, a probe shows


def _clip(x: object) -> str:
    t = x if isinstance(x, str) else json.dumps(x)
    return t if len(t) <= 300 else t[:300] + "..."


def _read(tmp: Path, rel: str) -> str:
    """A file a scenario's command made, read below the fixture directory without following any link (not at
    the end, not in a directory on the way: the program under test can have planted one) and without blocking on a
    FIFO. Anything else than a regular file reads as empty; a missing one raises FileNotFoundError."""
    try:
        return safefs.read(tmp, rel, CAP * 4, clip=True).decode("utf-8", errors="backslashreplace")[:CAP]
    except FileNotFoundError:
        raise
    except OSError:
        return ""


def _limits() -> None:
    resource.setrlimit(resource.RLIMIT_FSIZE, (FSIZE, FSIZE))


class _Capped:
    """A sink for a stream: keeps at most CAP characters of it and discards the rest, but takes it all."""

    def __init__(self) -> None:
        self.keep, self.size = [], 0
        self.dec = codecs.getincrementaldecoder("utf-8")("backslashreplace")
        self.done = False

    def __call__(self, chunk: bytes) -> None:
        if self.size < CAP:
            t = self.dec.decode(chunk)[:CAP - self.size]
            self.keep.append(t)
            self.size += len(t)

    def text(self) -> str:
        """What was kept. The decoder is flushed (a multibyte sequence cut off at the end of the stream is shown as escapes, not lost
        or left pending); once, so a second call gives the same text."""
        if not self.done:
            self.done = True
            t = self.dec.decode(b"", final=True)[:max(CAP - self.size, 0)]
            self.keep.append(t)
            self.size += len(t)
        return "".join(self.keep)


def _exec(cmd: str | list[str], stdin: str, cwd: Path, env: dict, timeout: int) -> tuple[int, str, str, bool]:
    """Run `cmd` in its own process group; (exit code, stdout, stderr, timed_out). Output is read through
    pipes and capped in memory, so nothing a command prints reaches disk; files it writes itself are
    limited by RLIMIT_FSIZE. A string runs in a shell; a list is an argv (the sandbox wrapper). No thread is ever
    started (see `procio`): every sandboxed child is forked while the orchestrator has a single thread."""
    data = stdin.encode("utf-8")
    proc = subprocess.Popen(cmd, shell=isinstance(cmd, str), cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, start_new_session=True, env=env,
                            preexec_fn=sb.preexec(_limits) if isinstance(cmd, list) else _limits)
    out, err = _Capped(), _Capped()
    streams = [proc.stdout, proc.stderr]
    rest: list = []   # copies of the pipes, closed on every path (an interrupt or a failing kill included)
    try:
        try:
            procio.pump(proc, streams, [out, err], data, timeout, grace=0)   # until the command itself has exited
            timed_out = False
        except subprocess.TimeoutExpired:
            timed_out = True
        finally:
            try:
                for f in streams:   # `kill_group` closes the pipes; what is in them stays readable through the copies
                    rest.append(os.fdopen(os.dup(f.fileno()), "rb", buffering=0) if f is not None else None)
            finally:
                procio.kill_group(proc)   # also reaps anything the command left running; quiet when the group is gone, and it does not wait for ever
        try:   # what is still in the pipes; a daemonised grandchild outside the group could hold them open
            procio.pump(proc, rest, [out, err], None, procio.EXIT_GRACE)
        except subprocess.TimeoutExpired:
            pass
    finally:
        for f in rest:
            if f is not None:
                f.close()
    return proc.returncode, out.text(), err.text(), timed_out


def _same(a: object, b: object) -> bool:
    """JSON equality that tells true from 1 from 1.0 apart."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_same(v, b[k]) for k, v in a.items())  # type: ignore[union-attr]
    if isinstance(a, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b, strict=True))  # type: ignore[arg-type]
    return a == b


def _check(exp: dict, code: int, out: str, err: str, tmp: Path) -> str:
    """'' when every expectation holds, else a description of the first one that does not."""
    if "exit_code" in exp and code != exp["exit_code"]:
        return f"exit_code: got {code}, expected {exp['exit_code']}"
    if "stdout" in exp and out != exp["stdout"]:
        return f"stdout: got {_clip(out)!r}, expected {_clip(exp['stdout'])!r}"
    for key, text in (("stdout_contains", out), ("stderr_contains", err)):
        for needle in exp.get(key, []):
            if needle not in text:
                return f"{key}: {_clip(needle)!r} not found in {_clip(text)!r}"
    for key, text in (("stdout_not_contains", out), ("stderr_not_contains", err)):
        for needle in exp.get(key, []):
            if needle in text:
                return f"{key}: {_clip(needle)!r} found in {_clip(text)!r}"
    if "stdout_json" in exp:
        try:
            got = json.loads(out)
        except ValueError:
            return f"stdout_json: stdout is not JSON: {_clip(out)!r}"
        if not _same(got, exp["stdout_json"]):
            return f"stdout_json: got {_clip(got)}, expected {_clip(exp['stdout_json'])}"
    for rel, want in exp.get("files", {}).items():
        try:
            got = _read(tmp, rel)
        except FileNotFoundError:
            return f"files: {rel} was not created"
        if got != want:
            return f"files: {rel} is {_clip(got)!r}, expected {_clip(want)!r}"
    for rel in exp.get("files_absent", []):
        try:
            found = safefs.lstat(tmp, rel) is not None   # a link of any kind, a directory or a FIFO counts as present
        except OSError:
            return f"files_absent: {rel} cannot be checked, a link on its path"   # never look through a link
        if found:
            return f"files_absent: {rel} exists"
    return ""


def _host_env(env: dict, path_first: Path | None, stack_env: dict | None) -> dict:
    """`env` for a scenario that runs without a sandbox (the sandbox's own policy carries these otherwise): the toolbox's `bin` first on PATH
    and the stack's `env`, as the stage commands have them (`gate._run_cmd`), so the program is run by the tools the build was judged with."""
    env = dict(env)
    if path_first is not None:
        env["PATH"] = ":".join([str(path_first), *(e for e in env.get("PATH", "").split(":") if e and e != str(path_first))])
    if stack_env:
        env = {**sb.service_free(env, stack_env), **stack_env}
    return env


def _why_it_died(code: int, err: str) -> str:
    """What follows an unexpected exit status in the reason: the signal that ended the program, and the end of what it wrote to stderr, so
    that a scenario that failed for a limit (a file over `FSIZE`, the time) says so and is not read as a wrong status."""
    notes = []
    # a program the sandbox's own process ran is `-n`; one the shell ran (`sh -c`, and bwrap in front of it) is reported as `128 + n`
    number = -code if code < 0 else code - 128 if 128 < code <= 128 + 64 else 0
    if number == signal.SIGXFSZ:
        notes.append(f"a file it wrote was over the {FSIZE // (1024 * 1024)} MiB limit of a scenario")
    elif number:
        name = signal.Signals(number).name if number in set(int(x) for x in signal.Signals) else f"signal {number}"
        notes.append(f"ended by signal {number} ({name})" if code < 0 else f"status {code} is what a shell reports for signal {number} ({name}): the program was ended by it, or exited with that status")
    if memory := sb.memory_note(err):   # the sandbox's memory ceiling, not a signal the program chose: say what to fix
        notes.insert(0, memory)
    tail = " ".join(err.split())[-200:]
    if tail:
        notes.append(f"stderr ends: {tail!r}")
    return f" ({'; '.join(notes)})" if notes else ""


class Why(str):
    """The reason a scenario failed, and whether it says nothing about the program: `inconclusive` is true for a scenario that timed out, that
    could not be started, that a service's fault ended, or whose command was not found or not executable (status 126 or 127). Such a failure is
    not an assertion that ran and was false (`change.discriminate` does not take it as 'failed on the base')."""
    inconclusive = False

    def __new__(cls, text: str, inconclusive: bool = False):
        self = super().__new__(cls, text)
        self.inconclusive = bool(text) and inconclusive
        return self


def _run_one(ws: Path, sc: dict, timeout: int, sandbox: Policy | None = None, path_first: Path | None = None,
             stack_env: dict | None = None, before: Callable[[], None] | None = None) -> str:
    with tempfile.TemporaryDirectory(prefix="holdout-") as d:
        tmp = Path(d)
        for rel, text in sc["files"].items():
            safefs.write(tmp, rel, text)
        cmd = sc["cmd"]
        if before is not None:   # a service's reset: every scenario starts from an empty database
            before()
        with gate.bytecode_env(sandbox is not None) as py:   # no bytecode is read from or written next to the sources
            env = {**os.environ, "HOLDOUT_TMP": str(tmp), "CI": "1", "NO_COLOR": "1", **py}
            if sandbox:   # /tmp is a fresh tmpfs in there, so the fixture directory is bound in explicitly
                cmd = wrap(["sh", "-c", cmd], cwd=ws, policy=sandbox, extra_writable=(tmp,))
                env = sb.env(sandbox, env)
            else:
                env = _host_env(env, path_first, stack_env)
            for attempt in range(1, len(sb.WRAPPER_PAUSES) + 2):   # a wrapper that could not start the command is tried again: it never ran (`sb.wrapper_failed`)
                code, out, err, timed_out = _exec(cmd, sc["stdin"], ws, env, timeout)
                if not sandbox or timed_out or not sb.wrapper_failed(code, err, out, cmd):
                    if sandbox and not timed_out:
                        sb.wrapper_unknown("scenario", code, err, out)
                    break
                if not sb.wrapper_try("scenario", attempt, code, err):   # the wrapper's text is in the operator's note and nowhere else
                    raise sb.EnvironmentFailed(f"the sandbox wrapper could not start a scenario's command ({attempt} tries; exit status {code}): "
                                               "no scenario result is trusted, nothing is judged")
                if sandbox:
                    cmd = sb.retry_argv(cmd, attempt, code, err)   # a scope that cannot be made any more: the next try runs under prlimit, or the run stops
        broken = getattr(before, "settle", None)   # a service's: what the scenario did to its database is its own failure
        if broken is not None and (fault := broken()):
            return Why(services.fault_in(f"{services.FAULT_MARK}{fault}", "scenario"), True)
        if timed_out:
            return Why(f"timed out after {timeout}s", True)
        if sc.get("probe"):   # an arbiter's probe (`nodes.run_probes`): nothing is expected, what it printed and returned is the answer
            return Why(f"exit code {code}\n--- stdout ---\n{out[:PROBE_TEXT]}\n--- stderr ---\n{err[:PROBE_TEXT]}")
        why = _check(sc["expect"], code, out, err, tmp)
        return Why(why + _why_it_died(code, err) if why.startswith("exit_code:") else why, code in (126, 127))


def run_scenarios(directory: Path, scenarios: list[dict], timeout: int, sandbox: Policy | None = None, path_first: Path | None = None,
                  stack_env: dict | None = None, before: Callable[[], None] | None = None) -> list[dict]:
    """Run each scenario in `directory` (an export of the committed tree); one {id, title, ok, why} per scenario, in
    order. `why` is for the human-facing results file only. With a sandbox every scenario runs in a throwaway
    overlay of `directory`, so nothing one writes is seen by the next; without one the caller passes a disposable
    export and what the scenarios write there is its own to delete, and `path_first` (the toolbox's `bin`) and `stack_env` are what the
    program is run with: the sandbox's policy carries them otherwise. `before` is called once per scenario, just before its command starts (a
    service's reset); a service that is gone (`RunStopped`) ends the run, it is not a scenario's failure."""
    if sandbox:   # scenario code runs against a throwaway copy of the directory and home
        sandbox = dataclasses.replace(sandbox, ephemeral=True)
    out = []
    for sc in scenarios:
        try:
            why = _run_one(directory, sc, timeout, sandbox, path_first, stack_env, before)
        except (RunStopped, sb.EnvironmentFailed):   # not a scenario's failure: the run of scenarios has no result (a pass, a failure and an inconclusive one all say something about the build)
            raise
        except Exception as e:  # a scenario that cannot even start is a failure, not a crash
            why = Why(f"could not run: {type(e).__name__}: {e}", True)
        out.append({"id": sc["id"], "title": sc["title"], "ok": not why, "why": str(why), "inconclusive": bool(getattr(why, "inconclusive", False))})
    return out


# ---- the store: outside the build repo, never mentioned in state or prompts

FILE = "scenarios.json"


def store_for(cfg: dict, ws: Path) -> Path:
    return Path(cfg["holdout_dir"]).expanduser() / ws.name


def save(store: Path, data: dict) -> None:
    store.mkdir(parents=True, exist_ok=True)
    safefs.atomic_write(store / FILE, json.dumps(data, indent=2))   # the orchestrator's own store, outside every sandbox; a kill leaves the old store or the new one


def load(store: Path | None) -> dict | None:
    if store is None or not (store / FILE).is_file():
        return None
    try:
        return json.loads((store / FILE).read_text())
    except (ValueError, RecursionError):
        return None


def reset(store: Path) -> None:
    try:
        safefs.remove_tree(store)
    except OSError:
        pass
