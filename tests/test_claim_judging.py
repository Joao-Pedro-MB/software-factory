"""A claimed spec conflict that no review answered is judged before ship (`judge_before_ship`): once per run, outside the round cap, under the budget guard.

`test_factory` and `test_prd_amend` are imported as modules, not by name, so that their test classes are not collected a second time here.
"""
from __future__ import annotations

import test_prd_amend as pa
import test_factory as tf
from factory import nodes

FIRST, SECOND = pa.FIRST, pa.SECOND
BUDGET = 0.6   # with sessions of $0.05: the round and what it may send to be built are estimated above what is left when the claim stays unanswered
JUDGE = "judge the claimed spec conflicts"


def answer(at, confirmed, **extra):
    """A review that says nothing about the claims but at the call `at` (the judging round), where it answers the issue of the first claim."""
    def review(ws, n):
        out = {"verdict": "ship", "summary": "s", "findings": []}
        if n == at:
            out["conflict_verdicts"] = [{"issue": FIRST, "confirmed": confirmed, "reason": "r", "evidence": "docs/PRD.md:9", **extra}]
        return out
    return review


class JudgedBeforeShip(pa.AmendBase):
    def judge_calls(self):
        return [p for n, p in self.llm.prompts if n == "review" and JUDGE in p]

    def test_a_claim_no_review_answered_is_judged_and_a_refuted_one_is_filed_again_and_built(self):
        state, _ = self.build(self.script(review=answer(2, False)), max_review_rounds=1)
        self.assertEqual(len(self.judge_calls()), 1)
        self.assertEqual(state["conflicts"][FIRST]["verdict"], "refuted")
        self.assertIn(FIRST, state["refiled"])
        self.assertEqual(self.statuses()[state["refiled"][FIRST]], "done")
        self.assertEqual(state["judging_done"], True)
        self.assertEqual((state["outcome"], state["partial_reasons"]), ("complete", []))
        self.assertNotIn("claimed, not judged", self.report())

    def test_a_confirmed_claim_takes_the_amend_road_and_the_issue_is_filed_again(self):
        state, _ = self.build(self.script(review=answer(2, True, cause="prd")), max_review_rounds=1)
        self.assertEqual(len(self.judge_calls()), 1)
        self.assertEqual(state["conflicts"][FIRST]["verdict"], "confirmed")
        self.assertEqual(len(nodes.amendment_records(state)), 1)
        self.assertIn(FIRST, state["refiled"])
        self.assertEqual(state["outcome"], "complete", state["partial_reasons"])

    def test_the_judging_round_has_no_gate_no_scenarios_and_is_the_only_one(self):
        state, _ = self.build(self.script(review=answer(2, False)), max_review_rounds=1)
        prompt = self.judge_calls()[0]
        self.assertNotIn("Hidden acceptance checks", prompt)
        self.assertIn("the only time they are judged", prompt)
        self.assertEqual(state["judging"]["round"], 2)
        self.assertGreaterEqual(state["review_extra_rounds"], 1)   # the round is outside `max_review_rounds`: the cap holds it and the round that sees what it filed

    def test_a_judging_that_answers_nothing_is_not_asked_again_and_the_report_says_claimed_not_judged(self):
        state, _ = self.build(self.script(review=answer(99, True)), max_review_rounds=1)
        self.assertEqual(len(self.judge_calls()), 1)
        self.assertEqual(self.statuses()[FIRST], "blocked")
        self.assertTrue(any("claimed, not judged" in r for r in state["partial_reasons"]), state["partial_reasons"])
        self.assertEqual(state["outcome"], "partial")

    def test_a_run_that_cannot_pay_for_it_ships_as_it_did_and_says_the_bound(self):
        state, _ = self.build(tf.FakeLLM(self.script(review=answer(2, False)), cost=0.05), max_review_rounds=1, total_budget_usd=BUDGET)
        self.assertEqual(self.judge_calls(), [])
        self.assertIn("claim_judging_budget", state["bounds_hit"])
        self.assertTrue(any("claimed, not judged" in r for r in state["partial_reasons"]), state["partial_reasons"])

    def test_a_claim_the_review_answered_is_not_judged_again(self):
        def review(ws, n):
            out = {"verdict": "ship", "summary": "s", "findings": []}
            if n == 1:
                out["conflict_verdicts"] = [{"issue": FIRST, "confirmed": False, "reason": "r", "evidence": "docs/PRD.md:9"}]
            return out
        state, _ = self.build(self.script(review=review), max_review_rounds=3)
        self.assertEqual(self.judge_calls(), [])
        self.assertNotIn("judging", state)

    def test_a_claim_of_the_lineage_after_the_judging_stays_unjudged_and_nothing_loops(self):
        def implement(ws, n):   # the issue filed again claims once more
            tf.add_test(ws, f"work{n}")
            if n <= 2:
                return {"done": False, "summary": "stuck", "conflict": dict(pa.CLAIM)}
            return {"done": True, "summary": f"did {n}"}
        state, _ = self.build(self.script(review=answer(2, False), implement=implement), max_review_rounds=1)
        self.assertEqual(len(self.judge_calls()), 1)
        self.assertTrue(any("claimed, not judged" in r for r in state["partial_reasons"]), state["partial_reasons"])


