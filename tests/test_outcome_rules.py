"""Why builds still end partial, and what changes (section E of the 2026-12-17 design record): the PRD fits what the profile can
build (E2), and a blocked issue whose work was delivered is not counted (E4). E3 is in tests/test_review_followup.py.

`test_factory` is imported as a module, not by name, so that its test classes are not collected a second time here.
"""
from __future__ import annotations

import types
import unittest
from unittest import mock
from pathlib import Path

import test_factory as tf
from factory import nodes
from factory import graph
from factory.graph import END, NodeError


def prd_with(count: int, tail: str = "") -> str:
    """A PRD with `count` acceptance criteria (distinct ids, each starting its line)."""
    lines = [f"- US-{i // 50 + 1}.{i % 50 + 1}: criterion {i + 1}" for i in range(count)]
    return "# PRD\n\n## User stories\n\n" + "\n".join(lines) + "\n" + tail


def prd_script(sizes, **over):
    """A `prd` agent that writes a PRD of `sizes[n - 1]` criteria at its n-th call (the last size from then on)."""
    def prd(ws, n):
        tf.write(ws, "docs/PRD.md", prd_with(sizes[min(n, len(sizes)) - 1]))
        return {"summary": "ok"}
    return tf.happy_script(prd=prd, **over)


class PrdLimit(tf.Base):
    """E2: `max_issues` times `MAX_COVERS` is what the build can claim; the PRD is told it and checked against it."""

    def prds(self) -> list[str]:
        return [p for n, p in self.llm.prompts if n == "prd"]

    def test_the_limit_is_the_issue_cap_times_the_cover_cap(self):
        self.assertEqual(nodes.criteria_limit({"max_issues": 3}), 3 * nodes.MAX_COVERS)

    def test_the_target_is_three_quarters_of_the_limit(self):
        self.assertEqual([nodes.criteria_target(n * nodes.MAX_COVERS) for n in (1, 2, 3, 8)], [15, 30, 45, 120])

    def test_the_prd_session_is_told_a_target_below_the_limit_and_the_limit_in_one_plain_sentence(self):
        self.run_factory(prd_script([5]), max_issues=2)
        prompt = self.prds()[0]
        self.assertNotIn("$max_criteria", prompt)
        self.assertNotIn("$target_criteria", prompt)
        sentence = next(s for s in prompt.replace("\n", " ").split(". ") if "at most 40" in s)
        self.assertIn("at most 30", sentence)
        self.assertIn("fewer, wider", sentence)
        self.assertIn("never drop", sentence)

    def test_a_prd_between_the_target_and_the_limit_is_not_refused(self):
        self.run_factory(prd_script([40]), max_issues=2)
        self.assertEqual(self.llm.calls.count("prd"), 1)

    def test_a_prd_at_the_limit_goes_to_the_plan_review_without_a_retry(self):
        state, _ = self.run_factory(prd_script([40]), max_issues=2)
        self.assertEqual(self.llm.calls.count("prd"), 1)
        self.assertNotIn("prd_criteria_limit", state.get("bounds_hit", []))

    def test_a_prd_over_the_limit_is_refused_with_both_numbers_before_the_plan_review_and_the_retry_is_told(self):
        state, _ = self.run_factory(prd_script([41, 40]), max_issues=2)
        self.assertEqual(self.llm.calls[:5], ["research", "decide", "prd", "prd", "plan_review"])
        retry = self.prds()[1]
        self.assertIn("41", retry.split("Plan review feedback")[0])
        self.assertIn("40", retry.split("Plan review feedback")[0])
        self.assertNotIn("prd_criteria_limit", state.get("bounds_hit", []))
        error = next(h["error"] for h in state["history"] if h["node"] == "prd" and "error" in h)
        self.assertIn("41", error)
        self.assertIn("40", error)

    def test_the_last_attempt_over_the_limit_continues_and_says_so_as_an_uncovered_criterion_does(self):
        state, _ = self.run_factory(prd_script([41]), max_issues=2)   # always 41: three attempts, then on
        self.assertEqual(self.llm.calls.count("prd"), 3)
        self.assertEqual(state["node"], END)
        self.assertIn("prd_criteria_limit", state["bounds_hit"])
        self.assertEqual(state["outcome"], "partial")
        self.assertTrue(any("claimed by no issue" in r for r in state["partial_reasons"]))

    def test_a_later_revision_that_fits_takes_the_bound_back_out(self):
        reviews = {1: {"approved": False, "problems": ["be shorter"]}}
        script = prd_script([41, 41, 41, 30], plan_review=lambda ws, n: reviews.get(n) or {"approved": True, "problems": []})
        state, _ = self.run_factory(script, max_issues=2)
        self.assertEqual(self.llm.calls.count("prd"), 4)
        self.assertNotIn("prd_criteria_limit", state.get("bounds_hit", []))
        self.assertNotIn("prd_criteria_limit", (self.ws / "docs/FACTORY-REPORT.md").read_text())

    def test_the_check_reads_the_committed_prd_not_the_workspace(self):
        def prd(ws, n):
            tf.write(ws, "docs/PRD.md", prd_with(5))
            return {"summary": "ok"}
        orig = nodes.commit
        calls = []

        def commit(ctx, message, *a, **kw):
            result = orig(ctx, message, *a, **kw)
            if message == "docs(factory): PRD" and not calls:
                calls.append(1)
                tf.write(ctx.ws, "docs/PRD.md", prd_with(99))   # an uncommitted change after the commit: not what HEAD has
            return result
        from unittest import mock
        with mock.patch.object(nodes, "commit", commit):
            state, _ = self.run_factory(tf.happy_script(prd=prd), max_issues=2)
        self.assertEqual(self.llm.calls.count("prd"), 1)

    def test_a_revision_after_the_plan_review_is_checked_too(self):
        reviews = {1: {"approved": False, "problems": ["be shorter"]}}
        script = prd_script([30, 45, 40], plan_review=lambda ws, n: reviews.get(n) or {"approved": True, "problems": []})
        state, _ = self.run_factory(script, max_issues=2)
        self.assertEqual(self.llm.calls[2:8], ["prd", "plan_review", "prd", "prd", "plan_review", "scaffold"])
        self.assertEqual(state["plan_revisions"], 1)
        self.assertEqual(state["retries"], {})

    def test_a_run_resumed_past_the_prd_is_not_refused_for_a_prd_that_predates_the_limit(self):
        self.cfg["max_issues"] = 8
        self.cfg["max_node_retries"] = 0
        def scaffold(ws, n):
            raise RuntimeError("stop here")
        state, _ = self.run_factory(prd_script([70], scaffold=scaffold))
        self.assertEqual(state["failed_at"], "scaffold")
        self.assertEqual(self.llm.calls.count("prd"), 1)
        self.cfg["max_issues"] = 2   # the profile changed under the run
        graph.reopen(state)
        state, _ = self.run_factory(tf.happy_script(), state=state)
        self.assertEqual(self.llm.calls.count("prd"), 0)
        self.assertNotIn("prd_criteria_limit", state.get("bounds_hit", []))


