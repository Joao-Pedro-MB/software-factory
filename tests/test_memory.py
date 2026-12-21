"""The memory ceiling of everything the sandbox runs: the size setting, the argv with and without the mechanism, the fallback, what a caller sees when
the kernel ended something, and a real allocator run through the wrapper."""
from __future__ import annotations

import dataclasses
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_factory as tf
from factory import cli, gate, holdout, llm, sandbox

GIB = 2**30
SCOPE = ("scope", "a systemd scope with MemoryMax and no swap")
RLIMIT = ("rlimit", "a per-process data limit (prlimit); no scope: x")
NONE = ("none", "no scope (x) and no prlimit")
SCOPE_HERE = unittest.skipUnless(sandbox.memory_mechanism()[0] == "scope", "no systemd user scope with a memory limit here: " + sandbox.memory_mechanism()[1])
ALLOCATOR = ("a = []\nfor _ in range(200):\n    a.append(bytearray(10 * 2**20)); a[-1][::4096] = bytes(len(a[-1][::4096]))\nprint('survived')")


class MemorySetting(unittest.TestCase):
    def test_the_default_is_half_the_ram_between_two_and_six_gib(self):
        for ram, want in ((4 * GIB, 2 * GIB), (8 * GIB, 4 * GIB), (14 * GIB, 6 * GIB), (64 * GIB, 6 * GIB), (GIB, 2 * GIB)):
            self.assertEqual(sandbox.memory_limit({}, ram), want, ram)
        self.assertEqual(sandbox.memory_limit({"memory_max": "auto"}, 8 * GIB), 4 * GIB)

    def test_sizes_shares_and_off(self):
        self.assertEqual(sandbox.memory_limit({"memory_max": "4g"}, 8 * GIB), 4 * GIB)
        self.assertEqual(sandbox.memory_limit({"memory_max": "512m"}, 8 * GIB), 512 * 2**20)
        self.assertEqual(sandbox.memory_limit({"memory_max": "25%"}, 8 * GIB), 2 * GIB)
        self.assertEqual(sandbox.memory_limit({"memory_max": 3 * GIB}, 8 * GIB), 3 * GIB)
        for off in ("off", "0", 0):
            self.assertEqual(sandbox.memory_limit({"memory_max": off}, 8 * GIB), 0)

    def test_nonsense_is_refused(self):
        for bad in ("lots", "10 parsecs", "64m", True, [], "-1g"):
            with self.assertRaises(ValueError, msg=bad):
                sandbox.memory_limit({"memory_max": bad}, 8 * GIB)

    def test_the_policies_carry_it_and_git_runs_without(self):
        cfg = {"sandbox": {"mode": "bwrap", "memory_max": "3g"}}
        session, command = sandbox.policies(cfg, Path("/tmp/ws"))
        self.assertEqual((session.memory_max, command.memory_max), (3 * GIB, 3 * GIB))
        self.assertEqual(sandbox.git_policy(command).memory_max, 0)
        with self.assertRaises(ValueError):
            sandbox.policies({"sandbox": {"mode": "bwrap", "memory_max": "much"}}, Path("/tmp/ws"))

    def test_the_shipped_config_has_the_key(self):
        self.assertEqual(cli.load_config()["sandbox"]["memory_max"], "auto")


