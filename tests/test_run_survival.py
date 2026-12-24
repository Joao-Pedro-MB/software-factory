"""Group A of `docs/superpowers/plans/2026-12-17-run-survival-review-followup-measures.md`: a run survives what is not its
fault (an outage that lasts, a named API failure, a usage limit that is waited out, an interrupt, a machine that sleeps).
No test calls a model, the network or a real `systemd-inhibit` except the one that says so."""
from __future__ import annotations

import contextlib
import errno
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import test_factory as tf   # the module, not its names: `from test_factory import Base` would collect its classes here too
from factory import bench, cli, gate, gitops, inhibit, limits, llm, nodes, procio, sandbox, toolbox, variants
from factory.graph import END, FAILED, Graph, reopen
from factory.llm import LLMResult


def graph_ctx(**cfg):
    """The smallest context the graph loop runs with (as `TransientFailures.graph_ctx`), and the pauses it asked for."""
    saved, naps = [], []
    ctx = type("C", (), {"cfg": {"max_node_retries": 1, **cfg}, "log": lambda self, m: None,
                         "sleep": lambda self, secs: naps.append(secs),
                         "checkpoint": lambda self, s: saved.append(json.loads(json.dumps(s)))})()
    return ctx, saved, naps


def always_down(calls, fault="outage", ran=False):
    def node(ctx, state):
        calls.append(1)
        raise tf.nodes.AgentFailed("down", ran=ran, transient=True, fault=fault)
    return node


class A1_OutageThatLastsIsTheMachines(unittest.TestCase):
    def test_a_persisting_api_outage_or_limit_ends_the_run_as_a_machine_failure(self):
        for fault in ("outage", "limit"):
            calls = []
            ctx, _, _ = graph_ctx(max_infra_retries=2, infra_backoff_s=1, usage_limit_wait_s=0)
            state = Graph({"a": always_down(calls, fault)}, start="a").run(ctx, {})
            self.assertEqual((state["node"], state["failed_at"]), (FAILED, "a"), fault)
            self.assertIs(state.get("failure_machine"), True, fault)
            self.assertEqual(bench.outcome_of(state, False), "stopped")
            self.assertTrue(bench.resumable({"outcome": bench.outcome_of(state, False)}))

    def test_a_persisting_untrusted_ending_stays_the_builds_failure(self):
        # a timeout, non-JSON output, an exit by signal, a zero cost: transient, but possibly the build's own doing (a hanging test, a session that kills its claude)
        for out, code in (("not json", 0), ("", 1), (json.dumps({"total_cost_usd": 1.0, "is_error": False}), -9), (json.dumps({"total_cost_usd": 0}), 0)):
            res = llm.parse_result(out, code, 1.0)
            self.assertTrue(res.infra and res.fault == "", (out, code))

            def node(ctx, state, res=res):
                raise tf.nodes.AgentFailed(res.error, ran=res.ran, transient=res.infra, fault=res.fault)
            ctx, _, _ = graph_ctx(max_infra_retries=1, infra_backoff_s=1)
            state = Graph({"a": node}, start="a").run(ctx, {})
            self.assertEqual(state["node"], FAILED)
            self.assertNotIn("failure_machine", state, (out, code))
            self.assertEqual(bench.outcome_of(state, False), "failed")

    def test_the_fault_survives_the_holdout_wrapper_and_the_session_result(self):
        self.assertEqual(tf.nodes.AgentFailed("x", ran=False, transient=True, fault="outage").fault, "outage")
        self.assertEqual(tf.nodes.AgentFailed("x", ran=False, transient=True, fault="bogus").fault, "")

    def test_an_ordinary_failure_is_still_the_builds(self):
        def node(ctx, state):
            raise tf.nodes.AgentFailed("bad", ran=True)
        ctx, _, _ = graph_ctx()
        state = Graph({"a": node}, start="a").run(ctx, {})
        self.assertEqual((state["node"], state.get("failure_machine")), (FAILED, None))
        self.assertEqual(bench.outcome_of(state, False), "failed")


def error_doc(status=None, *, api_error=None, text="boom", subtype="success", is_error=True, cost=0.02, **over) -> str:
    """A made-up result document of a session that ended in an API error (nothing here was seen from a real limit)."""
    doc = {"type": "result", "subtype": subtype, "is_error": is_error, "result": text, "total_cost_usd": cost, **over}
    if status is not None:
        doc["api_error_status"] = status
    if api_error is not None:
        doc["api_error"] = api_error
    return json.dumps(doc)


class A2_AnApiFailureIsReadAndNamed(unittest.TestCase):
    def test_the_status_names_the_fault(self):
        for status, fault in ((401, "login"), (402, "credit"), (429, "limit"), (408, "outage"), (500, "outage"), (529, "outage"), (599, "outage"),
                              (400, ""), (403, ""), (404, ""), (600, ""), (True, ""), ("401", ""), (429.5, ""), (None, "")):
            self.assertEqual(llm.classify_fault(json.loads(error_doc(status))), fault, status)

    def test_the_api_error_field_and_the_text_name_it_when_there_is_no_status(self):
        for kw, fault in (({"api_error": "usage_limit_reached"}, "limit"), ({"text": "Claude usage limit reached|1760000000"}, "limit"),
                          ({"text": "Credit balance is too low"}, "credit"), ({"text": "Invalid API key. Please run /login"}, "login"),
                          ({"text": "OAuth token has expired"}, "login"), ({"text": "API Error: Unable to connect to API (ECONNREFUSED)"}, "outage"),
                          ({"text": "Overloaded"}, "outage"), ({"api_error": "authentication_error"}, "login"),
                          ({"text": "the tests failed and I gave up"}, ""), ({"api_error": 7, "text": 5}, ""), ({"api_error": ["usage_limit_reached"]}, "")):
            self.assertEqual(llm.classify_fault(json.loads(error_doc(**kw))), fault, kw)

    def test_the_status_wins_over_the_words(self):
        self.assertEqual(llm.classify_fault(json.loads(error_doc(529, text="Credit balance is too low"))), "outage")

    def test_an_agent_ending_is_not_read_from_its_words(self):   # a model's own last message can say anything
        for subtype in ("error_max_turns", "error_max_budget_usd", "error_during_execution", "error_max_structured_output_retries"):
            doc = json.loads(error_doc(subtype=subtype, text="usage limit reached; credit balance is too low; please run /login"))
            self.assertEqual(llm.classify_fault(doc), "", subtype)

    def test_a_success_never_has_a_fault(self):
        good = json.dumps({"subtype": "success", "is_error": False, "total_cost_usd": 0.5, "structured_output": {"a": 1},
                           "result": "usage limit reached", "api_error_status": 401, "api_error": "usage_limit_reached"})
        res = llm.parse_result(good, 0, 1.0)
        self.assertEqual((res.ok, res.fault), (True, ""))
        not_error = error_doc(401, is_error=False, text="usage limit reached")   # not an error document, and exit 0
        self.assertEqual(llm.parse_result(not_error, 0, 1.0).fault, "")

    def test_an_error_exit_keeps_its_cost_and_names_the_fault_in_fixed_words(self):
        for status, fault, infra in ((401, "login", False), (402, "credit", False), (429, "limit", True), (503, "outage", True)):
            res = llm.parse_result(error_doc(status, text="SECRET-MARKER scenario text", cost=0.3), 1, 1.0, stderr="SECRET-MARKER")
            self.assertEqual((res.ok, res.ran, res.fault, res.infra), (False, False, fault, infra), status)
            self.assertAlmostEqual(res.cost_usd, 0.3)
            self.assertNotIn("SECRET-MARKER", res.error)
            self.assertIn(llm.FAULT_WORDS[fault], res.error)

    def test_a_connection_error_without_a_status_is_an_outage_not_an_ordinary_failure(self):
        res = llm.parse_result(error_doc(None, text="API Error: Unable to connect to API"), 1, 1.0)
        self.assertEqual((res.fault, res.infra, res.ran), ("outage", True, False))
        res = llm.parse_result(error_doc(None, text="API Error: Unable to connect to API"), 0, 1.0)   # a trusted error document
        self.assertEqual((res.fault, res.infra, res.ran), ("outage", True, True))
        self.assertNotIn("Unable", res.error)

    def test_a_document_that_is_not_trusted_has_no_fault(self):
        for out, code in ((error_doc(401), 137), (error_doc(401), 2), ("not json", 1), ("[1]", 1), (error_doc(401, cost=True), 1),
                          (error_doc(401, cost=float("nan")), 1), (error_doc(401, cost=-1), 1)):
            self.assertEqual(llm.parse_result(out, code, 1.0).fault, "", (out, code))

    def test_what_ok_ran_and_the_charge_are_as_they_were(self):
        res = llm.parse_result(error_doc(401, cost=9.0), 1, 1.0)
        self.assertEqual((res.ok, res.ran, res.cost_usd), (False, False, 1.0))
        res = llm.parse_result(error_doc(401), 0, 1.0)
        self.assertEqual((res.ok, res.ran), (False, True))


