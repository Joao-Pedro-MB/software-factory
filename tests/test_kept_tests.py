"""A fix issue that only asks for a missing test is closed by the test an attempt added and kept (`nodes.close_on_kept_tests`).

`test_factory` is imported as a module, not by name, so that its test classes are not collected a second time here.
"""
from __future__ import annotations

import copy
import unittest

import test_factory as tf
from factory import nodes
from factory.graph import END
from test_review_rounds import NAME, changes, nothing, serious

add_test, write = tf.add_test, tf.write


def closed() -> dict:
    """A review that answers that the issue is closed, with evidence."""
    return {**nothing(), "followups": [{"issue": NAME, "closed": True, "evidence": "ran the new test and the tie-break case: it passes"}]}


class KeptTest(tf.RedCheckBase):
    def kept(self, filed: bool = True):
        self.start()
        self.ctx_.cfg["max_attempts_per_issue"] = 2
        if filed:   # the issue is one a review round made from a finding: the next round is asked about it
            self.state["review_issues"] = {"1": [{"issue": "001-thing.md", "title": "the tie-break has no test", "done_when": "a test covers it"}]}
        self.attempt(lambda ws: add_test(ws, "tie_break"), done=False)     # the test is added, the session does not call it done
        self.assertEqual(self.status(), "open")
        self.assertIn("001-thing.md", self.state["tests_kept"])
        self.assertEqual(self.state["red_checks"]["001-thing.md"], ["tests_only"])

    def test_a_planned_issue_is_never_closed_on_a_kept_test(self):
        # Nothing looks at a planned issue again after it is done, and code a later attempt of it adds is the issue's own work: the rule is for issues a review filed.
        self.start()
        self.ctx_.cfg["max_attempts_per_issue"] = 2
        self.attempt(lambda ws: add_test(ws, "tie_break"), done=False)
        self.assertNotIn("tests_kept", self.state)
        self.attempt(lambda ws: write(ws, "app.py", tf.GREET_APP), done=False)   # code and no test: refused as it always was, not closed
        self.assertNotEqual(self.status(), "done")
        self.assertEqual([e for e in self.events(self.ctx_) if e["kind"] == "tests_kept_closed"], [])

    def test_a_later_attempt_that_changes_nothing_closes_the_issue_on_the_kept_test(self):
        self.kept()
        head = self.head()
        self.attempt(lambda ws: None, done=False)
        self.assertEqual(self.status(), "done")
        self.assertEqual(self.state["red_checks"]["001-thing.md"], ["tests_only", "no_change"])
        self.assertNotIn("001-thing.md", self.state.get("gate_failure", {}))
        self.assertNotIn("001-thing.md", self.state.get("blocked_reason", {}))
        self.assertTrue((self.ws / "tests/test_tie_break.py").exists())      # the kept test is in HEAD
        self.assertNotEqual(self.head(), head)
        self.assertEqual([e["why"] for e in self.events(self.ctx_) if e["kind"] == "tests_kept_closed"], ["no_change"])

    def test_a_later_attempt_that_only_changes_code_is_refused_not_closed_on_the_spot(self):
        self.kept()
        self.ctx_.cfg["max_attempts_per_issue"] = 3
        self.attempt(lambda ws: write(ws, "app.py", tf.GREET_APP), done=False)   # that code may be the real fix: the session is told to write the failing test first
        self.assertEqual(self.status(), "open")
        self.assertEqual(self.state["gate_failure_kind"]["001-thing.md"], "red_check")
        self.assertEqual(self.state["red_checks"]["001-thing.md"], ["tests_only", "no_tests"])
        self.assertEqual([e for e in self.events(self.ctx_) if e["kind"] == "tests_kept_closed"], [])

    def test_code_without_a_test_at_the_attempt_cap_closes_on_the_kept_test_and_discards_the_code(self):
        self.kept()
        self.attempt(lambda ws: write(ws, "app.py", tf.GREET_APP), done=False)   # the second and last attempt
        self.assertEqual(self.status(), "done")
        self.assertFalse((self.ws / "app.py").exists())
        self.assertEqual(self.state["red_checks"]["001-thing.md"], ["tests_only", "no_tests"])
        self.assertEqual([e["why"] for e in self.events(self.ctx_) if e["kind"] == "tests_kept_closed"], ["attempt_cap"])

    def test_an_attempt_that_needed_code_ends_the_mark_and_a_later_one_that_changes_nothing_is_not_closed(self):
        self.kept()
        self.ctx_.cfg["max_attempts_per_issue"] = 4
        self.attempt(tf.honest, done=False, summary="case Z still crashes")   # a failing test and code: red check `red`, committed as progress
        self.assertEqual(self.state["red_checks"]["001-thing.md"], ["tests_only", "red"])
        self.attempt(lambda ws: None, done=False, summary="case Z still crashes; I could not fix it")
        self.assertEqual(self.state["red_checks"]["001-thing.md"], ["tests_only", "red", "no_change"])
        self.assertNotIn("001-thing.md", self.state["tests_kept"])
        self.assertNotEqual(self.status(), "done")
        self.assertEqual([e for e in self.events(self.ctx_) if e["kind"] == "tests_kept_closed"], [])

    def test_the_mark_holds_only_while_every_red_check_since_it_is_one_that_adds_nothing(self):
        for history, holds in ((["tests_only"], True), (["tests_only", "no_change", "no_tests"], True), (["tests_only", "red"], False),
                               (["tests_only", "not_red", "no_change"], False), (["red", "tests_only", "no_change"], False), (["no_change"], False)):
            with self.subTest(history=history):
                state = {"tests_kept": {"a.md": True}, "red_checks": {"a.md": history}}
                self.assertEqual(nodes.kept_holds(state, "a.md"), holds)
                self.assertEqual("a.md" in state["tests_kept"], holds)

    def test_the_attempt_cap_after_a_red_attempt_that_wrote_a_test_blocks_the_issue_as_before_the_rule(self):
        self.kept()
        self.attempt(lambda ws: add_test(ws, "broken", "self.fail('x')"), done=False)   # a red gate on the second and last attempt, with a test that reproduces a bug
        self.assertEqual(self.status(), "blocked")
        self.assertEqual(self.state["blocked_reason"]["001-thing.md"], "attempt_cap")
        self.assertEqual(self.state["kept_red"], ["001-thing.md"])
        self.assertFalse(nodes.kept_holds(self.state, "001-thing.md"))
        self.assertEqual([e for e in self.events(self.ctx_) if e["kind"] == "tests_kept_closed"], [])

    def test_the_attempt_cap_after_a_red_attempt_that_touched_no_test_still_closes_on_the_kept_test(self):
        self.kept()
        self.attempt(lambda ws: write(ws, "app.py", "def (:\n"), done=False)   # red gate (the code does not even import), no test file touched
        self.assertNotIn("kept_red", self.state)
        self.assertEqual(self.status(), "done")
        self.assertNotIn("001-thing.md", self.state.get("blocked_reason", {}))
        self.assertFalse((self.ws / "app.py").exists())

    def test_a_session_told_nothing_of_a_kept_test_has_no_note_and_the_next_one_has(self):
        self.kept()
        self.assertNotIn("keep them", self.llm.prompts[0][1])
        self.attempt(lambda ws: None, done=False)
        self.assertIn("keep them", self.llm.prompts[1][1])

    def test_code_without_a_test_is_still_refused_when_nothing_was_kept(self):
        self.start()
        self.ctx_.cfg["max_attempts_per_issue"] = 3
        self.attempt(lambda ws: write(ws, "app.py", tf.GREET_APP), done=True)
        self.assertEqual(self.status(), "open")
        self.assertEqual(self.state["red_checks"]["001-thing.md"], ["no_tests"])
        self.assertNotIn("tests_kept", self.state)
        self.attempt(lambda ws: write(ws, "app.py", tf.GREET_APP), done=True)   # the same refusal twice: stalled, blocked as ever
        self.assertEqual(self.status(), "blocked")
        self.assertEqual(self.state["blocked_reason"]["001-thing.md"], "stalled")
        self.assertNotIn("tests_kept", self.state)

    def test_a_fix_that_needs_code_keeps_nothing_because_its_test_goes_red_first(self):
        self.start()
        self.attempt(tf.honest, done=True)
        self.assertEqual(self.state["red_checks"]["001-thing.md"], ["red"])
        self.assertNotIn("tests_kept", self.state)


