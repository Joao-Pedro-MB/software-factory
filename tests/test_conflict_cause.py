"""The cause of a confirmed spec conflict (the review says what clashes: the PRD with itself, the issue with the PRD, or an earlier test), where each
cause goes, the bound on how many times an issue is filed again, and what a withdrawn issue is.

`test_factory` and `test_prd_amend` are imported as modules, so that their test classes are not collected a second time here.
"""
from __future__ import annotations

import re
import unittest
from unittest import mock
from pathlib import Path

import test_change as tc
import test_change_ship as ts
import test_factory as tf
import test_prd_amend as pa
from factory import nodes
from factory.graph import END

PLAN = "---\nid: 002\ntitle: t\nstatus: blocked\nsource: planner\n---\n\n# t\n"
FINDING = "---\nid: 005\ntitle: t\nstatus: blocked\nsource: review round 2 (major)\n---\n\n# t\n"
FILED = "---\nid: 009\ntitle: t\nstatus: blocked\nsource: review round 3 (spec conflict confirmed on 005-t.md, PRD amended)\n---\n\n# t\n"
RECORD = {"tests/a.py::t": {"from": "001-x", "cases": 1}, "tests/b.py::t": {"from": "unknown", "cases": 1}, "tests/s.py::t": {"from": "scaffold", "cases": 1}}
DONE = ["001-x.md"]


PRD_TEXT = ("# PRD\n\n## Interface\n\n`app convert FILE` converts FILE. A missing FILE exits 2 and prints nothing.\n\n## User stories\n\n"
            "- US-1.1: converts a file\n- US-1.2: rejects a missing file: `app convert nope.txt` exits 1\n\n```\nan example inside a fence\n```\n")


def route(verdict=None, claim=None, root=PLAN, prd_text=PRD_TEXT, record=RECORD, done=DONE, **more):
    return nodes.conflict_route({"confirmed": True, "reason": "r", "evidence": "e", **(verdict or {})}, claim or {"explanation": "x", "evidence": "y"},
                                root_text=root, prd_text=prd_text, record=record, done_names=done, **more)