def paths(*pairs):
    """`statuses` as `delivered_issues` reads them: (path, status)."""
    return [(Path(n), st) for n, st in pairs]


A, B, C, D = "001-a.md", "002-b.md", "003-c.md", "004-d.md"


class Delivered(unittest.TestCase):
    """E4: which blocked issues are not counted because the issues after them delivered what they were for."""

    def delivered(self, claims, *statuses, refiled=None, planned=(A,)):
        """`planned`: the issues the `issues` session wrote (a successor not in it was filed after, by the orchestrator)."""
        state = {"claims": claims, "planned_issues": list(planned), **({"refiled": refiled} if refiled else {})}
        return nodes.delivered_issues(state, paths(*statuses))

    def test_a_blocked_issue_whose_every_criterion_is_claimed_by_a_done_issue_after_it_is_delivered_by_them(self):
        got = self.delivered({A: ["US-1.1", "US-1.2"], B: ["US-1.1"], C: ["US-1.2", "US-1.3"]}, (A, "blocked"), (B, "done"), (C, "done"))
        self.assertEqual(got, {A: [B, C]})

    def test_a_criterion_claimed_by_several_done_issues_names_the_first(self):
        got = self.delivered({A: ["US-1.1"], B: ["US-1.1"], C: ["US-1.1"]}, (A, "blocked"), (B, "done"), (C, "done"))
        self.assertEqual(got, {A: [B]})

    def test_a_successor_that_claims_only_some_of_them_delivers_nothing(self):
        got = self.delivered({A: ["US-1.1", "US-1.2"], B: ["US-1.1"]}, (A, "blocked"), (B, "done"))
        self.assertEqual(got, {})

    def test_only_a_done_successor_counts(self):
        for status in ("blocked", "open", "deferred"):
            with self.subTest(status=status):
                self.assertEqual(self.delivered({A: ["US-1.1"], B: ["US-1.1"]}, (A, "blocked"), (B, status)), {})

    def test_an_issue_before_it_is_not_a_successor(self):
        self.assertEqual(self.delivered({A: ["US-1.1"], B: ["US-1.1"]}, (A, "done"), (B, "blocked")), {})

    def test_an_issue_with_no_claim_is_counted_as_it_was(self):
        for claims in ({B: ["US-1.1"]}, {A: [], B: ["US-1.1"]}):
            with self.subTest(claims=claims):
                self.assertEqual(self.delivered(claims, (A, "blocked"), (B, "done")), {})

    def test_only_a_blocked_issue_can_be_delivered(self):
        for status in ("done", "open", "deferred"):
            self.assertEqual(self.delivered({A: ["US-1.1"], B: ["US-1.1"]}, (A, status), (B, "done")), {})

    def test_an_issue_the_issues_session_planned_delivers_nothing_however_its_claims_overlap(self):
        self.assertEqual(self.delivered({A: ["US-1.1"], B: ["US-1.1"]}, (A, "blocked"), (B, "done"), planned=(A, B)), {})
        self.assertEqual(self.delivered({A: ["US-1.1"], B: ["US-1.1"], C: ["US-1.1"]}, (A, "blocked"), (B, "done"), (C, "done"), planned=(A, B)), {A: [C]})

    def test_a_state_that_does_not_say_what_was_planned_delivers_nothing(self):
        for planned in (None, "x", 3):
            with self.subTest(planned=planned):
                state = {"claims": {A: ["US-1.1"], B: ["US-1.1"]}, **({} if planned is None else {"planned_issues": planned})}
                self.assertEqual(nodes.delivered_issues(state, paths((A, "blocked"), (B, "done"))), {})

    def test_the_claims_are_the_orchestrators_record_and_a_damaged_one_gives_nothing(self):
        for claims in (None, "x", {A: "US-1.1", B: ["US-1.1"]}, {A: [3], B: [3]}, {A: ["US-1.1"], B: None}):
            with self.subTest(claims=claims):
                self.assertEqual(nodes.delivered_issues({"claims": claims}, paths((A, "blocked"), (B, "done"))), {})
        self.assertEqual(nodes.delivered_issues({}, paths((A, "blocked"), (B, "done"))), {})

    def test_an_issue_filed_again_is_delivered_by_its_replacement_when_that_is_done(self):
        got = self.delivered({A: ["US-1.1"], B: ["US-1.1"]}, (A, "blocked"), (B, "done"), refiled={A: B})
        self.assertEqual(got, {A: [B]})

    def test_issue_numbers_are_compared_as_numbers(self):
        got = nodes.delivered_issues({"claims": {"999-a.md": ["US-1.1"], "1000-b.md": ["US-1.1"]}, "planned_issues": ["999-a.md"]}, paths(("999-a.md", "blocked"), ("1000-b.md", "done")))
        self.assertEqual(got, {"999-a.md": ["1000-b.md"]})


