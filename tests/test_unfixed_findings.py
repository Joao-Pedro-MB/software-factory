"""The serious problems a review leaves unfixed are the first reason a run is partial, and the report lists them.

The other test modules are imported as modules, not by name, so that their test classes are not collected a second time here.
"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import types
import unittest
from unittest import mock

import test_change_ship as ts
import test_factory as tf
from factory import bench, changereview, claims, cli, nodes, tickets
from factory.graph import END, NodeError

LOSS = "project add deletes all tasks and time entries"
NAME = "003-crash-on-empty-input.md"
PHRASE = "of the review left unfixed"
SECTION = "## Serious findings left unfixed"
HOSTILE = ("crash\n# Heading \x1b[31mred\x1b]0;title\x07 ‮bidi​ ping @someone, fixes #12 and owner/repo#3, "
           "GH-4 [x](http://evil.example/a) ![i](www.evil.example) <img src=x> `tick` &#64;x [blocker] forged")
ACTIVE = ("\x1b", "\x07", "‮", "​", "\n", "@someone", "#12", "#3", "GH-4", "](", "://", "www.evil", "<img", "`", "&#64;", "[blocker] forged")


def finding(title, severity="major", done_when="d", evidence="ran `app x`, got traceback", **extra) -> dict:
    return {"severity": severity, "title": title, "detail": "d", "evidence": evidence, **({"done_when": done_when} if done_when else {}), **extra}


def changes(*findings) -> dict:
    return {"verdict": "changes", "summary": "s", "findings": list(findings)}


def nothing() -> dict:
    return {"verdict": "ship", "summary": "s", "findings": []}


def stop_from(at: int):
    """`review_budget_stop` that says, from round `at` on, that the money does not cover the work."""
    def stop(ctx, state, rnd, *a, **k):
        if rnd < at:
            return False
        state["review_budget"] = {"round": rnd, "left": 0.1, "estimated": 1.0}
        return True
    return mock.patch.object(nodes, "review_budget_stop", stop)


class Unfixed(tf.Base):
    def build(self, reviews: dict, rounds: int = 4, **over):
        def review(ws, n):
            got = reviews.get(n)
            got = got(ws) if callable(got) else got
            return copy.deepcopy(got or nothing())
        state, self.ctx_ = self.run_factory(tf.happy_script(review=review, **over), max_review_rounds=rounds)
        self.assertEqual(state["node"], END, state.get("failure"))
        return state

    def again(self, state, review=None):
        """One more review of a finished run, as an operator's extra round or the judging round is."""
        self.llm.script["review"] = lambda ws, n: copy.deepcopy(review or nothing())
        return nodes.review(self.ctx_, state)

    def report(self) -> str:
        return (self.ws / "docs/FACTORY-REPORT.md").read_text()

    def reason(self, state) -> str:
        found = [r for r in state["partial_reasons"] if PHRASE in r]
        self.assertEqual(found, state["partial_reasons"][:1], state["partial_reasons"])
        return found[0]

    def assert_inert(self, text: str):
        for token in ACTIVE:
            self.assertNotIn(token, text)


class BothRoads(Unfixed):
    TWO = changes(finding("Wrong total"), finding(LOSS, "blocker"))
    WANT = f"2 serious finding(s) of the review left unfixed: [blocker] {LOSS}; [major] Wrong total"

    def check(self, state):
        self.assertEqual(self.reason(state), self.WANT)
        self.assertEqual(state["unfixed_findings"], [{"severity": "blocker", "title": LOSS}, {"severity": "major", "title": "Wrong total"}])
        self.assertEqual(state["outcome"], "partial")
        report = self.report()
        self.assertIn(f"**Outcome:** partial\n\n- {self.WANT}\n", report)
        section = report.split(SECTION)[1].split("\n## ")[0]
        self.assertIn(f"- [blocker] {LOSS}\n- [major] Wrong total\n", section)
        self.assertLess(report.index(SECTION), report.index("## Cost by node"))
        self.assertNotIn("round cap left unfiled", report)

    def test_a_review_that_stops_for_budget_names_what_it_left(self):
        with stop_from(1):
            state = self.build({1: self.TWO})
        self.assertIn("review_budget", state["bounds_hit"])
        self.check(state)
        self.assertIn('listed under "Serious findings left unfixed"', self.report())

    def test_a_review_that_ends_at_its_round_cap_names_what_it_left(self):
        state = self.build({1: changes(finding("Wrong total", done_when=""), finding(LOSS, "blocker", done_when=""))}, rounds=1)
        self.assertIn("review_rounds", state["bounds_hit"])
        self.check(state)

    def test_more_than_five_are_counted_and_more_than_fifty_are_kept_as_a_total(self):
        state = self.build({1: changes(*[finding(f"fault number {i}", done_when="") for i in range(53)])}, rounds=1)
        reason = self.reason(state)
        self.assertTrue(reason.startswith("53 serious finding(s)"), reason)
        self.assertTrue(reason.endswith("[major] fault number 4; and 48 more"), reason)
        self.assertEqual((len(state["unfixed_findings"]), state["unfixed_total"]), (50, 53))
        self.assertIn("and 3 more", self.report().split(SECTION)[1])

    def test_a_finding_fixed_in_a_later_round_leaves_nothing_and_the_run_is_complete(self):
        state = self.build({1: changes(finding("Crash on empty input"))})
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertNotIn("unfixed_findings", state)
        self.assertNotIn(SECTION, self.report())


