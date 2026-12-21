"""Small defects: the budget guard before an escalated attempt, the event kinds list, a newer model family, the pinned test command in a change run's
prompts, and a refactoring review's answer on behaviour."""
from __future__ import annotations

import re
import unittest
from pathlib import Path
from unittest import mock

from factory import cli, models as modelnames, nodes
from factory import change

CHEAP, STRONG, TOP = "claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"
ROOT = Path(__file__).resolve().parent.parent


class Ctx:
    def __init__(self, total: float, steps=(CHEAP, TOP)):
        self.cfg = {"models": {"default": STRONG, "implement": CHEAP}, "node_budget_usd": {"default": 100.0}, "total_budget_usd": total,
                    "escalation": {"implement": list(steps)}}


def state(spent: float, attempt: int = 2) -> dict:
    return {"cost_usd": spent, "issue_attempts": {"i": attempt}, "sessions": [{"node": "implement", "model": CHEAP, "cost_usd": 0.10}]}   # an opus attempt is priced 0.10 x 5 x 1.5


class TheFloorOfASession(unittest.TestCase):
    """`work_estimate` ends with the round and ship; `call` does not start a session with less than `MIN_LEFT` ($0.10) left, and ship is cents. Under `"first"`
    the reserve `implement` keeps is never less than that floor for the round and for ship after it (a run that spent down to the sum of the two estimates ended
    FAILED in ship); `"whole"` is the sum of the estimates, as before."""

    def tail(self, budget_stop: str, change: bool = False):
        ctx, st = TheIssuesAnAmendmentFilesAgain().real_run(budget_stop)   # the real run's prices: a round $0.0915, ship $0.021
        if change:
            st["change"] = True
        return ctx, st, nodes.session_estimate(ctx, st, "review"), nodes.session_estimate(ctx, st, "ship")

    def test_a_build_keeps_the_round_and_at_least_the_floor_for_ship_under_first(self):
        ctx, st, review, ship = self.tail("first")
        self.assertLess(ship, nodes.MIN_LEFT)
        self.assertAlmostEqual(nodes.work_estimate(ctx, st), review + nodes.MIN_LEFT)
        self.assertAlmostEqual(nodes.work_estimate(ctx, st, 1, 0, 0), nodes.issue_estimate(ctx, st) + review + nodes.MIN_LEFT)

    def test_a_change_run_keeps_at_least_the_floor_for_the_round_it_has_no_ship_session(self):
        ctx, st, review, _ = self.tail("first", change=True)
        self.assertLess(review, nodes.MIN_LEFT)
        self.assertEqual(nodes.work_estimate(ctx, st), nodes.MIN_LEFT)
        st["sessions"].append({"node": "review", "model": CHEAP, "cost_usd": 0.40})   # a round dearer than the floor is kept as it is
        self.assertEqual(nodes.work_estimate(ctx, st), nodes.session_estimate(ctx, st, "review"))

    def test_whole_is_the_sum_of_the_estimates_as_before(self):
        ctx, st, review, ship = self.tail("whole")
        self.assertAlmostEqual(nodes.work_estimate(ctx, st), review + ship)
        ctx, st, review, _ = self.tail("whole", change=True)
        self.assertEqual(nodes.work_estimate(ctx, st), review)

    def test_the_floor_of_call_is_the_constant(self):
        self.assertEqual(nodes.MIN_LEFT, 0.10)