class PartialReasonsOfDelivered(tf.Base):
    """E4 in the reasons: the three counts leave a delivered issue out, the others stay, and what is not about issues is untouched."""

    def reasons(self, state, statuses, **kw):
        ctx = self.ctx()
        listed = paths(*statuses)
        return nodes.partial_reasons(ctx, state, kw.pop("results", None), kw.pop("ho", {}), nodes.unfinished_issues(listed),
                                     delivered=nodes.delivered_issues(state, listed))

    def test_all_three_counts_agree(self):
        state = {"claims": {A: ["US-1.1"], B: ["US-1.2"], C: ["US-1.3"], D: ["US-1.1", "US-1.2", "US-1.3"]}, "planned_issues": [A, B, C, D],
                 "blocked_reason": {A: "attempt_cap", B: "spec_conflict", C: "dependency"}}
        before = self.reasons(state, [(A, "blocked"), (B, "blocked"), (C, "blocked"), (D, "blocked")])
        self.assertEqual(before, ["4 issue(s) blocked", "1 issue(s) blocked by a claimed spec conflict (1 claimed, not judged)", "1 issue(s) blocked by a dependency"])
        state["claims"]["005-e.md"] = ["US-1.1", "US-1.2", "US-1.3"]
        after = self.reasons(state, [(A, "blocked"), (B, "blocked"), (C, "blocked"), (D, "blocked"), ("005-e.md", "done")])
        self.assertEqual(after, [])

    def test_some_delivered_and_some_not(self):
        state = {"claims": {A: ["US-1.1"], B: ["US-1.2"], C: ["US-1.1"]}, "planned_issues": [A, B],
                 "blocked_reason": {A: "spec_conflict", B: "spec_conflict"}, "conflicts": {B: {"verdict": "refuted"}}}
        got = self.reasons(state, [(A, "blocked"), (B, "blocked"), (C, "done")])
        self.assertEqual(got, ["1 issue(s) blocked", "1 issue(s) blocked by a claimed spec conflict (1 refuted by the reviewer)"])

    def test_a_failing_hidden_check_unclaimed_criteria_and_the_round_cap_are_untouched(self):
        state = {"claims": {A: ["US-1.1"], B: ["US-1.1"]}, "planned_issues": [A], "blocked_reason": {A: "attempt_cap"}, "bounds_hit": ["review_rounds"],
                 "criteria": {"required": ["US-1.1", "US-1.2"], "unclaimed": ["US-1.2"]}}
        got = self.reasons(state, [(A, "blocked"), (B, "done")], results=[], ho={"failing": [{"id": "US-1.1", "title": "t"}]})
        self.assertEqual(got, ["1 holdout scenario(s) fail: US-1.1", "1 acceptance criteria claimed by no issue: US-1.2",
                               "the review ended at its round cap with a blocker or major finding"])

    def test_without_the_argument_nothing_changes(self):
        ctx = self.ctx()
        self.assertEqual(nodes.partial_reasons(ctx, {}, None, {}, [[A], [], []]), ["1 issue(s) blocked"])


class DeliveredWholeRun(tf.Base):
    """E4 in a run: the report, the ship gate and the outcome say the same. The issue that delivers is one filed after the block: here the issue the
    orchestrator made of a failing hidden check (the check keeps failing, so the build stays partial for that and for nothing about issues)."""

    NEW = "003-holdout-scenario-us-1-2-fails-us-1-2-check.md"

    def setUp(self):
        super().setUp()
        self.cfg["use_holdouts"] = True

    def script(self, conflict_calls=(1,), **over):
        def implement(ws, n):
            tf.add_test(ws, f"work{n}")
            if n in conflict_calls:
                return {"done": False, "summary": "stuck", "conflict": {"criterion": "US-1.2", "explanation": "wants A and not A", "evidence": "docs/PRD.md:3"}}
            return {"done": True, "summary": f"did {n}"}
        return tf.criteria_script(**{"issues": tf.covering("US-1.2", "US-1.1, US-2.3"), "implement": implement,
                                     "holdout": tf.writes([tf.scen("US-1.2", False), tf.scen("US-1.1", True), tf.scen("US-2.3", True)]), **over})

    def report(self):
        return (self.ws / "docs/FACTORY-REPORT.md").read_text()

    def issue_after(self):
        return next(n for n in self.statuses() if n.startswith("003"))

    def test_a_conflict_whose_work_a_later_issue_delivered_is_not_counted_and_the_report_names_who_delivered_it(self):
        state, _ = self.run_factory(self.script(), max_review_rounds=2)
        later = self.issue_after()
        self.assertEqual(self.statuses(), {"001-thing-1.md": "blocked", "002-thing-2.md": "done", later: "done"})
        self.assertEqual(state["blocked_reason"]["001-thing-1.md"], "spec_conflict")
        self.assertEqual(state["planned_issues"], ["001-thing-1.md", "002-thing-2.md"])
        self.assertEqual(state["partial_reasons"][0], "1 holdout scenario(s) fail: US-1.2")
        self.assertFalse([r for r in state["partial_reasons"] if "blocked" in r], state["partial_reasons"])   # the failing check stays, the issue is not counted
        rep = self.report()
        self.assertIn("## Blocked, delivered by other issues", rep)
        self.assertIn(f"- issues/001-thing-1.md: delivered by issues/{later}", rep)
        self.assertNotIn("## Blocked: spec conflict", rep)
        self.assertIn("blocked: 0", rep)
        self.assertEqual(tf.gitops.git(self.ws, "status", "--porcelain"), "")

    def test_the_ship_gate_reads_the_same_list(self):
        state, ctx = self.run_factory(self.script(), max_review_rounds=2)
        self.assertFalse([r for r in nodes.reasons_before_ship(ctx, state) if "blocked" in r])

    def test_a_successor_that_is_not_done_leaves_it_counted(self):
        state, _ = self.run_factory(self.script(conflict_calls=(1, 3)), max_review_rounds=2)
        self.assertEqual(self.statuses()[self.issue_after()], "blocked")
        self.assertIn("2 issue(s) blocked", state["partial_reasons"])
        self.assertNotIn("delivered by other issues", self.report())