class TheRoute(unittest.TestCase):
    """`conflict_route`: a pure function of the verdict, the claim, the root of the issue's lineage, the PRD and the frozen record."""

    def test_a_prd_cause_is_the_conflict_as_it_was_and_goes_to_amend(self):
        got = route({"cause": "prd"})
        self.assertEqual((got["verdict"], got["cause"]), ("confirmed", "prd"))
        self.assertNotIn("origins", got)

    def test_a_verdict_with_no_cause_or_a_bad_one_is_the_confirmed_conflict_of_today(self):
        for v in ({}, {"cause": "nonsense"}, {"cause": 5}, {"cause": None}):
            with self.subTest(v=v):
                got = route(v)
                self.assertEqual(got["verdict"], "confirmed")
                self.assertNotIn("cause", got)
                self.assertNotIn("origins", got)

    def test_a_test_cause_needs_a_cited_file_that_declares_frozen_tests_of_a_done_issue(self):
        got = route({"cause": "test", "test": "tests/a.py:30"})
        self.assertEqual((got["cause"], got["origins"]), ("test", ["001"]))
        for cite in ("tests/c.py:3", "tests/a.py", "nonsense", "", "tests/b.py:3", "../tests/a.py:3x"):   # not frozen, no line, unknown origin
            with self.subTest(cite=cite):
                got = route({"cause": "test", "test": cite})
                self.assertNotIn("cause", got)
                self.assertNotIn("origins", got)

    def test_the_scaffolds_tests_count_as_the_origin_scaffold(self):
        got = route({"cause": "test", "test": "tests/s.py:1"})
        self.assertEqual(got["origins"], ["scaffold"])

    def test_the_citation_may_be_in_the_verdicts_evidence_and_an_issue_nobody_has_done_grants_nothing(self):
        self.assertEqual(route({"cause": "test", "test": "", "evidence": "tests/a.py:30 pins it"})["origins"], ["001"])
        self.assertNotIn("origins", route({"cause": "test", "test": "tests/a.py:30"}, done=[]))

    def test_with_no_cause_a_cited_frozen_test_in_the_claim_or_the_verdict_is_a_test_cause(self):
        for kw in ({"claim": {"explanation": "x", "evidence": "tests/a.py:40: assert main() == 0"}}, {"verdict": {"reason": "see tests/a.py:40"}},
                   {"verdict": {"cause": "test", "test": "nope", "evidence": "tests/a.py:40"}}):
            with self.subTest(kw=kw):
                got = route(**kw)
                self.assertEqual((got.get("cause"), got.get("origins")), ("test", ["001"]))

    def test_a_prd_or_an_issue_cause_is_never_changed_into_a_test_cause_by_a_citation(self):
        claim = {"explanation": "x", "evidence": "tests/a.py:40"}
        self.assertEqual(route({"cause": "prd"}, claim)["cause"], "prd")
        self.assertNotIn("origins", route({"cause": "prd"}, claim))
        self.assertEqual(route({"cause": "issue"}, claim)["cause"], "issue")
        self.assertNotIn("origins", route({"cause": "issue"}, claim))

    def test_an_issue_cause_on_an_issue_the_plan_made_is_filed_again_and_never_withdrawn(self):
        got = route({"cause": "issue", "evidence": "docs/PRD.md:5"})
        self.assertEqual(got["cause"], "issue")
        self.assertNotIn("withdrawn", got)

    def test_an_issue_cause_on_an_issue_made_from_a_finding_is_a_withdrawal_only_with_a_line_of_a_criterion_or_rule_the_reason_quotes(self):
        got = route({"cause": "issue", "evidence": "docs/PRD.md:5", "reason": "the PRD says a missing FILE exits 2 and prints nothing, the finding wants 1"}, root=FINDING)
        self.assertEqual((got["cause"], got.get("withdrawn")), ("issue", True))
        got = route({"cause": "issue", "evidence": "see docs/PRD.md:10: rejects a missing file", "reason": "US-1.2 rejects a missing file and the finding says otherwise"}, root=FINDING)
        self.assertTrue(got.get("withdrawn"))
        why = "the PRD says a missing FILE exits 2 and prints nothing"
        for evidence in ("docs/PRD.md:99", "docs/PRD.md:0", "docs/PRD.md", "the PRD says so", "src/docs/PRD.md:5", "",
                         "docs/PRD.md:1", "docs/PRD.md:3", "docs/PRD.md:4", "docs/PRD.md:7", "docs/PRD.md:12", "docs/PRD.md:13"):   # a heading, a blank line, a fence, a line that is none of the PRD
            with self.subTest(evidence=evidence):
                got = route({"cause": "issue", "evidence": evidence, "reason": why}, root=FINDING)
                self.assertNotIn("withdrawn", got)
                self.assertNotIn("cause", got)   # a verdict without a valid cause is a confirmed conflict as it always was
        self.assertNotIn("withdrawn", route({"cause": "prd", "evidence": "docs/PRD.md:5", "reason": why}, root=FINDING))
        self.assertNotIn("withdrawn", route({"cause": "test", "test": "tests/a.py:1", "evidence": "docs/PRD.md:5", "reason": why}, root=FINDING))

    def test_a_line_that_exists_but_is_not_what_the_reason_is_about_withdraws_nothing(self):
        for reason in ("the finding contradicts the PRD", "the issue is wrong", "converts a banana", ""):
            with self.subTest(reason=reason):
                self.assertNotIn("withdrawn", route({"cause": "issue", "evidence": "docs/PRD.md:5", "reason": reason}, root=FINDING))
        self.assertNotIn("withdrawn", route({"cause": "issue", "evidence": "docs/PRD.md:9", "reason": "a missing FILE exits 2 and prints nothing"}, root=FINDING))   # the words of another line

    def test_nothing_in_the_claim_can_withdraw_anything(self):
        got = route({"cause": "issue", "evidence": "nothing"}, {"explanation": "docs/PRD.md:3", "evidence": "docs/PRD.md:3"}, root=FINDING)
        self.assertNotIn("withdrawn", got)

    def test_a_state_that_is_damaged_gives_the_confirmed_conflict(self):
        self.assertEqual(nodes.conflict_route({"confirmed": True}, {}, root_text="", prd_text="", record=None, done_names=[])["verdict"], "confirmed")
        self.assertEqual(nodes.conflict_route({"confirmed": True, "cause": "test", "test": 5}, 7, root_text=None, prd_text=None, record="y",
                                              done_names=5)["verdict"], "confirmed")