class TheIssuesAnAmendmentFilesAgain(unittest.TestCase):
    """What an amendment files again, for the budget (`nodes.amend_refiles`): one issue for each conflict that has one, the issues blocked for a dependency that are
    opened again behind them, at least one; a contradiction of the PRD that the review itself found has no issue. And the real Kotlin build that was refused its
    amendment with $3.08 of $4.00 left: the repair, the three issues behind it and two fixes were estimated at $3.19 by a stop that sent back all of the work or none,
    and the build ended partial with every check passing; `budget_stop = "first"` prices the first unit of the work."""
    FOUND = [("001-load.md", {}), ("prd-contradiction-r1-1", {"review_found": True}), ("prd-contradiction-r1-2", {"review_found": True})]

    def refiles(self, found, with_issue=("001-load.md", "002-more.md")):
        with mock.patch.object(nodes, "amendable_conflicts", return_value=found), \
                mock.patch.object(nodes, "head_issue_text", side_effect=lambda ctx, name: "---\nid: 1\n---\n" if name in with_issue else ""):
            return nodes.amend_refiles(Ctx(4.0), {})

    def test_a_conflict_counts_as_an_issue_only_when_it_has_one(self):
        self.assertEqual(self.refiles(self.FOUND), 1)                                   # one issue, two findings of the review about the PRD
        self.assertEqual(self.refiles(self.FOUND[1:]), 1)                               # none has an issue: an amended criterion is still somebody's work
        self.assertEqual(self.refiles([*self.FOUND, ("002-more.md", {})]), 2)
        self.assertEqual(self.refiles([]), 0)

    def test_whole_counts_the_amendable_conflicts_as_before(self):
        ctx = Ctx(4.0)
        ctx.cfg["budget_stop"] = "whole"
        with mock.patch.object(nodes, "amendable_conflicts", return_value=self.FOUND), mock.patch.object(nodes, "head_issue_text", return_value="---\nid: 1\n---\n"), \
                mock.patch.object(nodes, "dependents_reopened", return_value=[("002-more.md", "001-load.md")]):
            self.assertEqual(nodes.amend_refiles(ctx, {}), 3)   # the conflicts, whether or not they have an issue, and nothing behind them
            ctx.cfg["budget_stop"] = "first"
            self.assertEqual(nodes.amend_refiles(ctx, {}), 4)   # the three have an issue (mocked) and one dependent is opened behind them
        with mock.patch.object(nodes, "amendable_conflicts", return_value=[]):
            self.assertEqual(nodes.amend_refiles(ctx, {}), 0)

    def real_run(self, budget_stop: str):
        """The context and the state of the real run: $0.92 spent of $4.00, one implement session of $0.363, the cheap model for everything."""
        ctx = Ctx(4.0, steps=(CHEAP, STRONG))
        ctx.cfg["models"] = {"default": CHEAP}
        ctx.cfg["budget_stop"] = budget_stop
        ctx.holdout_store = None
        st = {"cost_usd": 0.92, "sessions": [{"node": "decide", "model": CHEAP, "cost_usd": 0.014}, {"node": "prd", "model": CHEAP, "cost_usd": 0.095},
                                             {"node": "holdout", "model": CHEAP, "cost_usd": 0.035},
                                             {"node": "implement", "model": CHEAP, "issue": "001-load.md", "cost_usd": 0.363},
                                             {"node": "review", "model": CHEAP, "cost_usd": 0.061}]}
        return ctx, st

    def test_the_whole_of_the_real_runs_work_is_short_and_its_first_unit_is_not(self):
        # the amendment files three issues again (one with an issue, two blocked for waiting on it: `dependents_reopened`) and the round has two fixes
        ctx, st = self.real_run("whole")
        whole = nodes.stop_estimate(ctx, st, 0, 3, 2)
        self.assertEqual(whole, nodes.work_estimate(ctx, st, 0, 3, 2))
        self.assertEqual(nodes.budget_short(ctx, st, whole), (3.08, round(whole, 2)))   # the all-or-nothing stop: nothing is sent back, the run ends partial with most of its money
        ctx, st = self.real_run("first")
        first = nodes.stop_estimate(ctx, st, 0, 3, 2)
        self.assertEqual(first, nodes.first_unit_estimate(ctx, st, 0, 3, 2))
        self.assertLess(first, whole)
        self.assertIsNone(nodes.budget_short(ctx, st, first))
        floor = nodes.MIN_LEFT - nodes.session_estimate(ctx, st, "ship")   # ship is cents: "first" keeps the floor of a session for it, "whole" does not
        self.assertAlmostEqual(whole - first, 2 * nodes.issue_estimate(ctx, st) - floor)   # the repair, one issue filed again and the two fixes built before it: the two issues behind it are trimmed

    def test_the_first_unit_is_what_is_built_before_the_amended_issue_and_one_issue_filed_again_else_one_issue_else_one_fix_else_nothing(self):
        ctx, st = self.real_run("first")
        # the fixes and planned issues a round files are numbered below the issue the amendment files again: `implement` builds them first
        self.assertEqual(nodes.first_unit_estimate(ctx, st, 4, 2, 5), nodes.work_estimate(ctx, st, 4, 1, 5))
        self.assertGreater(nodes.first_unit_estimate(ctx, st, 0, 2, 5), nodes.work_estimate(ctx, st, 0, 1, 0))
        self.assertEqual(nodes.first_unit_estimate(ctx, st, 4, 0, 5), nodes.work_estimate(ctx, st, 1, 0, 0))
        self.assertEqual(nodes.first_unit_estimate(ctx, st, 0, 0, 5), nodes.work_estimate(ctx, st, 0, 0, 1))
        self.assertEqual(nodes.first_unit_estimate(ctx, st, 0, 0, 0), nodes.work_estimate(ctx, st))
        self.assertEqual(nodes.stop_estimate(ctx, st, 4, 0, 5), nodes.work_estimate(ctx, st, 1, 0, 0))
        del ctx.cfg["budget_stop"]   # no setting: the default is the first unit
        self.assertEqual(nodes.stop_estimate(ctx, st, 4, 0, 5), nodes.work_estimate(ctx, st, 1, 0, 0))

    def test_whole_prices_everything_as_before(self):
        ctx, st = self.real_run("whole")
        self.assertEqual(nodes.stop_estimate(ctx, st, 4, 2, 5), nodes.work_estimate(ctx, st, 4, 2, 5))
        self.assertFalse(nodes.budget_first(ctx))

    def test_the_setting_is_validated_and_first_is_the_default(self):
        self.assertEqual(cli.load_config()["budget_stop"], "first")
        import tempfile
        text = (ROOT / "config.toml").read_text()
        with tempfile.TemporaryDirectory() as d:
            for value, ok in (("whole", True), ("first", True), ("some", False)):
                path = Path(d) / "c.toml"
                path.write_text(text.replace('budget_stop = "first"', f'budget_stop = "{value}"'))
                if ok:
                    self.assertEqual(cli.load_config(path=path)["budget_stop"], value)
                else:
                    with self.assertRaises(SystemExit):
                        cli.load_config(path=path)