class IssuesRetryRoom(tf.Base):
    """The issues session is told the room it has: how many issues and how many criteria an issue may claim."""

    def test_the_prompt_and_the_retry_name_the_issue_cap_and_the_claim_cap(self):
        script = tf.criteria_script(issues=tf.covering("US-1.1", "US-2.3"))   # US-1.2 is claimed by no issue: the retry
        self.run_factory(script, max_issues=5)
        first, second = [p for n, p in self.llm.prompts if n == "issues"][:2]
        self.assertNotIn("$max_covers", first)
        self.assertRegex(first, r"at most 20 criteria in `covers`")
        retry = second.split("Break the PRD")[0]
        self.assertIn("US-1.2", retry)
        self.assertIn("at most 5 issues", retry)
        self.assertIn(f"at most {nodes.MAX_COVERS} criteria", retry)
        self.assertIn("100 in all", retry)


class PlannedSiblingDoesNotDeliver(tf.Base):
    """Fix 3: an issue the `issues` session planned beside the blocked one never delivers it, whatever its `covers` say."""

    def test_a_planned_sibling_with_overlapping_covers_leaves_the_blocked_issue_counted(self):
        def issues(ws, n):
            for name, covers in ((A, "US-1.1, US-1.2"), (B, "US-1.1, US-1.2, US-2.3")):
                tf.write(ws, f"issues/{name}", f"---\nid: {name[:3]}\ntitle: {name[4:-3]}\nstatus: open\ncovers: [{covers}]\n---\n# {name}\n")
            return {"summary": "ok"}

        def implement(ws, n):
            tf.add_test(ws, f"work{n}", "self.fail('x')" if n == 1 else "self.assertTrue(True)")
            return {"done": True, "summary": f"did {n}"}
        state, _ = self.run_factory(tf.criteria_script(issues=issues, implement=implement), max_attempts_per_issue=1, max_review_rounds=1)   # at the cap: the review files no blocked issue again, so the count is what a planned sibling leaves
        self.assertEqual(self.statuses(), {A: "blocked", B: "done"})
        self.assertEqual(state["planned_issues"], [A, B])
        self.assertEqual(state["outcome"], "partial")
        self.assertIn("1 issue(s) blocked", state["partial_reasons"])

    def test_a_session_cannot_plan_its_way_in_by_what_it_writes_in_an_issue(self):
        def issues(ws, n):
            for name, covers in ((A, "US-1.1, US-1.2"), (B, "US-1.1, US-1.2, US-2.3")):
                tf.write(ws, f"issues/{name}", f"---\nid: {name[:3]}\ntitle: {name[4:-3]}\nstatus: open\nsource: review round 1 (major)\ncovers: [{covers}]\n---\n# {name}\n")
            return {"summary": "ok"}

        def implement(ws, n):
            tf.add_test(ws, f"work{n}", "self.fail('x')" if n == 1 else "self.assertTrue(True)")
            return {"done": True, "summary": f"did {n}"}
        state, _ = self.run_factory(tf.criteria_script(issues=issues, implement=implement), max_attempts_per_issue=1, max_review_rounds=1)   # at the cap: the review files no blocked issue again, so the count is what a planned sibling leaves
        self.assertIn("1 issue(s) blocked", state["partial_reasons"])


class RefileBase(tf.Base):
    """What the tests of a refuted conflict filed again need; it has no tests of its own."""

    OLD = "002-b.md"
    NEW = "004-spec-conflict-refuted-002-b.md"

    def issues(self, deps):
        """Issues 001 (US-1.1), 002 (US-1.2), and the later ones in `deps`: {file name: (covers, blocked_by)}."""
        def write_all(ws, n):
            rows = {A: ("US-1.1", ""), B: ("US-1.2", ""), **deps}
            for name, (covers, blockers) in sorted(rows.items()):
                by = f"blocked_by: [{blockers}]\n" if blockers else ""
                tf.write(ws, f"issues/{name}", f"---\nid: {name[:3]}\ntitle: {name[4:-3]}\nstatus: open\ncovers: [{covers}]\n{by}---\n# {name}\n")
            return {"summary": "ok"}
        return write_all

    def script(self, deps, order, fails=(), conflicting=(B,), verdict_calls=(1,), **over):
        """`order`: the issue the n-th implement call works on; `conflicting`: those that claim a conflict at their call; `verdict_calls`: the
        review calls that refute every claim shown."""
        def implement(ws, n):
            issue = order[n - 1] if n <= len(order) else ""
            tf.add_test(ws, f"work{n}", "self.fail('x')" if issue in fails else "self.assertTrue(True)")
            if issue in conflicting and n <= 1 + len(conflicting):
                return {"done": False, "summary": "stuck", "conflict": {"criterion": "US-1.2", "explanation": "e", "evidence": "v"}}
            return {"done": True, "summary": f"did {n}"}
        verdict = [{"issue": i, "confirmed": False, "reason": "it is fine", "evidence": "docs/PRD.md:3"} for i in conflicting]
        review = lambda ws, n: {"verdict": "ship", "summary": "s", "findings": [], "conflict_verdicts": verdict if n in verdict_calls else []}
        return tf.criteria_script(**{"issues": self.issues(deps), "implement": implement, "review": review, **over})

    def front(self, name, key):
        return nodes.front_list((self.ws / "issues" / name).read_text(), key)


