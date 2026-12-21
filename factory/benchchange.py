"""Ticket cases for `factory bench run --changes`: tickets delivered into an existing repository with `factory change --queue`, graded by checkers the owner wrote.

A case lives in `<bench_dir>/changes/<name>/` (`bench_dir` is hidden from every sandboxed process, so nothing here reaches a session):

    repo/          the starting repository as a plain directory tree (no `.git`): the bench makes a fresh git repository of it, with one commit, for every trial
    tickets/       one or more Markdown files, run in name order as a queue (`tickets.py`); a ticket is the request, as `factory change` receives it
    checkers/*.py  the owner's graders: each takes the path of a checkout of the delivered branch and prints one JSON line
                   `{"keep": [passed, total], "new": [passed, total]}` (`keep`: behaviour that existed and must still hold; `new`: what the tickets asked for)
    bench.toml     optional: `stack`, `test_cmd`, `budget_usd` (per ticket), `checker_timeout_s`

A sweep (`bench.run_sweep(changes=...)`) is the ideas' sweep with cases in the place of ideas: the same manifest, rows, resume, lock and spend ceiling. A trial
makes the starting repository in `<sweep>/<slug>/repo`, copies the tickets to `<sweep>/<slug>/tickets` (the queue's name is that path's, so no two trials share a
record) and runs `tickets.run` on them. The last branch the queue delivered (a partial one too) is then exported with `git archive` into an empty scratch
directory and every checker is run on it with `python3 -I`, a timeout, and an environment of its own, never in a run's workspace. A checker is not copied into
a workspace and nothing of its output but the two counts is kept. A case is validated when it is loaded: on the starting repository every `keep` must pass and
no checker's `new` may pass whole, or the case asks for nothing (refused, before anything is spent).

The owner's branch must not move: the trial records the repository's refs (but the `factory/` branches the queue adds), its HEAD and its status before and
after, and a row says `owner_moved` when they differ."""
from __future__ import annotations

import csv
import dataclasses
import hashlib
import io
import json
import os
import re
import signal
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
from collections import Counter
from pathlib import Path
from typing import Callable

from . import bench, benchreport, change, gitops, procio, safefs, sandbox, stacks, stats, tickets
from .graph import FAILED, reopen

KIND = "change"
DIR = "changes"
META, MAX_META = "bench.toml", 4096
META_KEYS = ("stack", "test_cmd", "budget_usd", "checker_timeout_s")
MAX_FILES, MAX_TREE_BYTES = 5000, 50 << 20
MAX_CHECKER, MAX_CHECKERS = 1 << 20, 10
DEFAULT_TIMEOUT_S, MAX_TIMEOUT_S = 900, 3600
MAX_CHECKS = 100_000       # a checker's own count of checks
MAX_OUT = 64 << 10         # the end of a checker's output that is looked at for the JSON line
CHECKER_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,59}\.py")
WORDS = ("complete", "partial", "undelivered", "failed", "stopped", "unfinished", "not_run")   # what became of one ticket
GRADED = ("branch", "none")
CHECKER_WORDS = ("timeout", "no_result", "bad_result", "cannot_start")
ROW_KEYS = ("kind", "tickets", "keep", "new", "checker_errors", "owner_moved", "fidelity")
FIDELITY_KEYS = ("units", "carried", "open", "unjudged")
ERROR_RE = re.compile(r"(?:[A-Za-z0-9][A-Za-z0-9._-]{0,59}\.py|all): (?:" + "|".join(CHECKER_WORDS) + ")")
IDENT = ("user.name=bench", "user.email=bench@example.invalid", "commit.gpgsign=false", "core.hooksPath=/dev/null")


def changes_dir(cfg: dict) -> Path:
    return sandbox.bench_path(cfg) / DIR


def list_cases(cfg: dict) -> list[str]:
    try:
        return sorted(n for n, _ in safefs.listdir(changes_dir(cfg)) if bench.NAME_RE.fullmatch(n) and (changes_dir(cfg) / n).is_dir())
    except OSError:
        return []


# ---------------------------------------------------------------------------------------------------------------------------------- loading