class A2_InTheRun(tf.Base):
    def test_a_login_failure_stops_the_run_names_the_remedy_and_gives_the_attempt_back(self):
        state, ctx = self.run_factory(tf.happy_script(implement=lambda ws, n: LLMResult(ok=False, cost_usd=0.2, error="SECRET-MARKER", fault="login")))
        self.assertEqual((state["node"], state["failed_at"], state.get("failure_machine")), (FAILED, "implement", True))
        self.assertIn("log in again", state["failure"])
        self.assertIn("factory resume app --retry", state["failure"])
        self.assertRegex(state["failure"], r"logs/\d+-implement\.json")
        self.assertNotIn("SECRET-MARKER", state["failure"])
        self.assertEqual((state.get("implement_runs", 0), state.get("issue_attempts", {})), (0, {}))
        self.assertAlmostEqual(state["cost_by_node"]["implement"], 0.2)   # the cost stays charged
        self.assertEqual(state["retries"].get("implement", 0), 0)   # no node retry was used
        self.assertEqual(bench.outcome_of(state, False), "stopped")

    def test_a_credit_failure_stops_the_run_and_says_so(self):
        state, _ = self.run_factory(tf.happy_script(implement=lambda ws, n: LLMResult(ok=False, cost_usd=0.2, error="x", fault="credit")))
        self.assertEqual((state["node"], state.get("failure_machine")), (FAILED, True))
        self.assertIn("credit", state["failure"])
        self.assertIn("factory resume app --retry", state["failure"])
        self.assertEqual((state.get("implement_runs", 0), state.get("issue_attempts", {})), (0, {}))

    def test_a_login_failure_in_another_node_stops_the_run_too(self):
        state, _ = self.run_factory(tf.happy_script(research=lambda ws, n: LLMResult(ok=False, cost_usd=0.2, error="x", fault="login")))
        self.assertEqual((state["node"], state["failed_at"], state.get("failure_machine")), (FAILED, "research", True))

    def test_the_run_goes_on_after_the_login_is_back(self):
        state, ctx = self.run_factory(tf.happy_script(implement=lambda ws, n: LLMResult(ok=False, cost_usd=0.2, error="x", fault="login")))
        saved = json.loads(ctx.state_path.read_text())
        reopen(saved)
        state, _ = self.run_factory(tf.happy_script(), state=saved)
        self.assertEqual(state["node"], END)

    def test_an_outage_fault_is_waited_out_like_any_outage(self):
        naps = []
        with tf.mock.patch.object(tf.Ctx, "sleep", lambda ctx, secs: naps.append(secs)):
            outage = LLMResult(ok=False, cost_usd=0.2, error="x", fault="outage", infra=True)
            base = tf.happy_script()["implement"]
            state, _ = self.run_factory(tf.happy_script(implement=lambda ws, n: outage if n == 1 else base(ws, n - 1)))
        self.assertEqual((state["node"], naps), (END, [30]))


T0 = 1_800_000_000.0   # a made-up "now" for the wait arithmetic


class Clock:
    """A wall clock that only the pauses move, so that no test waits."""

    def __init__(self, t: float = T0):
        self.t, self.naps = t, []

    def sleep(self, seconds: float) -> None:
        self.naps.append(seconds)
        self.t += seconds


def limit_ctx(clock: Clock, probes=None, **cfg):
    """A graph context that has the hooks of a real one: a clock, a pause, an event log and, when `probes` is a list, a probe that answers from it
    (an exception in the list is raised; `asked` holds the budget the probe was given). Without `probes` it has no probe at all."""
    saved, events, logs, asked, models = [], [], [], [], []
    attrs = {"cfg": {"max_node_retries": 1, **cfg}, "log": lambda self, m: logs.append(m), "sleep": lambda self, secs: clock.sleep(secs),
             "clock": lambda self: clock.t, "checkpoint": lambda self, s: saved.append(json.loads(json.dumps(s))),
             "event": lambda self, kind, **f: events.append((kind, f))}
    if probes is not None:
        def probe_limit(self, budget, model=""):
            asked.append(budget)
            models.append(model)
            answer = probes.pop(0)
            if isinstance(answer, BaseException):
                raise answer
            return answer
        attrs["probe_limit"] = probe_limit
    ctx = type("C", (), attrs)()
    ctx.saved, ctx.events, ctx.logs, ctx.asked, ctx.models = saved, events, logs, asked, models
    return ctx


def limited(fails: int, model: str = ""):
    """A node that hits the usage limit `fails` times and then goes on."""
    calls = []

    def node(ctx, state):
        calls.append(1)
        if len(calls) <= fails:
            raise tf.nodes.AgentFailed("limit", ran=False, transient=True, fault="limit", model=model)
        return END
    return node, calls


def rejected(resets_in: float | None, cost: float = 0.01) -> limits.Probe:
    return limits.Probe("rejected", None if resets_in is None else T0 + resets_in, cost)


ALLOWED = limits.Probe("allowed", None, 0.01)
UNKNOWN = limits.Probe("unknown", None, 0.01)


def stream(*events: dict, result: dict | None = None) -> str:
    lines = [json.dumps(e) for e in events]
    if result is not None:
        lines.append(json.dumps({"type": "result", **result}))
    return "\n".join(lines) + "\n"


def limit_event(status="rejected", resets=T0 + 3600, **info) -> dict:
    return {"type": "rate_limit_event", "rate_limit_info": {"status": status, "resetsAt": resets, "rateLimitType": "five_hour",
                                                            "isUsingOverage": False, **info}}


class A3_TheStreamAndTheNumbers(unittest.TestCase):
    def test_the_event_is_read(self):
        self.assertEqual(limits.read_stream(stream(limit_event())), ("rejected", T0 + 3600))
        self.assertEqual(limits.read_stream(stream(limit_event("allowed", T0 + 5))), ("allowed", T0 + 5))
        self.assertEqual(limits.read_stream(stream(limit_event("allowed_warning", T0 + 5)))[0], "allowed")

    def test_the_last_event_counts_and_noise_is_skipped(self):
        text = "not json\n[1]\n" + stream({"type": "system"}, limit_event("rejected", T0 + 10), limit_event("allowed", T0 + 20), {"type": "result"})
        self.assertEqual(limits.read_stream(text), ("allowed", T0 + 20))

    def test_nothing_usable_is_unknown(self):
        for text in ("", "garbage", stream({"type": "system"}), stream(limit_event("who knows")), stream({"type": "rate_limit_event"}),
                     stream({"type": "rate_limit_event", "rate_limit_info": "rejected"}), stream(limit_event(status=5))):
            self.assertEqual(limits.read_stream(text)[0], "unknown", text)

    def test_a_reset_that_is_not_a_number_is_dropped_but_the_status_stays(self):
        for bad in ("soon", True, None, [1], float("nan"), float("inf"), 10 ** 400):
            self.assertEqual(limits.read_stream(stream(limit_event(resets=bad))), ("rejected", None), bad)

    def test_a_reset_must_be_near_enough(self):
        self.assertEqual(limits.sane_reset(T0 + 60, T0), T0 + 60)
        self.assertEqual(limits.sane_reset(T0 - 60, T0), T0 - 60)   # a little in the past: the other side's clock
        self.assertEqual(limits.sane_reset(T0 + 7.9 * 86400, T0), T0 + 7.9 * 86400)
        for bad in (T0 - 3600, T0 + 8.5 * 86400, T0 + 10 ** 12, float("nan"), float("inf"), True, "x", None, [T0]):
            self.assertIsNone(limits.sane_reset(bad, T0), bad)

    def test_the_probes_cost_is_the_documents_when_usable_and_the_whole_budget_when_not(self):
        ok = stream(limit_event(), result={"is_error": True, "total_cost_usd": 0.012})
        self.assertEqual(limits.probe_result(ok, 1, 0.05), limits.Probe("rejected", T0 + 3600, 0.012))
        for result in ({"total_cost_usd": float("nan")}, {"total_cost_usd": True}, {"total_cost_usd": -1}, {}):
            self.assertEqual(limits.probe_result(stream(limit_event(), result=result), 0, 0.05).cost_usd, 0.05, result)
        self.assertEqual(limits.probe_result(stream(limit_event(), result={"total_cost_usd": 9.0}), 0, 0.05).cost_usd, 0.05)   # clamped to the budget
        self.assertEqual(limits.probe_result(stream(limit_event()), 0, 0.05).cost_usd, 0.05)   # no result document
        self.assertEqual(limits.probe_result(ok, 137, 0.05).cost_usd, 0.05)   # killed: whatever it printed may be a tool's
        self.assertEqual(limits.probe_result("", 1, 0.05), limits.Probe("unknown", None, 0.05))


