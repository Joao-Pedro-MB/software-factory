"""`budget_stop`: a budget that cannot pay all the work after a review sends back what it covers (`"first"`, the default) or nothing (`"whole"`, the
behaviour of before). `implement` stops by itself, before an attempt, when what is left cannot pay it and the round and ship after it.

Every session costs the same here and every node's cap is that cost, so each estimate is one session: the numbers in a test are counts of sessions.
`test_factory` and `test_prd_amend` are imported as modules, not by name, so that their test classes are not collected a second time here.
"""
from __future__ import annotations

import copy
import unittest
from unittest import mock

import test_factory as tf
import test_prd_amend as pa
from factory import gitops, nodes
from factory.graph import END
from factory.llm import LLMResult

COST = 0.5
TWO_FINDINGS = {"verdict": "changes", "summary": "s", "findings": [
    {"severity": "major", "title": "Crash on empty input", "detail": "d", "evidence": "ran `app x`, got traceback", "done_when": "d"},
    {"severity": "major", "title": "Wrong total", "detail": "d", "evidence": "ran `app y`, got 3", "done_when": "d"}]}


class PricedFake(tf.FakeLLM):
    """Sessions priced as in a real build (`prices`: by node, $0.05 for the rest), the implement sessions from the third on at `build_cost`; a session given less
    than it wants fails as the CLI does at its budget (`error_max_budget_usd`, charged what it was given). `budgets` records what each session was given."""

    def __init__(self, script, prices: dict | None = None, build_cost: float = 0.9, first_builds: int = 2):
        super().__init__(script, cost=0.05)
        self.prices, self.build_cost, self.first_builds, self.budgets = prices or {}, build_cost, first_builds, []

    def __call__(self, prompt, **kw):
        node = kw["log_path"].stem.split("-", 1)[1]
        n = self.calls.count("implement") + (1 if node == "implement" else 0)
        want = self.build_cost if node == "implement" and n > self.first_builds else self.prices.get(node, self.cost)
        self.budgets.append((node, round(kw["budget"], 3)))
        if want > kw["budget"] + 1e-9:
            self.calls.append(node)
            return LLMResult(ok=False, cost_usd=kw["budget"], ran=True, error="error_max_budget_usd: out of money")
        res = super().__call__(prompt, **kw)
        if isinstance(res, LLMResult) and res.ok:
            res.cost_usd = want
        return res


class TheFloorOfASession(tf.Base):
    """`call` does not start a session with less than $0.10 left, and ship is cents: a reserve of the review and ship estimates let `implement` spend down to a
    sum from which ship could not start, and the run ended FAILED in ship after the work. The prices are a real build's (decide $0.014, review $0.061, an
    implement session $0.363) at a total of $1.80, with a review that files two fixes."""
    PRICES = {"decide": 0.014, "review": 0.061, "implement": 0.363}

    def go(self, build_cost: float, **cfg):
        script = tf.happy_script(review=lambda ws, n: copy.deepcopy(TWO_FINDINGS) if n == 1 else {"verdict": "ship", "summary": "s", "findings": []})
        caps = {"default": 3.0, "implement": 4.0, "review": 4.0, "ship": 1.0, "research": 3.0}
        llm = PricedFake(script, self.PRICES, build_cost)
        state, _ = self.run_factory(llm, total_budget_usd=1.8, node_budget_usd=caps, **cfg)
        return state, llm

    def ends_partial_and_ships(self, build_cost: float):
        state, llm = self.go(build_cost)
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertIsNone(state.get("failure"))
        self.assertEqual(state["outcome"], "partial")
        self.assertEqual(llm.calls[-1], "ship")
        self.assertEqual(gitops.git(self.ws, "status", "--porcelain"), "")

    def test_a_fix_as_estimated_ends_partial_and_ships_not_failed(self):
        self.ends_partial_and_ships(0.5)

    def test_a_fix_a_little_over_its_estimate_ends_partial_and_ships_not_failed(self):
        self.ends_partial_and_ships(0.6)

    def test_a_fix_that_eats_the_whole_of_the_room_it_is_given_ends_partial_and_ships_not_failed(self):
        self.ends_partial_and_ships(1.0)

    def test_the_session_is_left_at_least_the_floor_for_ship_after_the_round(self):
        state, llm = self.go(1.0)
        ship = [b for node, b in llm.budgets if node == "ship"]
        self.assertTrue(ship and ship[0] >= nodes.MIN_LEFT, llm.budgets)