class RefutedConflictFiledAgain(RefileBase):
    """E6: the issue the review makes from a refuted spec conflict is the old issue filed again: it carries the old claims, `state["refiled"]`
    names it, and the issues that were blocked for waiting on the old one wait for it instead and are opened again."""

    def test_the_new_issue_carries_the_old_claims_and_the_dependents_are_opened_and_built(self):
        state, _ = self.run_factory(self.script({C: ("US-2.3", f"{A[:3]}, {B[:3]}")}, [A, B, self.NEW, C]), max_review_rounds=3, max_attempts_per_issue=1)
        self.assertEqual(state["refiled"], {B: self.NEW})
        self.assertEqual(state["conflicts"][B]["refiled"], self.NEW)
        self.assertEqual(self.front(self.NEW, "covers"), ["US-1.2"])
        self.assertEqual(state["claims"][self.NEW], ["US-1.2"])
        self.assertEqual(self.front(C, "blocked_by"), [A[:3], self.NEW[:-3]])
        self.assertNotIn("Not attempted", (self.ws / "issues" / C).read_text())
        self.assertNotIn(C, state.get("blocked_reason", {}))
        self.assertEqual(self.statuses(), {A: "done", B: "blocked", C: "done", self.NEW: "done"})
        self.assertEqual((state["outcome"], state["partial_reasons"]), ("complete", []))
        self.assertEqual(tf.gitops.git(self.ws, "status", "--porcelain"), "")

    def test_a_chain_of_dependents_is_opened_again(self):
        deps = {C: ("US-2.3", B[:3]), D: ("US-2.3", C[:3])}
        state, _ = self.run_factory(self.script(deps, [A, B, self.NEW, C, D]), max_review_rounds=3, max_attempts_per_issue=1)
        self.assertEqual(set(self.statuses().values()) - {"done", "blocked"}, set())
        self.assertEqual({n: st for n, st in self.statuses().items() if st == "blocked"}, {B: "blocked"})
        self.assertEqual(self.front(D, "blocked_by"), [C[:3]])   # it still waits for the one it waited for
        self.assertEqual(state["partial_reasons"], [])

    def test_a_dependent_with_another_blocker_that_stays_blocked_waits_for_both_and_is_counted(self):
        deps = {C: ("US-2.3", f"{B[:3]}, 005"), "005-e.md": ("US-3.4", "")}
        state, _ = self.run_factory(self.script(deps, [A, B, "005-e.md", self.NEW], fails=("005-e.md",)), max_review_rounds=2, max_attempts_per_issue=1)   # the last round: no blocked issue is filed again before the ship
        self.assertEqual(self.statuses()[C], "blocked")
        self.assertEqual(self.front(C, "blocked_by"), ["006-spec-conflict-refuted-002-b", "005"])   # the new issue is the next number: 006
        self.assertEqual(state["blocked_reason"][C], "dependency")
        self.assertIn("2 issue(s) blocked", state["partial_reasons"])   # 005 and the dependent; 002 is its replacement's business

    def test_at_the_round_cap_nothing_is_filed_and_nothing_reopens_and_the_outcome_says_so(self):
        state, _ = self.run_factory(self.script({C: ("US-2.3", B[:3])}, [A, B]), max_review_rounds=1, max_attempts_per_issue=1)
        self.assertEqual(state.get("refiled", {}), {})
        self.assertEqual(self.statuses(), {A: "done", B: "blocked", C: "blocked"})
        self.assertEqual(state["blocked_reason"][C], "dependency")
        self.assertEqual(state["outcome"], "partial")
        self.assertTrue(any(r.startswith("2 issue(s) blocked") for r in state["partial_reasons"]), state["partial_reasons"])

    def test_the_helper_rewrites_only_the_entries_that_name_the_old_issue(self):
        text = "---\nid: 003\nblocked_by: [001, '002', 002-b.md, 005]\n---\n# t\n\n## Factory note\n\nNot attempted: it depends on x.\n"
        names = {A, B, C, "005-e.md", "004-n.md"}
        got = nodes.blockers_replaced(text, names, B, "004-n.md")
        self.assertEqual(nodes.front_list(got, "blocked_by"), ["001", "004-n", "005"])
        self.assertEqual(nodes.blockers_replaced(text, names, "005-e.md", "004-n.md").count("002"), 2)