class TheAttemptIsPricedAsTheReviewPricedIt(unittest.TestCase):
    """`implement`'s own budget guard: a fix the review filed is priced as the review priced it (the median session), a planned issue by the dearest."""
    SESSIONS = [{"node": "implement", "model": CHEAP, "issue": "001-a.md", "cost_usd": 0.40}, {"node": "implement", "model": CHEAP, "issue": "002-b.md", "cost_usd": 0.02},
                {"node": "implement", "model": CHEAP, "issue": "003-c.md", "cost_usd": 0.04}, {"node": "review", "model": CHEAP, "cost_usd": 0.06}]
    HEADS = {"004-fix.md": "---\nid: 4\nstatus: open\nsource: review\n---\n\n# Fix\n\nThe text says source: nothing.\n", "003-c.md": "---\nid: 3\nstatus: open\n---\n\n# C\n\nsource: review\n"}

    def estimate(self, name, sessions=None):
        ctx = Ctx(4.0, steps=(CHEAP,))
        ctx.cfg["models"] = {"default": CHEAP}
        st = {"cost_usd": 0.52, "sessions": sessions or self.SESSIONS}
        with mock.patch.object(nodes, "head_issue_text", side_effect=lambda c, n: self.HEADS.get(n, "")):
            return nodes.attempt_estimate(ctx, st, name), nodes.fix_estimate(ctx, st), nodes.session_estimate(ctx, st, "implement")

    def test_a_fix_is_the_median_and_a_planned_issue_the_dearest(self):
        fix, median, dearest = self.estimate("004-fix.md")
        self.assertEqual(fix, max(median, nodes.MIN_LEFT))   # the median is $0.06: the guard prices an attempt at the floor of a session at least
        self.assertLess(median, dearest)
        planned, _, dearest = self.estimate("003-c.md")   # `source: review` in the body is not the frontmatter the factory wrote
        self.assertEqual(planned, dearest)

    def test_a_fix_dearer_than_the_floor_is_the_median_times_the_margin_exactly(self):
        dear = [{"node": "implement", "model": CHEAP, "issue": f"00{i}-x.md", "cost_usd": c} for i, c in enumerate((0.40, 0.30, 0.20), 1)] \
            + [{"node": "review", "model": CHEAP, "cost_usd": 0.06}]
        fix, estimate, dearest = self.estimate("004-fix.md", dear)
        self.assertEqual(fix, estimate)
        self.assertEqual(fix, nodes.BUDGET_MARGIN * 0.30)   # the median of the three sessions, with the margin, as `fix_estimate` says
        self.assertGreater(fix, nodes.MIN_LEFT)
        self.assertLess(fix, dearest)

    def test_the_guard_is_armed_only_when_a_review_and_an_implement_session_are_paid(self):
        ctx = Ctx(4.0)
        self.assertTrue(nodes.budget_guards_implement(ctx, {"sessions": self.SESSIONS}))
        self.assertFalse(nodes.budget_guards_implement(ctx, {"sessions": self.SESSIONS[:3]}))   # no review yet
        self.assertFalse(nodes.budget_guards_implement(ctx, {"sessions": self.SESSIONS[3:]}))   # no implement session: it would be priced at its cap
        ctx.cfg["budget_stop"] = "whole"
        self.assertFalse(nodes.budget_guards_implement(ctx, {"sessions": self.SESSIONS}))


