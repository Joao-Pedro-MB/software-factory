"""The test suite in parallel: `python3 -B tests/run_parallel.py [-j N] [names...]`.

The suite is found by unittest's own discovery (`tests/test*.py`, as `python3 -m unittest discover -s tests` does). Its classes, not its
tests, are the unit of work: a worker (a fresh Python process) is given one class at a time from a queue, the longest first by the
seconds recorded the last time (a class never timed goes first), so the run does not end on one long class. Each worker has a
temporary directory of its own for `TMPDIR`, so what the tests make under the system's temporary directory is not shared.

Some classes must not run beside one another: the ones that use the real Docker daemon (they count and clean up labelled containers) or a
fixed path (`/tmp/sf-real-state`) or port. They run first, one after another in a single worker and with nothing else running: a
database test that fills a data area within a client's ten-second read timeout fails on a loaded machine (seen: `ReviewS1Real`
with four busy workers beside it), and these classes take about two minutes together. Then the other classes run over all the
workers. A class is exclusive when it says so (`parallel_unsafe = "why"`), is in `EXCLUSIVE`, or its source (and its base
classes') contains one of `EXCLUSIVE_SOURCE`: a new class that uses what an old one used is caught without anyone remembering to list it.

The exit status is 0 only when every discovered test ran, and none failed, errored or succeeded unexpectedly, no worker died or hung
(`--timeout` seconds for one class), and the count of tests run is what discovery listed. Ctrl-C stops every worker and what they started.
Seconds per class are kept in `$XDG_CACHE_HOME/software-factory/test-timings.json` (`~/.cache/...`), outside the repository; a missing or
broken file is a run with nothing known.

Standard library only.
"""
from __future__ import annotations

import argparse
import inspect
import io
import json
import os
import re
import selectors
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

DEFAULT_WORKERS = 4
WORKER_MB = 700          # what one worker needs of free memory (measured: see docs/development.md)
RESERVE_MB = 2048        # memory left for the rest of the machine
DEFAULT_TIMEOUT_S = 1800   # one class; the slowest in the suite takes a fraction of this

# Classes that must not run beside each other, by id (`module.Class`) -> why. A class says so itself with `parallel_unsafe = "why"`.
EXCLUSIVE: dict[str, str] = {}
# Source text that makes a class exclusive, wherever it is (the class itself, or a base class it inherits from).
EXCLUSIVE_SOURCE: tuple[tuple[str, str], ...] = (
    (r"real_docker_problem\(", "uses the real Docker daemon and its labelled containers"),
    (r"sf-real-state", "uses a fixed state directory"),
    (r"""["'](?:/tmp|/var/tmp)/sf-""", "uses a fixed directory under /tmp or /var/tmp"),
    (r"""\.bind\(\(\s*["'][^"']*["']\s*,\s*[1-9]\d*\s*\)\)""", "binds a fixed port"),
    (r"parallel_unsafe\s*=", "says so itself"),
)


# ---------------------------------------------------------------------------------------------------------------- discovery

def classes_of(suite: unittest.TestSuite):
    """(class, [test ids]) for every test class in `suite`, in the order found; `unittest.loader._FailedTest` entries (a module that
    does not import) are returned apart: (module name, error text)."""
    found: dict[type, list[str]] = {}
    failed: list[tuple[str, str]] = []

    def walk(item) -> None:
        if isinstance(item, unittest.TestSuite):
            for sub in item:
                walk(sub)
        elif type(item).__name__ == "_FailedTest":
            failed.append((item.id().removeprefix("unittest.loader._FailedTest."), _failed_text(item)))
        else:
            found.setdefault(type(item), []).append(item.id())
    walk(suite)
    return found, failed


def _failed_text(item) -> str:
    try:
        getattr(item, item._testMethodName)()
    except BaseException as e:   # the import error the loader kept, raised again to be read
        import traceback
        return "".join(traceback.format_exception(e)).strip()
    return "the module could not be imported"


def class_id(cls: type) -> str:
    return f"{cls.__module__}.{cls.__qualname__}"


