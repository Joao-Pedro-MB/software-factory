"""What the environment does is never charged to the build: an attempt a kill from outside cut off is handed back on resume, a session the memory ceiling
killed is the attempt's own failure (told to the next one, never waited out as an outage), and a user systemd manager that goes away mid-run is the machine's
failure (the scope is made again under `prlimit`, or the run stops resumable), never a command run with no ceiling. systemd-run is a fake on PATH here:
a logout cannot be made in a test."""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_factory as tf
from factory import gate, inflight, llm, nodes, sandbox
from factory.graph import END, FAILED
from factory.llm import LLMResult

GIB = 2**30
BUS = "Failed to connect to bus: No medium found\n"
MEMORY = sandbox.MEMORY_MARK + "6g\n"
SCOPE_ARGV = [*sandbox._SCOPE, "--", "sh", "-c", "x"]
OWN_ERROR = "Failed to connect to localhost port 5432: Connection refused\n"   # a client's own error, not systemd-run's


class Killed(BaseException):
    """The process dies here: nothing above it runs a handler that matters (a SIGKILL cannot be caught; this is not an Exception, so the graph does not either)."""


def kill_first(script: dict, issue_no: int = 1) -> dict:
    """`script` whose first implement session kills the process after its work is started."""
    real = script["implement"]
    def implement(ws, n):
        if n == 1:
            raise Killed()
        return real(ws, n - 1)
    return {**script, "implement": implement}


class AttemptCutOff(tf.Base):
    def killed_state(self, **cfg):
        ctx = None
        try:
            self.run_factory(kill_first(tf.happy_script()), **cfg)
        except Killed:
            pass
        ctx = tf.Ctx(ws=self.ws, cfg=self.cfg, llm=None, prompts=tf.ROOT / "prompts", quiet=True)
        return json.loads(ctx.state_path.read_text()), ctx

    def test_the_attempt_is_marked_on_disk_before_the_session_starts(self):
        disk, _ = self.killed_state()
        self.assertEqual(disk["attempt_inflight"]["issue"], "001-thing-1.md")
        self.assertEqual(disk["issue_attempts"], {"001-thing-1.md": 1})   # counted, and said to be unfinished
        self.assertEqual(disk["implement_runs"], 1)

    def test_a_resumed_run_hands_the_cut_off_attempt_back(self):
        disk, ctx = self.killed_state()
        state, _ = self.run_factory(tf.happy_script(), state=disk)
        self.assertEqual(state["node"], END)
        self.assertEqual(state["issue_attempts"], {"001-thing-1.md": 1, "002-thing-2.md": 1})   # not 2 for the first issue
        self.assertEqual(state["attempt_handbacks"], {"001-thing-1.md": 1})
        self.assertNotIn("attempt_inflight", state)
        events = [json.loads(l) for l in (ctx.run_dir / "events.jsonl").read_text().splitlines()]
        self.assertTrue(any(e["kind"] == "attempt_handed_back" and e["issue"] == "001-thing-1.md" for e in events))
        self.assertIn("Attempts handed back: 1 on 1 issue", "\n".join(nodes.run_metrics_lines(state)))

    def test_a_session_that_ends_leaves_no_marker(self):
        state, _ = self.run_factory(tf.happy_script())
        self.assertNotIn("attempt_inflight", state)
        self.assertNotIn("attempt_handbacks", state)

    def test_a_state_with_counters_and_no_marker_is_resumed_as_before(self):
        state = {"issue_attempts": {"001-thing-1.md": 1}, "implement_runs": 1}
        self.assertEqual(inflight.hand_back(mock.Mock(), state, nodes.uncharge_attempt), "")
        self.assertEqual((state["issue_attempts"], state["implement_runs"]), ({"001-thing-1.md": 1}, 1))

    def test_hand_backs_are_capped_per_issue(self):
        ctx = mock.Mock()
        state = {"issue_attempts": {"a": 1}, "implement_runs": 1}
        got = []
        for _ in range(inflight.MAX_HANDBACKS + 1):
            state["issue_attempts"], state["implement_runs"] = {"a": 1}, 1
            state["attempt_inflight"] = {"issue": "a", "run": 1}
            got.append(inflight.hand_back(ctx, state, nodes.uncharge_attempt))
        self.assertEqual(got, ["a", "a", ""])
        self.assertEqual(state["issue_attempts"], {"a": 1})   # the last one stays charged
        self.assertEqual(state["attempt_handbacks"], {"a": 2})
        self.assertEqual([c.args[0] for c in ctx.event.call_args_list], ["attempt_handed_back", "attempt_handed_back", "attempt_kept"])