class TheLineage(unittest.TestCase):
    def test_the_depth_counts_the_issues_it_was_filed_again_from_by_any_road(self):
        state = {"refiled": {"001-a.md": "004-a.md", "004-a.md": "007-a.md"}, "follows": {"009-n.md": "007-a.md"}}
        self.assertEqual(nodes.lineage_of(state, "001-a.md"), [])
        self.assertEqual(nodes.lineage_of(state, "004-a.md"), ["001-a.md"])
        self.assertEqual(nodes.lineage_of(state, "009-n.md"), ["007-a.md", "004-a.md", "001-a.md"])
        self.assertEqual([nodes.lineage_full(state, n) for n in ("001-a.md", "004-a.md", "007-a.md", "009-n.md")], [False, False, True, True])

    def test_a_cycle_or_a_damaged_state_ends_and_is_not_believed(self):
        self.assertEqual(nodes.lineage_of({"refiled": {"a.md": "b.md", "b.md": "a.md"}}, "a.md"), ["b.md"])
        for bad in ({"refiled": 5}, {"follows": "x"}, {"refiled": {"a": 5, 6: "b"}}, {}):
            self.assertEqual(nodes.lineage_of(bad, "b.md"), [])

    def test_the_root_is_the_oldest_issue_of_the_lineage(self):
        self.assertEqual(nodes.lineage_root({"refiled": {"001-a.md": "004-a.md"}}, "004-a.md"), "001-a.md")
        self.assertEqual(nodes.lineage_root({}, "004-a.md"), "004-a.md")

    def test_a_withdrawn_issue_is_a_finding_the_review_took_back_and_is_in_no_count(self):
        state = {"withdrawn": {"005-a.md": {"round": 2, "reason": "r", "evidence": "docs/PRD.md:3"}, 5: "x"}, "review_issues": {
            "2": [{"issue": "005-a.md", "title": "a", "done_when": "x"}, {"issue": "006-b.md", "title": "b", "done_when": "y"}]}}
        self.assertEqual(nodes.withdrawn_issues(state), {"005-a.md"})
        self.assertEqual(nodes.withdrawn_issues({"withdrawn": []}), set())
        self.assertEqual([r["issue"] for r in nodes.tracked_issues(state)], ["006-b.md"])


class Build(pa.AmendBase):
    """Whole runs; it has no tests of its own."""
    NEW = "003-thing-1.md"

    def verdicts(self, table, **extra):
        """A review that gives, at each round of `table`, the verdicts it lists ({issue: fields})."""
        def review(ws, n):
            out = {"verdict": "ship", "summary": "s", "findings": []}
            if n in table:
                out["conflict_verdicts"] = [{"issue": i, "confirmed": True, "reason": "the issue says one thing and the PRD another", "evidence": "docs/PRD.md:3", **v}
                                            for i, v in table[n].items()]
            return out
        return review


