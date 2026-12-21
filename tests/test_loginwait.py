"""A stored login that is about to lapse is waited out and renewed (`factory/loginwait.py`). No test sleeps, calls the CLI or reads the real login."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_factory as tf
from factory import bench, loginwait, nodes, sandbox, sessionrecords, timings
from factory.graph import END, FAILED, Graph

T0 = 1_800_000_000.0
WITHIN = 3900.0   # a session of 3600 s and the margin


class World:
    """A fake credentials file, a clock only the pauses move, and the hooks of a real context."""

    def __init__(self, test: unittest.TestCase, expires_in: float | None = 1200.0, renew_to: float | None = 8 * 3600.0, **cfg):
        self.t, self.naps, self.events, self.logs, self.saved, self.renewals = T0, [], [], [], [], []
        self.dir = tempfile.TemporaryDirectory()
        test.addCleanup(self.dir.cleanup)
        self.creds = Path(self.dir.name) / "creds.json"
        if expires_in is not None:
            self.write(expires_in)
        patcher = mock.patch.object(sandbox, "REAL_CREDENTIALS", self.creds)
        patcher.start()
        test.addCleanup(patcher.stop)
        self.offset = 0   # the process-id offset of the wake time (`loginwait.offset_s`) is its own test
        off = mock.patch.object(loginwait, "offset_s", lambda: self.offset)
        off.start()
        test.addCleanup(off.stop)
        self.renew_to, self.cost = renew_to, 0.01
        outer = self
        self.ctx = type("C", (), {
            "cfg": {"max_node_retries": 1, "login_wait": True, "timeouts_s": {"default": 3600},
                    "sandbox": {"state_dir": str(Path(self.dir.name) / "state")}, **cfg},   # the renewal lock goes in a temporary state directory
            "log": lambda s, m: outer.logs.append(m), "sleep": lambda s, secs: outer.sleep(secs), "clock": lambda s: outer.t,
            "mono": lambda s: outer.t, "event": lambda s, kind, **f: outer.events.append((kind, f)),
            "checkpoint": lambda s, st: outer.saved.append(json.loads(json.dumps(st))),
            "renew_login": lambda s, model: outer.renew(model)})()

    def write(self, expires_in: float) -> None:
        self.creds.write_text(json.dumps({"claudeAiOauth": {"accessToken": "SECRET", "expiresAt": int((self.t + expires_in) * 1000)}}))

    def sleep(self, secs: float) -> None:
        self.naps.append(secs)
        self.t += secs

    def renew(self, model: str):
        self.renewals.append((model, self.t))
        if self.renew_to is not None:
            self.write(self.renew_to)
        return self.cost, "the CLI call ended with exit code 0"

    def node(self, calls: list, env: dict | None = None, charge: bool = False):
        def run(ctx, state):
            calls.append(self.t)
            if charge:
                state["issue_attempts"] = state.get("issue_attempts", 0) + 1
            sandbox.require_login(env or {}, self.creds, valid_for=WITHIN, now=lambda: self.t)
            return END
        return run


class Wait(unittest.TestCase):
    def run_graph(self, w: World, node, state=None, **kw):
        return Graph({"a": node}, start="a").run(w.ctx, state if state is not None else {}, **kw)

    def test_the_run_waits_for_the_lapse_renews_and_the_session_then_starts(self):
        w, calls = World(self), []
        state = self.run_graph(w, w.node(calls), max_steps=1)   # the failed start is no step
        self.assertEqual(state["node"], END)
        self.assertEqual(len(calls), 2)
        self.assertEqual(sum(w.naps), 1200 + loginwait.MARGIN_S)
        self.assertEqual(len(w.renewals), 1)
        self.assertGreaterEqual(w.renewals[0][1], T0 + 1200)   # renewed only after the lapse
        self.assertIn("login_wait", [k for k, _ in w.events])
        self.assertIn("login_renewed", [k for k, _ in w.events])
        self.assertEqual(sum("lapses at" in m for m in w.logs), 1)   # said once
        self.assertEqual(state["cost_by_node"]["login_renew"], 0.01)
        self.assertAlmostEqual(state["cost_usd"], 0.01)

    def test_nothing_is_charged_to_the_node_or_the_retry_counters(self):
        w, calls = World(self), []
        state = self.run_graph(w, w.node(calls, charge=True))
        self.assertEqual(state["issue_attempts"], 1)   # the cut-off start's count was given back: one, not two
        self.assertEqual(state["retries"], {})
        self.assertEqual(state["infra_retries"], {})
        self.assertEqual(state.get("login_waits", {}), {})   # forgotten once the node went on

    def test_the_time_is_recorded_as_a_wait_and_reported(self):
        w, calls = World(self), []
        state = self.run_graph(w, w.node(calls))
        rec = state["timings"]["wait"]["login"]
        self.assertEqual((rec["n"], rec["s"]), (1, 1260.0))
        self.assertTrue(any("login" in line and "1260.0 s" in line for line in timings.report_lines(state)))

    def test_a_login_that_is_good_already_is_neither_slept_for_nor_renewed(self):
        w = World(self, expires_in=10 * 3600)
        state = {}
        self.assertIsNone(loginwait.settle(w.ctx, state, "a", limit=WITHIN))   # renewed by the operator since the refusal
        self.assertEqual((w.naps, w.renewals, w.events, state), ([], [], [], {}))

    def test_a_login_renewed_by_someone_else_during_the_wait_ends_it_and_no_call_is_made(self):
        w = World(self)
        real = w.sleep
        def sleep(secs):
            real(secs)
            if len(w.naps) == 2:
                w.write(8 * 3600)   # another process renewed it
        w.sleep = sleep
        state = {}
        self.assertIsNone(loginwait.settle(w.ctx, state, "a", limit=WITHIN))
        self.assertEqual(len(w.naps), 2)   # not the 21 pieces of the whole wait
        self.assertEqual(w.renewals, [])
        self.assertNotIn("cost_usd", state)
        self.assertIs(dict(w.events)["login_renewed"]["renewed"], False)

    def test_the_wake_time_has_an_offset_from_the_process_id_of_5_to_60_seconds(self):
        seen = set()
        with mock.patch.object(loginwait.os, "getpid") as pid:
            for n in (1, 55, 56, 12345, 99999):
                pid.return_value = n
                seen.add(loginwait.offset_s())
        self.assertTrue(all(5 <= v <= 60 for v in seen))
        self.assertGreater(len(seen), 1)
        w = World(self)
        w.offset = 7
        self.assertIsNone(loginwait.settle(w.ctx, {}, "a", limit=WITHIN))
        self.assertEqual(sum(w.naps), 1200 + loginwait.MARGIN_S + 7)

    def test_the_wait_is_bounded_by_what_the_refused_session_needed_not_the_nodes_timeout(self):
        w, calls = World(self, expires_in=6000), []   # good for the node's 3900 s, short for a session of 7200 s
        def node(ctx, state):
            calls.append(w.t)
            sandbox.require_login({}, w.creds, valid_for=7200, now=lambda: w.t)
            return END
        state = self.run_graph(w, node)
        self.assertEqual(state["node"], END)
        self.assertEqual(sum(w.naps), 6000 + loginwait.MARGIN_S)   # to the lapse, not to the node's bound plus the slack (4200 s)
        self.assertEqual(len(w.renewals), 1)
        self.assertEqual(len(calls), 2)

    def test_the_refusal_carries_what_the_session_needed(self):
        w = World(self)
        with self.assertRaises(sandbox.LoginExpiring) as cm:
            sandbox.require_login({}, w.creds, valid_for=7200, now=lambda: w.t)
        self.assertEqual(cm.exception.valid_for, 7200)
        with self.assertRaises(sandbox.LoginExpiring) as cm:
            sandbox.prepare_session_home(Path(w.dir.name) / "home", {}, w.creds, valid_for=5000, now=lambda: w.t)
        self.assertEqual(cm.exception.valid_for, 5000)

    def test_a_renewal_that_does_not_move_the_expiry_ends_the_run_with_the_message(self):
        w, calls = World(self, renew_to=None), []
        state = self.run_graph(w, w.node(calls))
        self.assertEqual((state["node"], state["failed_at"]), (FAILED, "a"))
        self.assertIs(state["failure_machine"], True)
        self.assertIn("the stored Claude login", state["failure"])
        self.assertIn("CLAUDE_CODE_OAUTH_TOKEN", state["failure"])
        self.assertIn("renewed it with one call of the CLI", state["failure"])
        self.assertNotIn("SECRET", state["failure"])
        self.assertEqual((len(calls), len(w.renewals)), (1, 1))
        self.assertEqual(bench.outcome_of(state, False), "stopped")

    def test_a_renewal_that_raises_is_a_login_still_short(self):
        w, calls = World(self), []
        w.ctx.renew_login = lambda model: (_ for _ in ()).throw(OSError("offline"))
        state = self.run_graph(w, w.node(calls))
        self.assertEqual(state["node"], FAILED)
        self.assertIn("OSError", state["failure"])

    def test_a_login_that_keeps_lapsing_does_not_loop(self):
        w, calls = World(self), []   # each renewal satisfies `settle`, yet the session is refused again and again
        def node(ctx, state):
            calls.append(w.t)
            raise sandbox.LoginExpiring("the stored Claude login expires in 1 minute", valid_for=WITHIN)
        state = self.run_graph(w, node)
        self.assertEqual(state["node"], FAILED)
        self.assertEqual((loginwait.MAX_PER_NODE, len(calls)), (3, 4))   # waited three times, the fourth refusal ends the run
        self.assertIn("expires in 1 minute", state["failure"])
        self.assertEqual(state["login_waits"]["a"], 3)

    def test_the_setting_off_is_todays_behaviour(self):
        for off in (False, None):
            w, calls = World(self), []
            if off is None:
                del w.ctx.cfg["login_wait"]   # a configuration without the key never waits either
            else:
                w.ctx.cfg["login_wait"] = off
            state = self.run_graph(w, w.node(calls))
            self.assertEqual(state["node"], FAILED)
            self.assertIn("expires in 20 minutes", state["failure"])
            self.assertEqual((w.naps, w.renewals, len(calls)), ([], [], 1))

    def test_a_token_or_an_api_key_never_waits(self):
        for key in sandbox.SESSION_ENV_KEEP:
            w, calls = World(self), []
            state = self.run_graph(w, w.node(calls, env={key: "t"}))
            self.assertEqual(state["node"], END, key)
            self.assertEqual((w.naps, w.renewals, len(calls)), ([], [], 1), key)

    def test_a_kill_during_the_wait_leaves_the_node_to_run_again_and_a_resume_waits_and_goes_on(self):
        w, calls = World(self), []
        real_sleep, state = w.sleep, {}
        def kill(secs):
            raise KeyboardInterrupt
        w.sleep = kill
        with self.assertRaises(KeyboardInterrupt):
            self.run_graph(w, w.node(calls, charge=True), state)
        self.assertEqual(state["node"], "a")   # not failed: resumable as after a kill in a session
        self.assertEqual(w.saved[-1]["node"], "a")
        self.assertNotIn("issue_attempts", w.saved[-1])   # the attempt the cut-off start counted is given back
        w.sleep = real_sleep
        done = self.run_graph(w, w.node(calls), state)
        self.assertEqual(done["node"], END)
        self.assertEqual(len(w.renewals), 1)


class Preflight(unittest.TestCase):
    """What each node asks of the login before it pays for anything: the sum of the sessions it runs one after the other without a checkpoint."""

    class Asked(Exception):
        pass

    def test_the_sum_of_the_timeouts_and_the_margin_once(self):
        got = {}
        policy = object()
        ctx = type("C", (), {"session_sandbox": policy, "cfg": {"timeouts_s": {"default": 900, "review": 1200}}})()
        with mock.patch.object(sessionrecords.llm_mod, "session_env", return_value={}), \
                mock.patch.object(sessionrecords.sandbox_mod, "require_login", lambda env, **kw: got.update(kw)):
            sessionrecords.preflight(ctx, "review")
            self.assertEqual(got["valid_for"], 1200 + sandbox.LOGIN_MARGIN_S)
            sessionrecords.preflight(ctx, "review", "holdout_arbiter")
            self.assertEqual(got["valid_for"], 1200 + 900 + sandbox.LOGIN_MARGIN_S)

    def test_review_amend_plan_review_and_a_holdout_rewrite_ask_for_all_their_sessions(self):
        with mock.patch.object(nodes, "preflight", side_effect=lambda c, *kinds: (_ for _ in ()).throw(self.Asked(kinds))):
            for fn, state, cfg, want in (
                    (nodes.review, {}, {"holdout_store": "store"}, ("review", "holdout_arbiter")),
                    (nodes.review, {}, {}, ("review",)),   # no hidden checks: no arbiter can follow
                    (nodes.review, {"review_rounds": 1, "judging": {"round": 2}}, {"holdout_store": "store"}, ("review",)),   # the round that only judges
                    (nodes.amend, {}, {}, ("amend", "amend_judge")),
                    (nodes.plan_review, {}, {"fidelity_check": True}, ("plan_review", "plan_review")),
                    (nodes.plan_review, {}, {"fidelity_check": False}, ("plan_review",)),
                    (nodes.plan_review, {"plan_edit": True}, {}, ("plan_review",))):
                ctx = type("C", (), {"cfg": cfg, "holdout_store": cfg.get("holdout_store")})()   # the store is the context's, not a setting
                with self.assertRaises(self.Asked) as cm:
                    fn(ctx, state)
                self.assertEqual(cm.exception.args[0], want, fn.__name__)
            ctx = type("C", (), {"cfg": {}, "holdout_store": None})()
            with mock.patch.object(nodes, "holdout_plan", return_value=None):
                with self.assertRaises(self.Asked) as cm:
                    nodes.holdout(ctx, {"amend_rewrite": ["C1"]})
                self.assertEqual(cm.exception.args[0], ("holdout", "holdout"))   # the rewrite and its second session

class FakeProc:
    """A `Popen` whose `communicate` answers `out` (or raises `err`) and records the input and the timeout in `seen`. A failure to start is the
    constructor's (`err` an OSError)."""
    returncode, pid = 0, 0

    def __init__(self, out, seen: dict, err: Exception | None = None):
        self.out, self.seen, self.err = out, seen, err
        if isinstance(err, OSError):
            raise err

    def communicate(self, input=None, timeout=None):
        self.seen.update(input=input, timeout=timeout)
        if self.err:
            raise self.err
        return self.out, ""


