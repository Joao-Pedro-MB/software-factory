"""Hardening of the subprocess runners: a kill that finds the child gone, a drain that cannot wait for ever, output that cannot fill memory,
and a session's login directory that is always cleared. Real small subprocesses with short timeouts."""
import io
import json
import os
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from factory import benchchange, egress, gate, gates, holdout, llm, procio, toolbox
from factory import sandbox as sb
from factory.sandbox import Policy

# a child that leaves a grandchild, in a session of its own, holding the output pipe: no kill of the child's group reaches it
HOLDER = ("import os, subprocess, sys, time\n"
          "p = subprocess.Popen(['sleep', '30'], start_new_session=True)\n"
          "open(sys.argv[1], 'w').write(str(p.pid))\n"
          "print('started', flush=True)\n")


# the same, in the group of the command (what a command that starts a daemon of its own leaves behind): the group's kill reaches it
GROUP_HOLDER = ("import subprocess, sys\n"
                "p = subprocess.Popen(['sleep', '30'])\n"
                "open(sys.argv[1], 'w').write(str(p.pid))\n"
                "print('started', flush=True)\n")


def alive(pid: int) -> bool:
    """Whether the process is running (a zombie, killed and not yet reaped by whoever adopted it, is not)."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


def gone(pid: int, within: float = 3.0) -> bool:
    end = time.monotonic() + within
    while time.monotonic() < end:
        if not alive(pid):
            return True
        time.sleep(0.05)
    return not alive(pid)


def reap(path: Path) -> None:
    try:
        os.kill(int(path.read_text()), signal.SIGKILL)
    except (OSError, ValueError):
        pass


class Tmp(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.d = Path(self._tmp.name)
        self.pidfile = self.d / "holder.pid"
        self.addCleanup(reap, self.pidfile)

    def holder(self, tail: str) -> str:
        return f"{sys.executable} -c \"{HOLDER}{tail}\" {self.pidfile}"


def timeout_once(real=procio.pump):
    """A `pump` whose first call says the time ran out, though the child has already exited (the race a kill can lose)."""
    calls = []

    def pump(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            try:
                a[0].wait(timeout=3)   # the child has finished and been reaped by now: its group is gone (one that waits for input is not)
            except subprocess.TimeoutExpired:
                pass
            raise subprocess.TimeoutExpired("x", 1)
        return real(*a, **k)
    return pump


class TheGateOutput(unittest.TestCase):
    def test_under_the_cap_the_text_is_what_was_printed(self):
        s = gate.Output()
        for piece in (b"a\r\nb\rc", b"\nd\xe2\x82", b"\xac end"):
            s(piece)
        self.assertEqual(s.text(), "a\nb\nc\nd€ end")
        self.assertEqual(s.text(), "a\nb\nc\nd€ end")   # twice is the same

    def test_over_the_cap_it_keeps_the_start_and_the_end_by_whole_lines_and_says_so(self):
        with mock.patch.object(gate, "OUTPUT_HEAD", 100), mock.patch.object(gate, "OUTPUT_TAIL", 100):
            s = gate.Output()
            for i in range(1000):
                s(f"line {i:04d}\n".encode())
            t = s.text()
        self.assertLess(len(t), 400)
        self.assertTrue(t.startswith("line 0000\n"))
        self.assertTrue(t.endswith("line 0999\n"))
        self.assertIn("[factory] output cut: ", t)
        self.assertTrue(all(l.startswith("line ") or l.startswith("[factory] output cut") for l in t.splitlines()))   # no half line

    def test_the_id_line_survives_a_cut_wherever_it_was_printed_and_is_not_doubled(self):
        ids = "FACTORY-TEST-IDS v1 " + "Z" * 500
        with mock.patch.object(gate, "OUTPUT_HEAD", 100), mock.patch.object(gate, "OUTPUT_TAIL", 100):
            s = gate.Output()
            for i in range(200):
                s(f"line {i:04d}\n".encode())
                if i == 100:
                    s(ids[:30].encode())   # arrives in pieces
                    s((ids[30:] + "\n").encode())
            t = s.text()
        self.assertEqual(t.count("FACTORY-TEST-IDS"), 1)
        self.assertIn(ids + "\n", t)
        self.assertIn("output cut", t)
        s = gate.Output()   # one that is in the tail is not repeated
        s(b"x\n" * 10 + ids.encode() + b"\n")
        self.assertEqual(s.text().count("FACTORY-TEST-IDS"), 1)

    def test_the_parsers_still_read_what_a_cut_output_holds(self):
        with mock.patch.object(gate, "OUTPUT_HEAD", 200), mock.patch.object(gate, "OUTPUT_TAIL", 300):
            s = gate.Output()
            for i in range(2000):
                s(f"noise {i}\n".encode())
            s(b"Ran 2000 tests in 1.0s\n\nOK\n")
            t = s.text()
        self.assertIsNotNone(gate.count_tests(t, None))
        self.assertEqual(gate.count_tests(t, None), 2000)


class TheGateRunner(Tmp):
    def run_cmd(self, cmd, timeout=10):
        return gate._run_cmd(cmd, self.d, timeout, None, {})

    def test_a_child_that_has_exited_before_the_kill_is_still_a_timeout(self):
        with mock.patch.object(procio, "pump", timeout_once()):
            code, out = self.run_cmd("echo hi", 7)
        self.assertEqual(code, 124)
        self.assertIn("hi", out)
        self.assertTrue(out.endswith("\n[factory] test command timed out after 7s"))

    def test_a_process_outside_the_group_that_holds_the_pipe_cannot_stall_a_timeout(self):
        t = time.monotonic()
        code, out = self.run_cmd(self.holder("time.sleep(30)"), 1)
        self.assertLess(time.monotonic() - t, 10)
        self.assertEqual(code, 124)
        self.assertIn("started", out)
        self.assertIn("timed out after 1s", out)

    def test_nor_one_that_holds_the_pipe_after_the_command_has_exited(self):
        t = time.monotonic()
        code, out = self.run_cmd(self.holder("sys.exit(3)"), 20)
        self.assertLess(time.monotonic() - t, 10)
        self.assertEqual((code, out.strip()), (3, "started"))

    def test_a_holder_in_the_group_of_the_command_is_killed_when_the_command_has_exited(self):
        cmd = f"{sys.executable} -c \"{GROUP_HOLDER}import sys; sys.exit(3)\" {self.pidfile}"
        t = time.monotonic()
        code, out = self.run_cmd(cmd, 20)
        self.assertLess(time.monotonic() - t, 10)
        self.assertEqual((code, out.strip()), (3, "started"))   # its own status, and what it printed
        self.assertTrue(gone(int(self.pidfile.read_text())), "the background process outlived the command")

    def test_a_background_job_that_holds_the_pipe_does_not_write_into_the_tree_after_the_gate_returned(self):
        marker = self.d / "marker"
        t = time.monotonic()
        code, out = self.run_cmd(f"echo a; (sleep 3; touch {marker}; echo late) & echo b; exit 0", 30)
        self.assertEqual((code, out), (0, "a\nb\n"))
        self.assertLess(time.monotonic() - t, 2.9)
        time.sleep(1.5)   # past the second at which it would have written
        self.assertFalse(marker.exists())

    def test_a_quiet_background_job_is_killed_at_once_and_the_status_is_the_commands(self):
        marker = self.d / "marker"
        code, out = self.run_cmd(f"(exec >/dev/null 2>&1 </dev/null; sleep 1; touch {marker}) & echo done; exit 7", 30)
        self.assertEqual((code, out.strip()), (7, "done"))
        time.sleep(1.6)
        self.assertFalse(marker.exists())

    def test_output_written_within_the_grace_after_the_command_exits_is_still_read(self):
        code, out = self.run_cmd("(sleep 0.5; echo late) & echo first; exit 0", 30)
        self.assertEqual((code, out), (0, "first\nlate\n"))

    def test_kill_group_is_harmless_when_the_group_is_gone_and_keeps_the_exit_status(self):
        proc = subprocess.Popen(["sh", "-c", "exit 5"], start_new_session=True, stdout=subprocess.PIPE)
        proc.wait()
        procio.kill_group(proc)
        procio.kill_group(proc)
        self.assertEqual(proc.returncode, 5)

    def test_a_runaway_output_is_capped_and_its_end_is_kept(self):
        with mock.patch.object(gate, "OUTPUT_HEAD", 100_000), mock.patch.object(gate, "OUTPUT_TAIL", 100_000):
            code, out = self.run_cmd(f"{sys.executable} -c \"print('x' * 99); [print('y' * 99) for _ in range(300000)]; print('Ran 3 tests')\"", 30)
        self.assertEqual(code, 0)
        self.assertLess(len(out), 400_000)
        self.assertTrue(out.startswith("x" * 99 + "\n"))
        self.assertTrue(out.endswith("Ran 3 tests\n"))
        self.assertIn("output cut", out)

    def test_the_wrapper_retry_and_the_interrupt_are_as_they_were(self):
        sandbox = Policy(None, (), (), (), True)
        calls = []

        def retry(code, out, argv=None):
            calls.append(code)
            return len(calls) == 1
        with mock.patch.object(gate, "wrap", return_value=["sh", "-c", "echo ran"]), mock.patch.object(gate.sb, "preexec", return_value=None), \
                mock.patch.object(gate.sb, "env", side_effect=lambda p, e: e), mock.patch.object(gate.sb, "wrapper_failed", side_effect=retry), \
                mock.patch.object(gate.sb, "wrapper_try", return_value=True), mock.patch.object(gate.sb, "retry_argv", side_effect=lambda argv, *a: argv), \
                mock.patch.object(gate.sb, "wrapper_unknown"):
            code, out = gate._run_cmd("x", self.d, 10, sandbox, {})
        self.assertEqual((len(calls), code, out.strip()), (2, 0, "ran"))
        with mock.patch.object(procio, "pump", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.run_cmd("sleep 30")


class TheOtherRunners(Tmp):
    def test_llm_run_with_a_child_that_has_exited_before_the_kill_logs_the_timeout(self):
        log = self.d / "log.json"
        real = llm._talk
        calls = []

        def talk(*a, **k):
            calls.append(1)
            if len(calls) == 1:
                a[0].wait()   # reaped: its group is gone
                raise subprocess.TimeoutExpired("x", 1)
            return real(*a, **k)
        with mock.patch.object(llm, "_talk", talk):
            r = llm._run(["sh", "-c", "echo hi"], "p", cwd=self.d, timeout=4, log_path=log, sandbox=None, env=None, budget=1.0)
        self.assertFalse(r.ok)
        self.assertEqual(r.error, "timed out after 4s")
        self.assertTrue(log.read_text().startswith("TIMEOUT after 4s"))

    def test_llm_run_does_not_wait_for_ever_on_a_holder_of_the_stream(self):
        t = time.monotonic()
        r = llm._run(["sh", "-c", self.holder("time.sleep(30)")], "p", cwd=self.d, timeout=1, log_path=self.d / "l.json", sandbox=None, env=None, budget=1.0)
        self.assertLess(time.monotonic() - t, 10)
        self.assertEqual(r.error, "timed out after 1s")

    def test_toolbox_host_with_a_child_that_has_exited_before_the_kill(self):
        with mock.patch.object(procio, "pump", timeout_once()):
            code, out = toolbox._host("echo hi", 3, self.d)
        self.assertEqual(code, 124)
        self.assertEqual(out, "hi\n\n[factory] timed out after 3s")

    def test_toolbox_host_kills_what_the_command_left_running_and_keeps_its_status(self):
        marker = self.d / "marker"
        code, out = toolbox._host(f"(exec >/dev/null 2>&1 </dev/null; sleep 1; touch {marker}) & echo done; exit 7", 30, self.d)
        self.assertEqual((code, out.strip()), (7, "done"))
        cmd = f"{sys.executable} -c \"{GROUP_HOLDER}\" {self.pidfile}"
        code, out = toolbox._host(cmd, 30, self.d)
        self.assertEqual((code, out.strip()), (0, "started"))
        self.assertTrue(gone(int(self.pidfile.read_text())), "the background process outlived the command")
        time.sleep(1.6)
        self.assertFalse(marker.exists())

    def test_toolbox_host_cannot_be_stalled_by_a_holder_of_the_pipe_and_caps_its_output(self):
        t = time.monotonic()
        code, out = toolbox._host(self.holder("time.sleep(30)"), 1, self.d)
        self.assertLess(time.monotonic() - t, 10)
        self.assertEqual(code, 124)
        with mock.patch.object(gate, "OUTPUT_HEAD", 50_000), mock.patch.object(gate, "OUTPUT_TAIL", 50_000):
            code, out = toolbox._host(f"{sys.executable} -c \"[print('y' * 99) for _ in range(200000)]; print('done')\"", 30, self.d)
        self.assertEqual(code, 0)
        self.assertLess(len(out), 200_000)
        self.assertTrue(out.endswith("done\n"))

    def archive(self) -> bytes:
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            info = tarfile.TarInfo("app.py")
            info.size = 2
            tar.addfile(info, io.BytesIO(b"x\n"))
        return buf.getvalue()

    def test_run_checker_with_a_holder_of_the_pipe_times_out_at_once(self):
        src = (HOLDER.replace("sys.argv[1]", repr(str(self.pidfile))) + "time.sleep(30)\n").encode()
        t = time.monotonic()
        self.assertEqual(benchchange.run_checker("c.py", src, self.archive(), self.d, 1), "timeout")
        self.assertLess(time.monotonic() - t, 10)

    def test_run_checker_with_an_exited_child_at_the_timeout_and_a_runaway_output(self):
        src = b"import json\nprint(json.dumps({'keep': [1, 1], 'new': [0, 1]}))\n"
        with mock.patch.object(procio, "pump", timeout_once()):
            self.assertEqual(benchchange.run_checker("c.py", src, self.archive(), self.d, 5), "timeout")
        big = b"import json\nfor _ in range(30000): print('z' * 200)\nprint(json.dumps({'keep': [1, 1], 'new': [0, 1]}))\n"
        self.assertEqual(benchchange.run_checker("c.py", big, self.archive(), self.d, 30), {"keep": [1, 1], "new": [0, 1]})

    def test_notify_does_not_wait_for_ever_on_a_child_that_cannot_be_reaped(self):
        class Stuck:
            pid = 99999999
            returncode = None

            def wait(self, timeout=None):
                raise subprocess.TimeoutExpired("x", timeout)

            def kill(self):
                pass
        events, logs = [], []
        ctx = types.SimpleNamespace(cfg={"gates": {"notify_cmd": ["x"]}}, event=lambda name, **k: events.append((name, k)), log=logs.append)
        with mock.patch.object(gates.subprocess, "Popen", return_value=Stuck()):
            gates.notify(ctx, "shipped", {"slug": "app"})
        self.assertEqual(events, [("notify", {"event": "shipped", "ok": False, "reason": "timeout"})])


class TheHoldoutExec(unittest.TestCase):
    def test_a_trailing_partial_sequence_is_shown_not_lost_and_text_twice_is_safe(self):
        c = holdout._Capped()
        c(b"ab\xe2\x82")
        self.assertEqual(c.text(), "ab\\xe2\\x82")
        self.assertEqual(c.text(), "ab\\xe2\\x82")
        c = holdout._Capped()
        c(b"ab\xe2")
        c(b"\x82\xac")
        self.assertEqual((c.text(), c.text()), ("ab€", "ab€"))

    def test_the_flush_respects_the_cap(self):
        with mock.patch.object(holdout, "CAP", 3):
            c = holdout._Capped()
            c(b"abc\xe2")
            self.assertEqual(c.text(), "abc")

    def test_a_kill_that_is_refused_still_ends_a_timed_out_command(self):
        def refused(pid, sig):
            raise PermissionError(1, "no")
        with tempfile.TemporaryDirectory() as d, mock.patch.object(os, "killpg", refused):
            t = time.monotonic()
            code, out, err, timed_out = holdout._exec("echo out; exec sleep 30", "", Path(d), dict(os.environ), 1)
        self.assertLess(time.monotonic() - t, 10)
        self.assertTrue(timed_out)
        self.assertEqual(out.strip(), "out")

    def test_the_copies_of_the_pipes_are_closed_when_the_wait_is_interrupted_or_the_kill_is(self):
        def fds():
            return sorted(os.listdir("/proc/self/fd"))

        def run_and_look(cmd):
            """The descriptors while the exception is still being handled (its traceback holds the frame of `_exec`: a copy it left open is open now)."""
            try:
                holdout._exec(cmd, "", Path(d), dict(os.environ), 5)
            except KeyboardInterrupt:
                return fds()
            self.fail("not interrupted")
        with tempfile.TemporaryDirectory() as d:
            holdout._exec("echo hi", "", Path(d), dict(os.environ), 5)   # (one run first: whatever a first call opens for good is not a leak)
            before = fds()
            with mock.patch.object(procio, "pump", side_effect=KeyboardInterrupt):
                self.assertEqual(run_and_look("sleep 30"), before)
            real = procio.kill_group

            def interrupted(proc, *a, **k):
                real(proc)
                raise KeyboardInterrupt
            with mock.patch.object(procio, "kill_group", interrupted):
                self.assertEqual(run_and_look("echo hi"), before)
            self.assertEqual(holdout._exec("echo ok", "", Path(d), dict(os.environ), 5)[:2], (0, "ok\n"))
            self.assertEqual(fds(), before)

    def test_a_command_that_has_exited_before_the_kill_and_a_holder_of_the_pipes(self):
        with tempfile.TemporaryDirectory() as d:
            pid = Path(d) / "p"
            cmd = f"{sys.executable} -c \"{HOLDER}\" {pid}"
            t = time.monotonic()
            try:
                code, out, err, timed_out = holdout._exec(cmd, "", Path(d), dict(os.environ), 20)
            finally:
                reap(pid)
        self.assertLess(time.monotonic() - t, 10)
        self.assertEqual((code, out.strip(), timed_out), (0, "started", False))


class TheSessionHome(unittest.TestCase):
    def run_it(self, run, stop, report=None):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        proxy = mock.Mock()
        proxy.stop.side_effect = stop
        if report is not None:
            proxy.report.side_effect = report if isinstance(report, Exception) else None
            proxy.report.return_value = None if isinstance(report, Exception) else report
        pol = Policy(d / "home", (), (), (), True, egress=("api.anthropic.com:443",))
        with mock.patch.object(sb, "prepare_session_home", return_value=d / "cfg"), mock.patch.object(sb, "clear_session_home") as clear, \
                mock.patch.object(llm.egress, "begin", return_value=(proxy, pol, ["claude"])), mock.patch.object(llm, "_run", side_effect=run):
            try:
                res = llm.claude_runner("hi", model="m", schema=None, tools=[], allowed=[], cwd=d, timeout=5, budget=1.0, log_path=d / "001-x.json", sandbox=pol)
                err = None
            except BaseException as e:
                res, err = None, e
        return res, err, clear, d

    def test_a_proxy_that_fails_to_stop_still_clears_the_login_directory_and_keeps_the_result(self):
        ok = llm.LLMResult(ok=True, cost_usd=0.5)
        res, err, clear, d = self.run_it(lambda *a, **k: ok, RuntimeError("boom"))
        self.assertIsNone(err)
        self.assertIs(res, ok)
        clear.assert_called_once_with(d / "cfg")
        self.assertIn("did not stop cleanly", (d / "001-x-cleanup.txt").read_text())

    def test_a_proxy_that_fails_to_stop_still_reports_what_it_refused(self):
        refused = egress.Report({"refused": [{"host": "evil.example", "port": 443, "count": 3}], "tunnels": 1})
        ok = llm.LLMResult(ok=True, cost_usd=0.5)
        res, err, clear, d = self.run_it(lambda *a, **k: ok, RuntimeError("boom"), refused)
        self.assertIsNone(err)
        self.assertIs(res.egress, refused)   # the event and the report are made from it
        self.assertEqual(json.loads((d / "001-x-egress.json").read_text())["refused"], [{"host": "evil.example", "port": 443, "count": 3}])
        self.assertIn("did not stop cleanly", (d / "001-x-cleanup.txt").read_text())
        clear.assert_called_once()

    def test_a_proxy_that_can_neither_stop_nor_report_costs_the_session_nothing(self):
        ok = llm.LLMResult(ok=True, cost_usd=0.5)
        res, err, clear, d = self.run_it(lambda *a, **k: ok, RuntimeError("boom"), OSError("no log"))
        self.assertIsNone(err)
        self.assertIs(res, ok)
        self.assertIsNone(res.egress)
        self.assertFalse((d / "001-x-egress.json").exists())
        clear.assert_called_once()

    def test_a_session_that_raises_clears_it_and_its_error_is_not_masked_by_the_proxy(self):
        def run(*a, **k):
            raise KeyboardInterrupt
        res, err, clear, d = self.run_it(run, RuntimeError("boom"))
        self.assertIsInstance(err, KeyboardInterrupt)
        clear.assert_called_once()

    def test_the_normal_path_stops_the_proxy_and_clears_once(self):
        seen = mock.Mock(refused=[])
        ok = llm.LLMResult(ok=True, cost_usd=0.5)
        res, err, clear, d = self.run_it(lambda *a, **k: ok, [seen])
        self.assertIsNone(err)
        self.assertIs(res.egress, seen)
        clear.assert_called_once()
        self.assertFalse((d / "001-x-cleanup.txt").exists())


if __name__ == "__main__":
    unittest.main()