PROBLEMS = ["US-1.2 and the rule on line 9 disagree: see docs/PRD.md:9 and docs/PRD.md:12", "the export format is never defined"]


class OpenPlanProblems(pa.AmendBase):
    """The problems the plan review still had when planning ended are read: by the issue planner, by the first review round, and by the report."""

    def script(self, problems=PROBLEMS, touching="OP-1", **over):
        def issues(ws, n):
            for i, covers in ((1, "US-1.1, US-1.2"), (2, "US-2.3")):
                note = f"\n## Constraints\n\nOpen plan problem {touching}: build only the part that is not in question\n" if i == 1 and touching else ""
                tf.write(ws, f"issues/00{i}-thing-{i}.md", f"---\nid: 00{i}\ntitle: thing {i}\nstatus: open\ncovers: [{covers}]\n---\n# thing {i}\n{note}")
            return {"summary": "ok"}
        s = dict(prd=pa.prd_writer(), plan_review=lambda ws, n: {"approved": False, "problems": list(problems)} if problems else {"approved": True, "problems": []},
                 issues=issues, implement=lambda ws, n: (tf.add_test(ws, f"work{n}") or {"done": True, "summary": f"did {n}"}), review=lambda ws, n: {"verdict": "ship", "summary": "s", "findings": []})
        s.update(over)
        return tf.happy_script(**s)

    def test_the_problems_reach_the_issue_planner_and_the_first_review_round_only(self):
        state, _ = self.build(self.script(), max_plan_revisions=1)
        self.assertEqual([r["id"] for r in state["open_plan_problems"]], ["OP-1", "OP-2"])
        planner = self.prompts("issues")[0]
        self.assertIn("Problems the plan review left open", planner)
        self.assertIn("OP-1: US-1.2 and the rule on line 9 disagree", planner)
        self.assertIn("Open plan problem OP-<n>", planner)
        first = self.prompts("review")[0]
        self.assertIn("check these first", first)
        self.assertIn("OP-2: the export format is never defined", first)
        self.assertIn("`prd_lines`", first)

    def test_a_second_review_round_is_not_told_again(self):
        def review(ws, n):
            if n == 1:
                return {"verdict": "fix", "summary": "s", "findings": [{"severity": "major", "title": "t", "detail": "d", "evidence": "e"}]}
            return {"verdict": "ship", "summary": "s", "findings": []}
        self.build(self.script(review=review), max_plan_revisions=1, max_review_rounds=3)
        reviews = self.prompts("review")
        self.assertGreaterEqual(len(reviews), 2)
        self.assertNotIn("check these first", reviews[1])

    def test_the_issues_that_say_they_touch_a_problem_are_recorded_and_the_report_lists_each_problem_and_how_they_ended(self):
        state, _ = self.build(self.script(), max_plan_revisions=1)
        rows = {r["id"]: r for r in state["open_plan_problems"]}
        self.assertEqual(rows["OP-1"]["issues"], [FIRST])
        self.assertEqual(rows["OP-2"]["issues"], [])
        self.assertEqual(rows["OP-1"]["cites"], ["docs/PRD.md:12", "docs/PRD.md:9"])
        report = self.report()
        self.assertIn("## Plan problems left open", report)
        self.assertIn(f"touched by: issues/{FIRST} (done)", report)
        self.assertIn("touched by: no issue said so", report)

    def test_a_problem_that_cites_the_lines_of_a_contradiction_the_review_found_says_what_became_of_it(self):
        state = {"slug": "app", "idea": pa.IDEA, "cost_usd": 0.0, "open_plan_problems": [{"id": "OP-1", "text": "x", "cites": ["docs/PRD.md:9", "docs/PRD.md:12"], "issues": []}],
                 "conflicts": {"prd-contradiction-r1-1": {"review_found": True, "prd_lines": ["docs/PRD.md:9", "docs/PRD.md:12"], "amended": "changed"}}}
        lines = nodes.open_problem_lines(state, [])
        self.assertIn("the review found it a contradiction of the PRD: the PRD was amended", "\n".join(lines))

    def test_the_problems_are_bounded_in_count_and_length(self):
        rows = nodes.open_problem_rows([f"p{i} " + "x" * 1000 for i in range(30)] + [""])
        self.assertEqual(len(rows), nodes.MAX_PLAN_PROBLEMS)
        self.assertTrue(all(len(r["text"]) <= nodes.MAX_PLAN_PROBLEM for r in rows))
        self.assertEqual(nodes.open_problem_rows(["", "  "]), [])

    def test_a_run_with_no_open_problems_is_unchanged(self):
        state, _ = self.build(self.script(problems=None), max_plan_revisions=1)
        self.assertNotIn("open_plan_problems", state)
        for node in ("issues", "review"):
            self.assertNotIn("left open", self.prompts(node)[0])
        self.assertNotIn("Plan problems left open", self.report())


