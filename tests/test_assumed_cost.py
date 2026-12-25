"""A charge that no session reported ("assumed": a session that hung, was killed or said no usable cost is charged the most it may have spent) counts in full
against the budget, and never sets the price of a later session. A real build: a review hung for its 1200 s and was charged its whole $4.00 cap; the next one
worked for $0.37; the stop priced a review at the hung one and asked $4.36 with $3.40 left, so the run ended before its first repair.
`test_factory` and `test_harnesses` are imported as modules, not by name, so that their test classes are not collected a second time here."""
from __future__ import annotations

import json
import tempfile
import tomllib
import types
import unittest
from pathlib import Path
from unittest import mock

import test_factory as tf
import test_harnesses as th
import test_holdout_cover as hc
import test_prd_amend as pa
from factory import changereview, cli, escalation, harnesses, llm, nodes, retries, sessionrecords
from factory.graph import BudgetExceeded, NodeError

ROOT = Path(__file__).resolve().parent.parent
SONNET = "claude-sonnet-5-5"


def session(node: str, cost: float, state: dict, *, assumed: bool = False, model: str = SONNET, issue: str = "") -> None:
    """One session as `nodes.call` records it (the money, then the record)."""
    res = types.SimpleNamespace(ok=not assumed, ran=not assumed, infra=assumed, models=(), denials=[], meta={}, assumed=assumed)
    sessionrecords.record_session(state, node, issue, model, res, cost, 1.0)
    state["cost_by_node"] = {**state.get("cost_by_node", {}), node: round(state.get("cost_by_node", {}).get(node, 0.0) + cost, 4)}


class Ctx:
    """The shipped node caps and models, and a total that leaves $3.40 of the real run."""

    def __init__(self, total: float = 10.0):
        doc = tomllib.loads((ROOT / "config.toml").read_text())
        self.cfg = {"models": doc["models"], "node_budget_usd": doc["node_budget_usd"], "total_budget_usd": total,
                    "escalation": doc.get("escalation"), "use_holdouts": True, "max_implement_runs": 30, "max_attempts_per_issue": 3}
        self.holdout_store = Path("/nonexistent")
        self.events = []
        self.event = lambda kind, **fields: self.events.append((kind, fields))


def real_run(*, hung_is_assumed: bool = True) -> dict:
    state = {"cost_usd": 6.5978, "steps": 1}
    for cost in (0.1245, 0.1569, 0.0838, 0.1849, 0.1419, 0.2236, 0.2090, 0.1981):
        session("implement", cost, state)
    session("review", 4.0, state, assumed=hung_is_assumed, model="claude-opus-5-5")
    session("review", 0.3686, state, model="claude-opus-5-5")
    for node, costs in (("prd", (0.1079, 0.0287, 0.0227)), ("holdout", (0.0365, 0.0322, 0.1064, 0.0444, 0.1097)), ("decide", (0.0092,))):
        for cost in costs:
            session(node, cost, state, model="claude-opus-5-5")
    return state


class TheRealRunCanPayItsRepair(unittest.TestCase):
    """The figures of the build in which the review hung: $3.40 left, no amend and no ship session yet."""

    def test_one_fix_and_the_round_after_it(self):
        ctx, state = Ctx(), real_run()
        price = nodes.stop_estimate(ctx, state, fixes=1)
        self.assertAlmostEqual(price, 0.9092, places=3)   # the fix 0.2564, the review 1.5 x 0.3686, ship at the floor
        self.assertIsNone(nodes.budget_short(ctx, state, price))

    def test_a_fix_and_the_repair_of_a_prd_that_contradicts_itself(self):
        ctx, state = Ctx(), real_run()
        price = nodes.stop_estimate(ctx, state, amendments=1, fixes=1)
        self.assertAlmostEqual(price, 1.7329, places=3)   # ... and two sessions like the PRD's, one issue filed again, the rewrite of the scenarios
        self.assertIsNone(nodes.budget_short(ctx, state, price))

    def test_a_state_from_before_the_mark_is_priced_as_it_was(self):
        ctx, state = Ctx(), real_run(hung_is_assumed=False)
        price = nodes.stop_estimate(ctx, state, fixes=1)
        self.assertAlmostEqual(price, 4.3564, places=3)
        self.assertIsNotNone(nodes.budget_short(ctx, state, price))

    def test_the_money_is_counted_in_full(self):
        state = real_run()
        self.assertEqual(state["cost_usd"], 6.5978)
        self.assertAlmostEqual(state["cost_by_node"]["review"], 4.3686)
        self.assertEqual((state["cost_assumed_usd"], state["cost_assumed_sessions"]), (4.0, 1))
        self.assertEqual([r.get("assumed") for r in state["sessions"] if r["node"] == "review"], [True, None])
        self.assertNotIn("assumed", state["sessions"][0])