class A3_TheWait(unittest.TestCase):
    def run_graph(self, node, ctx, state=None, **kw):
        return Graph({"a": node}, start="a").run(ctx, state if state is not None else {}, **kw)

    def test_a_reset_time_is_waited_for_in_pieces_of_a_minute_and_costs_no_retry_and_no_step(self):
        node, calls = limited(1)
        clock = Clock()
        ctx = limit_ctx(clock, [rejected(2 * 3600)])
        state = self.run_graph(node, ctx, max_steps=1)   # the failed session does not count: one step is all there is
        self.assertEqual((state["node"], len(calls)), (END, 2))
        self.assertEqual(state["retries"], {})
        self.assertEqual(state["infra_retries"], {})
        self.assertEqual(sum(clock.naps), 2 * 3600 + limits.RESET_MARGIN_S)
        self.assertTrue(all(n <= 60 for n in clock.naps), clock.naps[:3])
        self.assertEqual(ctx.asked, [limits.PROBE_BUDGET_USD])
        self.assertEqual(state["limit_wait"]["used_s"], 2 * 3600 + 60)
        self.assertIn("limit_wait", [k for k, _ in ctx.events])
        self.assertTrue(any("usage limit" in m for m in ctx.logs))

    def test_a_probe_that_says_allowed_is_an_ordinary_outage_on_its_counter(self):
        node, calls = limited(1)
        clock = Clock()
        ctx = limit_ctx(clock, [ALLOWED], infra_backoff_s=30)
        state = self.run_graph(node, ctx)
        self.assertEqual((state["node"], len(calls)), (END, 2))
        self.assertEqual(clock.naps, [30])                      # the outage's pause, not a limit wait
        self.assertEqual(state.get("limit_wait", {}).get("used_s", 0), 0)
        self.assertTrue(any(s.get("infra_retries") == {"a": 1} for s in ctx.saved))

    def test_nothing_usable_pauses_and_then_the_node_is_the_test_on_doubling_pauses(self):
        # a probe that answers as the real one does when it has nothing: Probe("unknown")
        node, calls = limited(3)
        clock = Clock()
        ctx = limit_ctx(clock, [UNKNOWN, UNKNOWN, UNKNOWN])
        state = self.run_graph(node, ctx)
        self.assertEqual((state["node"], len(calls)), (END, 4))
        self.assertEqual([sum(clock.naps[i:j]) for i, j in ((0, 1), (1, 3), (3, 7))], [60, 120, 240])   # in pieces of at most a minute
        self.assertEqual(len(ctx.asked), 3)   # one probe per failure; after a pause the session itself is asked
        self.assertEqual(state["infra_retries"], {})

    def test_a_probe_that_always_says_nothing_cannot_keep_the_node_from_running_and_the_bound_holds(self):
        node, calls = limited(100)
        clock = Clock()
        ctx = limit_ctx(clock, [UNKNOWN] * 100, usage_limit_wait_s=3600)
        state = self.run_graph(node, ctx)
        self.assertEqual(state["node"], FAILED)
        self.assertGreater(len(calls), 3)    # the node ran after each pause
        self.assertLessEqual(sum(clock.naps), 3600)
        self.assertIs(state["failure_machine"], True)
        self.assertNotIn("did not lift", state["failure"])   # nothing is known about it: the message says only what was done

    def test_the_pauses_stop_doubling_at_half_an_hour(self):
        node, _ = limited(8)
        clock = Clock()
        ctx = limit_ctx(clock, [UNKNOWN] * 8, usage_limit_wait_s=10 ** 6)
        self.run_graph(node, ctx)
        pieces, got_all = iter(clock.naps), []
        want = [60, 120, 240, 480, 960, 1800, 1800, 1800]
        for w in want:
            got = 0
            while got < w:
                got += next(pieces)
            got_all.append(got)
        self.assertEqual(got_all, want)

    def test_without_a_probe_the_pauses_double_and_the_node_is_the_test(self):
        node, calls = limited(3)
        clock = Clock()
        ctx = limit_ctx(clock)
        self.assertFalse(hasattr(ctx, "probe_limit"))
        state = self.run_graph(node, ctx)
        self.assertEqual((state["node"], len(calls)), (END, 4))
        self.assertEqual(sum(clock.naps), 60 + 120 + 240)
        self.assertEqual(state["infra_retries"], {})
        self.assertEqual(state["retries"], {})

    def test_the_bound_is_all_the_waits_of_a_run_together(self):
        node, calls = limited(10)
        clock = Clock()
        ctx = limit_ctx(clock, usage_limit_wait_s=600)
        state = self.run_graph(node, ctx)
        self.assertEqual((state["node"], state["failed_at"]), (FAILED, "a"))
        self.assertIs(state["failure_machine"], True)
        self.assertIn("usage_limit_wait_s", state["failure"])
        self.assertLessEqual(sum(clock.naps), 600)
        self.assertNotIn("until", state["limit_wait"])
        self.assertEqual(ctx.saved[-1]["node"], FAILED)

    def test_zero_means_stop_at_once(self):
        node, calls = limited(1)
        clock = Clock()
        ctx = limit_ctx(clock, [rejected(60)], usage_limit_wait_s=0)
        state = self.run_graph(node, ctx)
        self.assertEqual((state["node"], len(calls), clock.naps, ctx.asked), (FAILED, 1, [], []))
        self.assertIs(state["failure_machine"], True)
        self.assertIn("usage limit", state["failure"])

    def test_a_reset_beyond_what_is_left_stops_the_run_and_names_the_reset_time(self):
        node, calls = limited(1)
        clock = Clock()
        ctx = limit_ctx(clock, [rejected(5 * 3600)], usage_limit_wait_s=3600)
        state = self.run_graph(node, ctx)
        self.assertEqual((state["node"], clock.naps), (FAILED, []))
        self.assertIs(state["failure_machine"], True)
        self.assertIn(time.strftime("%Y-%m-%d %H:%M", time.localtime(T0 + 5 * 3600)), state["failure"])

    def test_a_forged_or_odd_reset_costs_waiting_time_only_and_within_the_bound(self):
        for bad in (T0 - 86400.0, T0 + 20 * 86400.0, float("nan"), float("inf"), True, "tomorrow", None):
            node, calls = limited(1)
            clock = Clock()
            ctx = limit_ctx(clock, [limits.Probe("rejected", bad, 0.01)], usage_limit_wait_s=3600)
            state = self.run_graph(node, ctx)
            self.assertEqual(state["node"], END, bad)
            self.assertEqual(sum(clock.naps), 60, bad)   # the first doubling pause, then the node itself

    def test_a_probe_that_raises_or_answers_nonsense_is_nothing_usable(self):
        for answer in (RuntimeError("boom"), OSError(5, "x"), None, "rejected", object()):
            node, calls = limited(1)
            clock = Clock()
            ctx = limit_ctx(clock, [answer, ALLOWED])
            state = self.run_graph(node, ctx)
            self.assertEqual(state["node"], END, answer)
            self.assertEqual(sum(clock.naps), 60, answer)   # a probe that cannot answer is no test: after the pause the session itself is

    def test_the_probes_cost_is_charged_and_never_more_than_its_budget(self):
        for cost, charged in ((0.02, 0.02), (9.0, limits.PROBE_BUDGET_USD), (float("nan"), limits.PROBE_BUDGET_USD), (-1.0, 0.0)):
            node, _ = limited(1)
            ctx = limit_ctx(Clock(), [limits.Probe("allowed", None, cost)])
            state = self.run_graph(node, ctx, {"cost_usd": 1.0})
            self.assertAlmostEqual(state["cost_usd"], 1.0 + charged, msg=cost)
            self.assertAlmostEqual(state["cost_by_node"]["limit_probe"], charged, msg=cost)

    def test_a_budget_too_small_for_a_probe_waits_without_one_and_too_small_for_a_session_does_not_wait(self):
        node, calls = limited(1)
        clock = Clock()
        ctx = limit_ctx(clock, [rejected(600)], total_budget_usd=10.0)
        state = self.run_graph(node, ctx, {"cost_usd": 9.88})   # $0.12 left: a session can run, a probe and then a session cannot
        self.assertEqual((state["node"], ctx.asked, sum(clock.naps)), (END, [], 60))
        node, calls = limited(1)
        clock = Clock()
        ctx = limit_ctx(clock, [rejected(600)], total_budget_usd=10.0)
        state = self.run_graph(node, ctx, {"cost_usd": 9.95})
        self.assertEqual((state["node"], clock.naps, len(calls)), (FAILED, [], 1))
        self.assertIn("budget", state["failure"])
        self.assertNotIn("failure_machine", state)

    def test_a_success_forgets_the_pause_but_not_the_time_used(self):
        calls = []

        def node(ctx, state):
            calls.append(1)
            if len(calls) in (1, 3):
                raise tf.nodes.AgentFailed("limit", ran=False, transient=True, fault="limit")
            return "b" if len(calls) == 2 else END
        clock = Clock()
        state = Graph({"a": node, "b": node}, start="a").run(limit_ctx(clock), {})
        self.assertEqual(sum(clock.naps), 60 + 60)   # the second limit starts the pauses again at a minute
        self.assertEqual(state["limit_wait"]["used_s"], 120)

    def test_other_transient_failures_and_other_faults_are_not_waited_for(self):
        for fault in ("", "outage"):
            def node(ctx, state, fault=fault):
                raise tf.nodes.AgentFailed("down", ran=False, transient=True, fault=fault)
            clock = Clock()
            ctx = limit_ctx(clock, [], infra_backoff_s=30, max_infra_retries=1)
            state = self.run_graph(node, ctx)
            self.assertEqual(clock.naps, [30])
            self.assertNotIn("until", state.get("limit_wait", {}))   # no usage-limit wait began (an outage's step refund is booked there, and nothing else)
            self.assertEqual(ctx.asked, [])

    def test_a_state_saved_before_this_change_and_a_damaged_one_are_read(self):
        for book in (None, "x", [1], {"used_s": "a", "until": "b", "kind": 7, "pause_k": -3, "steps": "z"},
                     {"used_s": float("nan"), "until": float("inf"), "kind": "reset", "pause_k": 10 ** 9, "steps": -4}):
            node, calls = limited(1)
            state = {"node": "a"} if book is None else {"node": "a", "limit_wait": book}
            clock = Clock()
            state = self.run_graph(node, limit_ctx(clock), state)
            self.assertEqual(state["node"], END, book)
            self.assertLessEqual(max(clock.naps), 60)