def load_meta(d: Path, name: str) -> dict:
    """{stack, test_cmd, budget_usd, checker_timeout_s} of `bench.toml` (each None when it is not given; no file is no key). Anything else is refused."""
    none = dict.fromkeys(META_KEYS)
    try:
        raw = safefs.read(d, META, MAX_META)
    except FileNotFoundError:
        return none
    except OSError:
        raise bench.BenchError(f"case {name}: {META} is not a plain file of at most {MAX_META} bytes") from None

    def refuse(why: str):
        raise bench.BenchError(f"case {name}: {META}: {why}")
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        refuse(f"not valid TOML ({e})")
    if unknown := sorted(set(data) - set(META_KEYS)):
        refuse(f"unknown key {unknown[0]!r} (keys: {', '.join(META_KEYS)})")
    stack, cmd, usd, secs = (data.get(k) for k in META_KEYS)
    if stack is not None and not (isinstance(stack, str) and stacks.NAME_RE.fullmatch(stack)):
        refuse("stack must be the name of a stack (lower case letters, digits, - and _)")
    if cmd is not None and not (isinstance(cmd, str) and cmd.strip() and len(cmd) <= change.MAX_TEST_CMD and all(ord(c) >= 32 for c in cmd)):
        refuse(f"test_cmd must be one line of at most {change.MAX_TEST_CMD} characters")
    if usd is not None and not (isinstance(usd, (int, float)) and not isinstance(usd, bool) and 0 < usd <= 1000):
        refuse("budget_usd must be a number above 0 and at most 1000")
    if secs is not None and not (isinstance(secs, int) and not isinstance(secs, bool) and 1 <= secs <= MAX_TIMEOUT_S):
        refuse(f"checker_timeout_s must be a whole number of seconds from 1 to {MAX_TIMEOUT_S}")
    return {"stack": stack, "test_cmd": cmd.strip() if cmd else None, "budget_usd": float(usd) if usd is not None else None, "checker_timeout_s": secs}


def read_tree(repo: Path, name: str) -> list[tuple[str, bool, bytes]]:
    """The files of `repo` as (path, executable, bytes), sorted. Refused: a `.git` anywhere (the tree is plain), a link or a file that is not regular, too many or too large."""
    if not repo.is_dir():
        raise bench.BenchError(f"case {name}: no repo/ directory (the starting repository as a plain tree)")
    out, total = [], 0
    for dirpath, dirs, names in os.walk(repo, followlinks=False):
        for entry in (*dirs, *names):
            p = Path(dirpath) / entry
            rel = p.relative_to(repo).as_posix()
            if entry == ".git":
                raise bench.BenchError(f"case {name}: repo/ holds a .git ({rel}): store the plain tree, the bench makes the repository")
            if p.is_symlink() or not (p.is_dir() or p.is_file()):
                raise bench.BenchError(f"case {name}: repo/{rel} is a link or not a regular file")
            if not rel.isprintable():
                raise bench.BenchError(f"case {name}: a path in repo/ has a character in it that is not printable")
        for n in names:
            p = Path(dirpath) / n
            data = p.read_bytes()
            total += len(data)
            if len(out) >= MAX_FILES or total > MAX_TREE_BYTES:
                raise bench.BenchError(f"case {name}: repo/ is over {MAX_FILES} files or {MAX_TREE_BYTES >> 20} MB")
            out.append((p.relative_to(repo).as_posix(), bool(p.stat().st_mode & 0o111), data))
    if not out:
        raise bench.BenchError(f"case {name}: repo/ is empty")
    return sorted(out)


def read_checkers(d: Path, name: str) -> list[tuple[str, bytes]]:
    cdir = d / "checkers"
    if not cdir.is_dir():
        raise bench.BenchError(f"case {name}: no checkers/ directory: a case without a grader measures nothing")
    out = []
    for p in sorted(cdir.iterdir(), key=lambda q: q.name):
        if p.name.startswith(".") or p.suffix != ".py":
            continue
        if not CHECKER_RE.fullmatch(p.name) or p.is_symlink() or not p.is_file():
            raise bench.BenchError(f"case {name}: checkers/{safefs.text(p.name)[:60]} is not a plain file with a name of letters, digits, . _ - ending in .py")
        data = p.read_bytes()
        if not data.strip() or len(data) > MAX_CHECKER:
            raise bench.BenchError(f"case {name}: checkers/{p.name} is empty or over {MAX_CHECKER} bytes")
        out.append((p.name, data))
    if not out or len(out) > MAX_CHECKERS:
        raise bench.BenchError(f"case {name}: checkers/ must hold 1 to {MAX_CHECKERS} *.py files")
    return out


def fingerprint(case: dict) -> str:
    """A hash of everything that makes a case what it is: the tree, the tickets, the checkers and `bench.toml`. A resumed sweep must grade with what it began with."""
    tree = [[rel, exe, hashlib.sha256(data).hexdigest()] for rel, exe, data in case["files"]]
    parts = [tree, [[t["file"], t["sha256"]] for t in case["tickets"]], [[n, hashlib.sha256(b).hexdigest()] for n, b in case["checkers"]],
             {k: case.get(k) for k in META_KEYS}]
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def load_case(cfg: dict, name: str, validate: bool = True) -> dict:
    """The case `changes/<name>`: {id, kind, files, tickets, checkers, stack, test_cmd, budget_usd, checker_timeout_s}. BenchError, with the one reason, for anything the
    bench cannot use. `validate` runs the checkers on the starting repository (see `validate_case`): a sweep asks it, a resume does not (the fingerprint is the proof)."""
    if not bench.NAME_RE.fullmatch(name):
        raise bench.BenchError(f"case name {name!r} must match {bench.NAME_RE.pattern}")
    d = changes_dir(cfg) / name
    if not d.is_dir():
        raise bench.BenchError(f"no case {name!r} in {changes_dir(cfg)}")
    try:
        found = tickets.read_tickets(d / "tickets")
    except tickets.QueueError as e:
        raise bench.BenchError(f"case {name}: {safefs.text(e)[:300]}") from None
    case = {"id": name, "kind": KIND, "files": read_tree(d / "repo", name), "tickets": found, "checkers": read_checkers(d, name), **load_meta(d, name)}
    if validate:
        validate_case(case, cfg)
    return case