class AStopFromTheBudgetCapOfASession(tf.Base):
    """An implement session ended by its `budget_cap` (the room `implement` leaves for the round and ship) blocks the issue it was building, which HAD an attempt:
    it is "Stopped", not "Not attempted"; the issue behind it that had none is "Not attempted". The run ends partial, never failed."""

    def test_the_attempted_issue_is_stopped_and_the_unattempted_one_is_not_attempted(self):
        script = tf.happy_script(review=lambda ws, n: copy.deepcopy(TWO_FINDINGS) if n == 1 else {"verdict": "ship", "summary": "s", "findings": []})
        caps = {**{k: COST for k in self.cfg["node_budget_usd"]}, "implement": 1.0}
        llm = PricedFake(script, {}, build_cost=0.9)
        llm.cost = COST
        state, _ = self.run_factory(llm, total_budget_usd=6.3, node_budget_usd=caps)
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(state["outcome"], "partial")
        self.assertIsNone(state.get("failure"))
        attempted, unattempted = "003-crash-on-empty-input.md", "004-wrong-total.md"
        self.assertEqual(state["blocked_reason"], {attempted: "budget", unattempted: "budget"})
        self.assertGreaterEqual(state["issue_attempts"][attempted], 1)
        self.assertNotIn(unattempted, state["issue_attempts"])
        self.assertIn("Stopped: what is left of the budget does not cover another attempt.", (self.ws / "issues" / attempted).read_text())
        self.assertNotIn("Not attempted", (self.ws / "issues" / attempted).read_text())
        self.assertIn("Not attempted: what is left of the budget does not cover it.", (self.ws / "issues" / unattempted).read_text())
        self.assertEqual(llm.calls[-1], "ship")

    def test_the_run_cap_keeps_its_one_note_for_every_issue(self):
        ctx = Stops.ctx_for_stop(self)
        for n in self.statuses():
            self.assertNotIn("Stopped", (self.ws / "issues" / n).read_text())
        state = {"issue_attempts": {"001-thing-1.md": 2, "002-thing-2.md": 1}}
        opened = [self.ws / "issues" / n for n in sorted(self.statuses())]
        with mock.patch.object(nodes, "discard"), mock.patch.object(nodes, "commit"), mock.patch.object(nodes, "open_issues", return_value=opened):
            nodes.implement_stopped(ctx, state, "Not attempted: x.", "run_cap", "implement_runs")
        self.assertTrue(all("Not attempted: x." in (self.ws / "issues" / n).read_text() for n in self.statuses()))


