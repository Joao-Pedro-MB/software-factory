"""The parallel runner (`tests/run_parallel.py`), run on small test modules made in a temporary directory.

Run: python3 -m unittest discover -s tests   (or: python3 -B tests/run_parallel.py TestRunParallel)
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_parallel as rp   # noqa: E402

RUNNER = HERE / "run_parallel.py"


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


class Tmp(unittest.TestCase):
    def setUp(self):
        self._d = tempfile.TemporaryDirectory()
        self.addCleanup(self._d.cleanup)
        self.dir = Path(self._d.name)
        self.suite = self.dir / "suite"
        self.suite.mkdir()
        self.timings = self.dir / "timings.json"

    # The modules made below name no directory: a path under /tmp/sf-... in a class's source would make the runner treat the class as exclusive.
    def module(self, name: str, body: str) -> None:
        (self.suite / f"{name}.py").write_text(textwrap.dedent(body))

    def run_runner(self, *args: str, timeout: int = 60) -> subprocess.CompletedProcess:
        env = {**os.environ, "XDG_CACHE_HOME": str(self.dir / "cache"), "SF_OUT": str(self.dir)}   # the modules read where to write from here: their source names no path
        return subprocess.run([sys.executable, "-B", str(RUNNER), "--start-dir", str(self.suite), "--timings", str(self.timings), *args],
                              capture_output=True, text=True, timeout=timeout, env=env)

    @staticmethod
    def last(r: subprocess.CompletedProcess) -> str:
        return r.stdout.rstrip("\n").splitlines()[-1]


class Outcomes(Tmp):
    def test_passing_classes_are_counted_and_the_last_line_has_totals_and_time(self):
        self.module("test_a", """
            import unittest
            class A(unittest.TestCase):
                def test_1(self): pass
                def test_2(self): pass
            class B(unittest.TestCase):
                def test_3(self): pass
                @unittest.skip("later")
                def test_4(self): pass
            """)
        r = self.run_runner("-j", "2")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRegex(self.last(r), r"^OK: Ran 4 tests of 4 listed in \d+\.\ds: failures=0 errors=0 skipped=1 ")
        self.assertIn("skipped=1", self.last(r))

    def test_a_class_that_leaves_a_patch_started_is_named_and_the_next_class_does_not_run_under_it(self):
        self.module("test_leak", """
            import os, unittest
            from unittest import mock
            class A(unittest.TestCase):
                def test_leaves_it(self): mock.patch.object(os, "getcwd", return_value="PATCHED").start()
            class B(unittest.TestCase):
                def test_sees_the_real_one(self): self.assertNotEqual(os.getcwd(), "PATCHED")
            class C(unittest.TestCase):
                def test_tidy(self):
                    p = mock.patch.object(os, "getcwd", return_value="PATCHED"); p.start(); self.addCleanup(p.stop)
            """)
        r = self.run_runner("-j", "1")   # one process: B runs after A in it
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("ERROR: test_leak.A (left patched)", r.stdout)
        self.assertIn("getcwd", r.stdout)
        self.assertNotIn("test_leak.B", r.stdout.split("ERROR: test_leak.A (left patched)")[1].split("FAILED:")[0])   # B passed
        self.assertNotIn("test_leak.C (left patched)", r.stdout)
        self.assertRegex(self.last(r), r"^FAILED: Ran 3 tests of 3 listed .* failures=0 errors=1 ")

    def test_a_failure_and_an_error_are_printed_in_full_and_the_status_is_not_zero(self):
        self.module("test_b", """
            import unittest
            class Bad(unittest.TestCase):
                def test_fail(self): self.assertEqual(1, 2, "ONE IS NOT TWO")
                def test_error(self): raise RuntimeError("EXPLODED HERE")
                def test_fine(self): pass
            """)
        r = self.run_runner()
        self.assertEqual(r.returncode, 1)
        self.assertIn("FAIL: test_b.Bad.test_fail", r.stdout)
        self.assertIn("ONE IS NOT TWO", r.stdout)
        self.assertIn("Traceback", r.stdout)
        self.assertIn("ERROR: test_b.Bad.test_error", r.stdout)
        self.assertIn("EXPLODED HERE", r.stdout)
        self.assertRegex(self.last(r), r"^FAILED: Ran 3 tests of 3 listed .* failures=1 errors=1 ")

    def test_an_error_in_set_up_class_is_reported_and_its_missing_tests_are_a_count_mismatch(self):
        self.module("test_c", """
            import unittest
            class Broken(unittest.TestCase):
                @classmethod
                def setUpClass(cls): raise OSError("NO DISK FOR THE FIXTURE")
                def test_x(self): pass
                def test_y(self): pass
            class Fine(unittest.TestCase):
                def test_z(self): pass
            """)
        r = self.run_runner()
        self.assertEqual(r.returncode, 1)
        self.assertIn("NO DISK FOR THE FIXTURE", r.stdout)
        self.assertIn("COUNT: test_c.Broken ran 0 tests, discovery listed 2", r.stdout)
        self.assertRegex(self.last(r), r"Ran 1 tests of 3 listed .* errors=1 .*count_mismatches=1")

    def test_an_unexpected_success_fails_the_run_and_an_expected_failure_does_not(self):
        self.module("test_d", """
            import unittest
            class X(unittest.TestCase):
                @unittest.expectedFailure
                def test_expected(self): self.fail("known")
                @unittest.expectedFailure
                def test_unexpected(self): pass
            """)
        r = self.run_runner()
        self.assertEqual(r.returncode, 1)
        self.assertIn("UNEXPECTED SUCCESS: test_d.X.test_unexpected", r.stdout)
        self.assertRegex(self.last(r), r"expected_failures=1 unexpected_successes=1")

    def test_a_worker_that_exits_is_reported_and_the_other_classes_still_run(self):
        self.module("test_e", """
            import os, unittest
            class Dies(unittest.TestCase):
                def test_exit(self):
                    print("LAST WORDS", flush=True)
                    os._exit(3)
            class Other(unittest.TestCase):
                def test_a(self): pass
                def test_b(self): pass
            class More(unittest.TestCase):
                def test_c(self): pass
            """)
        r = self.run_runner("-j", "1")   # one worker: the replacement must carry on with the queue
        self.assertEqual(r.returncode, 1)
        self.assertIn("WORKER LOST: test_e.Dies", r.stdout)
        self.assertIn("status 3", r.stdout)
        self.assertIn("LAST WORDS", r.stdout)
        self.assertRegex(self.last(r), r"Ran 3 tests of 4 listed .* workers_lost=1 \(hung 0\)")

    def test_a_class_that_hangs_is_killed_with_what_it_started(self):
        pids = self.dir / "pids"
        self.module("test_f", """
            import os, subprocess, sys, time, unittest
            class Hangs(unittest.TestCase):
                def test_hang(self):
                    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"])
                    open(os.path.join(os.environ["SF_OUT"], "pids"), "w").write(f"{os.getpid()} {child.pid}")
                    time.sleep(300)
            class Quick(unittest.TestCase):
                def test_q(self): pass
            """)
        began = time.monotonic()
        r = self.run_runner("-j", "2", "--timeout", "3")
        self.assertLess(time.monotonic() - began, 30)
        self.assertEqual(r.returncode, 1)
        self.assertIn("WORKER LOST: test_f.Hangs: timeout: test_f.Hangs ran longer than 3s", r.stdout)
        self.assertRegex(self.last(r), r"workers_lost=1 \(hung 1\)")
        for pid in map(int, pids.read_text().split()):
            for _ in range(50):
                if not alive(pid):
                    break
                time.sleep(0.1)
            self.assertFalse(alive(pid), f"process {pid} survived the kill of its worker")

    def test_a_class_that_discovery_lists_and_the_worker_cannot_find_fails_the_run(self):
        self.module("test_g", """
            import sys, unittest
            if "--worker" not in sys.argv:          # only the runner's own discovery sees this class
                class Vanishes(unittest.TestCase):
                    def test_one(self): pass
                    def test_two(self): pass
            class Stays(unittest.TestCase):
                def test_s(self): pass
            """)
        r = self.run_runner()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("test_g.Vanishes", r.stdout)
        self.assertRegex(self.last(r), r"^FAILED: Ran 2 tests of 3 listed .* errors=1 .* count_mismatches=1")

    def test_a_module_that_does_not_import_fails_a_whole_run(self):
        self.module("test_h", "import no_such_module_anywhere\n")
        self.module("test_i", "import unittest\nclass Ok(unittest.TestCase):\n    def test_o(self): pass\n")
        r = self.run_runner()
        self.assertEqual(r.returncode, 1)
        self.assertIn("IMPORT: test_h", r.stdout)
        self.assertRegex(self.last(r), r"^FAILED: .*import_errors=1")

    def test_names_choose_classes_and_an_unknown_name_is_a_usage_error(self):
        self.module("test_j", """
            import unittest
            class One(unittest.TestCase):
                def test_a(self): pass
            class Two(unittest.TestCase):
                def test_b(self): self.fail("not asked for")
            """)
        r = self.run_runner("One")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("Ran 1 tests of 1 listed", self.last(r))
        r = self.run_runner("test_j.One")
        self.assertEqual(r.returncode, 0)
        r = self.run_runner("Three")
        self.assertEqual(r.returncode, 2)
        self.assertIn("no test class matches: Three", r.stderr)

    def test_an_empty_directory_is_not_a_pass(self):
        self.assertEqual(self.run_runner().returncode, 2)


class Exclusive(Tmp):
    BODY = """
        import os, time, unittest
        LOG = os.path.join(os.environ["SF_OUT"], "spans.txt")
        def span(name):
            def go(self):
                start = time.time(); time.sleep(0.6); end = time.time()
                with open(LOG, "a") as f: f.write(f"{name} {os.getpid()} {start} {end}\\n")
            return go
        class Base(unittest.TestCase):
            def helper(self): return "real_docker_problem(" # a base class that carries the marker in its source
        class ByBase(Base):
            test_x = span("ByBase")
        class ByName(unittest.TestCase):
            # uses /tmp/sf-real-state
            test_x = span("ByName")
        class ByFlag(unittest.TestCase):
            parallel_unsafe = "a fixed port"
            test_x = span("ByFlag")
        class Free1(unittest.TestCase):
            test_x = span("Free1")
        class Free2(unittest.TestCase):
            test_x = span("Free2")
        class Free3(unittest.TestCase):
            test_x = span("Free3")
        """

    def test_marked_classes_run_first_one_after_another_in_one_worker_and_the_others_after_them_in_several(self):
        log = self.dir / "spans.txt"
        self.module("test_k", self.BODY)
        r = self.run_runner("-j", "4")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("3 of them run first, one after another and alone", r.stdout)
        spans = {n: (int(p), float(s), float(e)) for n, p, s, e in (ln.split() for ln in log.read_text().splitlines())}
        marked = sorted((spans[n] for n in ("ByBase", "ByName", "ByFlag")), key=lambda x: x[1])
        self.assertEqual(len({p for p, _, _ in marked}), 1, "the marked classes were not in one worker")
        for (_, _, end), (_, start, _) in zip(marked, marked[1:], strict=False):
            self.assertLessEqual(end, start, "two marked classes ran at the same time")
        free = [spans[n] for n in ("Free1", "Free2", "Free3")]
        for _, start, _ in free:   # the marked classes run alone: nothing else overlaps them, and the rest follows
            self.assertGreaterEqual(start, max(e for _, _, e in marked))
        self.assertGreater(len({p for p, _, _ in free}), 1, "the other classes did not run in more than one process")

    def test_what_makes_a_class_exclusive(self):
        d, _ = rp.discover(HERE)
        explicit = {"x.Y": "listed"}
        tests = {n: c for n, (c, _) in d.items()}
        self.assertIsNotNone(rp.exclusive_reason(tests["test_factory.ServicesReal"]))
        self.assertIsNotNone(rp.exclusive_reason(tests["test_factory.ReviewS1Real"]), "marked through its base class")
        self.assertIsNone(rp.exclusive_reason(tests["test_factory.HappyPath"]))
        fake = type("Y", (unittest.TestCase,), {"__module__": "x"})
        self.assertEqual(rp.exclusive_reason(fake, explicit), "listed")
        self.assertIsNone(rp.exclusive_reason(fake, {}))
        fake.parallel_unsafe = "because"
        self.assertEqual(rp.exclusive_reason(fake, {}), "because")

    def test_no_class_of_the_suite_uses_a_fixed_path_or_the_real_daemon_without_being_marked(self):
        """The guard for a class someone adds: any class whose source (or a base's) names the real Docker or a fixed `sf-` path under /tmp is
        exclusive, whatever it is called and wherever it is."""
        import inspect
        d, failed = rp.discover(HERE)
        self.assertEqual(failed, [])
        tokens = re.compile(r"real_docker_problem\(|sf-real-state|[\"'](?:/tmp|/var/tmp)/sf-")
        unmarked = []
        for name, (cls, _) in d.items():
            if name.startswith("test_run_parallel."):
                continue   # this file names the tokens
            mro = [b for b in cls.__mro__ if not b.__module__.startswith(("unittest", "builtins"))]
            if any(tokens.search(inspect.getsource(b)) for b in mro) and not rp.exclusive_reason(cls):
                unmarked.append(name)
        self.assertEqual(unmarked, [])
        self.assertGreaterEqual(sum(1 for c, _ in d.values() if rp.exclusive_reason(c)), 10, "the real-Docker classes were not recognised")


class Helpers(Tmp):
    def test_the_slowest_class_goes_first_and_a_class_never_timed_goes_before_all(self):
        self.assertEqual(rp.order(["a", "b", "c", "d"], {"a": 1.0, "c": 9.0, "d": 4.0}), ["b", "c", "d", "a"])

    def test_timings_survive_a_missing_or_broken_file_and_merge(self):
        self.assertEqual(rp.load_timings(self.timings), {})
        for junk in ("", "{", "[]", '{"classes": 3}', '{"classes": {"a": "x", "b": -1, "c": 2.5}}'):
            self.timings.write_text(junk)
            self.assertIn(rp.load_timings(self.timings), ({}, {"c": 2.5}), junk)
        self.timings.write_text("{")
        rp.save_timings({"a": 1.234}, self.timings)
        rp.save_timings({"b": 2.0}, self.timings)
        self.assertEqual(json.loads(self.timings.read_text())["classes"], {"a": 1.23, "b": 2.0})
        rp.save_timings({"x": 1.0}, self.dir / "f" / "t.json")   # a new directory is made
        (self.dir / "f2").write_text("a file")
        rp.save_timings({"x": 1.0}, self.dir / "f2" / "t.json")   # cannot be written: not fatal

    def test_the_default_number_of_workers_follows_the_free_memory_and_the_cpus(self):
        meminfo = self.dir / "meminfo"

        def workers(mb: int, cpus: int = 16) -> int:
            meminfo.write_text(f"MemTotal: 99999999 kB\nMemAvailable: {mb * 1024} kB\n")
            return rp.default_workers(meminfo, cpus)
        self.assertEqual(workers(14000), 4)
        self.assertEqual(workers(14000, cpus=2), 2)
        self.assertEqual(workers(rp.RESERVE_MB + 2 * rp.WORKER_MB + 10), 2)
        self.assertEqual(workers(10), 1)
        meminfo.write_text("garbage")
        self.assertEqual(rp.default_workers(meminfo, 16), 4)
        self.assertEqual(rp.default_workers(self.dir / "missing", 16), 4)

    def test_every_worker_has_a_temporary_directory_of_its_own(self):
        self.module("test_t", """
            import os, tempfile, unittest
            def out(name): return os.path.join(os.environ["SF_OUT"], name)
            class T1(unittest.TestCase):
                def test_t(self): open(out("tmp1"), "w").write(tempfile.gettempdir())
            class T2(unittest.TestCase):
                def test_t(self):
                    import time; time.sleep(0.5)
                    open(out("tmp2"), "w").write(tempfile.gettempdir())
            """)
        self.assertEqual(self.run_runner("-j", "2").returncode, 0)
        one, two = (self.dir / "tmp1").read_text(), (self.dir / "tmp2").read_text()
        self.assertNotEqual(one, two)
        self.assertFalse(Path(one).exists(), "a worker's temporary directory was left behind")


class Interrupt(Tmp):
    def test_ctrl_c_kills_the_workers_and_what_their_tests_started(self):
        pids = self.dir / "pids"
        self.module("test_z", """
            import os, subprocess, sys, time, unittest
            class Long(unittest.TestCase):
                def test_long(self):
                    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"])
                    open(os.path.join(os.environ["SF_OUT"], "pids"), "w").write(f"{os.getpid()} {child.pid}")
                    time.sleep(300)
            """)
        p = subprocess.Popen([sys.executable, "-B", str(RUNNER), "--start-dir", str(self.suite), "--timings", str(self.timings)],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={**os.environ, "SF_OUT": str(self.dir)})
        self.addCleanup(lambda: p.poll() is None and p.kill())
        for _ in range(300):
            if pids.exists() and len(pids.read_text().split()) == 2:
                break
            time.sleep(0.1)
        else:
            self.fail("the test never started")
        worker, child = map(int, pids.read_text().split())
        p.send_signal(signal.SIGINT)
        _, err = p.communicate(timeout=30)
        self.assertEqual(p.returncode, 130, err)
        self.assertIn("interrupted", err)
        for pid in (worker, child):
            for _ in range(50):
                if not alive(pid):
                    break
                time.sleep(0.1)
            self.assertFalse(alive(pid), f"process {pid} was left running")


if __name__ == "__main__":
    unittest.main()