def timeout_of(case: dict) -> int:
    return int(case.get("checker_timeout_s") or DEFAULT_TIMEOUT_S)


def validate_case(case: dict, cfg: dict | None = None) -> None:
    """Every checker is run on the starting repository. Refused: one that gives no result, a `keep` that does not pass whole there (the behaviour it guards does not
    hold before any work, so a later failure would mean nothing), a `new` that already passes whole (the tickets would ask for what is there), and a case whose
    checkers hold no `new` check at all."""
    name = case["id"]
    with tempfile.TemporaryDirectory(prefix="bench-change-base-") as tmp:
        repo = Path(tmp) / "repo"
        sha = make_repo(case["files"], repo)
        graded = grade_rev(case, repo, sha, cfg)
    for checker, err in graded["errors"].items():
        raise bench.BenchError(f"case {name}: checker {checker}: {err} on the starting repository")
    for checker, res in graded["results"].items():
        (kp, kt), (np_, nt) = res["keep"], res["new"]
        if kp != kt:
            raise bench.BenchError(f"case {name}: checker {checker}: {kp} of {kt} keep checks pass on the starting repository: what must still hold does not hold before any work")
        if nt and np_ == nt:
            raise bench.BenchError(f"case {name}: checker {checker}: all {nt} new checks already pass on the starting repository, so its tickets ask for nothing")
    if not any(res["new"][1] for res in graded["results"].values()):
        raise bench.BenchError(f"case {name}: no checker has a new check: the case measures nothing the tickets asked for")


def ceiling(cases: list[dict], trials: int, variants: int, budget: float) -> float:
    """tickets x trials x variants x budget: a case's `budget_usd` (per ticket), else `budget`."""
    return sum(len(c["tickets"]) * float(c.get("budget_usd") or budget) for c in cases) * trials * variants


def ceiling_line(cases: list[dict], trials: int, variants: int, total: float, limit: float) -> str:
    per = f" x {variants} variants" if variants > 1 else ""
    return f"spend ceiling: {sum(len(c['tickets']) for c in cases)} tickets in {len(cases)} cases x {trials} trials{per} x their budgets = ${total:.2f} (limit ${limit:.2f})"


def check_cases(cfg: dict, cases: list[dict]) -> None:
    """What a sweep needs of the configuration, before anything is spent (the change keys, as `factory change` checks them)."""
    if problem := change.check_config(cfg):
        raise bench.BenchError(problem)


# ---------------------------------------------------------------------------------------------------------------------------------- git and the checkers

def _git(cwd: Path, *args: str) -> str:
    code, out, err = gitops.host_git(cwd, *args, overrides=IDENT)
    if code != 0:
        raise bench.BenchError(f"git {args[0]} failed in the case's repository: {err or code}")
    return out.decode("utf-8", "replace").strip()


def make_repo(files: list[tuple[str, bool, bytes]], dest: Path) -> str:
    """The plain tree as a git repository on `main` with one commit; returns the commit's id."""
    dest.mkdir(parents=True)
    for rel, exe, data in files:
        p = dest / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        if exe:
            p.chmod(0o755)
    _git(dest, "init", "-q", "-b", "main")
    _git(dest, "add", "-A", "-f")
    _git(dest, "commit", "-q", "-m", "the starting repository")
    return _git(dest, "rev-parse", "HEAD")


def snapshot(repo: Path) -> dict:
    """What the owner's repository is: its HEAD, every ref but the branches the queue adds, and its status."""
    def read(*args: str) -> str:
        code, out, err = gitops.host_git(repo, *args)
        return out.decode("utf-8", "replace").strip() if code == 0 else f"error: {err}"
    refs = [ln for ln in read("for-each-ref", "--format=%(refname) %(objectname)").splitlines() if not ln.startswith("refs/heads/factory/")]
    return {"head": read("symbolic-ref", "HEAD"), "refs": refs, "status": read("status", "--porcelain")}


def parse_result(raw: bytes) -> dict | None:
    """The last line of a checker's output that is JSON, as {keep: [p, t], new: [p, t]}; None when no line is JSON; ValueError when it is not that shape."""
    for line in reversed(raw[-MAX_OUT:].decode("utf-8", "replace").splitlines()):
        try:
            obj = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(obj, dict):
            continue
        res = {}
        for key in ("keep", "new"):
            v = obj.get(key)
            if not (isinstance(v, list) and len(v) == 2 and all(isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= MAX_CHECKS for x in v) and v[0] <= v[1]):
                raise ValueError(key)
            res[key] = list(v)
        return res
    return None