class TheIssueCause(Build):
    def test_an_issue_the_plan_made_is_filed_again_with_the_reviews_words_and_the_prd_decides_and_no_amend_runs(self):
        state, _ = self.build(self.script(review=self.verdicts({1: {pa.FIRST: {"cause": "issue", "reason": "the issue wants exit 1; the PRD says 2"}}}), amend=None))
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(state["refiled"], {pa.FIRST: self.NEW})
        self.assertEqual(self.llm.calls.count("amend"), 0)
        text = self.issue(self.NEW)
        body = text.split("\n---\n", 1)[1].strip()
        self.assertTrue(body.startswith("The PRD decides: where this issue's text says otherwise, build what docs/PRD.md says"), body[:200])
        self.assertIn("the issue wants exit 1; the PRD says 2", text)
        self.assertTrue(any(l.startswith("```") for l in text.splitlines()))
        self.assertEqual(state["conflicts"][pa.FIRST]["cause"], "issue")
        self.assertEqual(state["claims"][self.NEW], state["claims"][pa.FIRST])
        self.assertEqual(state["outcome"], "complete", state["partial_reasons"])

    def test_the_dependents_of_the_issue_are_opened_again_behind_the_new_one(self):
        state, _ = self.build(self.script(issues=pa.deps_issues, review=self.verdicts({1: {pa.FIRST: {"cause": "issue"}}}), amend=None))
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(state["outcome"], "complete", state["partial_reasons"])
        self.assertNotIn(pa.SECOND, state.get("blocked_reason", {}))

    def test_a_verdict_with_no_valid_cause_is_the_conflict_of_today_and_goes_to_amend(self):
        state, _ = self.build(self.script(review=self.verdicts({1: {pa.FIRST: {"cause": "nonsense"}}})))
        self.assertEqual(self.llm.calls.count("amend"), 1)
        self.assertNotIn("cause", state["conflicts"][pa.FIRST])

    def test_a_prd_cause_goes_to_amend_as_it_always_did(self):
        state, _ = self.build(self.script(review=self.verdicts({1: {pa.FIRST: {"cause": "prd"}}})))
        self.assertEqual(self.llm.calls.count("amend"), 1)
        self.assertEqual(state["conflicts"][pa.FIRST]["cause"], "prd")
        self.assertEqual(state["outcome"], "complete", state["partial_reasons"])

    def test_the_review_prompt_and_schema_ask_for_the_cause(self):
        self.build(self.script(review=self.verdicts({1: {pa.FIRST: {"cause": "prd"}}})))
        item = self.llm.schemas["review"]["properties"]["conflict_verdicts"]["items"]
        self.assertEqual(item["properties"]["cause"]["enum"], ["prd", "issue", "test"])
        self.assertIn("test", item["properties"])
        self.assertNotIn("cause", item["required"])
        text = " ".join(self.prompts("review")[0].split())
        for words in ("`cause`", "`prd`", "`issue`", "`test`", "path:line", "docs/PRD.md:<line>"):
            self.assertIn(words, text)


class TheWithdrawal(Build):
    """005 is made from a finding of round 1 and gives up on a claim; the review takes the finding back."""

    def finding(self, ws, n):
        return {"verdict": "changes", "summary": "s", "findings": [{"severity": "major", "title": "Crash on empty input", "detail": "d", "evidence": "ran it, got a traceback"}]} \
            if n == 1 else None

    def run_it(self, cite="docs/PRD.md:5", why="the PRD says a missing FILE exits 2 and prints nothing, which the finding contradicts", **cfg):
        def review(ws, n):
            if n == 1:
                return {"verdict": "changes", "summary": "s", "findings": [{"severity": "major", "title": "Crash on empty input", "detail": "d",
                                                                              "evidence": "ran it, got a traceback", "done_when": "run it: exit 0"}]}
            out = {"verdict": "ship", "summary": "s", "findings": []}
            if n == 2:
                out["conflict_verdicts"] = [{"issue": "003-crash-on-empty-input.md", "confirmed": True, "cause": "issue", "reason": why,
                                             "evidence": cite}]
            return out
        script = self.script(implement=pa.conflicting(on=lambda n: n == 3), review=review, amend=None, issues=tf.covering())
        return self.build(script, max_review_rounds=4, **cfg)

    def test_the_finding_is_withdrawn_the_file_stays_and_no_count_holds_it_against_the_build(self):
        state, _ = self.run_it()
        self.assertEqual(state["node"], END, state.get("failure"))
        name = "003-crash-on-empty-input.md"
        self.assertEqual(state["withdrawn"][name]["round"], 2)
        self.assertIn("which the finding contradicts", state["withdrawn"][name]["reason"])
        self.assertEqual(self.statuses()[name], "blocked")
        self.assertEqual(sorted(self.statuses()), [pa.FIRST, pa.SECOND, name])   # nothing was filed again, no Not closed
        self.assertEqual(state["outcome"], "complete", state["partial_reasons"])
        self.assertEqual(self.llm.calls.count("amend"), 0)
        self.assertNotIn("refiled", state)

    def test_the_report_lists_every_withdrawn_finding_with_its_reason_under_a_heading_of_its_own(self):
        state, _ = self.run_it()
        text = self.report()
        self.assertIn("## Findings withdrawn", text)
        self.assertIn("issues/003-crash-on-empty-input.md", text.split("## Findings withdrawn")[1])
        self.assertIn("which the finding contradicts", text.split("## Findings withdrawn")[1])
        self.assertNotIn("## Blocked: spec conflict", text)

    def test_a_citation_of_a_line_the_prd_does_not_have_withdraws_nothing(self):
        state, _ = self.run_it(cite="docs/PRD.md:9999", max_prd_amendments=0)
        self.assertNotIn("withdrawn", state)
        self.assertNotEqual(state["outcome"], "complete")

    def test_a_withdrawal_that_cites_an_unrelated_line_is_refused_and_the_issue_stays_blocked(self):
        for cite, why in (("docs/PRD.md:3", "the PRD says a missing FILE exits 2 and prints nothing"),          # a heading
                          ("docs/PRD.md:5", "the finding contradicts the PRD"),                                  # a rule the reason does not quote
                          ("docs/PRD.md:9", "the PRD says a missing FILE exits 2 and prints nothing")):          # the words of another line
            with self.subTest(cite=cite):
                state, _ = self.run_it(cite=cite, why=why, max_prd_amendments=0)
                self.assertNotIn("withdrawn", state)
                self.assertEqual(self.statuses()["003-crash-on-empty-input.md"], "blocked")
                self.assertNotEqual(state["outcome"], "complete")

    def test_a_withdrawn_issue_is_not_asked_about_in_the_next_round(self):
        state, _ = self.run_it()
        self.assertEqual(nodes.tracked_issues(state), [])
        self.assertIn("003-crash-on-empty-input.md", state["review_issues"]["1"][0]["issue"])   # it was tracked: the answer is what ended it

    def test_a_planned_issue_is_never_withdrawn_whatever_the_verdict_cites(self):
        state, _ = self.build(self.script(review=self.verdicts({1: {pa.FIRST: {"cause": "issue", "evidence": "docs/PRD.md:5"}}}), amend=None))
        self.assertNotIn("withdrawn", state)
        self.assertEqual(state["refiled"], {pa.FIRST: self.NEW})


