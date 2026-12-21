"""A review finding whose subject is the PRD itself (two of its lines cannot both hold, `prd_lines`) takes the amend route as a confirmed conflict with cause
`prd` does, and is never an implement issue: the real build in which the review's finding about where an error class lives went three rounds as three blocked issues.

`test_prd_amend` is imported as a module, not by name, so that its test classes are not collected a second time here.
"""
from __future__ import annotations

import copy
import unittest

import test_prd_amend as pa
from factory import nodes
from factory.graph import END

NAME = "prd-contradiction-r1-1"   # the name the finding has among the conflicts: no issue file
TWO_LINES = ["docs/PRD.md:5", "docs/PRD.md:11"]   # the rule (exits 2) and the example of US-1.2 (exits 1)


def finding(lines=TWO_LINES, **over):
    return {"severity": "major", "title": "The PRD contradicts itself on the exit code of a missing file", "detail": "line 5 says 2, the example of US-1.2 says 1",
            "evidence": "docs/PRD.md:5 and docs/PRD.md:11", "done_when": "docs/PRD.md says one exit code", "prd_lines": list(lines), **over}


def finding_in(rounds, **kw):
    def review(ws, n):
        out = {"verdict": "changes" if n in rounds else "ship", "summary": "s", "findings": []}
        if n in rounds:
            out["findings"] = [finding(**kw)]
        return out
    return review


class Routing(pa.AmendBase):
    def run_it(self, rounds=(1,), judge=None, **kw):
        script = self.script(review=finding_in(rounds, **kw), implement=pa.conflicting(on=lambda n: False), amend=pa.fix(changes=[pa.change(issues=(NAME,))]),
                             **({"amend_judge": judge} if judge else {}))
        return self.build(script)

    def test_a_finding_about_two_lines_of_the_prd_is_amended_and_no_implement_issue_is_filed_for_it(self):
        state, _ = self.run_it()
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(self.new_issues(), [])                                   # no issue for the finding: the amendment is the repair
        self.assertEqual(self.llm.calls.count("implement"), 2)                    # the two planned issues only
        self.assertEqual(self.llm.calls.count("amend"), 1)
        self.assertEqual(self.llm.calls.count("amend_judge"), 1)                  # the same judge as for a claim
        self.assertEqual(self.head_prd().count("exits 1"), 0)
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        (name, rec), = [(n, c) for n, c in state["conflicts"].items() if c.get("review_found")]
        self.assertEqual((rec["verdict"], rec["cause"], rec["amended"], rec["prd_lines"]), ("confirmed", "prd", "changed", TWO_LINES))
        self.assertEqual(state["prd_amendments"][0]["issues"], [name])
        self.assertEqual(state["review_rounds"], 2)                               # the repair is seen by one more round

    def test_the_amend_session_is_shown_the_finding_as_the_reviews_and_the_report_lists_it(self):
        state, _ = self.run_it()
        prompt = self.prompts("amend")[0]
        self.assertIn("the review's finding", prompt)
        self.assertIn("docs/PRD.md:5", prompt)
        rep = self.report()
        self.assertIn("## PRD contradictions found by the review", rep)
        section = rep.split("## PRD contradictions found by the review")[1].split("\n## ")[0]
        for word in ("docs/PRD.md:5", "docs/PRD.md:11", "amended", "round 1"):
            self.assertIn(word, section)
        self.assertNotIn("## Spec conflicts claimed by implementers", rep)         # it is no implementer's claim

    def test_a_refused_amendment_leaves_one_note_and_the_finding_is_not_filed_again_each_round(self):
        state, _ = self.run_it(rounds=(1, 2, 3), judge=pa.judging(accept=False, reason="the brief decides the other way"))
        self.assertEqual(self.new_issues(), [])
        self.assertEqual(self.llm.calls.count("implement"), 2)
        recs = [c for c in state["conflicts"].values() if c.get("review_found")]
        self.assertEqual(len(recs), 1)                                            # the same two lines, found again: not recorded again
        self.assertEqual(recs[0]["amended"], "failed")
        self.assertEqual(self.head_prd().count("exits 1"), 1)                     # the PRD is as it was
        rep = self.report()
        section = rep.split("## PRD contradictions found by the review")[1].split("\n## ")[0]
        self.assertEqual(section.count("docs/PRD.md:5"), 1)
        self.assertIn("not amended", section)
        self.assertEqual(len(state["prd_amendments"]), 1)

    def test_a_finding_without_prd_lines_is_an_issue_as_today(self):
        f = finding()
        f.pop("prd_lines")
        review = lambda ws, n: {"verdict": "changes" if n == 1 else "ship", "summary": "s", "findings": [copy.deepcopy(f)] if n == 1 else []}
        state, _ = self.build(self.script(review=review, implement=pa.conflicting(on=lambda n: False)))
        self.assertEqual(len(self.new_issues()), 1)
        self.assertEqual(self.llm.calls.count("amend"), 0)

    def test_a_finding_whose_lines_are_not_two_real_lines_is_an_issue_as_today(self):
        for lines in (["docs/PRD.md:5"], ["docs/PRD.md:5", "docs/PRD.md:5"], ["docs/PRD.md:5", "docs/PRD.md:999"], ["docs/PRD.md:5", "docs/PRD.md:6"], ["docs/PRD.md:5", "src/a.py:3"]):
            self.assertIsNone(nodes.prd_contradiction(finding(lines), pa.PRD), lines)
        self.assertEqual(nodes.prd_contradiction(finding(), pa.PRD), TWO_LINES)
        self.assertIsNone(nodes.prd_contradiction(finding(severity="minor"), pa.PRD))
        self.assertIsNone(nodes.prd_contradiction(finding(evidence=" "), pa.PRD))


if __name__ == "__main__":
    unittest.main()