def run_checker(name: str, source: bytes, archive: bytes, tmp: Path, timeout: int, cfg: dict | None = None) -> dict | str:
    """One checker on a fresh export of the branch: {keep, new}, or the word of what went wrong (`CHECKER_WORDS`). The export is made in an empty directory under
    `tmp`; the checker's source reaches the interpreter on its standard input (`python3 -I - <checkout>`), so it is on no disk the delivered code can read. With a
    `cfg` whose sandbox is on, the process runs as a scenario does: the command policy (`sandbox.policies`: no network, the bench directory and the holdouts
    denied, a throwaway overlay of the checkout, a private home) and a pid namespace of its own. Without one it has `-I`, a private HOME and TMPDIR and its own
    process group (killed whole on a timeout). The exit status is ignored (a checker exits non-zero when a check fails)."""
    try:
        box = Path(tempfile.mkdtemp(prefix="c-", dir=tmp))
        checkout, home = box / "checkout", box / "home"
        checkout.mkdir()
        home.mkdir()
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(checkout, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))   # noqa: S202 (a git archive, extracted with the data filter)
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(home), "TMPDIR": str(home), "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"}
        argv = [sys.executable, "-I", "-", str(checkout)]
        policy = sandbox.policies(cfg, box)[1] if cfg is not None else None
        if policy is not None:
            policy = dataclasses.replace(policy, ephemeral=True)
            argv = sandbox.wrap(argv, cwd=checkout, policy=policy, extra_writable=(box,))   # /tmp is a tmpfs in there: the box is bound in
            env = sandbox.env(policy, {**os.environ, **env, "HOME": "/tmp", "TMPDIR": "/tmp"})   # (the wrapper needs the user's session bus variables)
        proc = subprocess.Popen(argv, cwd=box, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, start_new_session=True,
                                preexec_fn=sandbox.preexec() if policy is not None else None)
    except (OSError, RuntimeError, tarfile.TarError, ValueError):
        return "cannot_start"
    keep = bytearray()

    def sink(chunk: bytes) -> None:   # only the end is read (`parse_result`): the rest of a checker that prints without end is dropped as it comes
        keep.extend(chunk)
        if len(keep) > 2 * MAX_OUT:
            del keep[:len(keep) - MAX_OUT]
    try:
        procio.pump(proc, [proc.stdout], [sink], source, timeout)
    except subprocess.TimeoutExpired:
        procio.kill_group(proc)   # quiet when it is already gone; reaped within a bound, so a process that holds the pipe cannot stall the run
        return "timeout"
    except BaseException:
        procio.kill_group(proc)
        raise
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)   # anything the checker left running
        except OSError:
            pass
        if proc.stdout is not None:
            proc.stdout.close()
    out = bytes(keep)
    try:
        res = parse_result(out)
    except ValueError:
        return "bad_result"
    return res if res is not None else "no_result"


def grade_rev(case: dict, repo: Path, rev: str, cfg: dict | None = None) -> dict:
    """{results: {checker: {keep, new}}, errors: {checker: word}}: every checker of the case on an export of `rev` of `repo`. Nothing of a checker's output but the
    two counts is kept."""
    results: dict[str, dict] = {}
    errors: dict[str, str] = {}
    code, archive, _ = gitops.host_git(repo, "archive", "--format=tar", rev, timeout=300)
    with tempfile.TemporaryDirectory(prefix="bench-change-") as tmp:
        for name, source in case["checkers"]:
            got = "cannot_start" if code != 0 else run_checker(name, source, archive, Path(tmp), timeout_of(case), cfg)
            if isinstance(got, str):
                errors[name] = got
            else:
                results[name] = got
    return {"results": results, "errors": errors}


# ---------------------------------------------------------------------------------------------------------------------------------- a trial

def ticket_words(cfg: dict, q: dict | None, count: int, read_state: Callable[[Path, dict], dict], machine: frozenset[str] | set[str] = frozenset()) -> list[str]:
    """What became of each ticket, from the queue's record (and the run's own state for a ticket whose run began and did not end the queue's way). A waiting
    ticket whose slug is in `machine` waited because the sandbox wrapper could not start a command: `stopped`, which `bench resume` goes on with."""
    words: list[str] = []
    for t in q["tickets"] if q else []:
        status = t.get("status")
        if status == "done":
            words.append("complete")
        elif status == "stopped":
            words.append(t["outcome"] if t.get("outcome") in ("partial", "undelivered") else "unfinished")
        elif status == "waiting":
            words.append("stopped" if t.get("slug") in machine else "not_run")
        else:
            try:
                state = read_state(Path(cfg["builds_dir"]).expanduser() / str(t["slug"]), cfg)
            except SystemExit:
                state = {}
            words.append(("stopped" if state.get("failure_machine") is True else "failed") if state.get("node") == FAILED else "unfinished")
    return (words + ["not_run"] * count)[:count]