class A3_TheModelThatWasRefused(unittest.TestCase):
    def test_the_probe_asks_with_the_model_whose_session_failed(self):
        node, _ = limited(1, "claude-opus-5-5")
        ctx = limit_ctx(Clock(), [ALLOWED])
        Graph({"a": node}, start="a").run(ctx, {})
        self.assertEqual(ctx.models, ["claude-opus-5-5"])

    def test_every_probe_of_the_wait_uses_it_and_it_survives_in_the_state(self):
        node, _ = limited(1, "claude-opus-5-5")
        node, _ = limited(2, "claude-opus-5-5")
        ctx = limit_ctx(Clock(), [UNKNOWN, UNKNOWN])
        Graph({"a": node}, start="a").run(ctx, {})
        self.assertEqual(ctx.models, ["claude-opus-5-5"] * 2)
        self.assertEqual(ctx.saved[-1]["limit_wait"]["model"], "claude-opus-5-5")

    def test_the_model_stays_in_the_state_for_the_next_failure_of_a_resumed_run(self):
        node, _ = limited(1, "claude-opus-5-5")
        ctx = limit_ctx(Clock(), [UNKNOWN])
        state = Graph({"a": node}, start="a").run(ctx, {})
        self.assertEqual(state["limit_wait"]["model"], "claude-opus-5-5")

    def test_a_damaged_model_is_dropped(self):
        for bad in (7, ["x"], "a\nb", "x" * 500, ""):
            self.assertNotIn("model", limits.book({"limit_wait": {"model": bad}}), bad)

    def test_the_probe_session_uses_that_model_else_the_cheapest_and_the_override_wins(self):
        seen = {}

        def runner(prompt, **kw):
            seen.update(kw)
            return limits.Probe()
        for cfg_models, asked, want in (({}, "claude-opus-5-5", "claude-opus-5-5"), ({}, "", limits.PROBE_MODEL),
                                        ({"limit_probe": "claude-x"}, "claude-opus-5-5", "claude-x")):
            case = A3_TheProbeSession("test_a_timeout_is_charged_like_any_session")
            case.setUp()
            try:
                case.cfg["models"] = {**case.cfg["models"], **cfg_models}
                nodes.limit_probe(case.ctx(llm=runner), 0.05, asked)
            finally:
                case.tearDown()
                case.doCleanups()   # a case set up by hand: its cleanups (the patches its setUp started) are run by hand too
            self.assertEqual(seen["model"], want)

    def test_a_dearer_model_that_answers_allowed_is_charged_at_most_the_cap(self):
        ctx = limit_ctx(Clock(), [limits.Probe("allowed", None, 0.9)])
        state = Graph({"a": limited(1, "claude-opus-5-5")[0]}, start="a").run(ctx, {"cost_usd": 1.0})
        self.assertAlmostEqual(state["cost_by_node"]["limit_probe"], limits.PROBE_BUDGET_USD)


class A3_InterruptAndResume(unittest.TestCase):
    def interrupted_wait(self, resets_in=3600):
        node, calls = limited(1)
        clock = Clock()
        ctx = limit_ctx(clock, [rejected(resets_in)])
        n = []

        def sleep(secs):
            n.append(secs)
            clock.sleep(secs)
            if len(n) == 3:
                raise KeyboardInterrupt
        ctx.sleep = sleep
        with self.assertRaises(KeyboardInterrupt):
            Graph({"a": node}, start="a").run(ctx, {})
        return json.loads(json.dumps(ctx.saved[-1])), clock

    def test_an_interrupt_during_the_wait_keeps_the_deadline(self):
        saved, clock = self.interrupted_wait()
        self.assertEqual(saved["node"], "a")
        self.assertEqual(saved["limit_wait"]["until"], T0 + 3600 + 60)
        self.assertEqual(saved["limit_wait"]["kind"], "reset")

    def test_a_resume_before_the_deadline_waits_only_for_the_rest(self):
        saved, clock = self.interrupted_wait()
        node, calls = limited(0)
        clock2 = Clock(clock.t)
        ctx = limit_ctx(clock2, [])
        state = Graph({"a": node}, start="a").run(ctx, saved)
        self.assertEqual(state["node"], END)
        self.assertEqual(sum(clock2.naps), 3660 - 180)
        self.assertNotIn("until", state["limit_wait"])
        self.assertEqual(ctx.asked, [])     # a reset wait ends in the session itself, not in a probe

    def test_a_resume_after_the_deadline_does_not_wait(self):
        saved, clock = self.interrupted_wait()
        node, calls = limited(0)
        clock2 = Clock(T0 + 10 * 3600)
        state = Graph({"a": node}, start="a").run(limit_ctx(clock2, []), saved)
        self.assertEqual((state["node"], clock2.naps), (END, []))

    def test_a_resume_in_a_doubling_pause_waits_the_rest_and_the_node_is_the_test(self):
        node, calls = limited(1)
        clock = Clock()
        ctx = limit_ctx(clock, [UNKNOWN])

        def sleep(secs):
            clock.sleep(secs)
            raise KeyboardInterrupt
        ctx.sleep = sleep
        with self.assertRaises(KeyboardInterrupt):
            Graph({"a": node}, start="a").run(ctx, {})
        saved = ctx.saved[-1]
        self.assertEqual(saved["limit_wait"]["kind"], "pause")
        ctx2 = limit_ctx(Clock(clock.t), [])
        node2, calls2 = limited(0)
        state = Graph({"a": node2}, start="a").run(ctx2, saved)
        self.assertEqual((state["node"], len(calls2), ctx2.asked), (END, 1, []))

    def test_a_resumed_wait_is_bound_by_the_bound_it_is_resumed_with(self):
        node, _ = limited(0)
        clock = Clock()
        state = {"node": "a", "limit_wait": {"until": T0 + 7 * 86400, "kind": "reset", "used_s": 5}}
        Graph({"a": node}, start="a").run(limit_ctx(clock, [], usage_limit_wait_s=3600), state)
        self.assertLessEqual(sum(clock.naps), 3600)

    def test_an_interrupt_in_the_first_pause_neither_counts_the_step_nor_loses_the_sessions_cost(self):
        node, _ = limited(1)
        clock = Clock()
        ctx = limit_ctx(clock, [rejected(600)])

        def sleep(secs):
            raise KeyboardInterrupt
        ctx.sleep = sleep
        with self.assertRaises(KeyboardInterrupt):
            Graph({"a": node}, start="a").run(ctx, {"cost_usd": 0.5})
        saved = ctx.saved[-1]
        self.assertEqual(saved["steps"] - saved["limit_wait"]["steps"], 0)
        self.assertGreaterEqual(saved["cost_usd"], 0.5)

    def test_the_first_checkpoint_is_before_the_probe(self):
        node, _ = limited(1)
        ctx = limit_ctx(Clock(), [])

        def probe(self, budget, model=""):
            raise KeyboardInterrupt
        type(ctx).probe_limit = probe
        with self.assertRaises(KeyboardInterrupt):
            Graph({"a": node}, start="a").run(ctx, {"cost_usd": 0.5})
        saved = ctx.saved[0]
        self.assertEqual(saved["steps"] - saved["limit_wait"]["steps"], 0)
        self.assertAlmostEqual(ctx.saved[-1]["cost_usd"], 0.5 + limits.PROBE_BUDGET_USD)   # killed mid-probe: charged what it could have spent

    def test_a_deadline_far_in_the_future_in_a_damaged_state_is_not_obeyed(self):
        node, calls = limited(0)
        clock = Clock()
        state = {"node": "a", "limit_wait": {"until": T0 + 10 ** 9, "kind": "reset", "used_s": 5}}
        state = Graph({"a": node}, start="a").run(limit_ctx(clock, []), state)
        self.assertEqual((state["node"], clock.naps), (END, []))

    def test_resume_retry_after_the_bound_was_used_up_starts_the_bound_anew(self):
        node, calls = limited(10)
        state = Graph({"a": node}, start="a").run(limit_ctx(Clock(), usage_limit_wait_s=600), {})
        self.assertEqual(state["node"], FAILED)
        self.assertGreater(state["limit_wait"]["used_s"], 0)
        reopen(state)
        self.assertEqual((state["limit_wait"]["used_s"], state["limit_wait"]["probes"]), (0, 0))
        node2, calls2 = limited(2)
        state = Graph({"a": node2}, start="a").run(limit_ctx(Clock(), usage_limit_wait_s=600), state)
        self.assertEqual(state["node"], END)

    def test_plain_resume_keeps_the_time_already_used(self):
        node, calls = limited(10)
        state = Graph({"a": node}, start="a").run(limit_ctx(Clock(), usage_limit_wait_s=600), {})
        self.assertEqual(state["node"], FAILED)
        used = state["limit_wait"]["used_s"]
        state["node"] = state.pop("failed_at")   # not `reopen`: only the node is put back
        state.pop("failure")
        state.pop("failure_machine")
        state = Graph({"a": limited(10)[0]}, start="a").run(limit_ctx(Clock(), usage_limit_wait_s=600), state)
        self.assertEqual(state["node"], FAILED)
        self.assertEqual(state["limit_wait"]["used_s"], used)

    def test_the_command_line_retry_starts_the_bound_anew_too(self):
        class Cli(tf.Interventions):
            pass
        failed = {**Cli.BASE, "node": FAILED, "failed_at": "review", "failure": "x", "retries": {"review": 3},
                  "limit_wait": {"used_s": 21600.0, "until": T0, "kind": "reset", "pause_k": 4, "probes": 40}}
        runner = Cli("resumed")
        runner.setUp()
        try:
            state, _ = runner.resumed(failed, "--retry")
        finally:
            runner.tearDown()
            runner.doCleanups()   # a case set up by hand: its cleanups (the patches its setUp started) are run by hand too
        self.assertEqual(state["limit_wait"]["used_s"], 0)
        self.assertNotIn("until", state["limit_wait"])