class Stops(tf.Base):
    """The run: six sessions before `implement` (research ... issues), two issues built, then a review that files two fixes. At that review 9 sessions are
    paid ($4.50); a fix is one session, and the round and ship after the work are two more."""

    def run_with(self, total: float, caps: dict | None = None, **cfg):
        script = tf.happy_script(review=lambda ws, n: copy.deepcopy(TWO_FINDINGS) if n == 1 else {"verdict": "ship", "summary": "s", "findings": []})
        nb = {**{k: COST for k in self.cfg["node_budget_usd"]}, **(caps or {})}
        state, ctx = self.run_factory(tf.FakeLLM(script, cost=COST), total_budget_usd=total, node_budget_usd=nb, **cfg)
        self.ctx_ = ctx
        return state

    def test_a_budget_that_covers_the_first_fix_but_not_both_builds_one_and_ends_partial_not_failed(self):
        state = self.run_with(6.2)   # left at the review: $1.70; the first fix, round and ship: $1.50; both fixes: $2.00
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(state["outcome"], "partial")
        self.assertIn("implement_budget", state["bounds_hit"])
        self.assertNotIn("review_budget", state["bounds_hit"])
        self.assertEqual(self.llm.calls.count("implement"), 3)   # the two issues and one fix
        blocked = [n for n, st in self.statuses().items() if st == "blocked"]
        self.assertEqual(len(blocked), 1)
        self.assertEqual(state["blocked_reason"], {blocked[0]: "budget"})
        self.assertIn("Not attempted: what is left of the budget does not cover it.", (self.ws / "issues" / blocked[0]).read_text())
        self.assertTrue(any("blocked" in r for r in state["partial_reasons"]), state["partial_reasons"])
        self.assertIn("## Blocked: stopped for budget", (self.ws / "docs/FACTORY-REPORT.md").read_text())
        self.assertEqual(gitops.git(self.ws, "status", "--porcelain"), "")

    def test_the_review_does_not_file_a_budget_blocked_issue_again(self):
        state = self.run_with(6.2)
        self.assertEqual(self.llm.calls.count("review"), 2)   # the second round found nothing to do, and nothing was opened again
        self.assertEqual(self.llm.calls.count("implement"), 3)
        self.assertNotIn("straggler_refiled", state)
        self.assertEqual(sorted(self.statuses().values()).count("blocked"), 1)

    def test_blocked_stragglers_does_not_offer_an_issue_blocked_for_budget_but_offers_the_same_one_at_the_attempt_cap(self):
        """The run-level test above passes without the exclusion (the budget check drops the straggler anyway): the function itself is asked here."""
        ctx = self.ctx_for_stop()
        names = sorted(self.statuses())   # blocked at HEAD, where `blocked_stragglers` reads them
        found = [(self.ws / "issues" / n, "blocked") for n in names]
        for reason, offered in (("budget", []), ("attempt_cap", [names[1]])):
            with self.subTest(reason=reason):
                state = {"blocked_reason": {names[0]: "spec_conflict", names[1]: reason}, "issue_attempts": {names[1]: 1}}
                got = nodes.blocked_stragglers(ctx, state, found, {}, [])
                self.assertEqual([n for n, _ in got], offered)

    def test_whole_stops_at_the_review_as_before(self):
        state = self.run_with(6.2, budget_stop="whole")
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(state["outcome"], "partial")
        self.assertIn("review_budget", state["bounds_hit"])
        self.assertNotIn("implement_budget", state["bounds_hit"])
        self.assertEqual(self.llm.calls.count("implement"), 2)   # nothing was sent back
        self.assertEqual(self.llm.calls.count("review"), 1)
        self.assertEqual(state["blocked_reason"] if "blocked_reason" in state else {}, {})
        self.assertGreater(state["review_budget"]["estimated"], state["review_budget"]["left"])

    def test_first_records_the_estimate_of_the_first_unit_when_it_does_stop(self):
        state = self.run_with(5.9)   # left at the review: $1.40, less than the first fix with the round and ship ($1.50)
        self.assertIn("review_budget", state["bounds_hit"])
        self.assertEqual(state["review_budget"]["estimated"], 1.5)   # the first unit's, not the two fixes'
        self.assertEqual(state["review_budget"]["left"], 1.4)
        self.assertEqual(state["outcome"], "partial")

    def test_enough_budget_is_complete_and_hits_no_bound(self):
        state = self.run_with(25.0)
        self.assertEqual((state["node"], state["outcome"]), (END, "complete"))
        self.assertEqual(state.get("bounds_hit", []), [])
        self.assertEqual(self.llm.calls.count("implement"), 4)

    def test_before_the_first_review_implement_has_no_guard_because_nothing_is_priced_yet(self):
        # real caps ($4 for implement and for review): a node never run is estimated at its cap, and a $4 build must not stop before its first attempt
        state, _ = self.run_factory(tf.FakeLLM(tf.happy_script(), cost=0.05), total_budget_usd=4.0)
        self.assertEqual((state["node"], state["outcome"]), (END, "complete"))
        self.assertEqual(self.llm.calls.count("implement"), 2)
        self.assertEqual(state.get("bounds_hit", []), [])

    def test_the_guard_stops_before_a_run_or_an_attempt_is_counted(self):
        state = self.run_with(6.2)
        self.assertEqual(state["implement_runs"], 3)   # the fix the guard blocked was not counted: two issues and one fix
        self.assertEqual(sum(state["issue_attempts"].values()), 3)

    def test_the_session_that_runs_is_given_what_is_left_less_the_round_and_ship_after_it(self):
        given = []
        real = nodes.call

        def spy(ctx, state, node, *a, **kw):
            if node == "implement" and nodes.dearest_session(state, "review") is not None:
                left = ctx.cfg["total_budget_usd"] - state["cost_usd"]
                given.append((kw.get("budget_cap"), round(left - nodes.work_estimate(ctx, state), 2)))
            return real(ctx, state, node, *a, **kw)
        with mock.patch.object(nodes, "call", spy):
            self.run_with(6.3, caps={"implement": 1.0})
        self.assertEqual([(round(c, 2), r) for c, r in given[:1]], [(0.8, 0.8)])   # $1.80 left, $1.00 for the round and ship: $0.80, under the cap of $1.00
        given.clear()
        with mock.patch.object(nodes, "call", spy):
            self.run_with(25.0)   # the room is far above the cap: the node's own cap stays
        self.assertTrue(given and all(c is None for c, _ in given), given)

    def test_an_issue_that_waits_only_for_the_leftovers_session_is_done_on_its_commit_not_blocked(self):
        ctx = self.ctx_for_stop()
        state = {"gate_failure_kind": {"001-thing-1.md": "leftovers"}}
        opened = [self.ws / "issues" / n for n in sorted(self.statuses())]   # HEAD says blocked (the run ended at its cap of runs); the node is asked about these two
        with mock.patch.object(nodes, "discard"), mock.patch.object(nodes, "commit"), mock.patch.object(nodes, "open_issues", return_value=opened):
            self.assertEqual(nodes.implement_stopped(ctx, state, "Not attempted: x.", "budget", "implement_budget"), "review")
        self.assertEqual(self.statuses(), {"001-thing-1.md": "done", "002-thing-2.md": "blocked"})
        self.assertEqual(state["blocked_reason"], {"002-thing-2.md": "budget"})
        self.assertEqual(state["bounds_hit"], ["implement_budget"])

    def ctx_for_stop(self):
        state, ctx = self.run_factory(tf.happy_script(implement=lambda ws, n: {"done": False, "summary": "not yet"}), max_implement_runs=0)
        self.assertEqual(self.statuses(), {"001-thing-1.md": "blocked", "002-thing-2.md": "blocked"})
        for name in self.statuses():
            nodes.set_status(self.ws / "issues" / name, "open")
        return ctx