def outcome_of(words: list[str], crashed: bool) -> str:
    """The trial's outcome word: `complete` when every ticket was delivered complete; `error` when no run began; `stopped` when the machine stopped one (`bench resume`
    goes on with it); `failed` when a run failed; `crashed (queue)` when the process died or a run did not end; else `partial`."""
    if all(w == "complete" for w in words):
        return "complete"
    if all(w == "not_run" for w in words):
        return "error"
    if "stopped" in words:
        return "stopped"
    if "failed" in words:
        return "failed"
    if crashed or "unfinished" in words:
        return "crashed (queue)"
    return "partial"


def merged_state(states: list[dict]) -> dict:
    """The tickets' run states as one state for `bench.row_extras`: the per-issue counts, the sessions and the seconds of every run together."""
    def joined(key: str) -> dict:
        return {f"{i}:{issue}": v for i, s in enumerate(states) for issue, v in (s.get(key) if isinstance(s.get(key), dict) else {}).items()}
    last = states[-1] if states else {}
    return {"red_checks": joined("red_checks"), "frozen_checks": joined("frozen_checks"),
            "node_seconds": {f"{i}:{n}": v for i, s in enumerate(states) for n, v in (s.get("node_seconds") if isinstance(s.get("node_seconds"), dict) else {}).items()},
            "sessions": [x for s in states for x in (s.get("sessions") if isinstance(s.get("sessions"), list) else [])],
            "stack": next((s["stack"] for s in states if s.get("stack")), None), "services": [],
            "partial_reasons": [r for s in states for r in (s.get("partial_reasons") if isinstance(s.get("partial_reasons"), list) else [])],
            "quality": last.get("quality"), "mutation_last": last.get("mutation_last")}


def fidelity_counts(states: list[dict]) -> dict:
    out = dict.fromkeys(FIDELITY_KEYS, 0)
    for s in states:
        f = s.get("fidelity") if isinstance(s.get("fidelity"), dict) else {}
        for key in ("units", "carried"):
            out[key] += bench._count(f.get(key)) or 0
        for key in ("open", "unjudged"):
            out[key] += len(f[key]) if isinstance(f.get(key), (dict, list)) else 0
    return out


def _reading(read_state: Callable[[Path, dict], dict], enabled: bool) -> Callable[[Path, dict], dict]:
    """`read_state` that reopens, once per workspace, a run the machine failed (not the ticket: `bench.resumable`), so that the queue goes on with it as `bench resume` does for a build."""
    seen: set[Path] = set()

    def read(ws: Path, cfg: dict) -> dict:
        state = read_state(ws, cfg)
        if enabled and ws not in seen and state.get("node") == FAILED and state.get("failure_machine") is True and isinstance(state.get("failed_at"), str):
            seen.add(ws)
            reopen(state)
        return state
    return read


def run_trial(cfg: dict, sweep: str, sweep_dir: Path, item: dict, case: dict, profile: str | None, budget: float,
              runner: Callable[[Path, dict, dict], int], out: Callable[[str], None] = lambda text: None) -> dict:
    """Run (or go on with) one trial of a case, grade it, and return its row. A trial whose repository exists is a continuation: the queue goes on from its own record."""
    from .cli import read_run_state   # cli imports bench
    slug, variant = item["slug"], item["variant"]
    tdir = (sweep_dir / slug).resolve()
    repo, tix, marker = tdir / "repo", tdir / "tickets", tdir / "base.json"
    each = float(case.get("budget_usd") or budget)
    crashed, base, machine = False, None, set()
    started = time.monotonic()
    try:
        try:
            base = json.loads(marker.read_text())
        except (OSError, ValueError):
            base = None
        if base is None:   # a trial that began is not made again; one whose setup was cut short is
            if os.path.lexists(tdir):
                safefs.remove_tree(tdir)
            tdir.mkdir()
            sha = make_repo(case["files"], repo)
            tix.mkdir()
            for t in case["tickets"]:
                (tix / t["file"]).write_bytes(t["text"].encode("utf-8"))
            base = {"sha": sha, "snapshot": snapshot(repo)}
            safefs.atomic_write(marker, json.dumps(base))   # a kill leaves no half-written marker for a resume to trip on
            resumed = False
        else:
            resumed = True
        def prepare(*args, **kw):   # the queue's slugs say nothing of the sweep: the run says which case and variant it is a trial of (`lessons.group_of`)
            try:
                ws, state = change.prepare(*args, **kw)
            except sandbox.EnvironmentFailed:   # the machine's: the queue leaves the ticket waiting; the row says `stopped`, not that the case delivered less
                machine.add(str(kw.get("slug")))
                raise
            state["bench_group"] = f"bench-change:{case['id']}:{variant}"
            return ws, state
        run_cfg = {**cfg, "gates": {}, "retro": {}}   # a trial runs unattended, and never a retro
        tickets.run(run_cfg, str(tix), str(repo), rev=None, profile=profile, budget=each, max_spend=None, continue_on_partial=False, rerun_changed=False,
                    red_baseline=False, test_cmd=case.get("test_cmd"), prepare=prepare, runner=runner,
                    read_state=_reading(read_run_state, resumed), say=lambda text: out(f"    {text}"))
    except (Exception, SystemExit):   # a trial that cannot even run is a failed trial, not a missing one
        crashed = True
    wall = time.monotonic() - started
    q = None
    if base is not None:
        q = tickets.load(tickets.record_dir(cfg, tickets.queue_name(tix)))
        if q is not None:
            tickets.refresh_costs(cfg, q)
    words = ticket_words(cfg, q, len(case["tickets"]), read_run_state, machine)
    states = []
    for t in q["tickets"] if q else []:
        if t.get("status") != "waiting":
            try:
                states.append(read_run_state(Path(cfg["builds_dir"]).expanduser() / str(t["slug"]), cfg))
            except SystemExit:
                pass
    last = next((t for t in reversed(q["tickets"]) if t.get("sha") and t.get("status") in ("done", "stopped")), None) if q else None
    graded: dict = {"results": {}, "errors": {}}
    if last is not None:
        try:
            graded = grade_rev(case, repo, last["sha"], cfg)
        except Exception:   # the name of the failure only: the grading could not even start
            graded = {"results": {}, "errors": {"all": "cannot_start"}}
    moved = base is not None and snapshot(repo) != base["snapshot"]   # after the grading: whatever the delivered code did while the checkers ran is seen
    row = make_row(sweep, case, variant, item["trial"], slug, words, crashed, q, states, graded, "branch" if last is not None else "none", moved, wall)
    if moved:
        out(f"  {case['id']} t{item['trial']}: the owner's repository changed (HEAD, a ref or its status): the case fails")
    return row