class AnIssueFiledAsOftenAsItMayBe(Unfixed):
    """A "not closed" answer about the last issue of a lineage files nothing: the finding is named among those left unfixed."""

    def still(self, ws, closed=False):
        name = sorted(p.name for p in (ws / "issues").glob("*.md"))[-1]
        return {**nothing(), "followups": [{"issue": name, "closed": closed, "evidence": "ran it" + ("" if closed else ", still deletes")}]}

    def ended(self, last=None):
        reviews = {1: changes(finding(LOSS, "blocker")), 2: self.still, 3: self.still, 4: self.still, **({5: last} if last else {})}
        return self.build(reviews, rounds=6)

    def test_the_finding_is_named_with_its_severity_and_title(self):
        state = self.ended()
        self.assertEqual(len(sorted((self.ws / "issues").glob("*.md"))), 5, "two planned, one filed and two filed again")
        self.assertEqual(state["outcome"], "partial", state.get("partial_reasons"))
        self.assertEqual(self.reason(state), f"1 serious finding(s) of the review left unfixed: [blocker] Not closed: {LOSS}")
        self.assertIn(f"- [blocker] Not closed: {LOSS}", self.report().split(SECTION)[1])

    def test_an_answer_with_evidence_that_it_is_fixed_clears_it(self):
        for answer in ("unfixed-1", "the issue"):
            with self.subTest(answer):
                self.setUp()
                state = self.ended()
                state["review_extra_rounds"] = 1
                said = self.still(self.ws, closed=True)
                if answer == "unfixed-1":
                    said["followups"][0]["issue"] = answer
                self.again(state, said)
                self.assertNotIn(LOSS, "\n".join(nodes.reasons_before_ship(self.ctx_, state)))

    def test_a_lineage_built_from_findings_of_their_own_titles_clears_by_the_answer_that_it_is_fixed(self):
        def reopening(title):
            def answer(ws):
                name = sorted(p.name for p in (ws / "issues").glob("*.md"))[-1]
                return changes({**finding(title, "blocker"), "reopens": name})
            return answer

        state = self.build({1: changes(finding(LOSS, "blocker")), 2: reopening("add drops the old tasks"), 3: reopening("add empties the file"),
                            4: self.still}, rounds=6)
        self.assertEqual(state["outcome"], "partial", state.get("partial_reasons"))
        self.assertIn("add empties the file", self.reason(state))
        state["review_extra_rounds"] = 1
        self.again(state, self.still(self.ws, closed=True))
        self.assertNotIn("add empties the file", "\n".join(nodes.reasons_before_ship(self.ctx_, state)))

    def test_a_finding_the_review_does_not_raise_again_leaves_the_run_complete(self):
        state = self.build({1: changes(finding(LOSS, "blocker")), 2: self.still, 3: self.still, 4: lambda ws: self.still(ws, closed=True)}, rounds=6)
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))