class HandBackUndone(tf.Base):
    killed_state = AttemptCutOff.killed_state

    def resume_with_env_failure(self, first):
        disk, _ = self.killed_state()
        real = tf.happy_script()["implement"]
        calls = []
        def implement(ws, n):
            calls.append(n)
            return first() if len(calls) == 1 else real(ws, n - 1)
        with mock.patch.object(sandbox, "scope_lost", return_value="rlimit"):
            state, _ = self.run_factory({**tf.happy_script(), "implement": implement}, state=disk, max_infra_retries=3, infra_backoff_s=0)
        return state

    def test_a_machine_failure_after_the_hand_back_does_not_charge_the_attempt_again(self):
        state = self.resume_with_env_failure(lambda: LLMResult(ok=False, cost_usd=0.0, error="x", infra=True, idle=True, env=True))
        self.assertEqual(state["node"], END)
        self.assertEqual(state["issue_attempts"]["001-thing-1.md"], 1)
        self.assertEqual(state["attempt_handbacks"], {"001-thing-1.md": 1})   # spent once, however many times the node ran again

    def test_an_interrupt_after_the_hand_back_hands_it_back_again_on_the_next_resume(self):
        disk, _ = self.killed_state()
        def interrupted(ws, n):
            raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.run_factory({**tf.happy_script(), "implement": interrupted}, state=json.loads(json.dumps(disk)))
        state, _ = self.run_factory(tf.happy_script(), state=json.loads(json.dumps(disk)))
        self.assertEqual(state["issue_attempts"]["001-thing-1.md"], 1)
        self.assertEqual(state["attempt_handbacks"], {"001-thing-1.md": 1})


class MemoryKilledSession(tf.Base):
    def killed(self, ws, n):
        if n == 1:
            return llm.parse_result("", 137, 1.0, stderr=MEMORY)
        return tf.happy_script()["implement"](ws, n)

    def test_the_result_is_a_failure_of_the_attempt_not_an_outage(self):
        res = llm.parse_result("", 137, 1.0, stderr=MEMORY)
        self.assertFalse(res.ok)
        self.assertFalse(res.infra)
        self.assertFalse(res.idle)
        self.assertIn("killed for using more memory than the limit", res.error)
        self.assertEqual(nodes.failure_by_probe(mock.Mock(api_unreachable=lambda: "down"), res)[1:], (False, ""))   # not even a failed connection check turns it into one

    def test_the_next_attempt_is_told_and_the_killed_one_counts(self):
        state, _ = self.run_factory({**tf.happy_script(), "implement": self.killed})
        self.assertEqual(state["node"], END)
        self.assertEqual(state.get("infra_retries", {}), {})
        self.assertEqual(state["retries"].get("implement", 0), 0)   # the retry was cleared by the success after it, but it was never an outage
        told = [p for n, p in self.llm.prompts if n == "implement"]
        self.assertIn("killed for using more memory than the limit", told[1])
        self.assertEqual(state["issue_attempts"]["001-thing-1.md"], 2)   # it counted as the first attempt


def fake_systemd_run(directory: Path, down: bool) -> Path:
    """A `systemd-run` that fails as it does when the user manager is gone, while the file `down` exists, and otherwise runs the command after `--`."""
    exe = directory / "systemd-run"
    exe.write_text('#!/bin/sh\nif [ -e "' + str(directory / "down") + '" ]; then printf \'' + BUS.strip() + '\\n\' >&2; exit 1; fi\n'
                   'while [ "$1" != "--" ]; do shift; done; shift; exec "$@"\n')
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    if down:
        (directory / "down").write_text("")
    return exe