class BudgetBeforeEscalation(unittest.TestCase):
    def test_an_unaffordable_escalated_attempt_runs_on_the_first_model(self):
        ctx = Ctx(10.0)
        self.assertEqual(nodes.budgeted_choice(ctx, state(9.5), "implement", "i"), (CHEAP, False, False, "budget"))   # 0.5 left: opus 0.75 no, haiku 0.15 yes

    def guarded(self, cost: float):
        """The armed guard (a review and an implement session paid): $4.00 total, the escalated attempt of `003-x.md` priced at $1.125, the round and ship at $0.25."""
        ctx = Ctx(4.0, steps=(CHEAP, STRONG))
        ctx.cfg["models"] = {"default": CHEAP}
        ctx.cfg["node_budget_usd"] = {"default": 3.0, "implement": 4.0, "review": 4.0, "ship": 1.0}
        ctx.holdout_store = None
        st = {"cost_usd": cost, "issue_attempts": {"003-x.md": 2},
              "sessions": [{"node": "decide", "model": CHEAP, "cost_usd": 0.05}, {"node": "implement", "model": CHEAP, "issue": "001-a.md", "cost_usd": 0.30},
                           {"node": "implement", "model": CHEAP, "issue": "003-x.md", "cost_usd": 0.25}, {"node": "review", "model": CHEAP, "cost_usd": 0.10}]}
        return ctx, st

    def choice(self, ctx, st):
        with mock.patch.object(nodes, "head_issue_text", lambda c, n: "---\nid: 3\nstatus: open\n---\n"):
            return nodes.budgeted_choice(ctx, st, "implement", "003-x.md")

    def test_an_escalated_attempt_that_does_not_fit_what_is_left_less_the_round_and_ship_runs_on_the_first_model(self):
        """$1.25 left: the escalated attempt ($1.125) fits that, but the session is capped at what is left less the round and ship ($1.00), and it would die at its cap."""
        ctx, st = self.guarded(2.75)
        self.assertTrue(nodes.budget_guards_implement(ctx, st))
        left = 4.0 - st["cost_usd"]
        esc = nodes.escalation_estimate(ctx, st, "implement", STRONG, "003-x.md")
        room = left - nodes.work_estimate(ctx, st)
        self.assertTrue(room < esc <= left, (room, esc, left))
        self.assertEqual(self.choice(ctx, st), (CHEAP, False, False, "budget"))
        ctx.cfg["budget_stop"] = "whole"   # the guard is off: what is left is what is compared, as before
        self.assertEqual(self.choice(ctx, st), (STRONG, True, False, ""))

    def test_an_escalated_attempt_that_fits_the_room_escalates_with_the_guard_armed(self):
        ctx, st = self.guarded(2.30)   # $1.70 left, $1.45 of room against $1.125
        self.assertEqual(self.choice(ctx, st), (STRONG, True, False, ""))

    def test_an_affordable_one_escalates_as_before(self):
        self.assertEqual(nodes.budgeted_choice(Ctx(10.0), state(1.0), "implement", "i"), (TOP, True, False, ""))

    def test_when_neither_is_affordable_it_is_as_today(self):
        self.assertEqual(nodes.budgeted_choice(Ctx(10.0), state(9.95), "implement", "i"), (TOP, True, False, ""))   # 0.05 left: the guard of `call` stops it

    def test_the_first_attempt_and_a_run_without_a_list_are_not_touched(self):
        self.assertEqual(nodes.budgeted_choice(Ctx(10.0), state(9.5, 1), "implement", "i")[3], "")
        no_list = Ctx(10.0, steps=())
        self.assertEqual(nodes.budgeted_choice(no_list, state(9.5), "implement", "i"), (CHEAP, False, False, ""))

    def test_an_escalated_attempt_is_priced_by_what_such_attempts_cost_in_this_run(self):
        ctx = Ctx(4.0, steps=(CHEAP, STRONG))
        st = {"cost_usd": 2.05, "issue_attempts": {"i": 2}, "sessions": [{"node": "implement", "model": CHEAP, "cost_usd": 0.49}]}
        self.assertEqual(nodes.budgeted_choice(ctx, st, "implement", "i")[3], "budget")   # 0.49 x 3 x 1.5 = 2.2 against 1.95 left: no record of its own
        st["sessions"].append({"node": "implement", "model": STRONG, "cost_usd": 0.22})
        self.assertAlmostEqual(nodes.escalation_estimate(ctx, st, "implement", STRONG), 0.33)
        self.assertEqual(nodes.budgeted_choice(ctx, st, "implement", "i"), (STRONG, True, False, ""))   # 0.33 against 1.95 left
        st["sessions"].append({"node": "implement", "model": STRONG, "cost_usd": 0.60})
        st["cost_usd"] = 3.2
        self.assertEqual(nodes.budgeted_choice(ctx, st, "implement", "i")[3], "budget")   # 0.9 against 0.8 left, and the first model's 0.735 fits

    def test_the_first_escalation_of_a_run_is_priced_by_the_issues_own_attempt_not_the_runs_dearest(self):
        """A real Kotlin build: the first issue's first attempt cost $0.97, so every retry was priced at the cap and none escalated with half the budget left."""
        ctx = Ctx(4.0, steps=(CHEAP, STRONG))
        st = {"cost_usd": 1.82, "issue_attempts": {"003-anomalies.md": 2, "001-load.md": 2},
              "sessions": [{"node": "implement", "model": CHEAP, "issue": "001-load.md", "cost_usd": 0.971},
                           {"node": "implement", "model": CHEAP, "issue": "001-load.md", "cost_usd": 0.011},
                           {"node": "implement", "model": CHEAP, "issue": "002-levels.md", "cost_usd": 0.208},
                           {"node": "implement", "model": CHEAP, "issue": "003-anomalies.md", "cost_usd": 0.307}]}
        self.assertAlmostEqual(nodes.escalation_estimate(ctx, st, "implement", STRONG, "003-anomalies.md"), 0.307 * 3 * 1.5)   # its own attempt at sonnet's price
        self.assertEqual(nodes.budgeted_choice(ctx, st, "implement", "003-anomalies.md"), (STRONG, True, False, ""))             # 1.38 against 2.18 left
        whole = nodes.escalation_estimate(ctx, st, "implement", STRONG)                                                          # no issue named: the run's dearest, as before
        self.assertGreater(whole, 2.18)
        self.assertEqual(nodes.escalation_estimate(ctx, st, "implement", STRONG, "001-load.md"), whole)                          # the dear issue's own retry is still dear
        self.assertEqual(nodes.budgeted_choice(ctx, dict(st, cost_usd=1.29), "implement", "001-load.md")[3], "budget")           # 2.71 left does not cover it

    def test_a_cheap_fix_does_not_make_a_big_issues_retry_look_cheap(self):
        ctx = Ctx(5.0, steps=(CHEAP, STRONG))
        st = {"cost_usd": 3.0, "issue_attempts": {"001-big.md": 2},
              "sessions": [{"node": "implement", "model": CHEAP, "issue": "001-big.md", "cost_usd": 0.90},
                           {"node": "implement", "model": STRONG, "issue": "002-fix.md", "cost_usd": 0.10}]}
        self.assertAlmostEqual(nodes.escalation_estimate(ctx, st, "implement", STRONG), 0.15)                 # without the issue: as before
        self.assertAlmostEqual(nodes.escalation_estimate(ctx, st, "implement", STRONG, "002-fix.md"), 0.15)  # the fix's own dearest, priced at sonnet
        self.assertAlmostEqual(nodes.escalation_estimate(ctx, st, "implement", STRONG, "001-big.md"), 4.05)  # 0.90 x 3 x 1.5
        self.assertEqual(nodes.budgeted_choice(ctx, st, "implement", "001-big.md"), (CHEAP, False, False, "budget"))   # 2.0 left: haiku 1.35 fits

    def test_the_report_says_it(self):
        lines = nodes.escalation_lines({"escalation_held_budget": {"001-a.md": {"2": CHEAP}}})
        self.assertTrue(any("held back for the budget" in l and "001-a.md" in l for l in lines), lines)