def make_row(sweep: str, case: dict, variant: str, k: int, slug: str, words: list[str], crashed: bool, q: dict | None, states: list[dict], graded: dict,
             source: str, moved: bool, wall_s: float) -> dict:
    """One trial's row: the columns of an idea's row (passed and total count the checks, keep and new together), then `ROW_KEYS`. Only counts of checks reach it."""
    outcome = outcome_of(words, crashed)
    results = graded["results"]
    sums = {key: [sum(r[key][0] for r in results.values()), sum(r[key][1] for r in results.values())] if results else None for key in ("keep", "new")}
    errors = sorted(f"{name}: {word}" for name, word in graded["errors"].items())
    passed = sum(v[0] for v in sums.values() if v)
    total = sum(v[1] for v in sums.values() if v)
    whole = bool(sums["keep"]) and sums["keep"][0] == sums["keep"][1] and sums["new"][1] > 0 and sums["new"][0] == sums["new"][1]
    return {"sweep": sweep, "idea": case["id"], "variant": variant, "trial": k, "slug": slug, "outcome": outcome, "graded_from": source,
            "passed": passed, "total": total, "pass_fraction": round(passed / total, 4) if total else 0.0,
            "success": outcome == "complete" and source == "branch" and not errors and whole and not moved, "failing": [],
            "cost_usd": round(tickets.spent(q), 4) if q else 0.0, "wall_s": round(wall_s, 1), "ho_passed": None, "ho_total": None,
            **bench.row_extras(merged_state(states)), "why": "", "kind": KIND, "tickets": words, "keep": sums["keep"], "new": sums["new"],
            "checker_errors": errors, "owner_moved": moved, "fidelity": fidelity_counts(states)}


def row_ok(row: dict, item: dict) -> bool:
    """Whether a row of a ticket sweep is one: the columns of any row (`bench._row_ok`) and each of `ROW_KEYS`, checked (a row is a line of a file anything may have changed)."""
    if not isinstance(row, dict) or not set(ROW_KEYS) <= set(row):
        return False
    pair = lambda v: v is None or (isinstance(v, list) and len(v) == 2 and all(isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= 2 * MAX_CHECKS * MAX_CHECKERS for x in v) and v[0] <= v[1])
    rest = {k: v for k, v in row.items() if k not in ROW_KEYS}
    words, errors, fid = row["tickets"], row["checker_errors"], row["fidelity"]
    return (row["kind"] == KIND and bench._row_ok(rest, item) and row["graded_from"] in GRADED
            and isinstance(words, list) and 1 <= len(words) <= tickets.MAX_TICKETS and all(w in WORDS for w in words)
            and pair(row["keep"]) and pair(row["new"]) and isinstance(row["owner_moved"], bool)
            and isinstance(errors, list) and len(errors) <= MAX_CHECKERS and all(isinstance(e, str) and ERROR_RE.fullmatch(e) for e in errors)
            and isinstance(fid, dict) and set(fid) == set(FIDELITY_KEYS) and all(bench._count(v) is not None for v in fid.values()))