def discover(start: Path = HERE, pattern: str = "test*.py"):
    """`(classes, failed)`: classes is {class id: (class, count)}, in the order found."""
    for p in (str(start), str(ROOT)):
        if p not in sys.path:
            sys.path.insert(0, p)
    suite = unittest.TestLoader().discover(str(start), pattern=pattern, top_level_dir=str(start))
    found, failed = classes_of(suite)
    return {class_id(c): (c, len(ids)) for c, ids in found.items()}, failed


def exclusive_reason(cls: type, explicit: dict[str, str] | None = None) -> str | None:
    """Why `cls` must not run beside another exclusive class, or None."""
    explicit = EXCLUSIVE if explicit is None else explicit
    if why := getattr(cls, "parallel_unsafe", None):
        return why if isinstance(why, str) else "says so itself"
    if class_id(cls) in explicit:
        return explicit[class_id(cls)]
    for base in cls.__mro__:
        if base.__module__ in ("builtins", "unittest.case") or base.__module__.startswith("unittest"):
            continue
        try:
            text = inspect.getsource(base)
        except (OSError, TypeError):
            continue
        for pattern, why in EXCLUSIVE_SOURCE:
            if re.search(pattern, text):
                return why
    return None


# ---------------------------------------------------------------------------------------------------------------- timings

def timings_path() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "software-factory" / "test-timings.json"


def load_timings(path: Path | None = None) -> dict[str, float]:
    try:
        data = json.loads((path or timings_path()).read_text())
        return {k: float(v) for k, v in data["classes"].items() if isinstance(k, str) and isinstance(v, (int, float)) and v >= 0}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def save_timings(seen: dict[str, float], path: Path | None = None) -> None:
    """Merge `seen` into the file. Never fatal: a cache that cannot be written is a slower next run."""
    path = path or timings_path()
    try:
        data = {**load_timings(path), **seen}
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"classes": {k: round(v, 2) for k, v in sorted(data.items())}}, indent=1))
        os.replace(tmp, path)
    except OSError:
        pass


def order(ids: list[str], timings: dict[str, float]) -> list[str]:
    """Never-timed classes first (in the order given), then the rest from the longest to the shortest."""
    unknown = [i for i in ids if i not in timings]
    return unknown + sorted((i for i in ids if i in timings), key=lambda i: -timings[i])