class EventKinds(unittest.TestCase):
    def test_every_kind_the_code_emits_is_listed(self):
        found: set[str] = set()
        pat = re.compile(r"""(?:\bemit|\b_emit|\.event)\(\s*(?:\w+\s*,\s*)?["']([a-z_]+)["']""")
        for path in sorted((ROOT / "factory").glob("*.py")):
            found |= set(pat.findall(path.read_text()))
        self.assertIn("delivery", found)   # the scan finds something
        self.assertEqual(sorted(found - cli.EVENT_KINDS), [])


class NewFamily(unittest.TestCase):
    def test_a_newer_family_resolves_by_id_and_alias(self):
        self.assertEqual(modelnames.resolve("claude-fable-5-2"), "claude-fable-5-2")
        self.assertEqual(modelnames.resolve("claude-fable-5-2-20270101[1m]"), "claude-fable-5-2")
        self.assertEqual(modelnames.resolve("Fable"), "claude-fable-5-2")   # an alias names what the table says it names today
        self.assertEqual(modelnames.unknown(["fable", "claude-fable-5-2", "opus"]), [])

    def test_names_that_are_not_claude_ids_or_family_aliases_stay_refused(self):
        for bad in ("gpt-5", "gemini", "llama", "claude-nova-1-0", "opusplan", "default", "sonet", "opuss", "claude", "claude-sonet-5-5", "claude-opsu-5-5", "claude-hiaku-5-5", "claude-fable", "claude-fable-x", "anthropic.claude-fable-5-2-v1:0", "my model", ""):
            self.assertIsNone(modelnames.resolve(bad), bad)

    def test_a_bare_alias_and_an_id_of_one_family_are_the_same_model_for_the_judge_checks(self):
        self.assertTrue(modelnames.same("fable", "claude-fable-5-2"))
        self.assertTrue(modelnames.same("claude-fable-5-2", "FABLE"))
        self.assertFalse(modelnames.same("fable", "claude-sonnet-5-5"))
        self.assertFalse(modelnames.same("sonnet", "claude-sonnet-5-4"))   # known families still compare by id

    def test_the_judge_checks_refuse_a_new_family_spelled_two_ways(self):
        cfg = {"models": {"default": STRONG, "review": "claude-fable-5-2", "holdout": "claude-fable-5-2"}, "escalation": {"implement": ["haiku", "fable"]}, "fallback_models": {}}
        with self.assertRaises(SystemExit):
            cli.check_escalation(cfg)
        cfg = {"models": {"default": STRONG, "implement": "fable"}, "fallback_models": {"review": ["claude-fable-5-2"]}}
        with self.assertRaises(SystemExit):
            cli.check_fallbacks(cfg)

    def test_an_unknown_family_is_priced_as_the_dearest_and_said_once(self):
        modelnames.take_notes()
        modelnames._said.discard("fable")
        self.assertEqual(modelnames.weight("claude-fable-5-2"), max(modelnames.WEIGHT.values()))
        self.assertEqual(modelnames.weight("fable"), max(modelnames.WEIGHT.values()))
        notes = modelnames.take_notes()
        self.assertEqual(len(notes), 1)
        self.assertIn("fable", notes[0])
        self.assertEqual(modelnames.take_notes(), [])

    def test_a_session_on_it_is_priced_at_least_as_dear_as_opus(self):
        st = {"sessions": [{"node": "implement", "model": "claude-fable-5-2", "cost_usd": 1.0}]}
        self.assertGreaterEqual(nodes.priced_at("claude-fable-5-2", 1.0, TOP), 1.0)
        self.assertGreaterEqual(nodes.session_costs(st, "implement", CHEAP)[0], 0.2)