class WhatASessionIsPricedAt(unittest.TestCase):
    def only_assumed(self, node: str = "review", cost: float = 4.0) -> dict:
        state = {"cost_usd": cost}
        session(node, cost, state, assumed=True)
        return state

    def test_only_assumed_records_leave_the_cap_not_the_total_of_the_node(self):
        ctx = Ctx()
        state = self.only_assumed("implement", 2.5)
        self.assertIsNone(escalation.dearest_session(state, "implement"))
        self.assertIsNone(escalation.median_session(state, "implement"))
        self.assertEqual(nodes.session_estimate(ctx, state, "implement"), 4.0)
        self.assertEqual(nodes.fix_estimate(ctx, state), 4.0)

    def test_the_cap_is_not_replaced_by_the_price_of_a_node_that_resembles_it(self):
        ctx, state = Ctx(), self.only_assumed("ship", 1.0)
        session("decide", 0.01, state)
        self.assertEqual(nodes.session_estimate(ctx, state, "ship"), 1.0)

    def test_a_list_that_was_cut_to_assumed_records_only_still_leaves_the_cap(self):
        state = {**self.only_assumed("review", 4.0), "sessions_dropped": 5}
        state["cost_by_node"]["review"] = 9.0
        self.assertIsNone(escalation.dearest_session(state, "review"))

    def test_a_state_without_records_keeps_the_total_of_the_node(self):
        self.assertEqual(escalation.dearest_session({"cost_by_node": {"review": 0.7}}, "review"), 0.7)

    def test_a_record_that_is_dropped_still_counts_in_the_assumed_total(self):
        state = {"sessions": [{}] * sessionrecords.MAX_SESSION_RECORDS}
        session("review", 4.0, state, assumed=True)
        session("review", 1.25, state, assumed=True)
        self.assertEqual((state["cost_assumed_usd"], state["cost_assumed_sessions"], state["sessions_dropped"]), (5.25, 2, 2))

    def test_a_session_charged_nothing_is_not_assumed(self):
        state = {}
        session("review", 0.0, state, assumed=True)
        self.assertNotIn("assumed", state["sessions"][0])
        self.assertNotIn("cost_assumed_usd", state)

    def test_the_price_of_an_escalated_attempt_ignores_assumed_records(self):
        ctx = Ctx()
        ctx.cfg["escalation"] = {"implement": [SONNET, "claude-opus-5-5"]}
        state = {}
        session("implement", 0.1, state, issue="i")
        want = nodes.escalation_estimate(ctx, state, "implement", "claude-opus-5-5", "i")
        session("implement", 4.0, state, assumed=True, issue="i")
        session("implement", 4.0, state, assumed=True, issue="i", model="claude-opus-5-5")
        self.assertEqual(nodes.escalation_estimate(ctx, state, "implement", "claude-opus-5-5", "i"), want)

    def test_the_implement_guard_stays_on_when_no_session_reports_its_cost(self):
        ctx, state = Ctx(), self.only_assumed("review")
        self.assertFalse(nodes.budget_guards_implement(ctx, state))   # no implement session yet
        session("implement", 1.0, state, assumed=True)
        self.assertTrue(nodes.budget_guards_implement(ctx, state))