class TheBound(Build):
    def test_an_issue_and_its_replacements_are_filed_again_at_most_twice_and_the_last_stays_blocked_and_is_counted(self):
        a, b, c = pa.FIRST, "003-thing-1.md", "004-thing-1.md"
        table = {1: {a: {"cause": "issue"}}, 2: {b: {"cause": "issue"}}, 3: {c: {"cause": "issue"}}}
        state, _ = self.build(self.script(implement=pa.conflicting(on=lambda n: n in (1, 3, 4)), review=self.verdicts(table), amend=None), max_review_rounds=5)
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(state["refiled"], {a: b, b: c})
        self.assertEqual(self.statuses()[c], "blocked")
        self.assertIn("refile_lineage", state["bounds_hit"])
        self.assertEqual(state["outcome"], "partial")
        self.assertTrue(any("blocked by a claimed spec conflict" in r for r in state["partial_reasons"]), state["partial_reasons"])
        text = self.report()
        self.assertIn(f"issues/{c}", text.split("## Issues filed again too often")[1])
        self.assertIn(f"issues/{a}", text.split("## Issues filed again too often")[1])

    def test_an_amendment_does_not_amend_for_an_issue_whose_lineage_is_full(self):
        state = {"conflicts": {"007-a.md": {"verdict": "confirmed"}}, "refiled": {"001-a.md": "004-a.md", "004-a.md": "007-a.md"}}
        ctx = tf.Ctx(ws=Path("."), cfg={}, llm=None, prompts=tf.ROOT / "prompts", quiet=True)
        with mock.patch.object(nodes, "head_issue_text", return_value="x"):
            self.assertEqual(nodes.amendable_conflicts(ctx, state), [])
            state["refiled"] = {"001-a.md": "007-a.md"}
            self.assertEqual([n for n, _ in nodes.amendable_conflicts(ctx, state)], ["007-a.md"])


if __name__ == "__main__":
    unittest.main()


OWNER_TEST = "tests/test_app.py:9"