class PinnedTestCommand(unittest.TestCase):
    def st(self, cmd):
        return {"change": {"test_cmd": cmd, "kind_of_change": "feature"}}

    def test_the_prompts_name_the_pinned_command_as_the_way(self):
        for node in ("implement", "review"):
            text = change.appendix(self.st("python -m pytest -q"), node)
            self.assertIn("`python -m pytest -q`", text)
            self.assertIn("allowed exactly as written", text)
            self.assertIn("`make test`", text)   # the documented wrapper is said not to be allowed; the test tool itself is not forbidden
            self.assertNotIn("only way", text)

    def test_nothing_is_said_without_one(self):
        for st in (self.st(None), {"change": {}}, self.st("make test $(pwd)")):
            self.assertNotIn("allowed exactly as written", change.appendix(st, "implement"))

    def test_the_allow_list_is_the_exact_pinned_command_only(self):
        self.assertEqual(change.bash_extra_of({"test_cmd": "make test"}), ["Bash(make test)"])


class RefactorReview(unittest.TestCase):
    def st(self, kind):
        return {"change": {"kind_of_change": kind}}

    def test_a_refactoring_review_must_answer_per_finding(self):
        item = nodes.review_schema(self.st("refactor"))["properties"]["findings"]["items"]
        self.assertEqual(item["properties"]["behaviour_changed"]["enum"], ["yes", "no"])
        self.assertIn("behaviour_changed", item["required"])
        other = nodes.review_schema(self.st("feature"))["properties"]["findings"]["items"]
        self.assertNotIn("behaviour_changed", other["properties"])
        self.assertNotIn("behaviour_changed", nodes.REVIEW["properties"]["findings"]["items"]["properties"])   # the shared schema is not changed

    def test_the_prompt_asks_it_only_for_a_refactoring(self):
        self.assertIn("behaviour_changed", change.appendix(self.st("refactor"), "review"))
        self.assertNotIn("behaviour_changed", change.appendix(self.st("feature"), "review"))

    def test_a_yes_blocks_a_complete_outcome(self):
        st = self.st("refactor")
        change.note_behaviour(st, {"findings": [{"behaviour_changed": "no"}, {"behaviour_changed": "yes"}, {"title": "from the orchestrator"}]})
        self.assertEqual(st["change"]["behaviour_changed"], 1)
        self.assertTrue(any("observable behaviour changed" in r for r in change.outcome_reasons(st, {}, True)))
        change.note_behaviour(st, {"findings": [{"behaviour_changed": "no"}]})   # the last round replaces the one before
        self.assertFalse(any("observable behaviour changed" in r for r in change.outcome_reasons(st, {}, True)))

    def test_a_minor_yes_survives_a_later_empty_round(self):
        st = self.st("refactor")
        out = {"findings": [{"behaviour_changed": "yes", "severity": "minor", "title": "t1"}, {"behaviour_changed": "no", "severity": "major", "title": "t2"}]}
        change.note_behaviour(st, out)
        change.keep_behaviour(st, out)
        self.assertEqual(st["change"]["behaviour_changed"], 0)
        for out in ({"findings": []}, {"findings": []}):   # the later rounds read only the fix diff
            change.note_behaviour(st, out)
            change.keep_behaviour(st, out)
        self.assertTrue(any("1 finding" in r and "behaviour changed" in r for r in change.outcome_reasons(st, {}, True)))

    def test_a_filed_yes_is_counted_for_its_round_only(self):
        st = self.st("refactor")
        out = {"findings": [{"behaviour_changed": "yes", "severity": "major", "title": "t"}]}
        change.note_behaviour(st, out)
        change.keep_behaviour(st, out)
        self.assertEqual(st["change"]["behaviour_changed"], 1)
        change.note_behaviour(st, {"findings": []})
        change.keep_behaviour(st, {"findings": []})
        self.assertFalse(any("behaviour changed" in r for r in change.outcome_reasons(st, {}, True)))

    def test_another_kind_is_never_blocked_by_it(self):
        st = self.st("feature")
        change.note_behaviour(st, {"findings": [{"behaviour_changed": "yes"}]})
        self.assertFalse(any("observable behaviour changed" in r for r in change.outcome_reasons(st, {}, True)))