class TheAverageImplementSession(unittest.TestCase):
    """`leftover_session_fits` and `hint_failing`: twice the average implement session for the issue and each of the others."""

    def state(self, *, hung: bool) -> dict:
        state = {"cost_usd": 4.5, "implement_runs": 3, "issue_attempts": {}, "claims": {"a": ["US-1.1"]}, "experiments": {"per_issue_holdout": True}}
        session("implement", 0.2, state)
        session("implement", 0.3, state)
        session("implement", 4.0, state, assumed=hung)
        return state

    def test_a_hung_session_does_not_raise_it(self):
        self.assertAlmostEqual(escalation.average_implement(self.state(hung=True)), 0.25)

    def test_without_marks_it_is_the_old_figure(self):
        self.assertEqual(escalation.average_implement(self.state(hung=False)), 4.5 / 3)

    def test_when_every_session_is_assumed_it_is_the_old_figure(self):
        state = {"implement_runs": 2}
        session("implement", 4.0, state, assumed=True)
        session("implement", 3.0, state, assumed=True)
        self.assertEqual(escalation.average_implement(state), 3.5)
        self.assertEqual(escalation.average_implement({}), 0.0)

    def test_the_session_told_about_leftovers_is_affordable(self):
        ctx = Ctx(8.0)   # $3.50 left: 6 sessions at $0.25 fit, at $1.50 they do not
        self.assertTrue(retries.leftover_session_fits(ctx, self.state(hung=True), 0))
        self.assertFalse(retries.leftover_session_fits(ctx, self.state(hung=False), 0))

    def test_the_hint_is_looked_for(self):
        ctx = Ctx(6.0)   # $1.50 left: two sessions at $0.25 fit, at $1.50 they do not
        with mock.patch.object(nodes.hs, "load", return_value=None):
            nodes.hint_failing(ctx, self.state(hung=True), "a", "tree", 0)
        self.assertEqual([k for k, _ in ctx.events], ["issue_hint_skipped"])


class TheMarkFromClaude(unittest.TestCase):
    def test_each_path_that_charges_the_budget_marks_the_result(self):
        for stdout, code in (("Traceback", 1), ("[1]", 0), ('{"total_cost_usd": 0.2}', -9), ('{"total_cost_usd": "x"}', 0)):
            res = llm.parse_result(stdout, code, 2.0)
            self.assertEqual((res.cost_usd, res.assumed), (2.0, True), (stdout, code))

    def test_a_reported_cost_is_not_assumed(self):
        ok = '{"type": "result", "subtype": "success", "total_cost_usd": %s, "structured_output": {}}'
        for stdout, code in ((ok % 0.2, 0), (ok % 9.0, 0), (ok % 0.2, 1), (ok % 0, 0)):
            self.assertFalse(llm.parse_result(stdout, code, 2.0).assumed, (stdout, code))

    def run_(self, script: str, timeout: float = 30):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(tf.shutil.rmtree, d, True)
        return llm._run(["sh", "-c", script], "p", cwd=d, timeout=timeout, log_path=d / "log.json", sandbox=None, env=None, budget=4.0)

    def test_a_timeout_is_assumed(self):
        res = self.run_("sleep 30", timeout=0.3)
        self.assertEqual((res.cost_usd, res.assumed), (4.0, True))

    def test_a_crash_at_once_costs_nothing_and_is_not_assumed(self):
        res = self.run_("exit 134")
        self.assertEqual((res.cost_usd, res.assumed), (0.0, False))


class TheMarkFromOtherPrograms(unittest.TestCase):
    def result(self, outcome, code=0, budget=2.0, **spec):
        return harnesses.base.result(outcome, code, budget, stderr="", spec=th.spec(budget=budget, **spec), name="pi")

    def test_a_cost_nobody_reported_is_assumed(self):
        res = self.result(harnesses.Outcome(text="x", ended=True), model="deepseek/unpriced")
        self.assertEqual((res.ok, res.cost_usd, res.assumed), (True, 2.0, True))

    def test_a_cost_from_tokens_or_from_the_program_is_not(self):
        tokens = dict.fromkeys(harnesses.base.TOKEN_KEYS, 0) | {harnesses.base.TOKEN_KEYS[0]: 1000}
        for out, kw in ((harnesses.Outcome(text="x", ended=True, cost=0.5), {}), (harnesses.Outcome(text="x", ended=True, tokens=tokens), {"cfg": th.PRICED})):
            self.assertFalse(self.result(out, **kw).assumed, out)

    def test_a_killed_session_is_assumed_only_when_its_cost_was_raised(self):
        res = self.result(harnesses.Outcome(text="x", cost=0.5), 137)
        self.assertEqual((res.cost_usd, res.assumed), (2.0, True))
        res = self.result(harnesses.Outcome(text="x", cost=3.0), 137)
        self.assertEqual((res.cost_usd, res.assumed), (3.0, False))

    def test_a_session_refused_before_any_use_is_charged_nothing(self):
        res = self.result(harnesses.Outcome(status=429, error="slow down"), 1)
        self.assertEqual((res.cost_usd, res.assumed), (0.0, False))

    def test_a_process_that_died_as_it_started_assumes_nothing(self):
        res = self.result(harnesses.Outcome(), 134, budget=0.0, model="deepseek/unpriced")
        self.assertEqual((res.cost_usd, res.assumed), (0.0, False))

    def timed_out(self, cost: float):
        with mock.patch.object(type(harnesses.get("pi")), "read", return_value=harnesses.Outcome(cost=cost)):
            return harnesses.get("pi").timed_out("", 2.0, "timed out", spec=th.spec(), state=Path("/x"))

    def test_a_timeout(self):
        for cost, want in ((0.0, (2.0, True)), (0.5, (2.0, True)), (2.0, (2.0, False)), (3.0, (3.0, False))):
            res = self.timed_out(cost)
            self.assertEqual((res.cost_usd, res.assumed), want, cost)