class TheJudgingRoundKeepsTheRoundCap(pa.AmendBase):
    """The round that only judges claims has no findings and a raised cap: it must not erase what a real round's cap left unfiled."""

    TITLE = "Totals are wrong for an empty file"

    def run_it(self, claim=True, **cfg):
        def review(ws, n):
            if n == 1:
                return {"verdict": "fix", "summary": "s", "findings": [{"severity": "major", "title": self.TITLE, "detail": "d", "evidence": "app total empty.txt prints 1"}]}
            if n == 2 and claim:
                return {"verdict": "ship", "summary": "s", "findings": [], "conflict_verdicts": [{"issue": FIRST, "confirmed": False, "reason": "r", "evidence": "docs/PRD.md:9"}]}
            return {"verdict": "ship", "summary": "s", "findings": []}
        return self.build(self.script(review=review, **({} if claim else {"implement": lambda ws, n: (tf.add_test(ws, f"work{n}") or {"done": True, "summary": "ok"})})), max_review_rounds=1, **cfg)

    def test_a_finding_the_cap_left_unfiled_still_makes_the_run_partial_after_the_judging_round(self):
        state, _ = self.run_it()
        self.assertIn("review_rounds", state["bounds_hit"])
        self.assertIn("the review ended at its round cap with a blocker or major finding", state["partial_reasons"])
        self.assertEqual(state["outcome"], "partial")
        self.assertIn(self.TITLE, self.report())

    def test_without_a_claim_the_run_is_partial_the_same_way(self):
        state, _ = self.run_it(claim=False)
        self.assertIn("the review ended at its round cap with a blocker or major finding", state["partial_reasons"])
        self.assertIn(self.TITLE, self.report())