if __name__ == "__main__":
    unittest.main()


class TheReviewAndImplementAgreeAcrossTheFloor(unittest.TestCase):
    """The review's stop prices the first unit it sends back and `implement`'s guard prices the attempt and the round and ship after it: with sessions of
    cents (a unit priced under `MIN_LEFT`) the two must answer the same for every amount that is left, so that no round is paid for a fix that is blocked
    at once."""
    CHEAP_RUN = [{"node": "implement", "model": CHEAP, "issue": "001-a.md", "cost_usd": 0.02}] * 3 + [{"node": "review", "model": CHEAP, "cost_usd": 0.02},
                                                                                                      {"node": "ship", "model": CHEAP, "cost_usd": 0.02}]
    HEADS = {"004-fix.md": "---\\nid: 4\\nstatus: open\\nsource: review\\n---\\n\\n# Fix\\n", "003-c.md": "---\\nid: 3\\nstatus: open\\n---\\n\\n# C\\n"}

    def ctx(self, left: float, stop: str = "first"):
        ctx = Ctx(left, steps=(CHEAP,))
        ctx.cfg["models"] = {"default": CHEAP}
        ctx.cfg["budget_stop"] = stop
        return ctx, {"cost_usd": 0.0, "sessions": self.CHEAP_RUN}

    def answers(self, left: float, name: str, issues: int, fixes: int):
        ctx, st = self.ctx(left)
        with mock.patch.object(nodes, "head_issue_text", side_effect=lambda c, n: self.HEADS.get(n, "")):
            review_stops = nodes.review_budget_stop(ctx, st, 1, issues, 0, fixes)
            implement_short = bool(nodes.budget_short(ctx, st, nodes.attempt_estimate(ctx, st, name) + nodes.work_estimate(ctx, st)))
        return review_stops, implement_short

    def edges(self, name: str, issues: int, fixes: int):
        ctx, st = self.ctx(4.0)
        with mock.patch.object(nodes, "head_issue_text", side_effect=lambda c, n: self.HEADS.get(n, "")):
            edge = nodes.stop_estimate(ctx, st, issues, 0, fixes)
            self.assertAlmostEqual(edge, nodes.attempt_estimate(ctx, st, name) + nodes.work_estimate(ctx, st))   # the one price, from both sides
        return edge

    def test_a_fix_is_stopped_by_the_review_exactly_when_implement_would_refuse_it(self):
        edge = self.edges("004-fix.md", 0, 1)
        old = nodes.fix_estimate(*self.ctx(4.0)) + nodes.session_estimate(*self.ctx(4.0), "review") + nodes.MIN_LEFT   # the review's old price of the same fix
        self.assertLess(old, edge)   # the window existed: the floor moves the review's price up to implement's
        for left in (old - 0.005, old, (old + edge) / 2, edge - 1e-6, edge, edge + 1e-6, edge + 0.05):
            review_stops, implement_short = self.answers(left, "004-fix.md", 0, 1)
            self.assertEqual(review_stops, implement_short, left)
        self.assertEqual(self.answers(old, "004-fix.md", 0, 1), (True, True))
        self.assertEqual(self.answers(edge + 1e-6, "004-fix.md", 0, 1), (False, False))

    def test_a_planned_issue_is_stopped_by_the_review_exactly_when_implement_would_refuse_it(self):
        edge = self.edges("003-c.md", 1, 0)
        for left in (edge - 0.05, edge - 1e-6, edge, edge + 1e-6, edge + 0.05):
            review_stops, implement_short = self.answers(left, "003-c.md", 1, 0)
            self.assertEqual(review_stops, implement_short, left)
        self.assertEqual(self.answers(edge - 1e-6, "003-c.md", 1, 0), (True, True))
        self.assertEqual(self.answers(edge + 1e-6, "003-c.md", 1, 0), (False, False))

    def test_the_floor_is_only_under_first_and_only_in_the_first_unit(self):
        ctx, st = self.ctx(4.0, "whole")
        review, ship = nodes.session_estimate(ctx, st, "review"), nodes.session_estimate(ctx, st, "ship")
        fix, issue = nodes.fix_estimate(ctx, st), nodes.issue_estimate(ctx, st)
        self.assertLess(fix, nodes.MIN_LEFT)
        for n_issues, n_fixes in ((0, 1), (1, 0), (3, 2)):   # the values of the formula as it was
            self.assertEqual(nodes.stop_estimate(ctx, st, n_issues, 0, n_fixes), n_issues * issue + n_fixes * fix + review + ship)
            self.assertEqual(nodes.work_estimate(ctx, st, n_issues, 0, n_fixes), n_issues * issue + n_fixes * fix + review + ship)
        ctx, st = self.ctx(4.0)   # under first the whole work is not floored per unit either: the grouping and the arbiter guards price the whole
        self.assertAlmostEqual(nodes.work_estimate(ctx, st, 0, 0, 2), 2 * fix + review + nodes.MIN_LEFT)
        self.assertAlmostEqual(nodes.stop_estimate(ctx, st, 0, 0, 2), max(fix, nodes.MIN_LEFT) + review + nodes.MIN_LEFT)