class AmendmentWithTheDependents(pa.AmendBase):
    """The amendment of a contradiction that blocks one issue with two behind it (`deps_issues`): the repair, the issue filed again, the two behind it opened, and
    the round and ship. Eight sessions of $0.05 are paid when it is decided: $0.45 are left at a total of $0.85. Every estimate is 1.5 sessions ($0.075), and the
    reserve for the round and ship is $0.175 (the floor of $0.10 for ship). The repair twice and one issue filed again cost $0.225: the first unit is that and the
    reserve, $0.40."""

    def run_with(self, total: float = 0.85, review=None, cost: float = 0.05, **cfg):
        caps = {k: 1.5 * cost for k in self.cfg["node_budget_usd"]}   # every estimate is 1.5 sessions, the node's cap
        script = self.script(issues=pa.deps_issues, **({"review": review} if review else {}))
        state, _ = self.build(tf.FakeLLM(script, cost=cost), total_budget_usd=total, node_budget_usd=caps, **cfg)
        return state

    def test_the_amendment_is_made_when_its_first_unit_fits(self):
        state = self.run_with()
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertIn("amend", self.llm.calls)
        self.assertNotIn("prd_amendment_budget", state.get("bounds_hit", []))
        self.assertEqual(state["conflicts"][pa.FIRST]["amended"], "changed")
        self.assertEqual(self.statuses()[state["refiled"][pa.FIRST]], "done")   # the issue filed again was built: the amendment was not made for nothing

    def test_it_is_refused_under_whole_as_before(self):
        state = self.run_with(0.75, budget_stop="whole")   # one conflict as before: $0.375 for the repair, an issue, the round and ship, against $0.35 left
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertNotIn("amend", self.llm.calls)
        self.assertIn("prd_amendment_budget", state["bounds_hit"])
        self.assertEqual(state["outcome"], "partial")

    FIXES = [{"severity": "major", "title": f"Fix {i}", "detail": "d", "evidence": "e", "done_when": "d"} for i in range(2)]

    def review(self):
        return pa.confirm(extra=lambda n: {"findings": copy.deepcopy(self.FIXES), "verdict": "changes"} if n == 1 else {})

    def test_the_fixes_the_round_files_are_built_before_the_amended_issue_so_the_unit_counts_them(self):
        """The two fixes have lower numbers than the issue filed again: `implement` builds them first. A unit of the repair and one issue alone was fit by $0.85, and
        the issue filed again was then blocked for budget behind the fixes; the unit with the fixes is not, and the amendment is refused with the PRD as it was."""
        state = self.run_with(0.85, self.review())
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertNotIn("amend", self.llm.calls)
        self.assertIn("prd_amendment_budget", state["bounds_hit"])
        self.assertEqual(self.head_prd(), pa.PRD)
        self.assertEqual(state["outcome"], "partial")
        self.assertNotIn("budget", state.get("blocked_reason", {}).values())

    def test_with_a_little_more_money_the_amendment_is_made_and_the_issue_filed_again_is_built(self):
        # Sessions of $0.10 (an estimate of $0.15): no unit is priced under the floor of a session. With sessions of $0.05 this was $0.95, a window that was there
        # only because the review priced a fix at cents and `implement` at $0.10; the review prices it as `implement` does now, and the window is $1.84 to $1.86.
        state = self.run_with(1.85, self.review(), cost=0.10)
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertIn("amend", self.llm.calls)
        self.assertNotIn("prd_amendment_budget", state.get("bounds_hit", []))
        again = state["refiled"][pa.FIRST]
        self.assertEqual(self.statuses()[again], "done")
        self.assertEqual({n: st for n, st in self.statuses().items() if "fix" in n}, {"004-fix-0.md": "done", "005-fix-1.md": "done"})
        self.assertEqual(state["blocked_reason"].get(again), None)
        self.assertEqual(state["outcome"], "partial")   # the dependent behind it was trimmed, as the unit says, and ended blocked for budget
        self.assertEqual(state["blocked_reason"]["003-thing-3.md"], "budget")


if __name__ == "__main__":
    unittest.main()