class A3_InTheRun(tf.Base):
    def setUp(self):
        super().setUp()
        self.clock = Clock()
        for name, fake in (("sleep", lambda ctx, secs: self.clock.sleep(secs)), ("clock", lambda ctx: self.clock.t)):
            p = mock.patch.object(tf.Ctx, name, fake, create=True)
            p.start()
            self.addCleanup(p.stop)
        self.answers = []
        p = mock.patch.object(tf.Ctx, "probe_limit", lambda ctx, budget, model="": self.answers.pop(0), create=True)
        p.start()
        self.addCleanup(p.stop)

    def limited_implement(self, fails):
        base = tf.happy_script()["implement"]
        return lambda ws, n: LLMResult(ok=False, cost_usd=0.2, error="x", ran=True, infra=True, fault="limit") if n <= fails else base(ws, n - fails)

    def test_a_limit_in_implement_is_waited_out_and_costs_no_run_and_no_attempt(self):
        self.answers = [rejected(1800)]
        state, ctx = self.run_factory(tf.happy_script(implement=self.limited_implement(2)))
        self.assertEqual(state["node"], END)
        self.assertEqual(state["issue_attempts"], {"001-thing-1.md": 1, "002-thing-2.md": 1})
        self.assertEqual(state["implement_runs"], 2)
        self.assertEqual(state["infra_retries"], {})
        self.assertEqual(state["retries"], {})
        self.assertGreaterEqual(sum(self.clock.naps), 1800 + 60)
        self.assertAlmostEqual(state["cost_by_node"]["limit_probe"], 0.01)
        events = [json.loads(line) for line in (ctx.run_dir / "events.jsonl").read_text().splitlines()]
        self.assertIn("limit_wait", [e["kind"] for e in events])

    def test_the_session_text_of_a_limit_is_not_in_the_state(self):
        text = "SECRET-MARKER"
        self.cfg["usage_limit_wait_s"] = 0
        res = llm.parse_result(error_doc(429, text=text), 1, 1.0)
        state, ctx = self.run_factory(tf.happy_script(implement=lambda ws, n: res))
        self.assertEqual(state["node"], FAILED)
        self.assertNotIn(text, ctx.state_path.read_text())

    def test_a_limit_fault_reaches_the_graph_from_the_session_result(self):
        res = llm.parse_result(error_doc(429), 1, 1.0)
        self.assertEqual((res.fault, res.infra), ("limit", True))
        self.answers = [ALLOWED]
        base = tf.happy_script()["implement"]
        state, _ = self.run_factory(tf.happy_script(implement=lambda ws, n: res if n == 1 else base(ws, n - 1)))
        self.assertEqual(state["node"], END)
        self.assertEqual(self.clock.naps, [30])   # allowed: an ordinary outage after all


class A3_TheStatusAndTheEvent(tf.Base):
    def status(self, book):
        state = {"slug": "app", "node": "implement", "cost_usd": 1.0, **({} if book is None else {"limit_wait": book})}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.print_status(state, self.ws)
        return out.getvalue()

    def test_status_says_what_the_run_waits_for_and_until_when(self):
        until = time.time() + 3600
        text = self.status({"until": until, "kind": "reset", "used_s": 10})
        self.assertIn("usage limit", text)
        self.assertIn(time.strftime("%Y-%m-%d %H:%M", time.localtime(until)), text)

    def test_status_of_a_run_that_waits_for_nothing_or_whose_wait_is_over_says_nothing(self):
        for book in (None, {"until": time.time() - 10, "kind": "reset"}, {"used_s": 5}, {"until": "x"}, "x", {"until": float("nan")}):
            self.assertNotIn("usage limit", self.status(book), book)

    def test_the_event_kind_is_known(self):
        self.assertIn("limit_wait", cli.EVENT_KINDS)


class A3_TheLoginWarning(unittest.TestCase):
    def test_the_log_warns_when_the_stored_login_will_not_outlast_the_wait(self):
        ctx = limit_ctx(Clock(), [rejected(7200)])
        ctx.session_sandbox = object()
        node, _ = limited(1)
        with mock.patch.object(sandbox, "login_problem", return_value="the stored Claude login expires in 5 minutes") as problem:
            Graph({"a": node}, start="a").run(ctx, {})
        self.assertTrue(any("warning" in m and "login" in m for m in ctx.logs), ctx.logs)
        self.assertGreaterEqual(problem.call_args.kwargs["within"], 7200)

    def test_no_warning_without_a_sandbox_or_when_the_login_lasts(self):
        node, _ = limited(1)
        ctx = limit_ctx(Clock(), [rejected(7200)])
        with mock.patch.object(sandbox, "login_problem", return_value="x") as problem:
            Graph({"a": node}, start="a").run(ctx, {})
        self.assertFalse(problem.called)
        node, _ = limited(1)
        ctx = limit_ctx(Clock(), [rejected(7200)])
        ctx.session_sandbox = object()
        with mock.patch.object(sandbox, "login_problem", return_value=None):
            Graph({"a": node}, start="a").run(ctx, {})
        self.assertFalse(any("warning" in m for m in ctx.logs))


class A3_TheProbeSession(tf.Base):
    """`nodes.limit_probe`: what the real probe asks of the CLI. The runner is a fake: no test calls the real claude."""

    def probe(self, runner, **cfg):
        self.cfg.update(cfg)
        ctx = self.ctx(llm=runner)
        return ctx, nodes.limit_probe(ctx, limits.PROBE_BUDGET_USD)

    def test_the_probe_is_the_cheapest_model_with_no_tools_no_plugin_few_cents_in_an_empty_directory(self):
        seen = {}

        def runner(prompt, **kw):
            seen.update(kw, prompt=prompt, entries=sorted(p.name for p in Path(kw["cwd"]).iterdir()))
            return kw["parse"](stream(limit_event(), result={"is_error": True, "total_cost_usd": 0.004}), 1, kw["budget"], stderr="")
        ctx, res = self.probe(runner)
        self.assertEqual(res, limits.Probe("rejected", T0 + 3600, 0.004))
        self.assertEqual(seen["model"], limits.PROBE_MODEL)
        self.assertEqual((seen["tools"], seen["allowed"], seen["plugin_dir"], seen["schema"]), ([], [], None, None))
        self.assertEqual(seen["output_format"], "stream-json")
        self.assertLessEqual(seen["budget"], 0.05)
        self.assertEqual(seen["entries"], [])
        self.assertFalse(Path(seen["cwd"]).exists())   # removed again
        self.assertNotEqual(Path(seen["cwd"]).resolve(), self.ws.resolve())
        self.assertLessEqual(seen["timeout"], 120)
        self.assertIs(seen["persist"], False)
        self.assertNotIn(str(self.ws), seen["prompt"])

    def test_with_a_sandbox_the_probe_runs_under_the_session_policy_and_a_home_of_its_own(self):
        policy = sandbox.Policy(home=Path(self.tmp.name) / "sb" / "home", home_readable=(), deny_read=(), writable=(), network=True)
        seen = {}

        def runner(prompt, **kw):
            seen.update(kw)
            return limits.Probe("unknown", None, 0.0)
        ctx = self.ctx(llm=runner)
        with mock.patch.object(tf.Ctx, "session_sandbox", policy):
            nodes.limit_probe(ctx, 0.05)
        self.assertIsNotNone(seen["sandbox"])
        self.assertNotEqual(seen["sandbox"].home, policy.home)

    def test_a_timeout_is_charged_like_any_session(self):
        _, res = self.probe(lambda prompt, **kw: LLMResult(ok=False, cost_usd=kw["budget"], error="timed out", infra=True))
        self.assertEqual(res, limits.Probe("unknown", None, limits.PROBE_BUDGET_USD))

    def test_a_runner_that_raises_is_nothing_usable_and_never_raises_into_the_run(self):
        for exc in (RuntimeError("x"), OSError(2, "gone"), ValueError("v"), TypeError("kw")):
            def runner(prompt, exc=exc, **kw):
                raise exc
            _, res = self.probe(runner)
            self.assertEqual(res.status, "unknown", exc)

    def test_the_fake_that_cannot_take_the_probes_arguments_is_nothing_usable_too(self):
        _, res = self.probe(tf.FakeLLM({}))
        self.assertEqual(res.status, "unknown")