class RoundWritesStateAfterItsCommit(RefileBase):
    """Fix 1: a review round writes nothing to the state before its commit has returned (verdicts, `refiled`, claims), so a commit that fails or
    is interrupted leaves a state the repeated round decides from again, and an issue is never counted out for a replacement that is not there."""

    def flaky(self, error):
        real = nodes.commit
        hit = []

        def commit(ctx, message, **kw):
            if "issues from review round" in message and not hit:
                hit.append(1)
                raise error
            return real(ctx, message, **kw)
        return commit, hit

    def run_with(self, error, state=None):
        commit, hit = self.flaky(error)
        script = self.script({C: ("US-2.3", B[:3])}, [A, B, self.NEW, C, C], verdict_calls=(1, 2))
        with mock.patch.object(nodes, "commit", commit):
            if isinstance(error, KeyboardInterrupt):
                state = {"slug": "app", "idea": "a test app", "cost_usd": 0.0}
                with self.assertRaises(KeyboardInterrupt):
                    self.run_factory(script, state=state, max_review_rounds=3, max_attempts_per_issue=1)
                self.assertEqual(state.get("refiled", {}), {})   # what the checkpoint of the interrupt holds
                self.assertEqual(state["conflicts"][B]["verdict"], "")
                return self.run_factory(self.llm, state=state)[0]
            return self.run_factory(script, max_review_rounds=3, max_attempts_per_issue=1)[0]

    def check(self, state):
        self.assertEqual(state["node"], END)
        replacement = state["refiled"][B]
        self.assertIn(replacement, self.statuses())   # the file the entry names is at HEAD
        self.assertEqual(self.statuses()[replacement], "done")
        self.assertEqual((state["outcome"], state["partial_reasons"]), ("complete", []))
        self.assertEqual(self.statuses()[C], "done")

    def test_a_commit_that_fails_once_is_repeated_from_the_state_it_left(self):
        self.check(self.run_with(NodeError("refusing to commit: simulated")))

    def test_an_interrupt_inside_the_commit_leaves_a_state_a_resumed_run_decides_from_again(self):
        self.check(self.run_with(KeyboardInterrupt()))

    def test_a_refiled_entry_whose_replacement_is_not_at_head_takes_nothing_out_of_a_count(self):
        ctx = self.ctx()
        state = {"refiled": {A: "009-gone.md"}, "blocked_reason": {A: "spec_conflict"}, "conflicts": {A: {"verdict": "refuted"}},
                 "claims": {A: ["US-1.1"]}}
        listed = paths((A, "blocked"), (B, "done"))
        reasons = nodes.partial_reasons(ctx, state, None, {}, nodes.unfinished_issues(listed), nodes.delivered_issues(state, listed),
                                        present={A, B})
        self.assertEqual(reasons[:2], ["1 issue(s) blocked", "1 issue(s) blocked by a claimed spec conflict (1 refuted by the reviewer)"])
        state["refiled"][A] = B   # a replacement that is there takes it out, as before
        self.assertEqual(nodes.partial_reasons(ctx, state, None, {}, nodes.unfinished_issues(listed), {}, present={A, B}), [])


class TwoBlockersRefiledTogether(RefileBase):
    """Fix 2: an issue that waits for two issues the review files again in one round waits for both replacements."""

    def test_a_dependent_of_two_refuted_issues_waits_for_both_replacements_and_is_built(self):
        deps = {C: ("US-2.3", ""), D: ("US-1.1", f"{B[:3]}, {C[:3]}")}
        state, _ = self.run_factory(self.script(deps, [A, B, C, "005-x.md", "006-x.md", D], conflicting=(B, C)), max_review_rounds=3, max_attempts_per_issue=1)
        self.assertEqual(sorted(state["refiled"]), [B, C])
        self.assertEqual(self.front(D, "blocked_by"), [n[:-3] for n in [state["refiled"][B], state["refiled"][C]]])
        self.assertEqual(self.statuses()[D], "done")
        self.assertNotIn(D, state.get("blocked_reason", {}))

    def test_the_pairs_are_one_operation_over_the_text_as_already_rewritten(self):
        text = "---\nid: 004\nblocked_by: [002, 003]\n---\n# t\n"
        names = {A, B, C, D, "005-n.md", "006-m.md"}
        once = nodes.blockers_replaced(text, names, B, "005-n.md")
        self.assertEqual(nodes.front_list(nodes.blockers_replaced(once, names, C, "006-m.md"), "blocked_by"), ["005-n", "006-m"])


if __name__ == "__main__":
    unittest.main()


class RefutedStageClaim(RefileBase):
    """A spec conflict that is about a gate stage (the stack's own rule, not the PRD) and that the review refutes is filed again with the stage's failure
    and the sentence that the rule stands and the code must satisfy it, so the next session works on the failure instead of arguing it again."""

    STAGES = types.SimpleNamespace(stages=(types.SimpleNamespace(name="lint", cmd="ruff check --config ruff.toml src tests"),
                                           types.SimpleNamespace(name="types", cmd="mypy --config-file mypy.ini src tests")))

    def test_a_claim_names_a_stage_by_its_command_or_by_its_name_and_no_criterion(self):
        claim = {"criterion": "", "explanation": "ruff check flags S603", "evidence": ""}
        self.assertEqual(nodes.claim_stage(claim, self.STAGES), "lint")
        self.assertEqual(nodes.claim_stage({**claim, "explanation": "the types stage cannot pass", "evidence": ""}, self.STAGES), "types")
        self.assertEqual(nodes.claim_stage({**claim, "criterion": "US-1.2"}, self.STAGES), "")
        self.assertEqual(nodes.claim_stage({**claim, "explanation": "the issue contradicts itself"}, self.STAGES), "")
        self.assertEqual(nodes.claim_stage(claim, None), "")

    def test_the_text_says_the_rule_stands_and_forbids_arguing_it_again(self):
        text = nodes.refuted_stage_detail("001-a.md", "it is tooling", "lint")
        self.assertIn("`lint` stage's rule stands and the code must satisfy it", text)
        self.assertIn("do not report it as one", text)
        self.assertIn("issues/001-a.md", text)

    def test_the_issue_filed_again_carries_the_failure_the_attempt_met_and_the_claims_own_evidence(self):
        def stage(claim, stack):
            return "lint" if claim.get("explanation") == "e" else ""
        orig = nodes.parse_conflict
        with mock.patch.object(nodes, "claim_stage", stage), mock.patch.object(nodes, "parse_conflict", lambda out, req: (
                {**orig(out, req), "gate_failure": "src/a.py:3:1: S603 subprocess call"} if orig(out, req) else None)):
            self.run_factory(self.script({C: ("US-2.3", A[:3])}, [A, B, self.NEW, C], conflicting=(B,)), max_review_rounds=3, max_attempts_per_issue=1)
        text = (self.ws / "issues" / self.NEW).read_text()
        self.assertIn("the code must satisfy it", text)
        self.assertIn("S603 subprocess call", text)
        self.assertIn("The implementer's own report of it", text)

    def test_a_refuted_claim_about_the_prd_keeps_its_old_words(self):
        self.run_factory(self.script({C: ("US-2.3", A[:3])}, [A, B, self.NEW, C]), max_review_rounds=3, max_attempts_per_issue=1)
        text = (self.ws / "issues" / self.NEW).read_text()
        self.assertIn("implement what issues/002-b.md asks for, as written", text)
        self.assertNotIn("rule stands", text)