def default_workers(meminfo: Path = Path("/proc/meminfo"), cpus: int | None = None) -> int:
    """4, fewer when the memory available now (less a reserve) would not hold that many workers, and never more than the CPUs."""
    n = min(DEFAULT_WORKERS, cpus or os.cpu_count() or 1)
    try:
        for ln in meminfo.read_text().splitlines():
            if ln.startswith("MemAvailable:"):
                n = min(n, int((int(ln.split()[1]) // 1024 - RESERVE_MB) // WORKER_MB))
    except (OSError, ValueError, IndexError):
        pass
    return max(1, n)


# ---------------------------------------------------------------------------------------------------------------- the worker

def left_patched() -> list[str]:
    """The names of the `mock.patch(...).start()` patches still started, which are then stopped. A worker runs many classes in one process:
    a patch a class leaves started is in force while the next class's module is imported and its tests run, and what fails then is that class,
    in an order that differs from run to run."""
    from unittest import mock
    active = list(getattr(mock._patch, "_active_patches", ()))
    names = sorted({str(getattr(p, "attribute", None) or getattr(p, "in_dict", None) or p) for p in active})
    if active:
        mock.patch.stopall()
    return names


def worker_main(cmd_fd: int, res_fd: int, start: str) -> int:
    """Read class ids from `cmd_fd`, one per line, run each, write one JSON line per class to `res_fd`. Ends when `cmd_fd` does."""
    for fd in (cmd_fd, res_fd):
        os.set_inheritable(fd, False)   # nothing a test starts holds the channel
    for p in (str(ROOT), start):
        if p not in sys.path:
            sys.path.insert(0, p)
    cmds, out = os.fdopen(cmd_fd, "r"), os.fdopen(res_fd, "w", buffering=1)
    for raw in cmds:
        name = raw.strip()
        if not name:
            continue
        started = time.monotonic()
        try:
            suite = unittest.TestLoader().loadTestsFromName(name)
            result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
            doc = {"class": name, "ran": result.testsRun, "secs": time.monotonic() - started, "skipped": len(result.skipped),
                   "expected_failures": len(result.expectedFailures),
                   "unexpected_successes": [t.id() for t in result.unexpectedSuccesses],
                   "problems": [{"kind": kind, "test": t.id(), "text": text}
                                for kind, items in (("FAIL", result.failures), ("ERROR", result.errors)) for t, text in items]}
        except BaseException as e:   # the class cannot be loaded at all
            import traceback
            doc = {"class": name, "ran": 0, "secs": time.monotonic() - started, "skipped": 0, "expected_failures": 0, "unexpected_successes": [],
                   "problems": [{"kind": "ERROR", "test": name, "text": "".join(traceback.format_exception(e))}]}
        left = left_patched()
        if left:   # the next class in this process would import and run under it: say which class left it, and take it off
            doc["problems"].append({"kind": "ERROR", "test": f"{name} (left patched)", "text":
                                    "the class ended with mock patches still started, which the next class in this process would run under: "
                                    + ", ".join(left) + "\n"})
        out.write(json.dumps(doc) + "\n")
    return 0


# ---------------------------------------------------------------------------------------------------------------- the parent

class Worker:
    def __init__(self, slot: int, base: Path, start: Path):
        self.slot, self.base = slot, base
        self.current: str | None = None
        self.since = 0.0
        self.buf = b""
        self.why_killed = ""
        self.tmp = base / f"w{slot}-{time.monotonic_ns()}"
        self.tmp.mkdir()
        self.log_path = self.tmp.with_suffix(".log")
        cmd_r, self.cmd_w = os.pipe()
        self.res_r, res_w = os.pipe()
        log = open(self.log_path, "wb")
        env = {**os.environ, "TMPDIR": str(self.tmp), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": os.pathsep.join(
            [str(ROOT), str(start)] + ([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else []))}
        try:
            self.proc = subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), "--worker", str(cmd_r), str(res_w), str(start)], cwd=ROOT, env=env,
                                         stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, pass_fds=(cmd_r, res_w),
                                         start_new_session=True, preexec_fn=_die_with_parent)
        finally:
            log.close()
            os.close(cmd_r)
            os.close(res_w)

    def give(self, name: str) -> None:
        self.current, self.since = name, time.monotonic()
        os.write(self.cmd_w, (name + "\n").encode())

    def kill(self, why: str) -> None:
        self.why_killed = self.why_killed or why
        try:
            os.killpg(self.proc.pid, signal.SIGKILL)   # the worker and whatever its tests started
        except (ProcessLookupError, PermissionError):
            pass

    def tail(self, n: int = 25) -> str:
        try:
            return "\n".join(self.log_path.read_text(errors="replace").splitlines()[-n:])
        except OSError:
            return ""

    def close(self) -> None:
        for fd in (self.cmd_w, self.res_r):
            try:
                os.close(fd)
            except OSError:
                pass
        if self.proc.poll() is None:
            self.kill("closed")
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass


def _die_with_parent() -> None:
    """The worker is killed when the runner is (even by SIGKILL). Linux only; elsewhere the call is skipped."""
    try:
        import ctypes
        ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGKILL)   # PR_SET_PDEATHSIG
    except (OSError, AttributeError, ImportError):
        pass


class Report:
    def __init__(self):
        self.ran = 0
        self.skipped = 0
        self.expected_failures = 0
        self.problems: list[str] = []      # full text of every failure, error, unexpected success, dead or hung worker, count mismatch
        self.failures = self.errors = self.unexpected = self.died = self.hung = self.mismatched = self.missing = 0
        self.seen: dict[str, float] = {}