def line_of(row: dict) -> str:
    keep, new = row.get("keep"), row.get("new")
    show = lambda v: "-" if v is None else f"{v[0]}/{v[1]}"
    return (f"{' '.join(row['tickets'])}: {row['outcome']}, keep {show(keep)}, new {show(new)}"
            + (", CHECKER ERROR" if row["checker_errors"] else "") + (", OWNER'S REPOSITORY CHANGED" if row["owner_moved"] else "")
            + f", ${row['cost_usd']:.2f}, {row['wall_s']:.0f}s")


# ---------------------------------------------------------------------------------------------------------------------------------- the report

def ungraded(row: dict) -> bool:
    """A trial the grading could not even start (`cannot_start`: the machine's): counted apart, in no rate or mean. A checker that timed out, gave no result or a bad
    one on a delivery is that delivery's fault (the checkers finish on the starting repository, which loading proved): the trial counts, and only its means leave."""
    return not benchreport.crashed(row) and any(str(e).endswith(": cannot_start") for e in row.get("checker_errors") or [])


def _fraction(pair: list | None) -> float | None:
    return pair[0] / pair[1] if pair and pair[1] else None


def _group(case: str, variant: str, items: list[dict], rows: dict[str, dict]) -> dict:
    every = [rows[i["slug"]] for i in items if i["slug"] in rows]
    lost = {"crashed": [r for r in every if benchreport.crashed(r)], "ungraded": [r for r in every if ungraded(r)]}
    apart = {id(r) for rs in lost.values() for r in rs}
    mine = [r for r in every if id(r) not in apart]
    n, done = len(mine), sum(r["outcome"] == "complete" and not r["owner_moved"] for r in mine)   # a run that moved the owner's branch is not delivered complete
    graded = [r for r in mine if not r["checker_errors"]]   # the means are of trials the checkers graded
    mean = lambda xs: statistics.fmean(xs) if xs else None
    return {"idea": case, "variant": variant, "planned": len(items), "finished": n, "complete": done, "successes": sum(r["success"] for r in mine),
            "crashed": len(lost["crashed"]), "ungraded": len(lost["ungraded"]), "moved": sum(bool(r["owner_moved"]) for r in every),
            "apart": [f"t{r['trial']} ({'crashed' if benchreport.crashed(r) else 'ungraded'}, {r['outcome']})" for r in every if id(r) in apart],
            "rate": done / n if n else None, "ci": benchreport.wilson(done, n),
            "keep": mean([x for x in map(_fraction, (r["keep"] for r in graded)) if x is not None]),
            "new": mean([x for x in map(_fraction, (r["new"] for r in graded)) if x is not None]),
            "cost": sum(r["cost_usd"] for r in every), "per_trial_cost": sum(r["cost_usd"] for r in every) / len(every) if every else None,
            "per_trial_wall": sum(r["wall_s"] for r in every) / len(every) if every else None,
            "red_checks": dict(sorted(sum((Counter(r.get("red_checks") or {}) for r in mine), Counter()).items())),
            "fidelity_open": sum((r.get("fidelity") or {}).get("open", 0) for r in mine),
            "trials": [{k: r[k] for k in ("trial", "outcome", "tickets", "keep", "new", "checker_errors", "owner_moved", "cost_usd", "wall_s")}
                       | {"red_checks": r.get("red_checks") or {}, "fidelity_open": (r.get("fidelity") or {}).get("open", 0)} for r in every]}


def build_report(sweep: str, manifest: dict, rows: dict[str, dict], unreadable: list[str]) -> dict:
    groups = [_group(c, v, [x for x in manifest["items"] if x["idea"] == c and x["variant"] == v], rows) for c in manifest["ideas"] for v in manifest["variants"]]
    commits = Counter(r["factory_commit"] for r in rows.values() if isinstance(r.get("factory_commit"), str))
    return {"kind": KIND, "sweep": sweep, "profile": manifest["profile"], "planned": len(manifest["items"]), "finished": len(rows), "ideas": manifest["ideas"],
            "variants": manifest["variants"], "groups": groups, "fingerprints": manifest.get("fingerprints") or {}, "stack": None,
            "commits": [c for c, _ in commits.most_common()], "unreadable": unreadable}


def _frac(x: float | None) -> str:
    return "-" if x is None else f"{x:.2f}"


def _pair(v: list | None) -> str:
    return "-" if v is None else f"{v[0]}/{v[1]}"