class MemoryArgv(unittest.TestCase):
    def test_no_ceiling_leaves_the_argv_alone(self):
        self.assertEqual(sandbox.memory_wrapped(0, ["bwrap", "x"]), ["bwrap", "x"])

    def test_a_scope_goes_in_front_with_no_swap_and_the_unit_kept_after_a_kill(self):
        with mock.patch.object(sandbox, "memory_mechanism", return_value=SCOPE):
            argv = sandbox.memory_wrapped(2 * GIB, ["bwrap", "--", "true"])
        self.assertEqual(argv[:5], ["systemd-run", "--user", "--scope", "--quiet", "--collect"])
        self.assertIn(f"MemoryMax={2 * GIB}", argv)
        self.assertIn("MemorySwapMax=0", argv)
        self.assertIn("OOMPolicy=continue", argv)   # the wrapper must live to say what happened
        self.assertEqual(argv[-3:], ["bwrap", "--", "true"])

    def test_the_fallback_is_a_data_limit_never_an_address_space_limit(self):
        with mock.patch.object(sandbox, "memory_mechanism", return_value=RLIMIT):
            argv = sandbox.memory_wrapped(2 * GIB, ["bwrap", "x"])
        self.assertEqual(argv, ["prlimit", f"--data={2 * GIB}", "--", "bwrap", "x"])
        self.assertFalse(any("--as" in a for a in argv))

    def test_with_nothing_available_the_argv_is_unchanged(self):
        with mock.patch.object(sandbox, "memory_mechanism", return_value=NONE):
            self.assertEqual(sandbox.memory_wrapped(2 * GIB, ["bwrap", "x"]), ["bwrap", "x"])

    def test_wrap_puts_it_at_the_one_place_the_argv_is_built(self):
        pol = sandbox.Policy(None, (), (), (), False, memory_max=GIB)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(sandbox, "memory_mechanism", return_value=SCOPE):
            with_it = sandbox.wrap(["true"], cwd=Path(d), policy=pol)
            without = sandbox.wrap(["true"], cwd=Path(d), policy=dataclasses.replace(pol, memory_max=0))
        self.assertEqual(without[0], "bwrap")
        self.assertEqual(with_it[0], "systemd-run")
        self.assertEqual(with_it[-len(without):], without)

    def test_the_probe_falls_back_when_there_is_no_systemd_run(self):
        with mock.patch.object(sandbox, "_MECHANISM", None), mock.patch.object(sandbox.shutil, "which", side_effect=lambda n: "/x/prlimit" if n == "prlimit" else None):
            self.assertEqual(sandbox.memory_mechanism(refresh=True)[0], "rlimit")
        with mock.patch.object(sandbox, "_MECHANISM", None), mock.patch.object(sandbox.shutil, "which", return_value=None):
            self.assertEqual(sandbox.memory_mechanism(refresh=True)[0], "none")

    def test_the_probe_runs_once_and_is_kept(self):
        with mock.patch.object(sandbox, "_MECHANISM", None), mock.patch.object(sandbox.shutil, "which", return_value=None) as which:
            sandbox.memory_mechanism()
            n = which.call_count
            sandbox.memory_mechanism()
            self.assertEqual(which.call_count, n)

    def test_a_scope_that_does_not_stop_the_allocator_is_not_trusted(self):
        fake = subprocess.CompletedProcess([], 0, "192", "")
        with mock.patch.object(sandbox, "_MECHANISM", None), mock.patch.object(sandbox.subprocess, "run", return_value=fake), \
                mock.patch.object(sandbox.shutil, "which", side_effect=lambda n: "/x/" + n):
            kind, detail = sandbox.memory_mechanism(refresh=True)
        self.assertEqual(kind, "rlimit")
        self.assertIn("not stopped", detail)


class MemoryWords(unittest.TestCase):
    NOTE = sandbox.MEMORY_MARK + "2g\n"

    def test_the_note_is_in_the_factorys_words(self):
        self.assertEqual(sandbox.memory_note("x\n" + self.NOTE), "killed: it used more memory than the limit of 2g")
        self.assertEqual(sandbox.memory_note("nothing"), "")

    def test_a_scenario_that_was_killed_says_so(self):
        why = holdout._why_it_died(137, "Killed\n" + self.NOTE)
        self.assertIn("killed: it used more memory than the limit of 2g", why)

    def test_a_session_that_was_killed_is_a_failed_attempt_with_the_reason(self):
        res = llm.parse_result("", 137, 1.0, stderr=self.NOTE)
        self.assertFalse(res.ok)
        self.assertIn("killed: it used more memory than the limit of 2g", res.error)
        self.assertEqual(res.fault, "")   # not an outage or a limit: the machine is not at fault

    def test_the_gate_reason_names_it(self):
        out = "3 passed\nKilled\n" + self.NOTE
        with mock.patch.object(gate, "run_cmd", return_value=(137, out)):
            res = gate.run_gate(Path("/tmp"), contract={"test_cmd": "x"}, min_count=1, timeout=5)
        self.assertFalse(res.ok)
        self.assertIn("killed: it used more memory than the limit of 2g", res.reason)


class SandboxCheckLine(tf.Base):
    def test_a_machine_with_no_mechanism_is_reported_as_not_limited(self):
        pol = sandbox.Policy(None, (), (), (), False, memory_max=GIB)
        with mock.patch.object(sandbox, "memory_mechanism", return_value=NONE):
            label, ok = cli.memory_probe(pol, Path(self.tmp.name))
        self.assertFalse(ok)
        self.assertIn("NOT limited", label)

    @tf.BWRAP
    @SCOPE_HERE
    def test_the_probe_passes_where_the_scope_works_and_names_the_limit(self):
        pol = sandbox.Policy(None, (), (), (), False, memory_max=3 * GIB)
        label, ok = cli.memory_probe(pol, Path(self.tmp.name))
        self.assertTrue(ok, label)
        self.assertIn("limit 3g", label)
        self.assertIn("systemd scope", label)