def run_classes(classes: dict[str, tuple[type, int]], workers: int, timeout: float, timings: dict[str, float], *, verbose: bool = False,
                exclusive: dict[str, str] | None = None, out=sys.stdout, start: Path = HERE) -> Report:
    """Run the classes (id -> (class, expected count)) over `workers` worker processes and return what happened."""
    rep = Report()
    serial = order([i for i, (c, _) in classes.items() if exclusive_reason(c, exclusive)], timings)
    shared = order([i for i in classes if i not in set(serial)], timings)
    base = Path(tempfile.mkdtemp(prefix="sf-parallel-"))
    pool: dict[int, Worker] = {}
    sel = selectors.DefaultSelector()
    reported: set[str] = set()

    queue: list[str] = []

    def next_for(slot: int) -> str | None:
        return queue.pop(0) if queue else None

    def spawn(slot: int) -> None:
        job = next_for(slot)
        if job is None:
            return
        w = Worker(slot, base, start)
        pool[slot] = w
        sel.register(w.res_r, selectors.EVENT_READ, w)
        w.give(job)

    def finish_worker(w: Worker) -> None:
        sel.unregister(w.res_r)
        w.close()
        pool.pop(w.slot, None)

    def lost(w: Worker, why: str) -> None:
        name = w.current
        try:
            w.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:   # it closed its channel and goes on: it is not to be trusted again
            w.kill("closed its channel")
            w.proc.wait()
        status = w.proc.returncode
        rep.hung += 1 if w.why_killed.startswith("timeout") else 0
        rep.died += 0 if w.why_killed.startswith("timeout") else 1
        rep.problems.append(f"WORKER LOST: {name}: {why or w.why_killed or f'the worker ended (status {status}) while running it'}\n"
                            f"--- the last lines the worker printed\n{w.tail()}")
        reported.add(name)
        print(f"  LOST   {name}: {why or w.why_killed or f'status {status}'}", file=out, flush=True)
        finish_worker(w)
        spawn(w.slot)

    def handle(w: Worker, doc: dict) -> None:
        name = doc["class"]
        reported.add(name)
        rep.seen[name] = doc["secs"]
        expected = classes[name][1]
        rep.ran += doc["ran"]
        rep.skipped += doc["skipped"]
        rep.expected_failures += doc["expected_failures"]
        for p in doc["problems"]:
            if p["kind"] == "FAIL":
                rep.failures += 1
            else:
                rep.errors += 1
            rep.problems.append(f"{p['kind']}: {p['test']}\n{p['text']}")
        for t in doc["unexpected_successes"]:
            rep.unexpected += 1
            rep.problems.append(f"UNEXPECTED SUCCESS: {t}")
        if doc["ran"] != expected:
            rep.mismatched += 1
            rep.problems.append(f"COUNT: {name} ran {doc['ran']} tests, discovery listed {expected}")
        bad = doc["problems"] or doc["unexpected_successes"] or doc["ran"] != expected
        if verbose or bad or doc["secs"] >= 10:
            print(f"  {'FAILED' if bad else 'ok    '} {doc['secs']:7.1f}s  {name}  ({doc['ran']} tests"
                  + (f", {doc['skipped']} skipped" if doc["skipped"] else "") + ")", file=out, flush=True)
        job = next_for(w.slot)
        if job is None:
            finish_worker(w)
        else:
            w.give(job)

    def drain() -> None:
        while pool:
            for key, _ in sel.select(timeout=1.0):
                w: Worker = key.data
                try:
                    chunk = os.read(w.res_r, 1 << 20)
                except OSError:
                    chunk = b""
                if not chunk:   # the channel closed: the worker is gone
                    lost(w, "")
                    continue
                w.buf += chunk
                while b"\n" in w.buf:
                    line, w.buf = w.buf.split(b"\n", 1)
                    try:
                        doc = json.loads(line)
                    except ValueError:
                        continue
                    handle(w, doc)
                    if w.slot not in pool or pool[w.slot] is not w:
                        break
            now = time.monotonic()
            for w in list(pool.values()):
                if w.current and now - w.since > timeout and not w.why_killed:
                    w.kill(f"timeout: {w.current} ran longer than {timeout:g}s")

    try:
        for phase, n in ((serial, 1), (shared, workers)):   # what needs a quiet machine first, on one worker alone; then everything else
            queue[:] = phase
            for slot in range(min(n, len(phase))):
                spawn(slot)
            drain()
    finally:
        for w in list(pool.values()):
            w.kill("interrupted")
        for w in list(pool.values()):
            w.close()
        sel.close()
        shutil.rmtree(base, ignore_errors=True)
    for name in classes:
        if name not in reported:
            rep.missing += 1
            rep.problems.append(f"MISSING: {name} was never run")
    return rep