class GateWinsOverSignatures(RefileBase):
    """A line of an issue's Interfaces or of the PRD's technical design that a gate stage's rule forbids does not hold: the gate wins and the nearest form it
    allows is right. A claim of a spec conflict that names no PRD criterion and is about a stage is answered within the attempt loop, once; the stage of a claim is
    the one its own words name, also in a stack whose stage commands all begin alike."""

    GATE = types.SimpleNamespace(stages=tuple(types.SimpleNamespace(name=n, cmd=f"sh gradle/gate.sh {n}") for n in ("format", "lint", "compile", "arch", "test")))
    PATH_CLAIM = {"criterion": "", "explanation": "the issue asks for Path signatures and the arch stage forbids java.nio in app.application",
                  "evidence": "detekt-arch-application.yml: Imports of java.nio in app.application are forbidden"}

    def test_the_stage_is_the_one_the_claim_names_not_the_first_that_shares_its_command_head(self):
        self.assertEqual(nodes.claim_stage(self.PATH_CLAIM, self.GATE), "arch")
        self.assertEqual(nodes.claim_stage({**self.PATH_CLAIM, "explanation": "x", "evidence": "sh gradle/gate.sh arch failed: java.nio"}, self.GATE), "arch")
        self.assertEqual(nodes.claim_stage({**self.PATH_CLAIM, "explanation": "x", "evidence": "sh gradle/gate.sh lint failed"}, self.GATE), "lint")
        self.assertEqual(nodes.claim_stage({**self.PATH_CLAIM, "explanation": "the issue wants a Path", "evidence": "gate.sh says no"}, self.GATE), "")
        self.assertEqual(nodes.claim_stage({**self.PATH_CLAIM, "criterion": "US-1.2"}, self.GATE), "")

    def test_the_refiled_text_names_that_stage_and_never_asks_for_the_forbidden_line_as_written(self):
        text = nodes.refuted_stage_detail("003-x.md", "the gate is not a PRD line", "arch")
        self.assertIn("gate's `arch` stage", text)
        self.assertNotIn("`format`", text)
        self.assertNotIn("asks for, as written", text)
        self.assertIn("nearest form the rule allows is right", text)
        self.assertIn("says which line you deviated from and why", text)

    def run_claim(self, claims_after=0, reports=("done",), stage="arch", criterion=""):
        """Issue B claims a conflict (no PRD criterion unless `criterion`), then its next attempts end as `reports` say. `stage` "arch": the claim is the real one
        (the Path signatures against the arch stage's rule file) and the real `claim_stage` reads it with the real Kotlin stack, whose stages all begin
        `sh gradle/gate.sh`; "": a conflict between two PRD lines that cites a fixture path, read with the real python stack."""
        from factory import stacks
        real, seen = nodes.claim_stage, []
        stack = stacks.load(tf.ROOT / "stacks", "kotlin" if stage else "python")
        text = ({"explanation": "the issue asks for Path signatures and docs/PRD.md says String", "evidence": "detekt-arch-application.yml forbids java.nio in app.application"} if stage
                else {"explanation": "docs/PRD.md:12 and docs/PRD.md:40 disagree on the record order", "evidence": "tests/fixtures/test_records.json is read in the order the PRD gives"})

        def implement(ws, n):
            tf.add_test(ws, f"work{n}", "self.assertTrue(True)")
            seen.append(n)
            if n == 2:
                return {"done": False, "summary": "stuck", "conflict": {"criterion": criterion, **text}}
            if n >= 3 and n - 3 < len(reports) and reports[n - 3] == "not_done":
                return {"done": False, "summary": "Path signatures stay unmet"}
            return {"done": True, "summary": f"did {n}; deviated from Interfaces: String instead of Path, the arch stage forbids java.nio"}
        script = tf.criteria_script(**{"issues": self.issues({C: ("US-2.3", "")}), "implement": implement,
                                       "review": lambda ws, n: {"verdict": "ship", "summary": "s", "findings": [], "conflict_verdicts": []}})
        llm = tf.FakeLLM(script)
        with mock.patch.object(nodes, "claim_stage", lambda c, _s: real(c, stack)):   # the run has no stack: the real matcher is given a real one
            state, _ = self.run_factory(llm, max_review_rounds=2, max_attempts_per_issue=3)
        return state, llm

    def test_the_real_sequence_a_claim_about_a_stage_is_answered_and_the_next_attempt_finishes(self):
        state, llm = self.run_claim()
        self.assertEqual(self.statuses(), {A: "done", B: "done", C: "done"})
        self.assertEqual((state["outcome"], state["partial_reasons"]), ("complete", []))
        self.assertNotIn(B, state.get("blocked_reason", {}))
        self.assertNotIn(B, state.get("conflicts", {}))
        self.assertEqual(state.get("refiled", {}), {})
        third = [p for node, p in llm.prompts if node == "implement"][2]
        self.assertIn("names no acceptance criterion and what it is about is the gate's `arch` stage", third)
        self.assertIn("the nearest form the rule allows is the right one", third)
        self.assertIn("not a reason to report the issue as not done", third)

    def test_a_deviation_the_implementer_reports_as_done_is_done(self):
        self.run_claim(reports=("done",))
        self.assertEqual(self.statuses()[B], "done")
        self.assertIn("deviated from Interfaces", tf.gitops.git(self.ws, "log", "--format=%B"))

    def test_only_the_first_claim_is_answered_a_second_goes_to_the_review_as_ever(self):
        def implement(ws, n):
            tf.add_test(ws, f"work{n}", "self.assertTrue(True)")
            if n >= 2:
                return {"done": False, "summary": "stuck", "conflict": {"criterion": "", "explanation": "e", "evidence": "v"}}
            return {"done": True, "summary": "ok"}
        script = tf.criteria_script(**{"issues": self.issues({}), "implement": implement,
                                       "review": lambda ws, n: {"verdict": "ship", "summary": "s", "findings": [], "conflict_verdicts": []}})
        with mock.patch.object(nodes, "claim_stage", lambda c, s: "arch"):
            state, _ = self.run_factory(tf.FakeLLM(script), max_review_rounds=1, max_attempts_per_issue=3)
        self.assertEqual(state["blocked_reason"][B], "spec_conflict")
        self.assertEqual(state["conflicts"][B]["criterion"], "")
        self.assertEqual(state["gate_claims"][B], 1)

    def run_last_attempt_claim(self, attempts):
        def implement(ws, n):
            tf.add_test(ws, f"work{n}")
            if n == 2:   # the first attempt at issue B ends not done, the claim comes at its second
                return {"done": False, "summary": "not yet"}
            if n == 3:
                return {"done": False, "summary": "stuck", "conflict": {"criterion": "", "explanation": "e", "evidence": "v"}}
            return {"done": True, "summary": "ok"}
        script = tf.criteria_script(**{"issues": self.issues({}), "implement": implement,
                                       "review": lambda ws, n: {"verdict": "ship", "summary": "s", "findings": [], "conflict_verdicts": []}})
        with mock.patch.object(nodes, "claim_stage", lambda c, s: "arch" if c.get("explanation") == "e" else ""):
            return self.run_factory(tf.FakeLLM(script), max_review_rounds=1, max_attempts_per_issue=attempts)[0]

    def test_a_claim_on_the_last_attempt_is_not_answered_it_goes_to_the_review_as_a_claim(self):
        state = self.run_last_attempt_claim(2)
        self.assertEqual(state["blocked_reason"][B], "spec_conflict")
        self.assertIn(B, state["conflicts"])
        self.assertNotIn(B, state.get("gate_claims", {}))

    def test_a_claim_with_an_attempt_left_is_answered(self):
        state = self.run_last_attempt_claim(3)
        self.assertEqual(state["gate_claims"][B], 1)
        self.assertNotIn(B, state.get("conflicts", {}))

    def test_a_claim_that_names_a_prd_criterion_blocks_at_once_and_goes_to_the_review(self):
        state, llm = self.run_claim(criterion="US-1.2")
        self.assertEqual(state["blocked_reason"][B], "spec_conflict")
        self.assertEqual(state["conflicts"][B]["criterion"], "US-1.2")
        self.assertNotIn("gate_claims", state)
        self.assertEqual(self.statuses()[B], "blocked")

    def test_a_claim_about_no_stage_still_blocks(self):
        state, _ = self.run_claim(stage="")
        self.assertEqual(state["blocked_reason"][B], "spec_conflict")

    def test_a_not_done_report_after_the_answer_still_counts_as_not_done(self):
        state, _ = self.run_claim(reports=("not_done", "not_done", "not_done"))
        self.assertEqual(self.statuses()[B], "blocked")
        self.assertEqual(state["blocked_reason"][B], "attempt_cap")

    def test_the_prompts_say_the_gates_win_where_the_issue_is_read_and_where_it_is_judged(self):
        root = tf.ROOT / "prompts"
        for name in ("implement.md", "review.md", "stack/implement.md"):
            self.assertIn("nearest form", (root / name).read_text(), name)
        self.assertIn("may not import", (root / "stack/plan_review.md").read_text())
        self.assertIn("may import", (root / "stack/prd.md").read_text())
        self.assertIn("`String`", (tf.ROOT / "stacks/kotlin/guide.md").read_text())