def markdown(rep: dict) -> str:
    cell = benchreport.md_cell
    groups = rep["groups"]
    out = [f"# Bench report (ticket cases): {cell(rep['sweep'])}", ""]
    if rep["profile"]:
        out += [f"Profile: {cell(rep['profile'])}.", ""]
    out += [f"{rep['finished']} of {rep['planned']} trials finished." + ("" if rep["finished"] else " There are no finished trials, so there is nothing to report yet."), ""]
    if lost := [g for g in groups if g["apart"]]:
        out += ["Not in any rate or mean below (a trial that crashed, or whose grading could not start, is not a trial of the case):", ""]
        out += [f"- {cell(g['idea'])} ({cell(g['variant'])}): {cell(', '.join(g['apart']))}" for g in lost] + [""]
    if moved := [g for g in groups if g["moved"]]:
        out += ["FAILED: the owner's repository moved (its HEAD, a ref other than the `factory/` branches, or its status changed), which a run must never do:", ""]
        out += [f"- {cell(g['idea'])} ({cell(g['variant'])}): {g['moved']} trial(s)" for g in moved] + [""]
    if rep.get("unreadable"):
        out += ["Not readable, so in no rate below (a trial that has no readable row is counted as not finished; `bench resume` builds it):", ""]
        out += [f"- {cell(t)}" for t in rep["unreadable"][:20]] + [""]
    if not rep["finished"]:
        return "\n".join(out) + "\n"
    out += ["## Tickets delivered", "",
            "| case | variant | finished | delivered complete (95% Wilson interval) | every check passed | keep (mean fraction) | new (mean fraction) | owner's repository moved | $ per trial | wall s per trial |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    for g in groups:
        if not g["finished"]:
            out.append(f"| {cell(g['idea'])} | {cell(g['variant'])} | 0 of {g['planned']} trials finished | no finished trials | | | | {g['moved']} | | |")
            continue
        lo, hi = g["ci"]
        out.append(f"| {cell(g['idea'])} | {cell(g['variant'])} | {g['finished']} of {g['planned']}" + (f" (+ {g['crashed']} crashed, {g['ungraded']} ungraded)" if g["crashed"] or g["ungraded"] else "")
                   + f" | {g['complete']}/{g['finished']} ({g['rate'] * 100:.0f}%; {lo * 100:.0f}%-{hi * 100:.0f}%) | {g['successes']}/{g['finished']} | {_frac(g['keep'])} | {_frac(g['new'])} "
                   f"| {g['moved']} | {_frac(g['per_trial_cost'])} | {benchreport._fig(g['per_trial_wall'])} |")
    out += ["", "## Trials", "", "| case | variant | trial | outcome | tickets | keep | new | red checks | open fidelity units | $ | wall s | note |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for g in groups:
        for t in g["trials"]:
            note = "; ".join([*(f"checker error: {e}" for e in t["checker_errors"]), *(["owner's repository moved"] if t["owner_moved"] else [])])
            out.append(f"| {cell(g['idea'])} | {cell(g['variant'])} | {t['trial']} | {cell(t['outcome'])} | {cell(' '.join(t['tickets']))} | {_pair(t['keep'])} | {_pair(t['new'])} "
                       f"| {cell('; '.join(f'{k} {v}' for k, v in t['red_checks'].items()))} | {t['fidelity_open']} | {t['cost_usd']:.2f} | {t['wall_s']:.0f} | {cell(note)} |")
    out += ["", "## Reading this", "",
            "- **Delivered complete** is a trial in which every ticket of the case ended `complete` and was delivered; the interval is the 95% Wilson score interval. "
            "**Every check passed** also needs every `keep` and every `new` check of every checker to pass, no checker error, and the owner's repository unmoved.",
            "- The checkers grade the last branch the queue delivered (a partial one too). `keep` is behaviour that existed and must still hold; `new` is what the tickets asked for. "
            "A trial that delivered nothing has no branch to grade: `-` in both, and it counts as not complete.",
            "- A trial that crashed, or whose grading could not start, is listed above and is in no rate or mean; its dollars and seconds are counted. A trial whose checker timed out or printed no usable result counts in every rate (as a failure) and is left out of the keep and new means only.",
            "- The checkers' output is never kept: a row holds only their counts. Tickets are `complete`, `partial`, `undelivered`, `failed`, `stopped`, `unfinished` or `not_run` "
            "(the queue stops at a ticket that is not complete, so the ones after it are not run).", ""]
    return "\n".join(out)


COLUMNS = ["case", "variant", "planned", "finished", "delivered_complete", "rate", "ci_low", "ci_high", "every_check_passed", "keep_mean", "new_mean", "owner_moved",
           "cost_usd_total", "cost_per_trial", "wall_per_trial", "crashed", "ungraded"]


def csv_text(rep: dict) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(COLUMNS)
    for g in rep["groups"]:
        if not g["finished"]:
            continue
        f = lambda x, fmt: "" if x is None else fmt.format(x)
        lo, hi = g["ci"]
        cells = [g["idea"], g["variant"], g["planned"], g["finished"], g["complete"], f(g["rate"], "{:.4f}"), f(lo, "{:.4f}"), f(hi, "{:.4f}"), g["successes"],
                 f(g["keep"], "{:.4f}"), f(g["new"], "{:.4f}"), g["moved"], f"{g['cost']:.2f}", f(g["per_trial_cost"], "{:.2f}"), f(g["per_trial_wall"], "{:.1f}"),
                 g["crashed"], g["ungraded"]]
        w.writerow([stats.safe_cell(str(c)) for c in cells])
    return out.getvalue()