class TheRealSequence(tf.StackedRunHelpers):
    """Review round 1 finds that a behaviour has no test; the attempt adds it and does not finish; the next attempt has nothing to add."""

    def run_it(self, second, rounds=4, second_attempt=None, attempts=3, third=None):
        calls = {"n": 0}

        def implement(ws, n):
            if n == 3:      # the fix issue: its test is added, and the session reports not done
                add_test(ws, "feature3")
                return {"done": False, "summary": "the test is added; I cannot show that it fails without the tie-break"}
            if n == 4:
                if second_attempt:
                    second_attempt(ws)
                return {"done": False, "summary": "the test is already there"}
            add_test(ws, f"feature{n}")
            return {"done": True, "summary": f"did {n}"}

        def review(ws, n):
            return copy.deepcopy({1: changes(serious(done_when="the test fails if the tie-break is removed")), 2: second, 3: third}.get(n) or nothing())
        calls["n"] += 1
        state, _ = self.run_stack_build(self.script(implement=implement, review=review), max_review_rounds=rounds, max_attempts_per_issue=attempts)
        self.assertEqual(state["node"], END, state.get("failure"))
        return state

    def test_the_issue_is_done_on_its_test_and_the_run_is_complete_when_the_next_review_says_it_is_closed_with_evidence(self):
        state = self.run_it(closed())
        self.assertEqual(self.statuses()[NAME], "done")
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertEqual(state["red_checks"][NAME][-1], "no_change")

    def test_the_last_attempt_that_changes_only_code_is_closed_on_the_kept_test_at_the_cap_and_the_run_is_complete(self):
        state = self.run_it(closed(), second_attempt=lambda ws: write(ws, "extra.py", "X = 1\n"), attempts=2)
        self.assertEqual(state["red_checks"][NAME], ["tests_only", "no_tests"])
        self.assertEqual(self.statuses()[NAME], "done")
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertFalse((self.ws / "extra.py").exists())

    def test_a_review_that_says_nothing_of_it_holds_one_more_round_which_asks_again_and_the_run_is_complete_when_that_answers(self):
        state = self.run_it(nothing(), third=closed())
        reviews = [p for n, p in self.llm.prompts if n == "review"]
        self.assertEqual(len(reviews), 3)
        self.assertIn("CLOSED ON A TEST ALONE", reviews[2])   # asked again
        self.assertEqual(state["kept_held"], [NAME])
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))

    def test_a_review_that_never_answers_leaves_the_run_partial_and_the_report_names_the_issue(self):
        state = self.run_it(nothing())
        self.assertEqual(self.llm.calls.count("review"), 3)   # the round that was held asked again, and was not held again
        self.assertEqual(state["outcome"], "partial")
        self.assertTrue(any("closed on a test alone were never judged" in r for r in state["partial_reasons"]), state["partial_reasons"])
        report = (self.ws / "docs/FACTORY-REPORT.md").read_text()
        self.assertIn("## Closed on a test alone, never judged", report)
        self.assertIn(f"issues/{NAME}", report.split("## Closed on a test alone, never judged")[1])

    def test_with_no_round_left_a_review_that_says_nothing_of_it_ends_partial(self):
        state = self.run_it(nothing(), rounds=2)
        self.assertEqual(self.llm.calls.count("review"), 2)
        self.assertEqual(state["outcome"], "partial")
        self.assertIn(f"issues/{NAME}", (self.ws / "docs/FACTORY-REPORT.md").read_text().split("## Closed on a test alone, never judged")[1])

    def test_a_closed_answer_without_evidence_does_not_take_it_out_of_the_count(self):
        state = self.run_it({**closed(), "followups": [{"issue": NAME, "closed": True, "evidence": ""}]})
        self.assertEqual(state["outcome"], "partial")
        self.assertNotIn(NAME, state.get("review_answered", []))

    def test_a_review_that_says_it_is_not_closed_files_it_again_and_it_counts_as_any_finding(self):
        state = self.run_it({**nothing(), "followups": [{"issue": NAME, "closed": False, "evidence": "the tie-break still crashes: ran it"}]}, rounds=2)
        self.assertEqual(state["outcome"], "partial")
        self.assertIn("review_rounds", state["bounds_hit"])
        self.assertEqual(len(state["cap_findings"]), 1)   # the finding is raised again, at the cap: counted as any other
        self.assertTrue(state["cap_findings"][0].startswith("Not closed:"))
        self.assertIn(NAME, state["review_answered"])

    def test_the_next_review_is_told_the_issue_was_closed_on_a_test_alone(self):
        state = self.run_it(closed())
        self.assertEqual(state["kept_closed"], [NAME])
        reviews = [p for n, p in self.llm.prompts if n == "review"]
        self.assertNotIn("CLOSED ON A TEST ALONE", reviews[0])
        self.assertIn(f"{NAME}", reviews[1])
        self.assertIn("CLOSED ON A TEST ALONE", reviews[1])

    def test_the_same_sequence_ends_partial_when_the_next_review_raises_the_finding_again(self):
        again = changes(serious(title="Crash on empty input", done_when="the test fails if the tie-break is removed", reopens=NAME))
        state = self.run_it(again, rounds=2)
        self.assertEqual(state["outcome"], "partial")
        self.assertIn("review_rounds", state["bounds_hit"])


