"""The run lock is the kernel's (`cli.Lock`, `safefs.open_regular`) and the login renewal is made by one process at a time (`loginwait.renewing`)."""
from __future__ import annotations

import errno
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import test_loginwait as tl
from factory import cli, llm, loginwait, safefs

REPO = Path(__file__).resolve().parent.parent
HOLD = ("import sys, time\nfrom pathlib import Path\nfrom factory import cli\n"
        "ws = Path(sys.argv[1])\nl = cli.Lock(ws / '.factory', ws)\nl.__enter__()\nprint('held', flush=True)\ntime.sleep(60)\n")


class Dirs(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = Path(d.name)
        self.ws = self.tmp / "ws"
        self.ws.mkdir()
        self.run_dir = self.ws / ".factory"
        self.lock = self.run_dir / "lock"


class RunLock(Dirs):
    def test_a_second_lock_on_the_same_run_dir_is_refused_with_the_holders_pid(self):
        with cli.Lock(self.run_dir, self.ws):
            with self.assertRaises(SystemExit) as cm:
                cli.Lock(self.run_dir, self.ws).__enter__()
            self.assertEqual(cm.exception.code, f"another factory run (pid {os.getpid()}) is working on {self.ws}")
        with cli.Lock(self.run_dir, self.ws):   # released on exit
            pass
        self.assertFalse(self.lock.exists())

    def test_a_killed_holder_in_another_process_frees_the_lock_at_once(self):
        p = subprocess.Popen([sys.executable, "-c", HOLD, str(self.ws)], stdout=subprocess.PIPE, text=True, cwd=REPO, env={**os.environ, "PYTHONPATH": str(REPO)})
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.assertEqual(p.stdout.readline().strip(), "held")
        with self.assertRaises(SystemExit) as cm:
            cli.Lock(self.run_dir, self.ws).__enter__()
        self.assertIn(f"(pid {p.pid})", cm.exception.code)
        p.send_signal(signal.SIGKILL)
        p.wait()
        self.assertTrue(self.lock.exists())   # a killed run leaves the file: it no longer means anything
        with cli.Lock(self.run_dir, self.ws):
            self.assertEqual(self.lock.read_text(), str(os.getpid()))

    def test_a_pid_in_the_file_that_is_alive_but_holds_no_lock_does_not_block(self):
        self.run_dir.mkdir()
        for pid in (os.getppid(), 1):
            self.lock.write_text(str(pid))
            with cli.Lock(self.run_dir, self.ws):
                self.assertEqual(self.lock.read_text(), str(os.getpid()))

    def test_a_garbage_file_is_no_lock_and_is_not_taken_for_a_pid(self):
        self.run_dir.mkdir()
        self.lock.write_bytes(b"\xff\xfe not a pid \x00" * 100)
        with cli.Lock(self.run_dir, self.ws):
            with self.assertRaises(SystemExit) as cm:
                cli.Lock(self.run_dir, self.ws).__enter__()
            self.assertIn(f"(pid {os.getpid()})", cm.exception.code)

    def test_a_refusal_whose_file_holds_no_pid_says_unknown(self):
        self.run_dir.mkdir()
        fd = safefs.open_regular(self.ws, ".factory/lock")
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.addCleanup(os.close, fd)
        with self.assertRaises(SystemExit) as cm:
            cli.Lock(self.run_dir, self.ws).__enter__()
        self.assertEqual(cm.exception.code, f"another factory run (pid unknown) is working on {self.ws}")

    def test_a_lock_path_that_is_a_link_out_of_the_root_is_not_followed(self):
        outside = self.tmp / "outside.txt"
        outside.write_text("precious")
        self.run_dir.mkdir()
        self.lock.symlink_to(outside)
        with cli.Lock(self.run_dir, self.ws):
            self.assertFalse(self.lock.is_symlink())
        self.assertEqual(outside.read_text(), "precious")

    def test_a_state_directory_that_is_a_link_out_of_the_root_is_not_followed(self):
        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        self.run_dir.symlink_to(elsewhere)
        with self.assertRaises(OSError):
            cli.Lock(self.run_dir, self.ws).__enter__()
        self.assertEqual(os.listdir(elsewhere), [])

    def test_a_waiter_that_locked_a_file_that_was_removed_does_not_count_as_holding_the_lock(self):
        import fcntl
        self.run_dir.mkdir()
        fd = safefs.open_regular(self.ws, ".factory/lock")
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.assertTrue(safefs.names_fd(self.ws, ".factory/lock", fd))
        self.lock.unlink()
        self.assertFalse(safefs.names_fd(self.ws, ".factory/lock", fd))
        self.lock.write_text("")   # a new file at the path is another inode
        self.assertFalse(safefs.names_fd(self.ws, ".factory/lock", fd))

    def test_the_descriptor_is_not_inherited_by_a_child_process(self):
        lock = cli.Lock(self.run_dir, self.ws)
        with lock:
            self.assertIs(os.get_inheritable(lock.fd), False)
            # close_fds=False: the child gets every descriptor that is inheritable (with the default it gets none, whatever the flag says)
            out = subprocess.run(["sh", "-c", "ls -l /proc/self/fd | grep -c 'factory/lock' || true"], capture_output=True, text=True, close_fds=False).stdout.split()
            self.assertEqual(out[-1], "0")
            os.set_inheritable(lock.fd, True)   # ... and the same check does see a descriptor that is inheritable
            out = subprocess.run(["sh", "-c", "ls -l /proc/self/fd | grep -c 'factory/lock' || true"], capture_output=True, text=True, close_fds=False).stdout.split()
            self.assertEqual(out[-1], "1")

    def test_a_filesystem_without_locks_refuses_the_run_and_says_so(self):
        for number in (errno.ENOLCK, errno.EOPNOTSUPP, errno.EINVAL, errno.EIO):
            with self.subTest(errno=errno.errorcode[number]), mock.patch.object(cli.fcntl, "flock", side_effect=OSError(number, os.strerror(number))):
                with self.assertRaises(SystemExit) as cm:
                    cli.Lock(self.run_dir, self.ws).__enter__()
                self.assertIn(str(self.lock), cm.exception.code)
                self.assertIn(os.strerror(number), cm.exception.code)
                self.assertIn("does not support file locks", cm.exception.code)
                self.assertNotIn("another factory run", cm.exception.code)   # not "held"

    def test_only_a_busy_lock_is_a_held_one(self):
        for number in (errno.EWOULDBLOCK, errno.EAGAIN):
            with mock.patch.object(cli.fcntl, "flock", side_effect=OSError(number, "busy")):
                with self.assertRaises(SystemExit) as cm:
                    cli.Lock(self.run_dir, self.ws).__enter__()
            self.assertEqual(cm.exception.code, f"another factory run (pid unknown) is working on {self.ws}")

    def test_a_refused_lock_leaves_no_descriptor_open(self):
        def fds():
            return sorted(os.listdir("/proc/self/fd"))
        with cli.Lock(self.run_dir, self.ws):   # (one entry first: what that opens for good is not a leak)
            pass
        before = fds()
        with mock.patch.object(cli.fcntl, "flock", side_effect=OSError(errno.ENOLCK, "no locks")), self.assertRaises(SystemExit):
            cli.Lock(self.run_dir, self.ws).__enter__()
        self.assertEqual(fds(), before)

    def test_a_lock_file_replaced_by_something_that_is_not_a_file_is_tried_again_then_refused_in_a_line(self):
        for error in (safefs.NotRegular("not a regular file"), IsADirectoryError(21, "Is a directory"), PermissionError(13, "denied")):
            with self.subTest(error=type(error).__name__), mock.patch.object(safefs, "open_regular", side_effect=error) as opened:
                with self.assertRaises(SystemExit) as cm:
                    cli.Lock(self.run_dir, self.ws).__enter__()
                self.assertEqual(opened.call_count, cli.Lock.TRIES)
                self.assertIn(str(self.lock), cm.exception.code)
                self.assertIn(type(error).__name__, cm.exception.code)
                self.assertNotIn("\n", cm.exception.code)

    def test_a_lock_file_that_cannot_be_opened_the_first_times_is_taken_when_it_can(self):
        real = safefs.open_regular
        calls = []

        def flaky(root, rel):
            calls.append(1)
            if len(calls) < 4:
                raise safefs.NotRegular("planted")
            return real(root, rel)
        with mock.patch.object(safefs, "open_regular", flaky), cli.Lock(self.run_dir, self.ws):
            self.assertEqual(len(calls), 4)

    def test_a_path_that_does_not_name_the_file_the_first_times_is_tried_again(self):
        with mock.patch.object(safefs, "names_fd", side_effect=[False] * 3 + [True, True]) as names:   # (the last for the exit's own look)
            with cli.Lock(self.run_dir, self.ws):
                self.assertEqual(names.call_count, 4)

    def test_a_path_that_never_names_the_file_is_refused_after_the_tries_in_a_line(self):
        with mock.patch.object(safefs, "names_fd", return_value=False) as names:
            with self.assertRaises(SystemExit) as cm:
                cli.Lock(self.run_dir, self.ws).__enter__()
        self.assertEqual(names.call_count, cli.Lock.TRIES)
        self.assertIn("kept changing", cm.exception.code)
        self.assertIn(str(self.lock), cm.exception.code)
        self.assertNotIn("\n", cm.exception.code)


class OpenRegular(Dirs):
    def test_refuses_a_link_to_a_directory_parent_and_replaces_a_fifo(self):
        self.ws.joinpath("d").symlink_to(self.tmp)
        with self.assertRaises(safefs.Unsafe):
            safefs.open_regular(self.ws, "d/x")
        os.mkfifo(self.ws / "f")
        fd = safefs.open_regular(self.ws, "f")
        os.close(fd)
        self.assertTrue((self.ws / "f").is_file())


class RenewalLock(unittest.TestCase):
    def test_two_processes_that_find_the_login_short_renew_it_once(self):
        w = tl.World(self)
        w.sleep = lambda secs: None   # no clock moves: the threads race on the shared fake login only
        ready = threading.Barrier(2)
        calls, errs = [], []

        def slow_renew(model):
            calls.append(model)
            time.sleep(0.3)
            w.write(8 * 3600)
            return 0.01, "ok"
        w.ctx.renew_login = lambda model: slow_renew(model)

        def go():
            try:
                ready.wait(5)
                loginwait.settle(w.ctx, {}, "a", limit=tl.WITHIN)
            except BaseException as e:   # noqa: BLE001
                errs.append(e)
        ts = [threading.Thread(target=go) for _ in range(2)]
        [t.start() for t in ts]
        [t.join(10) for t in ts]
        self.assertEqual(errs, [])
        self.assertEqual(len(calls), 1)
        self.assertTrue((Path(w.dir.name) / "state" / loginwait.LOCK_NAME).exists())   # the lock is under the configured state directory

    def test_a_lock_that_cannot_be_had_in_time_is_a_renewal_that_did_not_work_and_no_call_is_made(self):
        w = tl.World(self)
        w.ctx.cfg["sandbox"]["state_dir"] = str(Path(w.dir.name) / "state")
        with loginwait.renewing(w.ctx.cfg) as first:
            self.assertTrue(first)
            with mock.patch.object(loginwait, "LOCK_WAIT_S", 0.2), mock.patch.object(loginwait, "LOCK_POLL_S", 0.05):
                with loginwait.renewing(w.ctx.cfg, wait_s=0.2) as second:
                    self.assertFalse(second)
                w.ctx.renew_login = lambda model: self.fail("a second renewal was made")
                state: dict = {}
                bad = loginwait.settle(w.ctx, state, "a", limit=tl.WITHIN)
        self.assertIn("still short", bad)
        self.assertIn("another factory process was renewing", bad)

    def settle_while_another_renews(self, w, login_good_by_then: bool):
        """`settle` while another process holds the renewal lock for longer than the wait; the login is good (the other one finished) or still short when the wait ends."""
        real_sleep = time.sleep

        def sleep(secs):
            if login_good_by_then:
                w.write(8 * 3600)   # the other process has just renewed it
            real_sleep(min(secs, 0.01))
        w.ctx.renew_login = lambda model: self.fail("a renewal was made by a process that did not have the lock")
        with loginwait.renewing(w.ctx.cfg) as first:
            self.assertTrue(first)
            with mock.patch.object(loginwait, "LOCK_WAIT_S", 0.1), mock.patch.object(loginwait, "LOCK_POLL_S", 0.02), mock.patch.object(loginwait.time, "sleep", sleep):
                state: dict = {}
                return loginwait.settle(w.ctx, state, "a", limit=tl.WITHIN), state

    def test_a_login_found_good_after_the_lock_wait_timed_out_is_renewed_elsewhere_not_by_this_process(self):
        w = tl.World(self)
        bad, state = self.settle_while_another_renews(w, True)
        self.assertIsNone(bad)   # the login is read again once the wait is over: good, so the run goes on
        events = dict(w.events)
        self.assertIs(events["login_renewed"]["renewed"], False)
        self.assertIs(events["login_renewed"]["ok"], True)
        self.assertEqual(events["login_renewed"]["cost_usd"], 0)
        self.assertTrue(any("good again (renewed elsewhere)" in m for m in w.logs), w.logs)
        self.assertFalse(any(m.endswith("is renewed; going on") for m in w.logs), w.logs)
        self.assertNotIn("cost_usd", state)

    def test_a_login_still_short_after_the_lock_wait_fails_as_a_renewal_that_did_not_help(self):
        w = tl.World(self)
        bad, state = self.settle_while_another_renews(w, False)
        self.assertIn("still short", bad)
        self.assertIn("another factory process was renewing it and did not finish", bad)
        self.assertIs(dict(w.events)["login_renewed"]["ok"], False)

    def test_a_filesystem_without_locks_is_no_lock_held_by_someone_and_the_renewal_goes_on_unlocked(self):
        w = tl.World(self)
        for number in (errno.ENOLCK, errno.EOPNOTSUPP, errno.EINVAL):
            notes = []
            with self.subTest(errno=errno.errorcode[number]), mock.patch.object(loginwait.fcntl, "flock", side_effect=OSError(number, os.strerror(number))), \
                    mock.patch.object(loginwait.time, "sleep", side_effect=AssertionError("it waited for a lock that cannot be had")):
                with loginwait.renewing(w.ctx.cfg, wait_s=5, log=notes.append) as got:
                    self.assertTrue(got)
                self.assertEqual(len(notes), 1)
                self.assertIn("does not support file locks", notes[0])
                self.assertIn(os.strerror(number), notes[0])

    def test_without_a_log_the_note_goes_to_stderr(self):
        w = tl.World(self)
        import contextlib
        import io
        err = io.StringIO()
        with mock.patch.object(loginwait.fcntl, "flock", side_effect=OSError(errno.ENOLCK, "no locks")), contextlib.redirect_stderr(err):
            with loginwait.renewing(w.ctx.cfg) as got:
                self.assertTrue(got)
        self.assertIn("does not support file locks", err.getvalue())

    def test_a_busy_lock_is_waited_for_and_only_a_busy_one(self):
        w = tl.World(self)
        for number in (errno.EWOULDBLOCK, errno.EAGAIN):
            with mock.patch.object(loginwait.fcntl, "flock", side_effect=OSError(number, "busy")), mock.patch.object(loginwait, "LOCK_POLL_S", 0.01):
                with loginwait.renewing(w.ctx.cfg, wait_s=0.05) as got:
                    self.assertFalse(got)

    def test_the_lock_is_released_by_the_end_of_the_block(self):
        cfg = {"sandbox": {"state_dir": tempfile.mkdtemp()}}
        self.addCleanup(lambda: __import__("shutil").rmtree(cfg["sandbox"]["state_dir"], ignore_errors=True))
        for _ in range(2):
            with loginwait.renewing(cfg, wait_s=0.2) as got:
                self.assertTrue(got)

    def test_a_timed_out_call_has_its_whole_process_group_killed(self):
        with tempfile.TemporaryDirectory() as d:
            pidfile = Path(d) / "child.pid"
            script = f"sleep 300 & echo $! > {pidfile}; wait"
            with mock.patch.object(llm, "build_cmd", return_value=["sh", "-c", script]):
                cost, note = loginwait.renew("m", timeout=1.0)
            self.assertEqual(cost, loginwait.RENEW_BUDGET_USD)
            self.assertIn("timed out", note)
            pid = int(pidfile.read_text())
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                try:
                    os.kill(pid, 0)
                    state = Path(f"/proc/{pid}/stat").read_text().split()[2] if Path(f"/proc/{pid}/stat").exists() else "Z"
                    if state == "Z":
                        break
                except ProcessLookupError:
                    break
                time.sleep(0.05)
            else:
                os.kill(pid, signal.SIGKILL)
                self.fail("the grandchild of the CLI is still running")


if __name__ == "__main__":
    unittest.main()