def select_classes(classes: dict, names: list[str]) -> tuple[dict, list[str]]:
    """The classes the command line names (a class name, `module.Class` or a module), and the names that match nothing."""
    if not names:
        return dict(classes), []
    chosen, unknown = {}, []
    for n in names:
        hits = [i for i in classes if n in (i, i.rsplit(".", 1)[-1], i.split(".")[0])]
        if not hits:
            unknown.append(n)
        for i in hits:
            chosen[i] = classes[i]
    return chosen, unknown


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="run_parallel.py", description="the test suite over several worker processes (the serial command still works: "
                                 "python3 -m unittest discover -s tests)")
    ap.add_argument("names", nargs="*", help="only these classes: a class name, module.Class, or a module (default: all)")
    ap.add_argument("-j", "--jobs", type=int, help=f"workers (default: {DEFAULT_WORKERS}, fewer when memory is short)")
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S, help="seconds one class may take before its worker is killed")
    ap.add_argument("--start-dir", type=Path, default=HERE, help=argparse.SUPPRESS)
    ap.add_argument("--timings", type=Path, help=argparse.SUPPRESS)
    ap.add_argument("-v", "--verbose", action="store_true", help="one line per class")
    a = ap.parse_args(argv)
    if a.jobs is not None and a.jobs < 1:
        ap.error("-j needs a number of at least 1")
    began = time.monotonic()
    classes, failed = discover(a.start_dir)
    if not classes and not failed:
        print("no tests found", file=sys.stderr)
        return 2
    chosen, unknown = select_classes(classes, a.names)
    if unknown:
        print(f"no test class matches: {', '.join(unknown)}", file=sys.stderr)
        return 2
    expected = sum(n for _, n in chosen.values())
    workers = a.jobs or default_workers()
    timings = load_timings(a.timings)
    print(f"{expected} tests in {len(chosen)} classes, {min(workers, len(chosen)) or 1} worker(s)"
          f"; {sum(1 for c, _ in chosen.values() if exclusive_reason(c))} of them run first, one after another and alone", flush=True)

    def stop(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    try:
        rep = run_classes(chosen, workers, a.timeout, timings, verbose=a.verbose, start=a.start_dir.resolve())
    except KeyboardInterrupt:
        print("\ninterrupted: every worker was killed", file=sys.stderr)
        return 130
    broken = []
    if not a.names:   # a module that does not import hides all its tests: only a whole run says so (a named class never sees it)
        broken = failed
    for module, text in broken:
        rep.problems.append(f"IMPORT: {module} could not be imported, so none of its tests were found\n{text}")
    save_timings(rep.seen, a.timings)
    for text in rep.problems:
        print("=" * 70 + "\n" + text, flush=True)
    secs = time.monotonic() - began
    bad = rep.problems or broken
    print("-" * 70)
    print(f"{'FAILED' if bad else 'OK'}: Ran {rep.ran} tests of {expected} listed in {secs:.1f}s: failures={rep.failures} errors={rep.errors} skipped={rep.skipped} "
          f"expected_failures={rep.expected_failures} unexpected_successes={rep.unexpected} workers_lost={rep.died + rep.hung} "
          f"(hung {rep.hung}) count_mismatches={rep.mismatched} never_run={rep.missing} import_errors={len(broken)}", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--worker":
        sys.exit(worker_main(int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]))
    sys.exit(main())