class RealAllocator(tf.Base):
    def run_wrapped(self, limit: int) -> subprocess.CompletedProcess:
        pol = sandbox.Policy(None, (), (), (), False, memory_max=limit)
        work = Path(self.tmp.name)
        return subprocess.run(sandbox.wrap([sys.executable, "-c", ALLOCATOR], cwd=work, policy=pol), capture_output=True, text=True, timeout=60,
                              env=sandbox.env(pol, dict(os.environ)), preexec_fn=sandbox.preexec())

    @tf.BWRAP
    @SCOPE_HERE
    def test_a_program_that_allocates_without_end_is_killed_and_the_caller_lives(self):
        r = self.run_wrapped(200 * 2**20)
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("survived", r.stdout)
        self.assertEqual(sandbox.memory_note(r.stderr), "killed: it used more memory than the limit of 200m")

    @tf.BWRAP
    @SCOPE_HERE
    def test_a_program_under_the_limit_is_left_alone_and_says_nothing(self):
        r = self.run_wrapped(2500 * 2**20)
        self.assertEqual((r.returncode, r.stdout.strip(), sandbox.memory_note(r.stderr)), (0, "survived", ""))

    @tf.BWRAP
    @SCOPE_HERE
    def test_dollar_signs_and_braces_in_the_command_reach_the_program_as_written(self):
        pol = sandbox.Policy(None, (), (), (), False, memory_max=GIB)
        word = "DO $$ BEGIN ${X} $HOME $(id) $ $$$ END $$"
        r = subprocess.run(sandbox.wrap(["printf", "%s", word], cwd=Path(self.tmp.name), policy=pol), capture_output=True, text=True, timeout=60,
                           env=sandbox.env(pol, dict(os.environ)), preexec_fn=sandbox.preexec())
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, word, ""))

    def test_the_argv_doubles_every_dollar_where_the_scope_expands_them_and_no_switch_exists(self):
        with mock.patch.object(sandbox, "memory_mechanism", return_value=SCOPE), mock.patch.object(sandbox, "scope_dollars", return_value="double"):
            argv = sandbox.memory_wrapped(GIB, ["sh", "-c", "echo $$ ${X}"])
        self.assertEqual(argv[-1], "echo $$$$ $${X}")
        self.assertNotIn("--expand-environment=no", argv)

    def test_a_systemd_with_the_switch_gets_it_and_nothing_is_doubled(self):
        with mock.patch.object(sandbox, "memory_mechanism", return_value=SCOPE), mock.patch.object(sandbox, "scope_dollars", return_value="switch"):
            argv = sandbox.memory_wrapped(GIB, ["sh", "-c", "echo $$ ${X}"])
        self.assertIn("--expand-environment=no", argv[:8])
        self.assertEqual(argv[-1], "echo $$ ${X}")

    def test_an_older_systemd_that_expands_nothing_is_given_the_words_as_they_are(self):
        with mock.patch.object(sandbox, "memory_mechanism", return_value=SCOPE), mock.patch.object(sandbox, "scope_dollars", return_value="none"):
            argv = sandbox.memory_wrapped(GIB, ["sh", "-c", "echo $$ ${X}"])
        self.assertNotIn("--expand-environment=no", argv)
        self.assertEqual(argv[-1], "echo $$ ${X}")

    def test_the_dollar_behaviour_is_probed_once_from_what_systemd_run_prints(self):
        def fake(outputs):
            calls = iter(outputs)
            return lambda *a, **k: subprocess.CompletedProcess(a[0], *next(calls))
        for outputs, want in (([(0, "$$x", "")], "switch"),                                # the switch is known and nothing is expanded
                              ([(1, "", "unrecognized option"), (0, "$x", "")], "double"),   # no switch, `$$` read as `$`
                              ([(1, "", "unrecognized option"), (0, "$$x", "")], "none")):   # no switch, nothing expanded (before systemd 254)
            with mock.patch.object(sandbox, "_DOLLARS", None), mock.patch.object(sandbox.subprocess, "run", side_effect=fake(outputs)) as run:
                self.assertEqual(sandbox.scope_dollars(), want)
                sandbox.scope_dollars()
                self.assertLessEqual(run.call_count, 2)

    def test_the_reason_when_the_scope_cannot_be_used_is_plain(self):
        bad = subprocess.CompletedProcess([], 1, "", "sh: 1: Syntax error: unterminated quoted string")
        with mock.patch.object(sandbox, "_MECHANISM", None), mock.patch.object(sandbox.subprocess, "run", return_value=bad), \
                mock.patch.object(sandbox, "scope_dollars", return_value="none"), mock.patch.object(sandbox.shutil, "which", side_effect=lambda n: "/x/" + n):
            kind, detail = sandbox.memory_mechanism(refresh=True)
        self.assertEqual(kind, "rlimit")
        self.assertIn("a systemd scope could not be used here", detail)
        self.assertNotIn("Syntax error", detail)

    @tf.BWRAP
    @SCOPE_HERE
    def test_a_scenario_that_is_killed_fails_with_the_reason(self):
        pol = sandbox.Policy(None, (), (), (), False, memory_max=200 * 2**20)
        ws = Path(self.tmp.name)
        sc = holdout.validate({"scenarios": [{"id": "S-1", "title": "t", "cmd": f"{sys.executable} -c \"{ALLOCATOR}\"", "expect": {"exit_code": 0}}]}, 40)["scenarios"]
        res = holdout.run_scenarios(ws, sc, 60, sandbox=pol)[0]
        self.assertFalse(res["ok"])
        self.assertIn("killed: it used more memory than the limit of 200m", res["why"])

    @tf.BWRAP
    @SCOPE_HERE
    def test_a_gate_command_that_is_killed_fails_with_the_reason(self):
        pol = sandbox.Policy(None, (), (), (), False, memory_max=200 * 2**20)
        code, out = gate.run_cmd(f"{sys.executable} -c \"{ALLOCATOR}\"", Path(self.tmp.name), 60, sandbox=pol)
        self.assertNotEqual(code, 0)
        self.assertIn("killed: it used more memory than the limit of 200m", out)