class SystemdGoesAway(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.dir, True))
        self.notes, self.naps = [], []
        for p in (mock.patch.dict(os.environ, {"PATH": f"{self.dir}:{os.environ['PATH']}"}),
                  mock.patch.object(sandbox, "_MECHANISM", ("scope", "a systemd scope")), mock.patch.object(sandbox, "_DOLLARS", "none"),
                  mock.patch.object(sandbox, "_LOST", False), mock.patch.object(sandbox, "_note", self.notes.append),
                  mock.patch.object(sandbox, "_sleep", self.naps.append),
                  mock.patch.object(gate, "wrap", lambda cmd, cwd, policy: sandbox.memory_wrapped(policy.memory_max, cmd))):
            p.start()
            self.addCleanup(p.stop)
        self.policy = sandbox.Policy(None, (), (), (), False, memory_max=GIB)

    def run_it(self):
        return gate.run_cmd("echo hi", self.dir, 30, self.policy)

    def test_its_own_failure_is_recognised_and_a_commands_is_not(self):
        for text in (BUS, "Failed to start transient scope unit: Connection timed out\n", "Failed to connect to bus: No such file or directory\n"):
            self.assertTrue(sandbox.scope_failed(1, text, argv=SCOPE_ARGV), text)
            self.assertTrue(sandbox.wrapper_failed(1, text, argv=SCOPE_ARGV), text)
        for code, text, out in ((2, BUS, ""), (1, BUS, "partial"), (1, "build: Failed to connect to bus\n", ""), (1, BUS + "tests failed\n", ""), (1, "", "")):
            self.assertFalse(sandbox.scope_failed(code, text, out, SCOPE_ARGV), (code, text, out))

    def test_a_manager_that_comes_back_is_waited_for(self):
        fake_systemd_run(self.dir, down=True)
        sandbox._sleep = lambda s: (self.naps.append(s), (self.dir / "down").unlink(missing_ok=True))
        code, out = self.run_it()
        self.assertEqual((code, out.strip()), (0, "hi"))
        self.assertEqual(self.naps, [sandbox.WRAPPER_PAUSES[0]])
        self.assertEqual(sandbox._MECHANISM[0], "scope")

    def test_a_manager_that_is_gone_hands_the_command_to_prlimit_and_says_so_once(self):
        fake_systemd_run(self.dir, down=True)
        code, out = self.run_it()
        self.assertEqual((code, out.strip()), (0, "hi"))
        self.assertEqual(self.naps, list(sandbox.WRAPPER_PAUSES))   # the pauses first, then the other mechanism
        self.assertEqual(sandbox._MECHANISM[0], "rlimit")
        self.assertEqual(sum("stopped starting memory scopes" in n for n in self.notes), 1)
        self.assertEqual(sandbox.memory_wrapped(GIB, ["x"])[0], "prlimit")   # and the next command is wrapped so from the start
        self.run_it()
        self.assertEqual(sum("stopped starting memory scopes" in n for n in self.notes), 1)

    def test_nothing_to_limit_with_stops_the_run_and_never_runs_unlimited(self):
        fake_systemd_run(self.dir, down=True)
        real = sandbox.shutil.which
        with mock.patch.object(sandbox.shutil, "which", lambda n: None if n == "prlimit" else real(n)):
            with self.assertRaises(sandbox.EnvironmentFailed):
                self.run_it()
            self.assertEqual(sandbox._MECHANISM[0], "none")
            with self.assertRaises(sandbox.EnvironmentFailed):   # a command wrapped afterwards is refused too, not run bare
                sandbox.memory_wrapped(GIB, ["echo", "hi"])

    def test_a_session_whose_scope_could_not_be_made_is_the_machines(self):
        fake_systemd_run(self.dir, down=True)
        argv = sandbox.memory_wrapped(GIB, ["claude"])
        res = self.session(argv)
        self.assertTrue(res.env and not res.ok and res.cost_usd == 0.0)

    def session(self, argv):
        log = self.dir / "s.log"
        with mock.patch.object(llm, "session_argv", lambda cmd, cwd, policy: argv):
            return llm._run(["claude"], "hi", cwd=self.dir, timeout=20, log_path=log, sandbox=None, env=dict(os.environ), budget=1.0)

    def test_a_command_that_printed_a_connection_error_is_not_a_wrapper_failure(self):
        for text in (OWN_ERROR, "Failed to connect to bus: No medium found\nFailed to connect to localhost port 1: Connection refused\n", "Connection refused\n"):
            self.assertFalse(sandbox.scope_failed(1, text, argv=SCOPE_ARGV), text)
            self.assertFalse(sandbox.wrapper_failed(1, text, argv=SCOPE_ARGV), text)
        self.assertFalse(sandbox.scope_failed(1, BUS, argv=["prlimit", "--data=1", "--", "x"]))   # no scope was asked for: nothing of systemd-run's
        self.assertFalse(sandbox.scope_failed(1, BUS))

    def test_a_red_command_with_that_output_runs_once_and_is_red(self):
        fake_systemd_run(self.dir, down=False)
        code, out = gate.run_cmd(f"printf %s {OWN_ERROR.strip()!r} >&2; exit 1", self.dir, 30, self.policy)
        self.assertEqual(code, 1)
        self.assertIn("Connection refused", out)
        self.assertEqual(self.naps, [])   # never tried again
        self.assertEqual(self.notes, [])

    def test_a_session_whose_own_error_looks_like_that_is_not_the_machines(self):
        fake_systemd_run(self.dir, down=False)
        argv = sandbox.memory_wrapped(GIB, ["sh", "-c", f"printf %s {OWN_ERROR.strip()!r} >&2; exit 1"])
        self.assertFalse(self.session(argv).env)
        self.assertFalse(self.session(["sh", "-c", f"printf %s {BUS.strip()!r} >&2; exit 1"]).env)   # an unwrapped session: not a scope's


class SessionWithoutScope(tf.Base):
    def test_that_failure_is_a_machine_stop_not_an_attempt(self):
        def implement(ws, n):
            return LLMResult(ok=False, cost_usd=0.0, error="x", infra=True, idle=True, env=True)
        with mock.patch.object(sandbox, "scope_lost", return_value="rlimit"):
            state, _ = self.run_factory({**tf.happy_script(), "implement": implement}, max_infra_retries=1, infra_backoff_s=0)
        self.assertEqual(state["node"], FAILED)
        self.assertTrue(state.get("failure_machine"))
        self.assertEqual(state.get("issue_attempts", {}), {})
        self.assertEqual(state["cost_usd"] < 0.1, True)


if __name__ == "__main__":
    unittest.main()