class A2_TheWordsForALimit(unittest.TestCase):
    def kind(self, text):
        return llm.classify_fault(json.loads(error_doc(text=text)))

    def test_the_variants_of_a_limit_are_read(self):
        for text in ("You've hit your weekly limit", "You've hit your session limit", "You have hit your limit", "5-hour limit reached",
                     "Claude usage limit reached|1760000000", "Weekly limit reached, resets Mon", "Opus limit reached", "Too many requests",
                     "rate_limit_error", "You've reached your usage limit", "Daily limit exceeded"):
            self.assertEqual(self.kind(text), "limit", text)

    def test_an_ordinary_failure_that_mentions_a_limit_is_not_one(self):
        for text in ("reached maximum number of turns", "file size limit", "the output token limit was hit", "context limit exceeded by the file",
                     "limit the scope of the change", "unlimited", "the session limit is enforced", "monthly spend limit",
                     "I added rate limiting to the server; the session limit is enforced", "set a daily limit of 5 in the config", "usage limits are documented", "Reached the limit of retries for the test"):
            self.assertEqual(self.kind(text), "", text)

    def test_the_order_of_the_kinds_is_kept(self):
        self.assertEqual(self.kind("Credit balance is too low; you've hit your weekly limit"), "credit")
        self.assertEqual(self.kind("Invalid API key; too many requests"), "login")
        self.assertEqual(self.kind("Too many requests, the API is overloaded"), "limit")

    def test_a_long_text_does_not_hold_the_matcher(self):
        started = time.monotonic()
        self.kind("hit your " + "a " * 100000)
        self.assertLess(time.monotonic() - started, 1)


class A3_Config(tf.Base):
    def test_the_shipped_key_and_its_default(self):
        self.assertEqual(cli.load_config()["usage_limit_wait_s"], 6 * 3600)

    def load_with(self, line):
        text = (tf.ROOT / "config.toml").read_text().replace("usage_limit_wait_s = 21600", line)
        path = Path(self.tmp.name) / "c.toml"
        path.write_text(text)
        return cli.load_config(path=path)

    def test_the_key_is_checked_at_load(self):
        self.assertEqual(self.load_with("usage_limit_wait_s = 0")["usage_limit_wait_s"], 0)
        for bad in ("-1", "1.5", "true", '"6h"', "[1]", "2592001"):
            with self.assertRaises(SystemExit, msg=bad) as e:
                self.load_with(f"usage_limit_wait_s = {bad}")
            self.assertIn("usage_limit_wait_s", str(e.exception), bad)

    def test_a_config_without_the_key_gets_the_default(self):
        text = (tf.ROOT / "config.toml").read_text().replace("usage_limit_wait_s = 21600", "")
        path = Path(self.tmp.name) / "c.toml"
        path.write_text(text)
        self.assertEqual(cli.load_config(path=path)["usage_limit_wait_s"], 21600)

    def test_a_bench_variant_may_not_set_it(self):
        self.assertIn("usage_limit_wait_s", variants.PROTECTED)
        self.assertNotIn("usage_limit_wait_s", variants.KEYS)


def gone(pid: int, wait: float = 5.0) -> bool:
    """Whether the process is dead (a zombie that nobody has reaped yet is dead too)."""
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        try:
            state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
        except (OSError, IndexError):
            return True
        if state in ("Z", "X"):
            return True
        time.sleep(0.05)
    return False