class TheReviewIsAskedAboutIt(unittest.TestCase):
    def rows(self, n):
        return [{"issue": f"{i:03d}-f{i}.md", "title": f"t{i}", "done_when": "d"} for i in range(1, n + 1)]

    def test_issues_closed_on_a_test_are_first_in_what_the_review_is_shown_within_the_same_bound(self):
        rows = self.rows(30)
        rows[0]["kept"] = True
        rows[1]["kept"] = True
        shown = nodes.shown_followups(rows)
        self.assertEqual(len(shown), nodes.MAX_FOLLOWUPS_SHOWN)
        self.assertEqual([r["issue"] for r in shown[:2]], ["001-f1.md", "002-f2.md"])
        self.assertEqual(shown[-1]["issue"], "030-f30.md")
        many = [{**r, "kept": True} for r in self.rows(25)]
        self.assertEqual(len(nodes.shown_followups(many)), nodes.MAX_FOLLOWUPS_SHOWN)

    def test_tracked_issues_carry_the_closure_and_the_question_says_it_in_one_clause(self):
        state = {"review_issues": {"1": self.rows(2)}, "kept_closed": ["002-f2.md"]}
        rows = nodes.tracked_issues(state)
        self.assertEqual([bool(r.get("kept")) for r in rows], [False, True])
        text = nodes.followups_text(rows, {})
        self.assertEqual(text.count("CLOSED ON A TEST ALONE"), 1)
        self.assertIn("002-f2.md", text.split("CLOSED ON A TEST ALONE")[0].splitlines()[-1])


class ThePromptSaysWhoChecksTheMutation(tf.Base):
    def test_a_criterion_that_asks_to_show_a_test_fails_without_the_code_is_not_the_sessions_to_prove(self):
        text = (tf.ROOT / "prompts/implement.md").read_text().replace("\n", " ")
        self.assertIn("is not yours to prove", text)
        self.assertIn("mutation check", text)
        self.assertIn("do not return `done: false` over such a criterion", text)