class AnExtraRound(Unfixed):
    """An operator's extra round is scoped to what changed: what it did not look at stays until it answers that it is fixed."""

    def ended(self):
        return self.build({1: changes(finding("Crash on empty input")), 2: changes(finding(LOSS, "blocker", done_when="", evidence="tests/test_feature3.py:3"))}, rounds=2)

    def extra(self, state, followups=()):
        state["review_extra_rounds"] = 1
        self.again(state, {**nothing(), "followups": list(followups)})
        return "\n".join(nodes.reasons_before_ship(self.ctx_, state))

    def test_an_entry_not_answered_stays(self):
        state = self.ended()
        for answer in ((), [{"issue": "unfixed-1", "closed": False, "evidence": "ran it"}], [{"issue": "unfixed-1", "closed": True, "evidence": " "}]):
            self.assertIn(LOSS, self.extra(state, answer), answer)
            state["review_rounds"] -= 1
        prompt = [p for n, p in self.llm.prompts if n == "review"][-1]
        self.assertIn(f"unfixed-1: [blocker] {LOSS}", prompt)

    def test_an_answer_that_it_is_fixed_with_evidence_clears_it(self):
        state = self.ended()
        self.assertNotIn(LOSS, self.extra(state, [{"issue": "unfixed-1", "closed": True, "evidence": "app.py:3 asks before deleting"}]))
        self.assertNotIn("unfixed_findings", state)

    def test_an_answer_of_not_closed_keeps_the_severity_of_the_finding(self):
        still = {**changes(finding("aaa", done_when="", evidence="tests/test_feature3.py:3")),
                 "followups": [{"issue": "003-project-add-deletes-all-tasks-and-time-e.md", "closed": False, "evidence": "ran it, still deletes"}]}
        state = self.build({1: changes(finding(LOSS, "blocker")), 2: still}, rounds=2)
        self.assertIn(f"left unfixed: [blocker] Not closed: {LOSS}; [major] aaa", state["partial_reasons"][0])


class OneEntryForEachProblem(Unfixed):
    def test_two_findings_without_a_title_of_their_own_are_both_counted(self):
        for titles in (("\x1b[31m", "\x07"), ("(hidden check)", "(hidden check)")):
            with self.subTest(titles=titles):
                self.setUp()
                state = self.build({1: changes(*[finding(t, done_when="") for t in titles])}, rounds=1)
                self.assertTrue(self.reason(state).startswith("2 serious finding(s)"), state["partial_reasons"])

    def test_a_filed_finding_answered_not_closed_at_the_end_is_counted_once(self):
        def implement(ws, n):
            if n <= 2:
                tf.add_test(ws, f"feature{n}")
                return {"done": True, "summary": "ok"}
            return {"done": False, "summary": "could not do it"}
        still = {**changes(), "followups": [{"issue": "003-project-add-deletes-all-tasks-and-time-e.md", "closed": False, "evidence": "ran it, still deletes"}]}
        state = self.build({1: changes(finding(LOSS, "blocker")), 2: still}, rounds=2, implement=implement)
        self.assertEqual(state["unfixed_findings"], [{"severity": "blocker", "title": f"Not closed: {LOSS}"}])   # the severity of the finding it is about
        self.assertEqual(self.reason(state), f"1 serious finding(s) of the review left unfixed: [blocker] Not closed: {LOSS}")