class Renew(unittest.TestCase):
    def test_the_call_is_minimal_outside_the_sandbox_in_an_empty_directory(self):
        seen = {}
        def fake(cmd, **kw):
            seen.update(cmd=cmd, **kw)
            seen["empty"] = os.listdir(kw["cwd"]) == []
            return FakeProc(json.dumps({"total_cost_usd": 0.004}), seen)
        with mock.patch.object(subprocess, "Popen", fake):
            cost, note = loginwait.renew("claude-haiku-5-5")
        self.assertEqual(cost, 0.004)
        self.assertIn("exit code 0", note)
        cmd = seen["cmd"]
        self.assertEqual(cmd[:2], ["claude", "-p"])
        self.assertEqual(cmd[cmd.index("--model") + 1], "claude-haiku-5-5")
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")   # no tools
        self.assertIn("--no-session-persistence", cmd)
        self.assertEqual(seen["input"], loginwait.RENEW_PROMPT)
        self.assertIs(seen["start_new_session"], True)   # its own process group
        self.assertEqual(seen["timeout"], loginwait.RENEW_TIMEOUT_S)
        self.assertTrue(seen["empty"])
        self.assertFalse(Path(seen["cwd"]).exists())   # the temporary directory is gone
        self.assertEqual(seen["env"], dict(os.environ))   # the operator's own environment, no sandbox wrapper
        self.assertNotIn("bwrap", cmd[0])

    def test_a_failing_call_never_raises(self):
        for err, cost_of in ((subprocess.TimeoutExpired("claude", 90), loginwait.RENEW_BUDGET_USD), (FileNotFoundError("claude"), 0.0)):
            fake = mock.patch.object(subprocess, "Popen", side_effect=lambda *a, _e=err, **k: FakeProc(None, {}, _e))
            with fake, mock.patch.object(loginwait.procio, "kill_group"):
                cost, note = loginwait.renew("m")
            self.assertEqual(cost, cost_of)   # a call that ran and was cut off may have spent its budget; one that could not run spent nothing
            self.assertTrue(note)

    def test_the_cost_charged_is_held_between_nothing_and_the_budget(self):
        for out, want in ((json.dumps({"total_cost_usd": 3.0}), 0.05), (json.dumps({"total_cost_usd": -1}), 0.0), (json.dumps({"total_cost_usd": 0.01}), 0.01),
                          ("not json", 0.05), (json.dumps({"result": "ok"}), 0.05), (json.dumps([1]), 0.05), (json.dumps({"total_cost_usd": True}), 0.05)):
            with mock.patch.object(subprocess, "Popen", return_value=FakeProc(out, {})):
                self.assertEqual(loginwait.renew("m")[0], want, out)

    def test_the_model_is_the_cheapest_the_configuration_names(self):
        pick = loginwait.renew_model
        self.assertEqual(pick({"models": {"default": "claude-sonnet-5-5", "review": "claude-opus-5-5", "issue_prune": "haiku"}}), "haiku")
        self.assertEqual(pick({"models": {"default": "claude-opus-5-5", "x": "claude-sonnet-5-5", "y": "not a model", "z": 3}}), "claude-sonnet-5-5")
        self.assertEqual(pick({"models": {"y": "not a model"}}), loginwait.DEFAULT_MODEL)
        self.assertEqual(pick({}), loginwait.DEFAULT_MODEL)

    def test_the_setting_is_on_by_default_in_config_toml(self):
        self.assertIs(tf.load_config()["login_wait"], True)