class TheMarkThroughARepairTurn(th.RunnerTests):
    def both(self, first_assumed: bool, second_assumed: bool, second_ok: bool = True):
        import dataclasses
        first = dataclasses.replace(self.BAD, assumed=first_assumed)
        second = dataclasses.replace(self.GOOD if second_ok else self.BAD, assumed=second_assumed)
        with mock.patch.object(llm, "_other_session", side_effect=[first, second]):
            return self.run_()

    def test_a_repair_turn_that_died_as_it_started_leaves_the_reported_cost_reported(self):
        import dataclasses
        stillborn = harnesses.base.result(harnesses.Outcome(), 134, 0.0, stderr="", spec=th.spec(model="deepseek/unpriced", budget=0.0), name="pi")
        with mock.patch.object(llm, "_other_session", side_effect=[dataclasses.replace(self.BAD), stillborn]):
            res = self.run_()
        self.assertEqual((res.cost_usd, res.assumed), (0.2, False))

    def test_the_sum_is_assumed_when_either_part_was(self):
        for first, second, ok in ((False, False, True), (True, False, True), (False, True, True), (False, False, False), (True, False, False), (False, True, False)):
            res = self.both(first, second, ok)
            self.assertEqual((res.ok, res.assumed), (ok, first or second), (first, second, ok))
            self.assertAlmostEqual(res.cost_usd, 0.25 if ok else 0.4)


for name in [n for n in vars(th.RunnerTests) if n.startswith("test_")]:   # its own tests run where they are; here only the setup is wanted
    setattr(TheMarkThroughARepairTurn, name, None)


class TheMarkInARun(tf.Base):
    def call(self, result, state=None):
        ctx = tf.Ctx(ws=self.ws, cfg=self.cfg, llm=tf.FakeLLM({"review": lambda ws, n: result}), prompts=ROOT / "prompts", quiet=True)
        state = state if state is not None else {"slug": "app", "idea": "i", "cost_usd": 0.0, "steps": 1, "last_error": {}, "retries": {}}
        try:
            nodes.call(ctx, state, "review", "review", nodes.DONE, nodes.READ)
        except NodeError:
            pass
        return state

    def test_hung_sessions_are_still_stopped_by_the_total(self):
        self.cfg["total_budget_usd"] = 1.0
        self.cfg["node_budget_usd"] = {"default": 0.3}
        state = None
        ran = []
        with self.assertRaises(BudgetExceeded):
            for _ in range(10):
                budget = min(0.3, 1.0 - (state or {}).get("cost_usd", 0.0))
                state = self.call(llm.LLMResult(ok=False, error="timed out", cost_usd=budget, infra=True, assumed=True), state)
                ran.append(budget)
        self.assertEqual(len(ran), 4)   # 0.3, 0.3, 0.3 and what was left
        self.assertAlmostEqual(state["cost_usd"], 1.0)
        self.assertAlmostEqual(state["cost_by_node"]["review"], 1.0)
        self.assertAlmostEqual(state["cost_assumed_usd"], 1.0)
        self.assertEqual(state["cost_assumed_sessions"], 4)

    def test_a_cost_that_is_no_number_is_assumed(self):
        self.cfg["node_budget_usd"] = {"default": 0.3}
        state = self.call(llm.LLMResult(ok=True, structured={"summary": "s"}, cost_usd=float("nan")))
        self.assertIs(state["sessions"][0]["assumed"], True)
        self.assertEqual(state["cost_assumed_usd"], 0.3)

    def report(self, assumed: bool) -> str:
        def research(ws, n):
            tf.write(ws, "docs/research.md", "# Research\nuse python\n")
            return llm.LLMResult(ok=True, structured={"summary": "ok"}, cost_usd=0.5, assumed=assumed)
        self.run_factory(tf.happy_script(research=research))
        return (self.ws / "docs/FACTORY-REPORT.md").read_text()

    def test_the_report_says_what_was_assumed(self):
        self.assertIn("- Cost: $0.59, of which $0.50 is assumed: 1 session ended without reporting its cost and is charged its whole budget\n", self.report(True))

    def test_the_report_is_as_before_when_nothing_was(self):
        self.assertIn("- Cost: $0.59\n", self.report(False))