if __name__ == "__main__":
    unittest.main()


class DiesWithTheOrchestrator(tf.Base):
    @tf.BWRAP
    @SCOPE_HERE
    def test_a_wrapped_command_does_not_outlive_a_parent_that_is_killed(self):
        mark = f"{os.getpid() % 1000 + 7000}.{abs(hash(self.tmp.name)) % 1000}"   # a sleep time nothing else uses
        parent = (
            "import os, signal, subprocess, sys\n"
            "from pathlib import Path\n"
            "from factory import sandbox\n"
            f"pol = sandbox.Policy(None, (), (), (), False, memory_max={GIB})\n"
            f"subprocess.Popen(sandbox.wrap(['sleep', '{mark}'], cwd=Path({self.tmp.name!r}), policy=pol), env=sandbox.env(pol, dict(os.environ)),\n"
            "                 preexec_fn=sandbox.preexec(), start_new_session=True)\n"
            "import time; time.sleep(2)\n"
            "os.kill(os.getpid(), signal.SIGKILL)\n")
        self.addCleanup(subprocess.run, ["pkill", "-9", "-f", f"sleep {mark}"], capture_output=True)
        root = str(Path(__file__).resolve().parent.parent)
        r = subprocess.run([sys.executable, "-c", parent], env={**os.environ, "PYTHONPATH": root}, timeout=60)
        self.assertEqual(r.returncode, -9)
        import time
        time.sleep(1.5)
        left = subprocess.run(["pgrep", "-f", f"sleep {mark}"], capture_output=True, text=True).stdout.split()
        self.assertEqual(left, [], "the wrapped command is still running after its parent was killed")

    def test_the_child_asks_to_die_with_its_parent_and_refuses_to_start_when_it_is_already_orphaned(self):
        # in a forked process: the keyring join and the death signal are the process's own, and the test runner must keep neither
        import ctypes

        def death_signal() -> int:
            value = ctypes.c_int(-1)
            ctypes.CDLL(None).prctl(2, ctypes.byref(value), 0, 0, 0)   # PR_GET_PDEATHSIG of this process
            return value.value
        before = death_signal()
        child = sandbox.preexec()
        pid = os.fork()
        if pid == 0:
            code = 2
            try:
                with mock.patch.object(sandbox.os, "getppid", return_value=1):
                    child()
            except OSError:
                code = 0
            finally:
                os._exit(code)
        _, status = os.waitpid(pid, 0)
        self.assertEqual(os.waitstatus_to_exitcode(status), 0)
        self.assertEqual(death_signal(), before)   # this process asked for nothing