class LaterRounds(Unfixed):
    def stopped(self):
        with stop_from(2):
            state = self.build({1: changes(finding("Crash on empty input")), 2: changes(finding(LOSS, "blocker", evidence="tests/test_feature3.py:3"))})
        self.assertEqual(state["unfixed_findings"], [{"severity": "blocker", "title": LOSS}])
        return state

    def test_an_extra_round_after_a_budget_stop_that_finds_nothing_clears_it(self):
        with stop_from(1):
            state = self.build({1: changes(finding(LOSS, "blocker"))})
        self.again(state)
        self.assertNotIn("unfixed_findings", state)
        self.assertEqual(nodes.reasons_before_ship(self.ctx_, state), [])

    def test_the_judging_round_and_the_scoped_round_after_it_keep_it(self):
        state = self.stopped()
        state.update(judging={"round": 3, "issues": []}, judging_done=True)
        self.again(state)
        self.assertEqual(state["unfixed_findings"], [{"severity": "blocker", "title": LOSS}])
        self.again(state)
        self.assertIsNotNone(nodes.review_scope(self.ctx_, state, "HEAD"))
        self.assertNotIn("review_budget", state["bounds_hit"])
        self.assertEqual(state["unfixed_findings"], [{"severity": "blocker", "title": LOSS}])
        reasons = nodes.reasons_before_ship(self.ctx_, state)
        self.assertEqual(reasons, [f"1 serious finding(s) of the review left unfixed: [blocker] {LOSS}"])

    def test_a_judging_round_that_stops_for_budget_adds_its_own_and_keeps_the_earlier_ones_once(self):
        state = self.stopped()
        state.update(judging={"round": 3, "issues": []}, judging_done=True)
        judged = changes(finding("Wrong total"), finding(LOSS, "blocker"))
        with stop_from(1), mock.patch.object(nodes, "judge_call", return_value={**judged, "conflict_verdicts": []}):
            self.again(state)
        self.assertEqual(state["unfixed_findings"], [{"severity": "blocker", "title": LOSS}, {"severity": "major", "title": "Wrong total"}])

    def test_a_round_that_stops_again_replaces_the_list_with_its_own(self):
        with stop_from(1):
            state = self.build({1: changes(finding(LOSS, "blocker"))})
            self.again(state, changes(finding("Wrong total")))
        self.assertEqual(state["unfixed_findings"], [{"severity": "major", "title": "Wrong total"}])

    def test_a_round_that_is_interrupted_leaves_the_old_list(self):
        with stop_from(1):
            state = self.build({1: changes(finding(LOSS, "blocker"))})
            with mock.patch.object(nodes, "commit", side_effect=NodeError("no commit")), self.assertRaises(NodeError):
                self.again(state, changes(finding("Wrong total")))
        self.assertEqual(state["unfixed_findings"], [{"severity": "blocker", "title": LOSS}])

    def test_a_state_without_the_key_has_the_reasons_and_the_report_it_had(self):
        state = self.build({1: changes(finding(LOSS, "blocker", done_when=""))}, rounds=1)
        del state["unfixed_findings"]
        state["cap_findings"] = [LOSS]
        self.assertEqual(nodes.reasons_before_ship(self.ctx_, state), ["the review ended at its round cap with a blocker or major finding"])
        lines = "\n".join(nodes.ship_report(self.ctx_, state, types.SimpleNamespace(count=1), None, [], [], {}, []))
        self.assertIn("## Findings the review's round cap left unfiled", lines)
        self.assertNotIn(SECTION, lines)
        for damaged in ("junk", [1, {"severity": "minor", "title": "x"}, {"title": 3}], {}):
            state["unfixed_findings"] = damaged
            self.assertEqual(len(nodes.reasons_before_ship(self.ctx_, state)), 1)


class FiledAndNotFinished(Unfixed):
    def test_a_filed_finding_whose_issue_ends_blocked_is_named_also_after_it_was_filed_again(self):
        def implement(ws, n):
            if n <= 2:
                tf.add_test(ws, f"feature{n}")
                return {"done": True, "summary": "ok"}
            return {"done": False, "summary": "could not do it"}
        state = self.build({1: changes(finding(LOSS, "blocker"), finding("Wrong total"))}, implement=implement)
        blocked = {n for n, st in self.statuses().items() if st == "blocked"}
        first = {e["issue"] for e in state["review_issues"]["1"]}
        self.assertTrue(set(state["refiled"]) >= first, state.get("refiled"))   # each was filed again, and it is the replacement that is counted
        self.assertTrue({state["refiled"][n] for n in first} <= blocked - first)
        self.assertEqual({e["severity"] for e in state["review_issues"]["1"]}, {"blocker", "major"})
        self.assertNotIn("unfixed_findings", state)
        self.assertEqual(self.reason(state), f"2 serious finding(s) of the review left unfixed: [blocker] {LOSS}; [major] Wrong total")
        self.assertIn("2 issue(s) blocked", state["partial_reasons"])
        self.assertIn(f"- [blocker] {LOSS}", self.report().split(SECTION)[1])
        state["review_issues"] = {r: [{k: v for k, v in e.items() if k != "severity"} for e in entries] for r, entries in state["review_issues"].items()}
        self.assertFalse([r for r in nodes.reasons_before_ship(self.ctx_, state) if PHRASE in r])   # an older state


class HiddenChecks(Unfixed):
    TITLE = tf.scen("US-2.3", False)["title"]

    def run_hidden(self, *findings):
        self.cfg["use_holdouts"] = True
        return self.build({1: changes(*findings)} if findings else {}, rounds=1, holdout=tf.writes([tf.scen("US-2.3", False)]))

    def test_a_finding_of_a_failing_check_alone_gives_no_new_reason(self):
        state = self.run_hidden()
        self.assertIn("review_rounds", state["bounds_hit"])
        self.assertNotIn("unfixed_findings", state)
        self.assertEqual(state["outcome"], "partial")
        self.assertTrue(state["partial_reasons"][0].startswith("1 holdout scenario(s) fail"), state["partial_reasons"])

    def test_it_is_not_listed_beside_a_finding_of_the_reviews_own_and_a_quoted_title_is_cut(self):
        state = self.run_hidden(finding(f"Broken: {self.TITLE}", done_when=""))
        reason = self.reason(state)
        self.assertEqual(reason, "1 serious finding(s) of the review left unfixed: [major] Broken: (hidden check)")
        self.assertNotIn(self.TITLE, "\n".join(state["partial_reasons"]))

    def test_an_issue_name_made_from_a_check_is_given_as_its_number(self):
        state = {"holdout": {}}
        self.assertEqual(nodes.unfixed_title(state, "Spec conflict refuted: 004-holdout-scenario-us-2-3-fails-the-secret"), "Spec conflict refuted: issues/004")