class TheWords(unittest.TestCase):
    def test_nothing_assumed_adds_nothing(self):
        for state in ({}, {"cost_assumed_usd": 0.0}, {"cost_assumed_usd": "x"}, {"cost_assumed_usd": 0.001}):
            self.assertEqual(sessionrecords.assumed_note(state), "", state)

    def test_more_than_one_session(self):
        self.assertEqual(sessionrecords.assumed_note({"cost_assumed_usd": 6.0, "cost_assumed_sessions": 2}),
                         ", of which $6.00 is assumed: 2 sessions ended without reporting their cost and are charged their whole budget")

    def test_the_change_review_and_status_say_it(self):
        state = {"slug": "s", "idea": "i", "cost_usd": 6.62, "cost_assumed_usd": 4.0, "cost_assumed_sessions": 1, "node": "end", "outcome": "complete",
                 "change": {"target": "/t", "target_rev": "a" * 40}}
        parts = ("what_changed", "verified", "review_rounds", "not_verified", "how_to")
        with mock.patch.multiple(changereview, **{p: mock.Mock(return_value=[]) for p in parts}), \
                mock.patch.object(changereview, "_change") as change, mock.patch.object(changereview, "_revise") as revise:
            change.return_value.changes_lines.return_value, revise.return_value.review_lines.return_value = [], []
            text = changereview.build(types.SimpleNamespace(ws=Path("/x")), state, g=None, results=None, statuses=[], reasons=[], ref="refs/heads/x", test_cmd="")
        self.assertIn("- Cost: $6.62, of which $4.00 is assumed: 1 session ended", text)
        said = []
        with mock.patch("builtins.print", lambda *a, **k: said.append(" ".join(map(str, a)))), mock.patch.object(cli.change, "changes_lines", return_value=[]):
            cli.print_status({"slug": "s", "node": "end", "cost_usd": 6.62, "budget_usd": 10.0, "cost_assumed_usd": 4.0, "cost_assumed_sessions": 1}, Path("/x"))
        self.assertIn("  cost:      $6.62 of $10.00, of which $4.00 is assumed: 1 session ended without reporting its cost and is charged its whole budget", said)


class ThePanelsAssumedCharges(th.PanelTests):
    def test_a_panelist_that_hung_is_counted_as_assumed(self):
        self.review(lambda kw: llm.LLMResult(ok=False, error="timed out", cost_usd=0.2, assumed=True) if "bug-hunter" in kw["log_path"].name
                    else llm.LLMResult(ok=True, structured={"summary": "fine", "findings": []}, cost_usd=0.05))
        self.assertAlmostEqual(self.state["cost_by_node"]["review_panel"], 0.3)
        self.assertEqual((self.state["cost_assumed_usd"], self.state["cost_assumed_sessions"]), (0.2, 1))


for name in [n for n in vars(th.PanelTests) if n.startswith("test_")]:   # as above
    setattr(ThePanelsAssumedCharges, name, None)