class StageOfAClaimFromTheRealStacks(unittest.TestCase):
    """`claim_stage` against the stack definitions the factory ships: an ordinary file name is no rule file, the stack's own files are."""

    @classmethod
    def setUpClass(cls):
        from factory import stacks
        cls.python = stacks.load(tf.ROOT / "stacks", "python")
        cls.kotlin = stacks.load(tf.ROOT / "stacks", "kotlin")

    def test_a_fixture_path_that_holds_a_stage_name_is_not_a_rule_file(self):
        claim = {"criterion": "", "explanation": "docs/PRD.md:12 and docs/PRD.md:40 disagree on the record order",
                 "evidence": "the fixture tests/fixtures/test_records.json is read in the order the PRD gives"}
        self.assertEqual(nodes.claim_stage(claim, self.python), "")
        self.assertEqual(nodes.claim_stage({**claim, "evidence": "see src/format_lint-types.json and arch-notes.yml"}, self.python), "")
        self.assertEqual(nodes.claim_stage({**claim, "evidence": "tests/fixtures/test_records.json"}, self.kotlin), "")

    def test_the_stacks_own_rule_file_names_its_stage(self):
        claim = {"criterion": "", "explanation": "Path in the signature", "evidence": "detekt-arch-application.yml forbids java.nio in app.application"}
        self.assertEqual(nodes.claim_stage(claim, self.kotlin), "arch")
        self.assertEqual(nodes.claim_stage({**claim, "evidence": "detekt-arch-domain.yml: no java.io"}, self.kotlin), "arch")

    def test_the_stages_of_a_shared_command_are_told_apart_by_the_real_definition(self):
        claim = {"criterion": "", "explanation": "x", "evidence": "`sh gradle/gate.sh arch` printed: java.nio is forbidden"}
        self.assertEqual(nodes.claim_stage(claim, self.kotlin), "arch")
        self.assertEqual(nodes.claim_stage({**claim, "evidence": "the lint stage flags S603"}, self.python), "lint")