class BenchRow(unittest.TestCase):
    def test_a_trial_that_could_not_start_says_why(self):
        idea = {"id": "alpha", "text": "t", "scenarios": [{"id": "S1", "title": "s", "cmd": "true", "expect": {}}], "stack": None, "services": []}
        row = bench.make_row("sw", idea, "base", 1, "slug", {}, bench.zero("no repository; the run ended: login"), 1.0, True, "no repository; the run ended: login")
        self.assertEqual(row["why"], "no repository; the run ended: login")
        self.assertTrue(bench._extras_ok(row))
        self.assertEqual(bench.make_row("sw", idea, "base", 1, "slug", {}, bench.zero("x"), 1.0)["why"], "")   # every row has the field; empty when there is nothing to say


if __name__ == "__main__":
    unittest.main()


class OneSegmentAProcess(unittest.TestCase):
    def test_a_wait_before_the_first_node_and_the_graph_open_one_segment_and_a_second_process_opens_another(self):
        from factory import timings
        ctx, state = type("C", (), {})(), {}
        timings.begin(ctx, state)   # the login check, before the first node
        timings.begin(ctx, state)   # the graph, in the same process
        self.assertEqual(state["timings"]["segments"], 1)
        timings.begin(type("C", (), {})(), state)   # a resume: another process
        self.assertEqual(state["timings"]["segments"], 2)