class TheHoldoutWritersBatches(hc.CoverBase):
    def test_a_hung_batch_with_little_money_left_does_not_stop_the_next_one(self):
        """Seventy criteria in three batches; the second session hangs once and is charged the node's cap, more than what is then left."""
        def writer(test):
            def w(ws, k):
                if k == 2:
                    return llm.LLMResult(ok=False, ran=True, error="timed out", cost_usd=3.0, assumed=True)
                tf.write(ws, tf.HOLDOUT_FILE, json.dumps({"scenarios": [hc.scenario(c) for c in hc.own_of(test.llm.prompts[-1][1])], "uncovered": []}))
                return {"summary": "ok"}
            return w
        self.script(70, writer)
        state, _ = self.run_factory(self.llm, total_budget_usd=5.0, node_budget_usd={"default": 3.0})
        self.assertNotIn("holdout_budget", state.get("bounds_hit", []))
        self.assertEqual(sorted(self.stored()), sorted(hc.ids_of(70)))
        self.assertEqual(state["cost_assumed_usd"], 3.0)


class WhatTheNextBatchIsPricedAt(unittest.TestCase):
    def test_from_the_batches_that_reported_their_charge(self):
        self.assertEqual(nodes.batch_price({"costs": [0.2, 3.0, 0.3], "assumed": [1]}), 0.3)

    def test_when_none_did_it_is_the_old_figure(self):
        self.assertEqual(nodes.batch_price({"costs": [3.0, 2.0], "assumed": [0, 1]}), 3.0)
        self.assertEqual(nodes.batch_price({"costs": [0.0, 3.0], "assumed": [1]}), 3.0)   # a session that never started reported nothing either

    def test_a_book_from_before_the_record_is_the_old_figure(self):
        self.assertEqual(nodes.batch_price({"costs": [0.2, 3.0]}), 3.0)
        self.assertEqual(nodes.batch_price({"costs": []}), 0.0)


class TheSecondSessionOfARewrite(unittest.TestCase):
    def asked(self, state: dict, spent: float, **kw) -> bool:
        ctx = types.SimpleNamespace(cfg={"total_budget_usd": 1.0, "max_holdout_total": 240}, log=lambda line: None, event=None)
        with mock.patch.object(nodes, "topup_session", return_value=None) as again:
            nodes.amend_topup(ctx, state, {"scenarios": [], "uncovered": []}, ["US-1.2"], 40, spent, **kw)
        return again.called

    def state(self, *, reported: bool) -> dict:
        state = {"cost_usd": 0.5}
        if reported:
            session("holdout", 0.2, state)
        session("holdout", 3.0, state, assumed=True)
        state["cost_usd"] = 0.5   # $0.50 left of the $1.00
        return state

    def test_an_assumed_first_session_is_not_demanded_again(self):
        self.assertTrue(self.asked(self.state(reported=True), 3.0, assumed=True))

    def test_with_no_reported_session_it_is_the_old_figure(self):
        self.assertFalse(self.asked(self.state(reported=False), 3.0, assumed=True))

    def test_a_reported_first_session_is_demanded_as_before(self):
        self.assertFalse(self.asked(self.state(reported=True), 3.0))


class TheRewriteSaysItsFirstSessionWasAssumed(pa.TheRewriteNote):
    def test_the_node_tells_the_second_session_so(self):
        for assumed in (True, False):
            with self.subTest(assumed=assumed):
                if not assumed:
                    self.tearDown()
                    self.doCleanups()
                    self.setUp()
                self.assertIs(self.flag(assumed), assumed)

    def flag(self, assumed: bool):
        self.cfg["use_holdouts"] = True

        def agent(ws, n):
            tf.write(ws, tf.HOLDOUT_FILE, json.dumps(self.first() if n == 1 else {"scenarios": self.ASKED_FOR, "uncovered": []}))
            return llm.LLMResult(ok=True, structured={"summary": "wrote"}, cost_usd=0.5, assumed=assumed and n == 2)
        with mock.patch.object(nodes, "amend_topup", wraps=nodes.amend_topup) as topup:
            self.build(self.script(holdout=agent))
        return topup.call_args.kwargs.get("assumed")


for name in [n for n in vars(pa.TheRewriteNote) if n.startswith("test_")]:
    setattr(TheRewriteSaysItsFirstSessionWasAssumed, name, None)


if __name__ == "__main__":
    unittest.main()