class TheRouteOfAnOwnersTest(unittest.TestCase):
    """`conflict_route` in a change run without a stack: the earlier tests are the owner's (`owner` says which paths are), and `base` is whether the PRD's
    `Changes:` line says the change alters existing behaviour (`change.base_grant`)."""

    def owner(self, path):
        return path.startswith("tests/")

    def test_with_the_grant_the_issue_is_filed_again_with_revises_base(self):
        got = route({"cause": "test", "test": OWNER_TEST}, record=None, owner=self.owner, base=True)
        self.assertEqual((got["cause"], got["origins"]), ("test", ["base"]))

    def test_without_the_grant_the_conflict_goes_to_amend_and_says_why(self):
        got = route({"cause": "test", "test": OWNER_TEST}, record=None, owner=self.owner, base=False)
        self.assertEqual((got["cause"], got.get("changes_gap")), ("prd", True))
        self.assertNotIn("origins", got)

    def test_a_citation_of_no_owner_test_is_as_it_was(self):
        for v in ({"cause": "test", "test": "src/app.py:3"}, {"cause": "test"}):
            got = route(v, record=None, owner=self.owner, base=True)
            self.assertNotIn("origins", got)
            self.assertNotIn("changes_gap", got)
        self.assertEqual(route({"cause": "prd"}, record=None, owner=self.owner, base=True)["cause"], "prd")

    def test_a_build_and_a_run_with_a_stack_are_as_they_were(self):
        self.assertNotIn("changes_gap", route({"cause": "test", "test": OWNER_TEST}, record=None))
        self.assertEqual(route({"cause": "test", "test": "tests/a.py:3"}, owner=self.owner, base=True)["origins"], ["001"])


class StacklessChangeConflict(ts.ShipBase):
    """A change run with no stack: the implementer says one of the owner's tests pins the behaviour the request changes, and the review confirms it."""
    extras = ()

    def implement(self, ws, n):
        tf.add_test(ws, f"work{n}")
        if n == 1:
            return {"done": False, "summary": "stuck", "conflict": {"explanation": "tests/test_app.py pins the old greeting", "criterion": "US-1.1", "evidence": OWNER_TEST}}
        return {"done": True, "summary": f"did {n}"}

    def review(self, ws, n):
        out = {"verdict": "ship", "summary": "s", "findings": [{"severity": "minor", "title": "US-1.1 and US-1.2 have no hidden check", "detail": "d", "evidence": "none"}]}
        if n == 1:
            out["conflict_verdicts"] = [{"issue": "001-add-a-farewell.md", "confirmed": True, "reason": "the test pins hello", "evidence": OWNER_TEST, "cause": "test", "test": OWNER_TEST}]
        return out

    def amend(self, ws, n):
        p = ws / "docs/PRD.md"
        p.write_text(p.read_text().replace("Changes: none", "Changes: the old greeting").replace("US-1.1: criterion 1", "US-1.1: criterion 1, and the old greeting goes"))
        name = re.search(r"Issue (\S+\.md)", self.llm.prompts[-1][1]).group(1)
        return {"summary": "s", "changes": [{"criterion": "US-1.1", "why": "an old test pins the old behaviour", "brief": "", "issues": [name]}], "unchanged": []}

    def run_it(self, changes):
        self.cfg["use_holdouts"] = False
        script = self.script(implement=self.implement, review=self.review, amend=self.amend, amend_judge=lambda ws, n: {"accept": True, "reason": "it settles the claim"},
                             prd=tc.prd_writer(tc.change_prd(changes=changes)))
        self.code = self.change("add a farewell", script=script)
        return self.state()

    def test_with_the_grant_the_issue_is_filed_again_with_revises_base_and_no_amendment_is_made(self):
        st = self.run_it("the old greeting")
        c = st["conflicts"]["001-add-a-farewell.md"]
        self.assertEqual((c["cause"], c["origins"]), ("test", ["base"]))
        self.assertEqual(self.llm.calls.count("amend"), 0)
        again = st["refiled"]["001-add-a-farewell.md"]
        self.assertIn("revises: [base]", (self.cws() / "issues" / again).read_text())

    def test_without_the_grant_the_prd_must_gain_the_behaviour_first_and_the_amend_session_is_told_so(self):
        st = self.run_it("none")
        c = st["conflicts"]["001-add-a-farewell.md"]
        self.assertEqual(c["cause"], "prd")
        self.assertEqual(self.llm.calls.count("amend"), 1)
        prompt = next(p for n, p in self.llm.prompts if n == "amend")
        self.assertIn("Changes:", prompt)
        self.assertIn("one of the owner's tests pins the old behaviour", prompt)
        self.assertEqual(st["change"]["changes"], ["the old greeting"])        # the state follows the PRD that was committed
        again = st["refiled"]["001-add-a-farewell.md"]
        self.assertIn("revises: [base]", (self.cws() / "issues" / again).read_text())