class A4_CtrlCLeavesNothingRunning(unittest.TestCase):
    """Each of the three runs a command in a process group of its own. An exception while it is waited for (Ctrl-C) used to leave it working."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="survival-"))
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(self.dir)]))
        self.pidfile = self.dir / "pid"
        # a shell that starts a grandchild, tells its pid and waits for it: the group is the shell and the sleeper
        self.script = f"sleep 300 & echo $! > {self.pidfile}.tmp; mv {self.pidfile}.tmp {self.pidfile}; wait"

    def pid_of_grandchild(self) -> int:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if self.pidfile.exists():
                return int(self.pidfile.read_text())
            time.sleep(0.02)
        self.fail("the command never started")

    def interrupt_when_started(self):
        def interrupt(*a, **k):
            self.pid_of_grandchild()
            raise KeyboardInterrupt
        return interrupt

    def test_a_session_is_killed_with_its_whole_group(self):
        with mock.patch.object(llm, "_talk", self.interrupt_when_started()):
            with self.assertRaises(KeyboardInterrupt):
                llm._run(["sh", "-c", self.script], "p", cwd=self.dir, timeout=60, log_path=self.dir / "log.json", sandbox=None, env=None, budget=1.0)
        self.assertTrue(gone(self.pid_of_grandchild()))

    def test_a_gate_command_is_killed_with_its_whole_group(self):
        with mock.patch.object(procio, "pump", self.interrupt_when_started()):   # the wait is `procio.pump`
            with self.assertRaises(KeyboardInterrupt):
                gate._run_cmd(self.script, self.dir, 60, None, {})
        self.assertTrue(gone(self.pid_of_grandchild()))

    def test_a_toolbox_host_command_is_killed_with_its_whole_group(self):
        with mock.patch.object(procio, "pump", self.interrupt_when_started()):   # the wait is `procio.pump`
            with self.assertRaises(KeyboardInterrupt):
                toolbox._host(self.script, 60, self.dir)
        self.assertTrue(gone(self.pid_of_grandchild()))

    def test_any_exception_kills_the_group_not_only_an_interrupt(self):
        def boom(*a, **k):
            self.pid_of_grandchild()
            raise RuntimeError("boom")
        with mock.patch.object(llm, "_talk", boom):
            with self.assertRaises(RuntimeError):
                llm._run(["sh", "-c", self.script], "p", cwd=self.dir, timeout=60, log_path=self.dir / "log.json", sandbox=None, env=None, budget=1.0)
        self.assertTrue(gone(self.pid_of_grandchild()))

    def test_the_timeout_paths_and_the_normal_paths_are_as_they_were(self):
        code, out = toolbox._host("echo hi", 10, self.dir)
        self.assertEqual((code, out.strip()), (0, "hi"))
        code, out = gate._run_cmd("echo hi; exit 3", self.dir, 10, None, {})
        self.assertEqual((code, out.strip()), (3, "hi"))
        code, out = toolbox._host("sleep 30", 1, self.dir)
        self.assertEqual(code, 124)

    def test_kill_group_of_a_process_that_is_already_gone_is_quiet(self):
        proc = subprocess.Popen(["true"], start_new_session=True)
        proc.wait()
        procio.kill_group(proc)


STAND_IN = """#!/bin/sh
# stands in for systemd-inhibit: records what it was given and runs the command, as the real one does once it holds the lock
echo "$@" > "$STAND_IN_DIR/args"
echo $$ > "$STAND_IN_DIR/pid.tmp"; mv "$STAND_IN_DIR/pid.tmp" "$STAND_IN_DIR/pid"
while [ "${1#--}" != "$1" ]; do shift; done
exec "$@"
"""
REFUSING = """#!/bin/sh
echo "Failed to connect to bus: no thanks" >&2
exit 1
"""
HANGING = """#!/bin/sh
echo $$ > "$STAND_IN_DIR/pid"
exec sleep 300
"""


class A5_TheMachineDoesNotSleepUnderARun(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="survival-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.warned = []
        self.env = mock.patch.dict(os.environ, {"STAND_IN_DIR": str(self.dir)})
        self.env.start()
        self.addCleanup(self.env.stop)

    def install(self, text: str = STAND_IN, name: str = "systemd-inhibit") -> Path:
        bin_dir = self.dir / "bin"
        bin_dir.mkdir(exist_ok=True)
        exe = bin_dir / name
        exe.write_text(text)
        exe.chmod(0o755)
        patch = mock.patch.dict(os.environ, {"PATH": f"{bin_dir}:{os.environ['PATH']}"})
        patch.start()
        self.addCleanup(patch.stop)
        return exe

    def holder_pid(self) -> int:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if (self.dir / "pid").exists():
                return int((self.dir / "pid").read_text())
            time.sleep(0.02)
        self.fail("the stand-in never ran")

    def lock(self):
        return inhibit.SleepLock("a run", warn=self.warned.append)

    def test_the_lock_is_taken_with_the_documented_command_and_goes_when_the_block_ends(self):
        self.install()
        with self.lock() as lock:
            self.assertTrue(lock.held)
            pid = self.holder_pid()
            self.assertFalse(gone(pid, 0.2))
            args = (self.dir / "args").read_text()
            self.assertIn("--what=idle:sleep", args)
            self.assertIn("--mode=block", args)
            self.assertTrue(args.split()[-1].endswith("cat"), args)
        self.assertTrue(gone(pid))
        self.assertEqual(self.warned, [])

    def test_the_holder_ends_by_itself_when_the_write_end_is_closed_not_by_the_kill(self):
        self.install()
        lock = self.lock()
        with lock:
            proc = lock._proc
            self.holder_pid()
        started = time.monotonic()
        self.assertEqual(proc.returncode, 0)   # `cat` read the end of its input; a kill after the five-second wait would say -9
        self.assertLess(time.monotonic() - started, 1)

    def test_the_read_end_is_closed_once_when_the_tool_cannot_be_started(self):
        exe = self.install()
        exe.write_text("not an executable format\n")   # exec fails with ENOEXEC from Popen
        closed = []
        real = os.close
        with mock.patch.object(inhibit.os, "close", side_effect=lambda fd: (closed.append(fd), real(fd))[1]):
            with self.lock() as lock:
                self.assertFalse(lock.held)
        self.assertEqual(len(closed), len(set(closed)), closed)

    def test_a_machine_without_the_tool_gets_one_warning_and_the_block_runs(self):
        with mock.patch.dict(os.environ, {"PATH": str(self.dir)}):
            ran = []
            with self.lock() as lock:
                ran.append(lock.held)
        self.assertEqual(ran, [False])
        self.assertEqual(len(self.warned), 1)
        self.assertIn("systemd-inhibit", self.warned[0])

    def test_a_machine_that_refuses_gets_one_warning_and_nothing_is_left_running(self):
        self.install(REFUSING)
        ran = []
        with self.lock() as lock:
            ran.append(lock.held)
        self.assertEqual(ran, [False])
        self.assertEqual(len(self.warned), 1)
        self.assertIn("exit 1", self.warned[0])
        self.assertIn("no thanks", self.warned[0])

    def test_a_tool_that_never_answers_is_killed_and_warned_about(self):
        self.install(HANGING)
        started = time.monotonic()
        with mock.patch.object(inhibit, "HANDSHAKE_S", 0.4):
            with self.lock() as lock:
                self.assertFalse(lock.held)
        self.assertEqual(len(self.warned), 1)
        self.assertLess(time.monotonic() - started, 15)
        self.assertTrue(gone(self.holder_pid()))

    def test_the_write_end_is_not_inheritable_and_reaches_neither_the_holder_nor_a_session(self):
        self.install()
        with self.lock() as lock:
            fd = lock._write_fd
            self.assertFalse(os.get_inheritable(fd))
            pipe = os.readlink(f"/proc/self/fd/{fd}")
            holder = self.holder_pid()
            holding = [n for n in os.listdir(f"/proc/{holder}/fd") if os.readlink(f"/proc/{holder}/fd/{n}") == pipe]
            self.assertEqual(holding, ["0"])   # the read end, as its stdin: not the write end
            listing = self.dir / "session.json"
            llm._run(["sh", "-c", "ls -l /proc/$$/fd"], "p", cwd=self.dir, timeout=30, log_path=listing, sandbox=None, env=None, budget=1.0)
            self.assertNotIn(pipe, listing.read_text())
            plain = subprocess.run(["sh", "-c", "ls -l /proc/$$/fd"], capture_output=True, text=True).stdout   # and a command the way gate.py starts one
            self.assertNotIn(pipe, plain)

    def test_a_killed_orchestrator_releases_the_lock(self):
        self.install()
        code = ("import sys, time\n"
                "sys.path.insert(0, %r)\n"
                "from factory import inhibit\n"
                "with inhibit.SleepLock('a run', warn=lambda m: print('WARN', m, flush=True)) as lock:\n"
                "    print('held' if lock.held else 'not held', flush=True)\n"
                "    time.sleep(300)\n" % str(tf.ROOT))
        child = subprocess.Popen([sys.executable, "-B", "-c", code], stdout=subprocess.PIPE, text=True, env=os.environ.copy())
        self.addCleanup(child.kill)
        self.addCleanup(child.stdout.close)
        self.assertEqual(child.stdout.readline().strip(), "held")
        holder = self.holder_pid()
        self.assertFalse(gone(holder, 0.3))
        child.send_signal(signal.SIGKILL)   # no `finally`, no atexit: only the kernel closes what the orchestrator held
        child.wait()
        self.assertTrue(gone(holder), "the holder outlived the orchestrator")

    def test_the_real_tool_when_this_machine_has_one_that_works(self):
        if shutil.which("systemd-inhibit") is None:
            self.skipTest("no systemd-inhibit on this machine")
        with inhibit.SleepLock("software-factory test", warn=self.warned.append) as lock:
            if not lock.held:
                self.skipTest(f"this machine refuses the lock: {self.warned}")
            listed = subprocess.run(["systemd-inhibit", "--list", "--no-pager"], capture_output=True, text=True)
            if listed.returncode == 0:
                self.assertIn(inhibit.WHO, listed.stdout)
            holder = lock._proc.pid
        self.assertTrue(gone(holder))
        listed = subprocess.run(["systemd-inhibit", "--list", "--no-pager"], capture_output=True, text=True)
        if listed.returncode == 0:
            self.assertNotIn("software-factory test", listed.stdout)

    def test_the_hold_follows_the_configuration(self):
        self.install()
        for cfg in ({}, {"prevent_sleep": False}, {"prevent_sleep": "yes"}):
            with inhibit.hold(cfg, "a run", self.warned.append) as lock:
                self.assertIsNone(lock, cfg)
        self.assertFalse((self.dir / "pid").exists())
        with inhibit.hold({"prevent_sleep": True}, "a run", self.warned.append) as lock:
            self.assertTrue(lock.held)


class A5_InTheRun(tf.Base):
    """`cli.run` holds the lock around the graph (and `factory bench` runs its trials through `cli.run`, so it has it too)."""

    def setUp(self):
        super().setUp()
        self.cfg["builds_dir"] = str(self.ws.parent)
        self.dir = Path(tempfile.mkdtemp(prefix="survival-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        bin_dir = self.dir / "bin"
        bin_dir.mkdir()
        exe = bin_dir / "systemd-inhibit"
        exe.write_text(STAND_IN)
        exe.chmod(0o755)
        env = mock.patch.dict(os.environ, {"STAND_IN_DIR": str(self.dir), "PATH": f"{bin_dir}:{os.environ['PATH']}"})
        env.start()
        self.addCleanup(env.stop)

    def run_with(self, **cfg):
        seen = {}

        def fake_graph_run(ctx, state):
            pid_file = self.dir / "pid"
            seen["holder"] = int(pid_file.read_text()) if pid_file.exists() else None
            seen["alive"] = seen["holder"] is not None and not gone(seen["holder"], 0.1)
            return {**state, "node": END, "tag": "t", "outcome": "complete"}
        graph = mock.Mock()
        graph.run.side_effect = fake_graph_run
        with mock.patch.object(cli, "build_graph", return_value=graph), mock.patch.object(cli, "check_sandbox"), \
             mock.patch.object(gitops, "configure"), contextlib.redirect_stdout(io.StringIO()):
            code = cli.run(self.ws, {"slug": "app", "idea": "x", "node": "implement", "cost_usd": 0.0}, {**self.cfg, **cfg})
        return code, seen

    def test_the_lock_is_held_while_the_graph_runs_and_gone_after(self):
        code, seen = self.run_with(prevent_sleep=True)
        self.assertTrue(seen["alive"])
        self.assertTrue(gone(seen["holder"]))

    def test_the_login_is_checked_inside_the_lock_and_the_inhibitor(self):
        seen = {}

        def check_login(ctx, state):
            lock = ctx.run_dir / "lock"
            seen["locked"] = lock.exists() and lock.read_text().strip() == str(os.getpid())
            pid_file = self.dir / "pid"
            seen["holder"] = int(pid_file.read_text()) if pid_file.exists() else None
            seen["alive"] = seen["holder"] is not None and not gone(seen["holder"], 0.1)
            seen["state"] = state
        graph = mock.Mock()
        graph.run.side_effect = lambda ctx, state: {**state, "node": END, "tag": "t", "outcome": "complete"}
        with mock.patch.object(cli, "build_graph", return_value=graph), mock.patch.object(cli, "check_sandbox"), mock.patch.object(cli, "check_login", check_login), \
             mock.patch.object(gitops, "configure"), contextlib.redirect_stdout(io.StringIO()):
            cli.run(self.ws, {"slug": "app", "idea": "x", "node": "implement", "cost_usd": 0.0}, {**self.cfg, "prevent_sleep": True})
        self.assertTrue(seen["locked"])
        self.assertTrue(seen["alive"])   # the machine is held awake while the login is waited for
        self.assertEqual(seen["state"]["slug"], "app")   # the run's own state: the wait is timed and the renewal charged to it

    def test_nothing_is_started_when_it_is_off(self):
        code, seen = self.run_with(prevent_sleep=False)
        self.assertIsNone(seen["holder"])

    def test_the_lock_is_released_when_the_run_raises(self):
        graph = mock.Mock()
        graph.run.side_effect = KeyboardInterrupt
        with mock.patch.object(cli, "build_graph", return_value=graph), mock.patch.object(cli, "check_sandbox"), \
             mock.patch.object(gitops, "configure"), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(KeyboardInterrupt):
                cli.run(self.ws, {"slug": "app", "idea": "x", "node": "implement", "cost_usd": 0.0}, {**self.cfg, "prevent_sleep": True})
        self.assertTrue(gone(int((self.dir / "pid").read_text())))

    def test_the_base_of_the_suite_starts_no_real_tool(self):
        self.assertIs(self.cfg.get("prevent_sleep"), False)


class A5_Config(tf.Base):
    def test_the_shipped_key_is_on(self):
        self.assertIs(cli.load_config()["prevent_sleep"], True)

    def test_the_key_is_checked_at_load(self):
        for bad in ('"yes"', "1", "[true]"):
            text = (tf.ROOT / "config.toml").read_text().replace("prevent_sleep = true", f"prevent_sleep = {bad}")
            path = Path(self.tmp.name) / "c.toml"
            path.write_text(text)
            with self.assertRaises(SystemExit, msg=bad) as e:
                cli.load_config(path=path)
            self.assertIn("prevent_sleep", str(e.exception))

    def test_a_config_without_the_key_gets_the_default_and_a_variant_may_not_set_it(self):
        text = (tf.ROOT / "config.toml").read_text().replace("prevent_sleep = true", "")
        path = Path(self.tmp.name) / "c.toml"
        path.write_text(text)
        self.assertIs(cli.load_config(path=path)["prevent_sleep"], True)
        self.assertIn("prevent_sleep", variants.PROTECTED)



class ToldOnce(unittest.TestCase):
    def test_a_run_that_is_taken_up_and_fails_before_any_node_is_told_again(self):
        ctx = limit_ctx(Clock(), [])
        state = {"node": "a", "steps": 1, "verdict_told": True, "retries": {}}
        with mock.patch.object(Graph, "_verdict") as verdict:
            state = Graph({"a": lambda c, s: END}, start="a").run(ctx, state, max_steps=0)
            Graph({"a": lambda c, s: END}, start="a").run(ctx, state)   # taken up as it ended: not again
        self.assertEqual((state["node"], verdict.call_count), ("FAILED", 1))


class FullDisk(unittest.TestCase):
    def test_no_space_in_a_node_is_the_machines_and_is_not_retried(self):
        for code in (errno.ENOSPC, errno.EDQUOT):
            calls: list[int] = []

            def node(ctx, state, calls=calls, code=code):
                calls.append(1)
                raise OSError(code, "full")
            ctx = limit_ctx(Clock(), [])
            ctx.record_error = mock.Mock(side_effect=OSError(code, "full"))
            state = Graph({"a": node}, start="a").run(ctx, {})
            self.assertEqual((len(calls), state["node"], state.get("failure_machine"), state["failed_at"]), (1, "FAILED", True, "a"))
            self.assertIn("--retry", state["failure"])



class FullDiskFromGitAndOurWrites(unittest.TestCase):
    def git(self, said: str):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(gitops, "_argv", lambda args: ["sh", "-c", f"echo \"{said}\" >&2; exit 128"]), \
             mock.patch.object(gitops, "_policy", None), mock.patch.object(gitops, "_required", False):
            gitops.git(Path(d), "add", "-A")

    def test_gits_words_for_it_are_an_error_of_the_disk_also_through_an_orchestrated_call(self):
        for said in ("fatal: unable to write loose object file: No space left on device", "error: file write error (Disk quota exceeded)"):
            with self.assertRaises(OSError) as got:
                self.git(said)
            self.assertIn(got.exception.errno, (errno.ENOSPC, errno.EDQUOT))

            @gitops.orchestrated
            def step(said=said):
                self.git(said)
            with self.assertRaises(OSError):
                step()
        with self.assertRaises(RuntimeError):
            self.git("error: pathspec 'x: No space left on device' did not match")

    def test_a_document_that_cannot_be_written_for_it_is_no_error_of_the_session(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(nodes.safefs, "write", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            with self.assertRaises(OSError):
                nodes.put(Path(d), Path(d) / "a.md", "x")

    def test_the_same_words_in_the_output_of_a_test_run_are_retried_like_any_red(self):
        calls: list[int] = []

        def node(ctx, state):
            calls.append(1)
            raise tf.nodes.NodeError("RED: OSError: [Errno 28] No space left on device")
        state = Graph({"a": node}, start="a").run(limit_ctx(Clock(), []), {})
        self.assertEqual((len(calls) > 1, state.get("failure_machine")), (True, None))


if __name__ == "__main__":
    unittest.main()


class A4_ACutOffAttemptIsNotCharged(tf.Base):
    """The orchestrator is stopped (a signal becomes KeyboardInterrupt) while an implement attempt is in flight: the state that is checkpointed then gives
    back the run, the attempt and the step that were counted for it, so a resume starts that attempt again and the build loses no try."""

    def interrupted_run(self, at: int = 2):
        base = tf.happy_script()
        real = base["implement"]

        def implement(ws, n):
            if n == at:
                raise KeyboardInterrupt
            return real(ws, n)
        state = {"slug": "app", "idea": "a test app", "cost_usd": 0.0}
        with self.assertRaises(KeyboardInterrupt):
            self.run_factory({**base, "implement": implement}, state=state, max_attempts_per_issue=2)
        return state, base

    def test_the_cut_off_attempt_is_not_counted_and_the_resume_starts_it_at_the_same_number(self):
        state, base = self.interrupted_run()
        self.assertEqual(state["node"], "implement")
        self.assertEqual(len(state["issue_attempts"]), 1)   # issue 001 ended and is counted once; issue 002 was cut off and is not there
        self.assertEqual(state["implement_runs"], 1)
        steps = state["steps"]
        self.assertGreater(state["cost_usd"], 0)   # what the session cost stays charged
        final, ctx = self.run_factory(base, state=state, max_attempts_per_issue=2)
        self.assertEqual(final["node"], END)
        self.assertEqual(sum(final["issue_attempts"].values()), 2)   # each issue once: the resumed attempt is its first
        self.assertEqual(final["implement_runs"], 2)
        self.assertGreater(final["steps"], steps)

    def test_an_attempt_that_ended_and_was_followed_by_a_kill_is_still_counted_once(self):
        state, _ = self.interrupted_run(at=2)
        self.assertEqual(sum(state["issue_attempts"].values()), 1)
        self.assertEqual(state["implement_runs"], 1)

    def test_the_other_bounded_counters_are_not_moved_by_an_interrupt(self):
        state, _ = self.interrupted_run()
        self.assertEqual(state["retries"], {})
        self.assertEqual(state.get("infra_retries", {}), {})
        self.assertNotIn("review_rounds", state)
        self.assertEqual(state.get("plan_revisions", 0), 0)

    def test_a_graph_node_that_charged_a_counter_and_was_interrupted_gives_it_back(self):
        def node(ctx, state):
            state["implement_runs"] = state.get("implement_runs", 0) + 1
            state.setdefault("issue_attempts", {})["x"] = state.get("issue_attempts", {}).get("x", 0) + 1
            raise KeyboardInterrupt
        ctx, saved, _ = graph_ctx()
        state = {"implement_runs": 3, "issue_attempts": {"x": 1, "y": 2}}
        with self.assertRaises(KeyboardInterrupt):
            Graph({"a": node}, start="a").run(ctx, state)
        self.assertEqual((saved[-1]["implement_runs"], saved[-1]["issue_attempts"]), (3, {"x": 1, "y": 2}))
        self.assertEqual((saved[-1]["steps"], limits.steps_refunded(saved[-1])), (1, 1))   # the step number is spent (the next session log has its own), the bound's count is not

    def test_everything_an_attempt_changes_before_it_ends_is_put_back_together(self):
        def node(ctx, state):
            state["implement_runs"] = 9
            state.setdefault("gate_claims", {})["x"] = 1
            state.setdefault("failure_sigs", {}).setdefault("x", []).append("sig")
            state.setdefault("holdout_hint_used", []).append("x")
            state.setdefault("gate_failure", {})["x"] = "red"
            state.setdefault("gate_failure_kind", {})["x"] = "red"
            state.setdefault("attempt_report", {})["x"] = "r"
            state["cost_usd"] = 5.0
            raise KeyboardInterrupt
        ctx, saved, _ = graph_ctx()
        state = {"implement_runs": 1, "failure_sigs": {"x": ["old"]}, "gate_failure": {"x": "earlier"}, "cost_usd": 1.0}
        with self.assertRaises(KeyboardInterrupt):
            Graph({"a": node}, start="a").run(ctx, state)
        got = saved[-1]
        self.assertEqual((got["implement_runs"], got["failure_sigs"], got["gate_failure"]), (1, {"x": ["old"]}, {"x": "earlier"}))
        for key in ("gate_claims", "holdout_hint_used", "gate_failure_kind", "attempt_report"):
            self.assertNotIn(key, got)
        self.assertEqual(got["cost_usd"], 5.0)   # the cost of the cut-off session stays charged

    def test_an_outage_with_no_pause_is_not_waited_on_and_is_no_step_of_the_bound(self):
        calls = []
        ctx, _, naps = graph_ctx(max_infra_retries=2, infra_backoff_s=0, infra_wait_s=7200)
        state = Graph({"a": always_down(calls)}, start="a").run(ctx, {"slug": "demo"}, )
        self.assertEqual((len(calls), naps), (3, [0, 0]))
        self.assertIs(state["failure_machine"], True)
        self.assertIn("stopped for the environment", state["failure"])
        self.assertNotIn("step limit", state["failure"])

    def test_the_tries_of_a_dead_network_do_not_use_the_step_limit(self):
        calls = []
        ctx, _, naps = graph_ctx(max_infra_retries=2, infra_backoff_s=30, infra_wait_s=3000)
        state = Graph({"a": always_down(calls)}, start="a").run(ctx, {"slug": "demo"}, max_steps=3)
        self.assertGreater(len(calls), 5)
        self.assertIn("stopped for the environment", state["failure"])
        reopen(state)
        self.assertLess(state["steps"] - limits.steps_refunded(state), 2)   # a resume with --retry does not start at the limit