class HostileText(Unfixed):
    def test_the_helper_is_inert_wherever_the_text_is_cut_and_is_bounded(self):
        clean = claims.title_line(HOSTILE)
        for n in range(len(clean) + 1):
            self.assert_inert(clean[:n])
        self.assertLessEqual(len(claims.title_line("a@b " * 2000)), 120)
        self.assert_inert(claims.title_line("a@b #1 " * 2000))
        self.assertEqual(claims.title_line("x" * 5000), "x" * 120)
        self.assertEqual(claims.title_line(claims.title_line(HOSTILE)), clean)
        self.assertEqual(claims.title_line("set_value() -> None when a < b"), "set_value() -> None when a < b")

    def test_no_output_of_a_run_carries_it(self):
        state = self.build({1: changes(finding(HOSTILE, done_when=""), finding("y" * 5000, done_when=""), finding("\x1b[31m", done_when=""))}, rounds=1)
        reason = self.reason(state)
        self.assertLess(len(reason), 600)
        for cut in (reason, reason[:200], reason[:300]):
            self.assert_inert(cut.replace("[major]", ""))
        report = self.report()
        near_top = report.split("**Idea:**")[0] + report.split(SECTION)[1].split("\n## ")[0].strip().replace("\n", " ")
        self.assert_inert(near_top.replace("[major]", "").replace("\n", " "))
        self.assertNotIn("\n# Heading", report)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.print_status(state, self.ws)
        printed = "".join(l for l in out.getvalue().splitlines() if PHRASE in l)
        self.assert_inert(printed.replace("[major]", ""))
        verdict = [json.loads(l) for l in (self.ctx_.run_dir / "events.jsonl").read_text().splitlines() if '"verdict"' in l and PHRASE in l][-1]
        self.assert_inert(verdict["reasons"][0].replace("[major]", ""))
        ticket = {}
        tickets._collect({}, ticket, {"node": END, "outcome": "partial", "partial_reasons": state["partial_reasons"], "cost_usd": 0,
                                      "change": {"delivered": {"ref": "refs/heads/factory/x", "sha": "a"}}}, self.ws)
        self.assertIn(PHRASE, ticket["note"])
        self.assert_inert(ticket["note"].replace("[major]", ""))


class BenchCode(unittest.TestCase):
    def test_the_reason_has_a_code(self):
        state = {"partial_reasons": [f"2 serious finding(s) of the review left unfixed: [blocker] {LOSS}; [major] x"]}
        self.assertEqual(bench.partial_codes(state), ["unfixed_findings"])


class ChangeRuns(ts.ShipBase):
    def test_the_report_and_the_change_review_name_it_first(self):
        def review(ws, n):
            at = {"evidence": "app.py:3 returns 'bye '"}
            return changes(finding(LOSS, "blocker", done_when="", **at), finding(HOSTILE, done_when="", **at), finding("z" * 300, done_when="", **at))
        self.cfg["max_review_rounds"] = 1
        self.assertEqual(self.go(review=review), 2, self.out + self.err)
        state = self.state()
        self.assertIn(PHRASE, state["partial_reasons"][0])
        report = (self.cws() / "docs/FACTORY-REPORT.md").read_text()
        self.assertIn(f"- [blocker] {LOSS}", report.split(SECTION)[1])
        text = (self.cws() / changereview.WHERE).read_text()
        top = text.split("**Outcome:**")[0]
        self.assertLess(top.index("serious finding(s)"), top.index("issue(s)") if "issue(s)" in top else len(top))
        self.assertIn(f"> - [blocker] {LOSS}\n", top)
        self.assertIn("> - [major] " + "z" * 120 + "\n", top)
        for line in text.splitlines():
            if "Heading" in line:
                self.assert_line(line)

    def assert_line(self, line: str):
        for token in ACTIVE:
            if token != "[blocker] forged":
                self.assertNotIn(token, line)


if __name__ == "__main__":
    unittest.main()
