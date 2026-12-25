"""Later review rounds check the fixes and what changed since the last round, and a build may have up to four rounds (E5).

`test_factory` is imported as a module, not by name, so that its test classes are not collected a second time here.
A build's first change is the tests of its first two issues; the issue a round-1 finding makes is built third, so
`tests/test_feature3.py` is what changed since round 1 and `tests/test_feature1.py` is what did not.
"""
from __future__ import annotations

import copy
import json
import re
import types
import unittest
from pathlib import Path
from unittest import mock

import test_change as tc
import test_change_ship as ts
import test_factory as tf
import test_prd_amend as pa
from factory import gitops, nodes
from factory.cli import load_config
from factory.graph import END, FAILED, NodeError

NAME = "003-crash-on-empty-input.md"
CHANGED = "tests/test_feature3.py:3"      # written by the implementer of the issue round 1 made
UNCHANGED = "tests/test_feature1.py:3"    # written before round 1 and not touched since
SCOPE_NOTE = "(downgraded: outside this round's scope)"


def serious(title="Crash on empty input", evidence="ran `app x`, got traceback", **extra) -> dict:
    return {"severity": "major", "title": title, "detail": "d", "evidence": evidence, **extra}


def changes(*findings, **extra) -> dict:
    return {"verdict": "changes", "summary": "s", "findings": list(findings), **extra}


def nothing() -> dict:
    return {"verdict": "ship", "summary": "s", "findings": []}


class Rounds(tf.Base):
    def build(self, reviews: dict, rounds: int = 4, script=None, state=None, **cfg):
        """A run whose review gives `reviews[n]` at its n-th call (nothing to report after the last one); an entry may be a
        function of the export the review works in."""
        def review(ws, n):
            got = reviews.get(n)
            got = got(ws) if callable(got) else got
            return copy.deepcopy(got or nothing())
        final, ctx = self.run_factory(script or tf.happy_script(review=review), state=state, max_review_rounds=rounds, **cfg)
        self.ctx_ = ctx
        return final

    def prompts(self) -> list[str]:
        return [p for n, p in self.llm.prompts if n == "review"]

    def doc(self, n=1) -> str:
        return (self.ws / f"docs/review-{n}.md").read_text()

    def issue_names(self) -> list[str]:
        return sorted(self.statuses())

    def events(self) -> list[dict]:
        return [json.loads(l) for l in (self.ctx_.run_dir / "events.jsonl").read_text().splitlines()]

    def round1_then(self, second, **kw):
        return self.build({1: changes(serious(done_when="d")), 2: second}, **kw)

    # ------------------------------------------------------------------ what a round is and what it is told

    def test_round_one_has_the_prompt_it_always_had(self):
        self.round1_then(nothing())
        first, second = self.prompts()
        self.assertNotIn("$scope", first)
        self.assertNotIn("later round", first)
        self.assertIn("later round", second)

    def test_a_later_round_names_the_range_the_last_round_reviewed_and_gives_it_to_the_subagents(self):
        state = self.round1_then(nothing())
        self.assertRegex(state["review_commit"], r"^[0-9a-f]{40}$")
        second = self.prompts()[1]
        reviewed = self.reviewed_by(1)   # round 1 reviewed the commit before its own documents
        self.assertIn(f"`git diff {reviewed}..HEAD`", second.split("later round")[1])
        self.assertIn(f"`git log --oneline {reviewed}..HEAD`", second.split("later round")[1])
        self.assertIn("subagents", second.split("later round")[1])
        self.assertIn("`reopens`", second)
        self.assertIn("`minor`", second)
        self.assertNotIn(reviewed, self.prompts()[0])
        self.assertIn(f"`git diff {state['baseline']}..HEAD`", second)   # the build's own range stays where it was

    def reviewed_by(self, rnd: int) -> str:
        """The commit round `rnd` reviewed: the one before its own documents."""
        docs = gitops.git(self.ws, "log", "--format=%H", "--grep", f"^docs(factory): review round {rnd}$")
        return gitops.git(self.ws, "rev-parse", f"{docs.split()[0]}^")

    def test_the_commit_a_round_reviewed_is_the_one_before_its_own_documents_and_only_a_round_that_sends_work_back_records_it(self):
        state = self.round1_then(nothing())
        self.assertEqual(state["review_commit"], self.reviewed_by(1))     # round 2 ended the review: it recorded nothing
        self.assertEqual(self.llm.calls.count("review"), 2)

    def test_a_later_round_still_gets_everything_the_orchestrator_supplies(self):
        self.cfg["use_holdouts"] = True
        script = tf.happy_script(holdout=tf.writes([tf.scen("US-2.3", False)]),
                                 review=lambda ws, n: changes(serious(done_when="d")) if n == 1 else nothing())
        self.build({}, script=script)
        first, second = self.prompts()[:2]
        for must in ("The orchestrator's own test run:", "- US-2.3: FAIL", "Spec conflicts claimed by implementers", "Earlier tests that could not",
                     "Issues that earlier rounds of this review made", f"- {NAME} (done)", "git log -p", "Issue status:", "- 001-thing-1.md: done"):
            self.assertIn(must, first if must.startswith("Issue status") else second, must)

    def test_a_round_the_orchestrator_cannot_scope_uses_the_whole_build_prompt(self):
        for damaged in ("absent", "junk", 5, "0" * 40, "f" * 40, ["a"]):
            with self.subTest(damaged=damaged):
                self.setUp()
                # a state that is at round 2 with an earlier review, but whose record of the reviewed commit is not usable
                first = self.round1_then(nothing(), rounds=4)
                self.assertEqual(self.llm.calls.count("review"), 2)
                state = {k: v for k, v in first.items() if k not in ("node", "tag", "outcome", "partial_reasons")}
                if damaged == "absent":
                    state.pop("review_commit")
                else:
                    state["review_commit"] = damaged
                self.assertIsNone(nodes.review_scope(self.ctx(), state, gitops.head(self.ws)))

    def test_a_commit_that_is_not_an_ancestor_of_head_is_not_a_range(self):
        self.round1_then(nothing())
        head = gitops.head(self.ws)
        side = gitops.git(self.ws, "commit-tree", "-m", "side", f"{head}^{{tree}}")   # a commit with no history in common with HEAD
        state = {"review_rounds": 1, "review_commit": side}
        self.assertIsNone(nodes.review_scope(self.ctx(), state, head))

    def test_nothing_changed_since_the_last_round_is_a_scoped_round_with_no_changed_file(self):
        self.round1_then(nothing())
        head = gitops.head(self.ws)
        got = nodes.review_scope(self.ctx(), {"review_rounds": 1, "review_commit": head}, head)
        self.assertEqual(got, (head, set()))
        self.assertIn("nothing changed", nodes.scope_text(2, head, set()))

    # ------------------------------------------------------------------ the rule

    def test_a_serious_finding_that_cites_no_changed_file_is_kept_as_minor_with_one_note_and_files_no_issue(self):
        state = self.round1_then(changes(serious("Old thing", evidence=f"{UNCHANGED}: assert True")))
        self.assertEqual(self.issue_names(), ["001-thing-1.md", "002-thing-2.md", NAME])
        doc = self.doc(2)
        self.assertIn(f"## [minor] Old thing {SCOPE_NOTE}\n\nd\n\nEvidence: {UNCHANGED}: assert True", doc)
        self.assertEqual(doc.count("downgraded"), 1)
        self.assertIn("## Outside this round's scope", doc)
        self.assertIn("- [major] Old thing", doc.split("## Outside this round's scope")[1])
        self.assertEqual(state["node"], END)
        review = [e for e in self.events() if e["kind"] == "review"][1]
        self.assertEqual((review["major"], review["blocker"], review["minor"]), (0, 0, 1))
        self.assertEqual(self.llm.calls.count("review"), 2)

    def blocker(self, title="Data loss on every save", evidence=UNCHANGED + ": assert True"):
        return {"severity": "blocker", "title": title, "detail": "d", "evidence": evidence, "done_when": "d"}

    def test_a_blocker_that_cites_a_place_that_exists_is_never_set_aside_whether_or_not_the_file_changed(self):
        state = self.round1_then(changes(self.blocker()), rounds=3)
        self.assertIn("## [blocker] Data loss on every save", self.doc(2))
        self.assertNotIn("Outside this round's scope", self.doc(2))
        self.assertIn("004-data-loss-on-every-save.md", self.issue_names())
        self.assertNotIn("review_out_of_scope", state)
        self.assertEqual(state["outcome"], "complete")      # the issue was built and the round after it found nothing

    def test_a_blocker_that_cites_nothing_that_exists_is_downgraded_like_one_without_evidence(self):
        for evidence in ("ran it and it lost data", "tests/test_nowhere.py:3", "tests/test_feature1.py:999", "/etc/passwd:1", "../x.py:1"):
            with self.subTest(evidence=evidence):
                self.setUp()
                state = self.round1_then(changes(self.blocker(evidence=evidence)), rounds=3)
                self.assertNotIn("004-data-loss-on-every-save.md", self.issue_names())
                self.assertIn(f"## [minor] Data loss on every save {SCOPE_NOTE}", self.doc(2))
                self.assertEqual(state["review_out_of_scope"]["2"][0]["severity"], "blocker")

    def test_a_major_in_unchanged_code_is_still_set_aside_beside_the_blocker(self):
        self.round1_then(changes(self.blocker(), serious("Old", evidence=UNCHANGED)), rounds=3)
        self.assertIn("## [blocker] Data loss", self.doc(2))
        self.assertIn(f"## [minor] Old {SCOPE_NOTE}", self.doc(2))

    def test_a_blocker_in_the_last_allowed_round_ends_the_review_at_its_cap_and_the_build_is_partial(self):
        state = self.round1_then(changes(self.blocker()), rounds=2)
        self.assertIn("review_rounds", state["bounds_hit"])
        self.assertEqual(state["outcome"], "partial")
        self.assertEqual(self.issue_names(), ["001-thing-1.md", "002-thing-2.md", NAME])    # a round at the cap files nothing, as always

    def test_the_prompt_of_a_later_round_says_a_blocker_anywhere_is_reported_with_its_file_and_line(self):
        self.round1_then(nothing())
        later = self.prompts()[1].split("later round")[1]
        self.assertIn("A `blocker` anywhere in the build is reported with the `path:line` that shows it", later)

    def test_a_finding_that_cites_a_file_changed_since_the_last_round_stays_serious(self):
        self.round1_then(changes(serious("New thing", evidence=f"{CHANGED}: assert True")), rounds=3)
        self.assertIn("004-new-thing.md", self.issue_names())
        self.assertNotIn("Outside this round's scope", self.doc(2))

    def test_a_finding_that_cites_a_changed_and_an_unchanged_file_is_in_scope(self):
        self.round1_then(changes(serious("Both", evidence=f"{UNCHANGED} and {CHANGED}")), rounds=3)
        self.assertIn("004-both.md", self.issue_names())

    def test_the_path_may_be_written_as_the_session_saw_it_under_its_export(self):
        self.build({1: changes(serious(done_when="d")), 2: lambda ws: changes(serious("Abs", evidence=f"{ws}/{CHANGED}: x"))}, rounds=3)
        self.assertIn("004-abs.md", self.issue_names())

    def test_a_citation_must_exist_in_the_tree_and_the_file_must_be_in_the_changed_list(self):
        for evidence in ("tests/test_feature3.py:999", "tests/test_nowhere.py:1", "tests/test_feature3.py", "/elsewhere/tests/test_feature3.py:3",
                         "../tests/test_feature3.py:3", "tests/test_feature3.py:0", "ran it: exit 1"):
            with self.subTest(evidence=evidence):
                self.setUp()
                self.round1_then(changes(serious("False", evidence=evidence)), rounds=3)
                self.assertNotIn("004-false.md", self.issue_names())
                self.assertIn(SCOPE_NOTE, self.doc(2))

    def test_the_papers_the_factory_writes_are_not_changed_code(self):
        self.round1_then(changes(serious("Paper", evidence=f"issues/{NAME}:3 and docs/review-1.md:1")), rounds=3)
        self.assertNotIn("004-paper.md", self.issue_names())
        self.assertIn(SCOPE_NOTE, self.doc(2))

    def test_a_finding_without_evidence_has_the_one_note_it_always_had(self):
        self.round1_then(changes(serious("Bare", evidence="  ")), rounds=3)
        doc = self.doc(2)
        self.assertIn("(downgraded: no evidence given)", doc)
        self.assertNotIn(SCOPE_NOTE, doc)
        self.assertNotIn("Outside this round's scope", doc)

    def test_a_finding_that_reopens_a_shown_issue_stays_serious_and_one_that_reopens_nothing_shown_does_not(self):
        self.round1_then(changes(serious("Again", evidence=UNCHANGED, reopens=NAME),
                                 serious("Ghost", evidence=UNCHANGED, reopens="777-x.md")), rounds=3)
        names = self.issue_names()
        self.assertIn("004-again.md", names)
        self.assertNotIn("005-ghost.md", names)
        self.assertNotIn("777-x.md", (self.ws / "issues/004-again.md").read_text())
        self.assertIn(f"## [minor] Ghost {SCOPE_NOTE}", self.doc(2))

    def test_a_finding_that_names_a_failing_hidden_check_stays_serious_and_a_passing_one_does_not(self):
        self.cfg["use_holdouts"] = True
        reviews = {1: changes(serious(done_when="d")),
                   2: changes(serious("Fails", evidence=UNCHANGED, holdout_ids=["US-2.3"]),
                              serious("Passes", evidence=UNCHANGED, holdout_ids=["S-1"]))}
        script = tf.happy_script(holdout=tf.writes([tf.scen("US-2.3", False), tf.PASSING]), review=lambda ws, n: copy.deepcopy(reviews.get(n) or nothing()))
        self.build(reviews, rounds=3, script=script)
        doc = self.doc(2)
        self.assertIn("## [major] Fails", doc)
        self.assertIn(f"## [minor] Passes {SCOPE_NOTE}", doc)

    def test_what_the_orchestrator_finds_itself_is_not_held_to_the_scope(self):
        self.cfg["use_holdouts"] = True
        reviews = {1: changes(serious(done_when="d")), 2: changes()}
        script = tf.happy_script(holdout=tf.writes([tf.scen("US-2.3", False)]), review=lambda ws, n: copy.deepcopy(reviews.get(n) or nothing()))
        self.build(reviews, rounds=3, script=script)
        self.assertTrue(any("us-2-3" in n for n in self.issue_names()))   # the failing check was filed again in round 2, and round 1

    def test_a_follow_that_is_not_closed_is_not_held_to_the_scope(self):
        self.round1_then(changes(followups=[{"issue": NAME, "closed": False, "evidence": "ran X"}]), rounds=3)
        self.assertIn("004-not-closed-crash-on-empty-input.md", self.issue_names())

    def test_a_verdict_of_changes_with_nothing_serious_left_ships(self):
        state = self.round1_then(changes(serious("Old", evidence=UNCHANGED)), rounds=3)
        self.assertEqual(state["node"], END)
        self.assertIn("Verdict overridden", self.doc(2))
        self.assertEqual(self.llm.calls.count("review"), 2)
        self.assertEqual(state["last_review"]["verdict"], "changes")

    def test_the_downgraded_finding_is_in_the_factory_report_under_its_own_heading(self):
        state = self.round1_then(changes(serious("Old thing", evidence=UNCHANGED)), rounds=3)
        report = (self.ws / "docs/FACTORY-REPORT.md").read_text()
        self.assertIn("## Findings outside a later round's scope", report)
        self.assertIn("- round 2, major: Old thing", report.split("## Findings outside a later round's scope")[1])
        self.assertEqual(state["review_out_of_scope"], {"2": [{"severity": "major", "title": "Old thing"}]})

    def test_a_title_cannot_leave_its_line_in_the_document_the_state_or_the_report(self):
        title = "Evil\n## Fake heading\n- injected " + "x" * 600
        state = self.round1_then(changes(serious(title, evidence=UNCHANGED)), rounds=3)
        section = self.doc(2).split("## Outside this round's scope\n\n")[1]
        self.assertEqual(len([l for l in section.splitlines() if l.startswith("- [")]), 1)
        self.assertEqual([l for l in section.splitlines() if l.startswith("#")], [])
        entry = state["review_out_of_scope"]["2"][0]["title"]
        self.assertNotIn("\n", entry)
        self.assertLessEqual(len(entry), nodes.MAX_SCOPE_TITLE)
        report = (self.ws / "docs/FACTORY-REPORT.md").read_text().split("## Findings outside a later round's scope\n\n")[1].split("\n\n")[0]
        self.assertEqual(len(report.splitlines()), 1)

    def test_what_is_kept_for_the_owner_is_bounded(self):
        many = [serious(f"Old {i}", evidence=UNCHANGED) for i in range(nodes.MAX_SCOPE_KEPT + 15)]
        state = self.round1_then(changes(*many), rounds=3)
        self.assertEqual(len(state["review_out_of_scope"]["2"]), nodes.MAX_SCOPE_KEPT)
        self.assertIn("15 more", self.doc(2))

    def test_a_minor_finding_is_not_listed_as_out_of_scope(self):
        self.round1_then(changes({**serious("Small", evidence=UNCHANGED), "severity": "minor"}), rounds=3)
        self.assertNotIn("Outside this round's scope", self.doc(2))

    def test_a_refactor_finding_already_downgraded_for_its_citation_is_not_noted_twice(self):
        f = {"severity": "minor", "title": "R (downgraded: a refactoring finding must cite a path:line that exists in the repository)",
             "detail": "d", "evidence": "x", "kind": "refactor"}
        findings = [f]
        notes = nodes.hold_to_scope(self.ctx(), gitops.head_tree(self.ws), findings, ("a" * 40, {"x.py"}), set(), [], set())
        self.assertEqual(notes, [])
        self.assertEqual(f["title"].count("downgraded"), 1)

    # ------------------------------------------------------------------ the rounds

    def test_the_last_allowed_round_is_scoped_too_and_ends_as_it_always_did(self):
        state = self.build({1: changes(serious(done_when="d")), 2: changes(serious("Fix 2", evidence=CHANGED, done_when="d")),
                            3: changes(serious("Still", evidence="tests/test_feature4.py:3", done_when="d"))}, rounds=3)
        self.assertEqual(self.llm.calls.count("review"), 3)
        self.assertIn("review_rounds", state["bounds_hit"])      # round 3 had a serious finding and no round left: as today
        self.assertEqual(state["outcome"], "partial")
        self.assertIn("later round", self.prompts()[2])

    def test_up_to_four_rounds_each_checked_against_the_one_before(self):
        reviews = {n: changes(serious(f"Fault {n}", evidence=f"tests/test_feature{n + 1}.py:3", done_when="d")) for n in (1, 2, 3)}
        state = self.build(reviews, rounds=4)
        self.assertEqual(self.llm.calls.count("review"), 4)
        self.assertEqual(state["review_rounds"], 4)
        self.assertEqual(state["outcome"], "complete")
        prompts = self.prompts()
        commits = [self.reviewed_by(n) for n in (1, 2, 3, 4)]
        for i in (1, 2, 3):
            self.assertIn(f"`git diff {commits[i - 1]}..HEAD`", prompts[i].split("later round")[1])

    def test_the_operators_extra_round_is_scoped_from_the_round_before(self):
        state = {"slug": "app", "idea": "a test app", "cost_usd": 0.0, "review_extra_rounds": 1}
        final = self.build({1: changes(serious(done_when="d")), 2: changes(serious("Fix 2", evidence=CHANGED, done_when="d"))}, rounds=2, state=state)
        self.assertEqual(self.llm.calls.count("review"), 3)
        self.assertEqual(final["review_commit"], self.reviewed_by(2))     # round 3 ended the review
        self.assertIn(f"`git diff {self.reviewed_by(2)}..HEAD`", self.prompts()[2].split("later round")[1])

    def resume_at_review(self, review, **state_changes):
        """What `factory another-round` does to a finished run: the saved state, at `review`, with the changes given, run again."""
        saved = json.loads(self.ctx_.state_path.read_text())
        saved.update(node="review", **state_changes)
        for key in ("outcome", "partial_reasons", "tag"):
            saved.pop(key, None)
        final, self.ctx_ = self.run_factory(tf.happy_script(review=review), state=saved)
        return final

    def test_the_operators_extra_round_after_the_cap_reads_what_the_cap_round_read_and_keeps_its_finding(self):
        same = serious("Still wrong", evidence=CHANGED, done_when="d")
        first = self.build({1: changes(serious(done_when="d")), 2: changes(same)}, rounds=2)
        self.assertEqual((first["review_rounds"], first["outcome"]), (2, "partial"))
        self.assertEqual(first["review_commit"], self.reviewed_by(1))   # the cap round recorded nothing: only round 1 sent work back
        final = self.resume_at_review(lambda ws, n: changes(copy.deepcopy(same)) if n == 1 else nothing(), review_extra_rounds=1)
        extra = self.prompts()[-1]
        self.assertIn(f"`git diff {self.reviewed_by(1)}..HEAD`", extra.split("later round")[1])    # what round 2 read, not an empty range
        self.assertIn("## [major] Still wrong", self.doc(3))
        self.assertNotIn("Outside this round's scope", self.doc(3))
        self.assertIn("review_rounds", final["bounds_hit"])
        self.assertEqual(final["outcome"], "partial")

    def test_with_one_round_the_operators_extra_round_is_a_full_one(self):
        first = self.build({1: changes(serious(done_when="d"))}, rounds=1)
        self.assertEqual(first["outcome"], "partial")
        self.assertNotIn("review_commit", first)
        old = serious("Old", evidence=UNCHANGED)
        final = self.resume_at_review(lambda ws, n: changes(copy.deepcopy(old)) if n == 1 else nothing(), review_extra_rounds=1)
        self.assertNotIn("later round", self.prompts()[-1])
        self.assertIn("## [major] Old", self.doc(2))
        self.assertEqual(final["review_rounds"], 2)

    def test_a_state_from_before_this_change_gets_the_whole_build_prompt_and_its_serious_findings_count(self):
        first = self.build({1: changes(serious(done_when="d")), 2: nothing()}, rounds=4)
        self.assertIn("review_commit", first)
        old = serious("Old", evidence=UNCHANGED, done_when="d")
        final = self.resume_at_review(lambda ws, n: changes(copy.deepcopy(old)) if n == 1 else nothing(), review_rounds=1, review_commit=None)
        self.assertEqual(final["node"], END)
        self.assertNotIn("later round", self.prompts()[0])
        self.assertIn("later round", self.prompts()[1])      # round 3 is scoped again: round 2 sent work back and recorded its commit
        self.assertNotIn("Outside this round's scope", self.doc(2))
        self.assertIn("## [major] Old", self.doc(2))
        self.assertTrue(any(n.endswith("-old.md") for n in self.issue_names()))

    def test_a_round_that_fails_is_repeated_over_the_same_range(self):
        real, failed = nodes.commit, []

        def flaky(ctx, message, *a, **k):
            if message.startswith("docs(factory): 1 issues from review round 2") and not failed:
                failed.append(message)
                raise NodeError("the commit failed")
            return real(ctx, message, *a, **k)

        with mock.patch.object(nodes, "commit", flaky):
            new = changes(serious("New", evidence=CHANGED, done_when="d"))
            state = self.build({1: changes(serious(done_when="d")), 2: new, 3: new}, rounds=4)
        self.assertEqual(len(failed), 1)
        ranges = [re.search(r"a later round.*?git diff ([0-9a-f]{40})\.\.HEAD", p, re.S) for p in self.prompts()]
        self.assertIsNone(ranges[0])
        self.assertEqual(ranges[1].group(1), ranges[2].group(1))      # the failed attempt recorded nothing: the same last round
        self.assertEqual(self.llm.calls.count("review"), 4)
        self.assertEqual(state["review_rounds"], 3)

    def test_a_run_with_a_small_budget_ends_as_the_budget_rules_say_the_guard_stops_it_before_the_hard_stop(self):
        llm = tf.FakeLLM(tf.happy_script(review=lambda ws, n: changes(serious(f"F{n}", evidence=f"tests/test_feature{n + 1}.py:3"))), cost=1.0)
        state, _ = self.run_factory(llm, max_review_rounds=4, total_budget_usd=12.0)
        self.assertEqual(state["node"], END, state.get("failure"))      # before the guard this ended FAILED for budget: now the review stops and the build ships partial
        self.assertIn("review_budget", state["bounds_hit"])
        self.assertLessEqual(state["cost_usd"], 12.0)
        self.assertLess(self.llm.calls.count("review"), 4)

    def test_the_default_and_the_cheap_profile_allow_four_rounds(self):
        self.assertEqual(load_config()["max_review_rounds"], 4)
        self.assertEqual(load_config("cheap")["max_review_rounds"], 4)

    def test_the_variant_one_review_round_still_means_one(self):
        state = self.build({1: changes(serious(done_when="d"))}, rounds=1)
        self.assertEqual(self.llm.calls.count("review"), 1)
        self.assertIn("review_rounds", state["bounds_hit"])
        self.assertIn("max_review_rounds = 1", (tf.ROOT / "bench/variants/one-review-round.toml").read_text())


class ExtraRoundAtTheCap(tf.Base):
    """The round at the cap that raises a new finding with a done-when gets one more round, once per run."""

    build, prompts, doc, issue_names, events = (Rounds.build, Rounds.prompts, Rounds.doc, Rounds.issue_names, Rounds.events)

    def new_finding(self, title="New fault", changed=3, **extra):
        return serious(title, evidence=f"tests/test_feature{changed}.py:3", done_when=f"{title} is gone", **extra)

    def extended(self, reviews, rounds=2, **kw):
        return self.build(reviews, rounds=rounds, **kw)

    def test_a_new_finding_with_a_done_when_in_the_last_round_adds_one_round_that_builds_and_reviews_the_fix(self):
        state = self.extended({1: changes(serious(done_when="d")), 2: changes(self.new_finding())})
        self.assertEqual(self.llm.calls.count("review"), 3)
        self.assertEqual(state["review_extra_rounds"], 1)
        self.assertEqual(state["cap_extension"]["round"], 2)
        self.assertEqual(state["cap_extension"]["findings"], ["New fault"])
        self.assertNotIn("review_rounds", state.get("bounds_hit", []))
        self.assertNotIn("cap_findings", state)
        self.assertEqual(self.statuses()["004-new-fault.md"], "done")
        self.assertEqual(state["outcome"], "complete")
        self.assertEqual([e for e in self.events() if e["kind"] == "extra_review_round"][0]["round"], 2)
        log = self.ctx_.log_dir / "run.log"
        self.assertTrue(log.exists())   # the console line is in the run's log: a missing log fails here, it does not pass
        self.assertIn("one more round is added", log.read_text())
        self.assertIn("A review round added at the cap", (self.ws / "docs/FACTORY-REPORT.md").read_text())
        self.assertIn("later round", self.prompts()[2])     # scoped as every round after the first

    def test_the_extra_round_that_finds_a_serious_finding_again_ends_at_the_cap_as_it_always_did(self):
        state = self.extended({1: changes(serious(done_when="d")), 2: changes(self.new_finding()), 3: changes(self.new_finding("Another fault", 4))})
        self.assertEqual(self.llm.calls.count("review"), 3)
        self.assertEqual(state["review_extra_rounds"], 1)
        self.assertIn("review_rounds", state["bounds_hit"])
        self.assertEqual(state["outcome"], "partial")
        self.assertEqual(state["cap_findings"], ["Another fault"])

    def test_a_finding_an_earlier_round_raised_is_the_cap_doing_its_job(self):
        for second in (changes(serious("Crash on empty input", evidence=CHANGED, done_when="other words")),    # the same title
                       changes(serious("Different title", evidence=CHANGED, done_when="d")),                    # the same done-when
                       changes(self.new_finding(reopens=NAME))):                                                # a reopened issue
            with self.subTest(second=second["findings"][0]["title"]):
                self.setUp()
                state = self.extended({1: changes(serious(done_when="d")), 2: second})
                self.assertEqual(self.llm.calls.count("review"), 2)
                self.assertNotIn("review_extra_rounds", state)
                self.assertIn("review_rounds", state["bounds_hit"])
                self.assertEqual(state["outcome"], "partial")

    def test_a_finding_without_a_done_when_gets_no_extension(self):
        state = self.extended({1: changes(serious(done_when="d")), 2: changes(serious("New fault", evidence=CHANGED))})
        self.assertEqual(self.llm.calls.count("review"), 2)
        self.assertNotIn("cap_extension", state)
        self.assertEqual(state["outcome"], "partial")

    def test_one_finding_without_a_done_when_beside_one_with_gets_none(self):
        state = self.extended({1: changes(serious(done_when="d")), 2: changes(self.new_finding(), serious("Other", evidence=CHANGED))})
        self.assertEqual(self.llm.calls.count("review"), 2)
        self.assertNotIn("cap_extension", state)

    def test_a_budget_that_does_not_cover_the_fixes_and_a_round_gets_no_extension(self):
        def short(ctx, state, estimate):
            return (0.1, 9.0) if state.get("review_rounds", 0) >= 1 else None
        with mock.patch.object(nodes, "budget_short", short):
            state = self.extended({1: changes(serious(done_when="d")), 2: changes(self.new_finding())})
        self.assertEqual(self.llm.calls.count("review"), 2)
        self.assertNotIn("cap_extension", state)
        self.assertEqual(state["outcome"], "partial")

    def test_the_extension_is_once_per_run_and_composes_with_the_operators_round(self):
        state = {"slug": "app", "idea": "a test app", "cost_usd": 0.0, "review_extra_rounds": 1}
        final = self.build({1: changes(serious(done_when="d")), 2: changes(self.new_finding("Two")), 3: changes(self.new_finding("Three", 4)),
                            4: changes(self.new_finding("Four", 5))}, rounds=2, state=state)
        self.assertEqual(final["review_extra_rounds"], 2)
        self.assertEqual(self.llm.calls.count("review"), 4)
        self.assertEqual(final["outcome"], "partial")

    def test_a_state_from_before_this_change_has_no_extension_and_the_cap_works_as_it_did(self):
        state = self.build({1: changes(serious(done_when="d")), 2: changes(serious("Same", evidence=CHANGED))}, rounds=2)   # a state with none of the new keys
        self.assertEqual(state["outcome"], "partial")
        self.assertNotIn("cap_extension", state)
        self.assertNotIn("review_extra_rounds", state)
        finding = self.new_finding()
        # the question the cap asks of a state that has no `cap_extension` (one written before the rule): yes for a new finding with a done-when, once
        self.assertTrue(nodes.cap_extends(self.ctx_, {}, [finding], [], 1, 0))
        self.assertFalse(nodes.cap_extends(self.ctx_, {"cap_extension": {"round": 2, "findings": []}}, [finding], [], 1, 0))
        self.assertFalse(nodes.cap_extends(self.ctx_, {}, [{**finding, "done_when": ""}], [], 1, 0))

    def test_a_round_that_fails_after_the_cap_decision_is_retried_as_the_round_at_the_cap(self):
        real, failed = nodes.commit, []

        def flaky(ctx, message, **kw):   # the round's issues are written; their commit fails once
            if message.startswith("docs(factory): 1 issues from review round 2") and not failed:
                failed.append(message)
                raise NodeError("git broke")
            return real(ctx, message, **kw)
        # the retried round's new session finds something that has no done-when: at the cap it gets no extension. Were the extension recorded before the
        # round's work, the retry would not be at the cap, would file it, and the run would go on with an extension nobody earned.
        with mock.patch.object(nodes, "commit", flaky):
            state = self.extended({1: changes(serious(done_when="d")), 2: changes(self.new_finding()), 3: changes(serious("Other fault", evidence=CHANGED))}, max_node_retries=2)
        self.assertEqual(len(failed), 1)
        self.assertNotIn("cap_extension", state)
        self.assertNotIn("review_extra_rounds", state)
        self.assertEqual(state["outcome"], "partial")
        self.assertIn("review_rounds", state["bounds_hit"])
        self.assertEqual(self.llm.calls.count("review"), 3)


class RoundsWithAStack(tf.StackedRunHelpers):
    """A build with a stack: a refactoring finding has its own citation rule, and the scope rule comes after it."""

    def refactor(self, title, evidence):
        return {"severity": "major", "title": title, "detail": "Behaviour does not change.", "evidence": evidence, "kind": "refactor", "done_when": "d"}

    def build(self, second):
        def review(ws, n):
            return copy.deepcopy({1: changes(serious(done_when="d")), 2: second}.get(n) or nothing())
        state, _ = self.run_stack_build(self.script(review=review), max_review_rounds=4)
        self.assertEqual(state["node"], END, state.get("failure"))
        return state

    def doc(self) -> str:
        return (self.ws / "docs/review-2.md").read_text()

    def test_a_refactoring_finding_that_cites_a_changed_file_is_filed_as_a_refactor_issue(self):
        self.build(changes(self.refactor("Split it", "tests/test_feature3.py:3: the rule is read in two places")))
        self.assertIn("\nkind: refactor\n", (self.ws / "issues/004-split-it.md").read_text())
        self.assertNotIn("downgraded", self.doc())

    def test_one_that_cites_an_unchanged_file_is_minor_with_the_one_note_of_the_scope(self):
        self.build(changes(self.refactor("Split it", "lint.cfg:1: `strict = true`; the rule is read in two places")))
        self.assertFalse(list(self.ws.glob("issues/004-*")))
        self.assertIn(f"## [minor] Split it {SCOPE_NOTE}", self.doc())
        self.assertEqual(self.doc().count("downgraded"), 1)

    def test_one_that_cites_no_place_at_all_has_the_note_of_its_own_rule_alone(self):
        self.build(changes(self.refactor("Split it", "the rule is read in two places")))
        self.assertIn("(downgraded: a refactoring finding must cite a path:line that exists in the repository)", self.doc())
        self.assertNotIn(SCOPE_NOTE, self.doc())
        self.assertEqual(self.doc().count("downgraded"), 1)
        self.assertNotIn("Outside this round's scope", self.doc())


class RoundsWithFrozenTests(tf.StackedRunHelpers):
    """The review's verdict on tests a later attempt changed is the orchestrator's finding: a later round does not hold it to the scope."""
    STACK_FILES = {**tf.StackedBase.STACK_FILES, "bin/ids.py": tf.FROZEN_IDS_PROGRAM}

    def implement(self, ws, n):
        if n == 1:
            tf.write(ws, "limit.txt", "10\n")
            tf.write(ws, "tests/test_one.py", tf.FrozenUnverified.DATA)
        elif n == 2:
            (ws / "limit.txt").unlink()
            tf.write(ws, "tests/test_one.py", tf.frozen_test("one"))
        else:
            tf.add_test(ws, f"more{n}")
        return {"done": True, "summary": f"did {n}"}

    def test_a_weakened_verdict_in_a_later_round_is_still_a_blocker(self):
        def review(ws, n):
            if n == 1:   # no verdict on the case: asked again is refused (no retries), so the orchestrator files its own major finding
                return {"verdict": "changes", "summary": "s", "findings": []}
            if n == 2:
                return {"verdict": "changes", "summary": "s", "findings": [], "frozen_verdicts": [
                    {"issue": "002-thing-2.md", "verdict": "weakened", "reason": "the data check went"}]}
            return nothing()
        self.cfg["quality"] = {"stacks": ["demo"], "red_check": False}
        state, _ = self.run_stack_build(self.script(implement=self.implement, review=review), stages=tf.frozen_stages(self.log), max_node_retries=0, max_review_rounds=4)
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertIn("later round", [p for n, p in self.llm.prompts if n == "review"][1])
        doc = (self.ws / "docs/review-2.md").read_text()
        self.assertIn("## [blocker] Earlier tests weakened by 002-thing-2\n", doc)
        self.assertNotIn("Outside this round's scope", doc)
        self.assertEqual(state["frozen_unverified"]["002-thing-2.md"]["verdict"], "weakened")


class RoundsAfterAnAmendment(pa.AmendBase):
    """review -> amend -> holdout -> implement -> review: the round after an amendment reads what changed since the round that sent the run to
    `amend`, and its scope rule meets the findings of E1 to E4."""

    def reviewed_by(self, rnd: int) -> str:
        docs = gitops.git(self.ws, "log", "--format=%H", "--grep", f"^docs(factory): review round {rnd}$")
        return gitops.git(self.ws, "rev-parse", f"{docs.split()[0]}^")

    def later(self) -> str:
        return self.prompts("review")[1].split("later round")[1]

    def review_with(self, second):
        base = pa.confirm()
        def review(ws, n):
            out = base(ws, n)
            return {**out, **second} if n == 2 and second else out
        return review

    def test_the_round_that_confirmed_the_conflict_records_its_commit_and_the_next_round_reads_the_range_from_it(self):
        state, _ = self.build()
        self.assertEqual(state["review_commit"], self.reviewed_by(1))
        self.assertIn(f"`git diff {self.reviewed_by(1)}..HEAD`", self.later())

    def test_the_amended_prd_is_a_changed_file_a_finding_may_cite_and_the_papers_are_not(self):
        cited = {"verdict": "changes", "summary": "s", "findings": [
            {"severity": "major", "title": "Prd case", "detail": "d", "evidence": "docs/PRD.md:9", "done_when": "d"},
            {"severity": "major", "title": "Paper case", "detail": "d", "evidence": f"issues/{pa.FIRST}:1", "done_when": "d"}]}
        self.build(self.script(review=self.review_with(cited)))
        doc = (self.ws / "docs/review-2.md").read_text()
        self.assertIn("## [major] Prd case", doc)
        self.assertIn("## [minor] Paper case (downgraded: outside this round's scope)", doc)

    def test_an_amendment_that_is_given_up_still_records_the_commit(self):
        def bad(ws, n):
            tf.write(ws, "README.md", "x\n")
            return pa.fix()(ws, n)
        state, _ = self.build(self.script(amend=bad))
        self.assertEqual(state["review_commit"], self.reviewed_by(1))
        self.assertIn("later round", self.prompts("review")[1])

    def test_an_amendment_refused_for_budget_with_a_finding_to_fix_goes_to_implement_and_records_it(self):
        review = pa.confirm(extra=lambda n: {"verdict": "changes", "findings": [
            {"severity": "major", "title": "Crash on empty input", "detail": "d", "evidence": "ran it", "done_when": "d"}]} if n == 1 else {})
        state, _ = self.build(tf.FakeLLM(self.script(review=review), cost=0.05), total_budget_usd=0.8)
        self.assertIn("prd_amendment_budget", state["bounds_hit"])
        self.assertNotIn("amend", self.llm.calls)
        self.assertEqual(state["review_commit"], self.reviewed_by(1))

    def test_what_the_orchestrator_makes_itself_is_not_held_to_the_scope_after_an_amendment(self):
        self.cfg["use_holdouts"] = True
        second = {"verdict": "changes", "summary": "s", "findings": [], "followups": [{"issue": pa.FIRST, "closed": False, "evidence": "ran it"}]}
        script = self.script(holdout=tf.writes([tf.scen("US-1.1", False)]), review=self.review_with(second))
        self.build(script)
        doc = (self.ws / "docs/review-2.md").read_text()
        self.assertNotIn("Outside this round's scope", doc)
        self.assertIn("Holdout scenario US-1.1 fails", doc)
        self.assertTrue(any(l.startswith("## [major] ") for l in doc.splitlines()))

    def test_a_refuted_conflict_finding_is_not_held_to_the_scope(self):
        def review(ws, n):
            out = {"verdict": "ship", "summary": "s", "findings": []}
            if n == 1:
                out["conflict_verdicts"] = [{"issue": pa.FIRST, "confirmed": False, "reason": "it can be done", "evidence": "docs/PRD.md:9"}]
            return out
        self.build(self.script(review=review), max_review_rounds=4)
        self.assertIn("## [major] Spec conflict refuted", (self.ws / "docs/review-1.md").read_text())
        self.assertIn("later round", self.prompts("review")[1])


class BudgetGuard(tf.Base):
    """A run that runs out of its total budget is FAILED and ships nothing: a review that would send work back to be built, or an amendment,
    first asks whether what is left covers what the work to come would cost (estimated from what this run has paid); if not it ends the review
    as it ends at its round cap, and the build ships partial."""

    def state(self, **sessions):
        """A state with the dearest session of each node given (`implement=0.5`)."""
        return {"sessions": [{"node": n, "cost_usd": c} for n, c in sessions.items()], "cost_usd": 0.0}

    def run_costing(self, cost, total, rounds=4, **extra):
        reviews = {1: changes(serious(done_when="d"))}
        llm = tf.FakeLLM(tf.happy_script(review=lambda ws, n: copy.deepcopy(reviews.get(n) or nothing())), cost=cost)
        nb = {k: v for k, v in self.cfg["node_budget_usd"].items()}
        nb.update({k: cost for k in nb})
        state, ctx = self.run_factory(llm, max_review_rounds=rounds, total_budget_usd=total, node_budget_usd=nb, **extra)
        self.ctx_ = ctx
        return state

    # ------------------------------------------------------------------ the estimator

    def test_a_session_is_estimated_at_the_dearest_of_its_node_so_far_times_the_margin_and_never_above_the_cap(self):
        ctx = self.ctx()
        self.cfg["node_budget_usd"] = {"default": 3.0, "implement": 4.0, "review": 4.0, "ship": 1.0}
        st = {"sessions": [{"node": "implement", "cost_usd": 0.1}, {"node": "implement", "cost_usd": 0.4}, {"node": "review", "cost_usd": 3.5}]}
        self.assertAlmostEqual(nodes.session_estimate(ctx, st, "implement"), 0.4 * nodes.BUDGET_MARGIN)
        self.assertEqual(nodes.session_estimate(ctx, st, "review"), 4.0)            # 3.5 x 1.5 is above the cap: the cap
        self.assertEqual(nodes.session_estimate(ctx, {}, "implement"), 4.0)         # never run, and nothing like it: the cap

    def test_a_node_not_run_yet_is_estimated_like_a_node_it_resembles(self):
        ctx = self.ctx()
        self.cfg["node_budget_usd"] = {"default": 3.0, "ship": 1.0}
        self.assertAlmostEqual(nodes.session_estimate(ctx, self.state(prd=0.2), "amend"), 0.2 * nodes.BUDGET_MARGIN)
        self.assertAlmostEqual(nodes.session_estimate(ctx, self.state(decide=0.04), "ship"), 0.04 * nodes.BUDGET_MARGIN)

    def test_a_state_without_session_records_is_read_from_the_cost_of_the_node(self):
        ctx = self.ctx()
        self.cfg["node_budget_usd"] = {"default": 3.0}
        st = {"cost_by_node": {"implement": 0.6}}                       # all the node ever cost: at least its dearest session
        self.assertAlmostEqual(nodes.session_estimate(ctx, st, "implement"), 0.6 * nodes.BUDGET_MARGIN)
        for junk in ({"sessions": "x"}, {"sessions": [None, 5, {"node": "implement", "cost_usd": "a"}, {"node": "implement", "cost_usd": float("nan")}]}):
            self.assertEqual(nodes.session_estimate(ctx, junk, "implement"), 3.0)

    def test_the_work_to_come_on_the_cheap_profile_of_four_dollars(self):
        """A run that has spent $1.20 with an implement session of $0.30 at the dearest, a review of $0.15, a decide of $0.05 and a prd of $0.10:
        two issues to build, one round and ship cost 2 x 0.45 + 0.225 + 0.10 = $1.225 (ship is priced at 0.075 but a session needs $0.10 to start, `MIN_LEFT`), and $2.80 are left."""
        ctx = self.ctx()
        self.cfg.update(total_budget_usd=4.0, node_budget_usd={"default": 3.0, "implement": 4.0, "review": 4.0, "ship": 1.0}, use_holdouts=False)
        st = {**self.state(implement=0.3, review=0.15, decide=0.05, prd=0.10), "cost_usd": 1.2}
        self.assertAlmostEqual(nodes.work_estimate(ctx, st, issues=2), 1.225)
        self.assertIsNone(nodes.budget_short(ctx, st, 1.2))
        self.assertEqual(nodes.budget_short(ctx, {**st, "cost_usd": 3.0}, 1.2), (1.0, 1.2))

    # what real builds on the cheap profile ($4 total) cost: (name, planned implement sessions, review of round 1, fix issues round 1 filed, spent at its end)
    REAL = (("kotlin", (1.407, 0.195, 0.163), 0.139, 1, 2.07), ("python-a", (0.771, 0.138, 0.010), 0.086, 3, 2.0),
            ("go-a", (0.411, 0.019, 0.034), 0.116, 8, 2.0), ("python-b", (0.256, 0.067, 0.032), 0.091, 2, 2.0),
            ("go-b", (0.174, 0.265, 0.091), 0.169, 4, 2.0))

    def real_state(self, planned, review, spent):
        sessions = [{"node": "implement", "cost_usd": c} for c in planned] + [{"node": "review", "cost_usd": review}, {"node": "decide", "cost_usd": 0.03}]
        return {"sessions": sessions, "cost_usd": spent}

    def test_the_guard_lets_round_one_of_each_real_build_send_its_fixes_back(self):
        ctx = self.ctx()
        self.cfg.update(total_budget_usd=4.0, node_budget_usd={"default": 3.0, "implement": 4.0, "review": 4.0, "ship": 1.0}, use_holdouts=False)
        for name, planned, review, fixes, spent in self.REAL:
            with self.subTest(build=name):
                st = self.real_state(planned, review, spent)
                estimate = nodes.work_estimate(ctx, st, fixes=fixes)
                self.assertIsNone(nodes.budget_short(ctx, st, estimate), (name, estimate))
                self.assertLess(estimate, 1.5)       # the work cost cents to a few tenths of a dollar, and two dollars were left

    def test_the_dearest_session_would_have_stopped_the_kotlin_build_and_the_median_does_not(self):
        ctx = self.ctx()
        self.cfg.update(total_budget_usd=4.0, node_budget_usd={"default": 3.0, "implement": 4.0, "review": 4.0, "ship": 1.0}, use_holdouts=False)
        st = self.real_state((1.407, 0.195, 0.163), 0.139, 2.07)
        self.assertAlmostEqual(nodes.work_estimate(ctx, st, issues=1), 1.407 * 1.5 + 0.139 * 1.5 + nodes.MIN_LEFT)   # a planned issue: the dearest; ship ($0.045) is kept at the floor of a session
        self.assertAlmostEqual(nodes.work_estimate(ctx, st, fixes=1), 0.195 * 1.5 + 0.139 * 1.5 + nodes.MIN_LEFT)     # a fix: the median
        self.assertIsNone(nodes.budget_short(ctx, st, nodes.work_estimate(ctx, st, fixes=1)))

    def test_the_guard_rightly_stops_when_little_is_left(self):
        ctx = self.ctx()
        self.cfg.update(total_budget_usd=4.0, node_budget_usd={"default": 3.0, "implement": 4.0, "review": 4.0, "ship": 1.0}, use_holdouts=False)
        st = self.real_state((1.407, 0.195, 0.163), 0.139, 3.7)       # $0.30 left: a fix, a round and ship are estimated at $0.60 (ship at the $0.10 floor)
        self.assertEqual(nodes.budget_short(ctx, st, nodes.work_estimate(ctx, st, fixes=1)), (0.3, 0.6))

    def test_the_kind_of_each_issue_to_come_is_what_the_orchestrator_knows(self):
        ctx = self.ctx()
        a, b, c = {"severity": "major"}, {"severity": "major"}, {"severity": "major"}
        self.assertEqual(nodes.issues_by_kind(ctx, {}, [a, b, c], [(a, "001-x.md")], ["x"], []), (2, 2))   # a refuted conflict and a frozen refile are planned; two findings are fixes

    def test_an_amendment_adds_the_amend_session_twice_for_its_judge_the_issues_it_files_and_the_rewrite_of_the_scenarios_when_there_is_a_store(self):
        ctx = self.ctx()
        self.cfg.update(total_budget_usd=4.0, node_budget_usd={"default": 3.0, "implement": 4.0, "review": 4.0, "ship": 1.0}, use_holdouts=False)
        st = self.state(implement=0.3, review=0.15, decide=0.05, prd=0.10, amend=0.2)
        plain = nodes.work_estimate(ctx, st, issues=0, amendments=1)
        self.assertAlmostEqual(plain, 2 * 0.3 + 0.45 + 0.225 + 0.10)   # amend x2, one issue, the extra round, ship (at the floor of a session, 0.075 priced)
        self.cfg["use_holdouts"] = True
        ctx = types.SimpleNamespace(cfg=self.cfg, holdout_store=Path(self.tmp.name) / "store")
        self.assertGreater(nodes.work_estimate(ctx, {**st, "sessions": st["sessions"] + [{"node": "holdout", "cost_usd": 0.1}]}, issues=0, amendments=1), plain)

    # ------------------------------------------------------------------ the guard in a run

    def test_a_review_that_cannot_pay_for_another_round_ends_the_review_and_the_build_ships_partial_not_failed(self):
        state = self.run_costing(0.5, 5.5)
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(self.llm.calls.count("review"), 1)
        self.assertIn("review_budget", state["bounds_hit"])
        self.assertEqual(state["outcome"], "partial")
        self.assertTrue(any(r.startswith("the review stopped for budget") for r in state["partial_reasons"]), state["partial_reasons"])
        self.assertEqual(set(state["review_budget"]), {"round", "left", "estimated"})
        self.assertGreater(state["review_budget"]["estimated"], state["review_budget"]["left"])
        self.assertEqual(sorted(self.statuses()), ["001-thing-1.md", "002-thing-2.md"])        # nothing was filed: as when the review ends at its cap
        self.assertIn("## [major] Crash on empty input", (self.ws / "docs/review-1.md").read_text())
        report = (self.ws / "docs/FACTORY-REPORT.md").read_text()
        self.assertIn("## The review stopped for budget", report)
        self.assertIn("estimated", report.split("## The review stopped for budget")[1])

    def test_the_stop_is_a_partial_reason_with_its_own_bench_code(self):
        from factory import bench
        state = self.run_costing(0.5, 5.5)
        self.assertEqual(bench.partial_codes(state), ["unfixed_findings", "review_budget"])

    def test_a_budget_that_covers_the_work_is_not_stopped_and_the_build_is_what_it_was(self):
        state = self.run_costing(0.5, 25.0)
        self.assertEqual((state["node"], state["outcome"]), (END, "complete"))
        self.assertNotIn("review_budget", state.get("bounds_hit", []))
        self.assertEqual(self.llm.calls.count("review"), 2)

    def test_the_hard_stop_stays_a_hard_stop(self):
        state, _ = self.run_factory(tf.happy_script(), state={"slug": "app", "idea": "x", "cost_usd": 24.95}, total_budget_usd=25.0)
        self.assertEqual(state["node"], FAILED)
        self.assertIn("budget", state["failure"])

    def test_the_stop_ends_a_later_round_too(self):
        reviews = {1: changes(serious(done_when="d")), 2: changes(serious("Fix 2", evidence=CHANGED, done_when="d"))}
        llm = tf.FakeLLM(tf.happy_script(review=lambda ws, n: copy.deepcopy(reviews.get(n) or nothing())), cost=0.5)
        nb = {k: 0.5 for k in self.cfg["node_budget_usd"]}
        state, _ = self.run_factory(llm, max_review_rounds=4, total_budget_usd=6.5, node_budget_usd=nb)
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(self.llm.calls.count("review"), 2)
        self.assertIn("review_budget", state["bounds_hit"])
        self.assertEqual(state["review_budget"]["round"], 2)

    def test_a_later_round_clears_the_stop_of_an_earlier_one(self):
        self.run_costing(0.5, 5.5)
        saved = json.loads(self.ctx_.state_path.read_text())
        self.assertIn("review_budget", saved["bounds_hit"])
        saved.update(node="review", total_extra=0)
        for key in ("outcome", "partial_reasons", "tag"):
            saved.pop(key, None)
        self.cfg["total_budget_usd"] = 50.0
        final, _ = self.run_factory(tf.happy_script(review=lambda ws, n: nothing()), state=saved)
        self.assertNotIn("review_budget", final.get("bounds_hit", []))
        self.assertNotIn("review_budget", final)


class BudgetAfterAnAmendment(pa.AmendBase):
    """Whatever the total, a run with an amendment is partial at worst, never FAILED for the budget the repair takes."""

    def test_no_total_budget_fails_the_run_after_an_amendment_that_the_run_could_have_gone_without(self):
        for total in (10.0, 10.5, 11.0, 11.5, 12.0, 13.0, 14.0, 20.0):   # below ten even the run without an amendment cannot pay for its own sessions
            with self.subTest(total=total):
                self.setUp()
                llm = tf.FakeLLM(self.script(), cost=1.0)
                nb = {k: 1.0 for k in self.cfg["node_budget_usd"]}
                state, _ = self.build(llm, total_budget_usd=total, node_budget_usd=nb)
                self.assertEqual(state["node"], END, (total, state.get("failure")))

    def test_a_round_that_confirms_a_conflict_and_files_fixes_counts_the_amendment_it_is_about_to_make(self):
        """The conflict confirmed in this round exists only in the round's own verdicts until its commit returns: the guard must read them."""
        fixes = [{"severity": "major", "title": f"Fix {i}", "detail": "d", "evidence": "e", "done_when": "d"} for i in range(3)]
        review = pa.confirm(extra=lambda n: {"findings": copy.deepcopy(fixes), "verdict": "changes"} if n == 1 else {})
        failed, tried = [], 0
        for total in [x / 2 for x in range(20, 44)]:
            base = None
            for amendments in (0, 2):
                self.setUp()
                llm = tf.FakeLLM(self.script(review=review), cost=1.0)
                nb = {k: 1.0 for k in self.cfg["node_budget_usd"]}
                state, _ = self.build(llm, total_budget_usd=total, node_budget_usd=nb, max_prd_amendments=amendments)
                if amendments == 0:
                    base = state["node"]
                elif base == END:        # the run could have ended without the repair: it may not be lost to pay for it
                    tried += 1
                    if state["node"] != END:
                        failed.append((total, state.get("failure")))
        self.assertGreater(tried, 5)
        self.assertEqual(failed, [])

    def test_the_amend_stop_reads_the_conflicts_of_the_round_it_is_given(self):
        ctx = self.ctx()
        self.cfg.update(total_budget_usd=4.0, node_budget_usd={"default": 3.0, "implement": 4.0, "review": 4.0, "ship": 1.0}, use_holdouts=False, max_prd_amendments=2, budget_stop="whole")   # the all-or-nothing stop prices every conflict's issue; `first` prices one
        st = {"sessions": [{"node": n, "cost_usd": c} for n, c in dict(implement=0.3, review=0.15, decide=0.05, prd=0.1).items()], "cost_usd": 3.2}
        seen = {**st, "conflicts": {"001-a.md": {"verdict": "confirmed"}, "002-b.md": {"verdict": "confirmed"}}}
        with mock.patch.object(nodes, "head_issue_text", lambda c, n: "x"):
            self.assertEqual(nodes.amend_stop(ctx, st), "prd_amendment_budget")     # one repair is assumed when none is known
            two = nodes.work_estimate(ctx, st, amendments=2)
            self.assertGreater(two, nodes.work_estimate(ctx, st, amendments=1))
            self.assertEqual(nodes.amend_stop(ctx, {**st, "cost_usd": 4.0 - two + 0.01}, seen), "prd_amendment_budget")
            self.assertEqual(nodes.amend_stop(ctx, {**st, "cost_usd": 4.0 - two - 0.01}, seen), "")

    def test_the_amend_stop_under_first_prices_one_unit_whatever_the_number_of_conflicts(self):
        ctx = self.ctx()
        self.cfg.update(total_budget_usd=4.0, node_budget_usd={"default": 3.0, "implement": 4.0, "review": 4.0, "ship": 1.0}, use_holdouts=False, max_prd_amendments=2, budget_stop="first")
        st = {"sessions": [{"node": n, "cost_usd": c} for n, c in dict(implement=0.3, review=0.15, decide=0.05, prd=0.1).items()], "cost_usd": 3.2}
        seen = {**st, "conflicts": {"001-a.md": {"verdict": "confirmed"}, "002-b.md": {"verdict": "confirmed"}}}
        with mock.patch.object(nodes, "head_issue_text", lambda c, n: "x"):
            two = nodes.work_estimate(ctx, st, amendments=2)
            self.assertEqual(nodes.amend_stop(ctx, {**st, "cost_usd": 4.0 - two + 0.01}, seen), "")   # the whole of the repair is short, its first unit is not
            one = nodes.work_estimate(ctx, st, amendments=1)
            self.assertEqual(nodes.amend_stop(ctx, {**st, "cost_usd": 4.0 - one + 0.01}, seen), "prd_amendment_budget")

    def test_an_open_planned_issue_is_estimated_as_planned_and_one_a_review_filed_as_a_fix(self):
        texts = {"001-a.md": "---\nid: 001\nstatus: open\nsource: planner\n---\n# a\n", "002-b.md": "---\nid: 002\nstatus: open\nsource: review round 1 (major)\n---\n# b\n"}
        with mock.patch.object(nodes, "head_issue_text", lambda c, n: texts[n]):
            self.assertEqual(nodes.issues_by_kind(self.ctx(), {}, [], [], [], ["001-a.md", "002-b.md"]), (1, 1))

    def test_the_amend_stop_is_the_estimate_not_a_reserve_made_of_caps(self):
        ctx = self.ctx()
        self.cfg.update(total_budget_usd=4.0, node_budget_usd={"default": 3.0, "implement": 4.0, "review": 4.0, "ship": 1.0}, use_holdouts=False)
        st = {"sessions": [{"node": n, "cost_usd": c} for n, c in dict(implement=0.3, review=0.15, decide=0.05, prd=0.1).items()], "cost_usd": 1.2}
        self.assertEqual(nodes.amend_stop(ctx, st), "")                  # $2.80 left, about $1.00 needed: a reserve of caps (3 + 4) would have refused it
        self.assertEqual(nodes.amend_stop(ctx, {**st, "cost_usd": 3.6}), "prd_amendment_budget")


class FrozenRefileSameRound(tf.StackedRunHelpers):
    """An issue that claims a conflict about earlier tests, confirmed by round 1, is filed again by round 1 itself, not by the round after it."""
    STACK_FILES = {**tf.StackedBase.STACK_FILES, "bin/ids.py": tf.FROZEN_IDS_PROGRAM}

    def implement(self, ws, n):
        if n == 1:
            tf.write(ws, "tests/test_one.py", tf.frozen_test("one"))
        elif n == 2:
            (ws / "tests/test_one.py").unlink()
            tf.write(ws, "tests/test_new.py", tf.frozen_test("new"))
        elif n == 3:
            return {"done": False, "summary": "cannot", "conflict": {"explanation": "the new criterion contradicts test_one", "criterion": "", "evidence": "tests/test_one.py"}}
        else:
            (ws / "tests/test_one.py").unlink()
            tf.write(ws, "tests/test_new.py", tf.frozen_test("new"))
        return {"done": True, "summary": f"did {n}"}

    def test_the_issue_is_filed_again_in_the_commit_of_the_round_that_confirmed_the_conflict(self):
        def review(ws, n):
            out = {"verdict": "ship", "summary": "ok", "findings": []}
            if n == 1:
                out["conflict_verdicts"] = [{"issue": "002-thing-2.md", "confirmed": True, "reason": "the criterion needs the old test to go", "evidence": "docs/PRD.md"}]
            return out
        state, _ = self.run_stack_build(self.script(implement=self.implement, review=review), stages=tf.frozen_stages(self.log),
                                        quality={"stacks": ["demo"], "red_check": False}, max_prd_amendments=0)
        self.assertEqual(state["node"], END, state.get("failure"))
        subjects = gitops.git(self.ws, "log", "--format=%s").splitlines()
        self.assertIn("docs(factory): 0 issues from review round 1, 1 filed again after a confirmed spec conflict", subjects)
        self.assertIn("filed again with `revises: [001]`", (self.ws / "docs/review-1.md").read_text())


class PathsSince(tf.Base):
    """`gitops.paths_since`: the files a range changed, read from git, whatever the history looks like."""

    def repo(self):
        for args in (("init", "-q"), ("config", "user.name", "t"), ("config", "user.email", "t@t")):
            gitops.git(self.ws, *args)
        tf.write(self.ws, "a.py", "1\n")
        tf.write(self.ws, "b.py", "1\n")
        tf.write(self.ws, "keep.py", "1\n")
        tf.commit_all(self.ws, "one")
        return gitops.head(self.ws)

    def test_renamed_and_deleted_files_are_listed_by_both_their_names(self):
        base = self.repo()
        (self.ws / "a.py").rename(self.ws / "c.py")
        (self.ws / "b.py").unlink()
        tf.write(self.ws, "new/d.py", "x\n")
        tf.commit_all(self.ws, "two")
        self.assertEqual(sorted(gitops.paths_since(self.ws, base, gitops.head(self.ws))), ["a.py", "b.py", "c.py", "new/d.py"])

    def test_the_same_commit_is_an_empty_range_and_a_stranger_is_none(self):
        base = self.repo()
        self.assertEqual(gitops.paths_since(self.ws, base, base), [])
        for bad in ("", "x", "0" * 40, base[:12], f"{base}^{{tree}}", "--all", 7, None):
            self.assertIsNone(gitops.paths_since(self.ws, bad, base), bad)

    def test_a_path_with_odd_characters_is_read_exactly(self):
        base = self.repo()
        tf.write(self.ws, "sp ace/é\"q.py", "x\n")
        tf.commit_all(self.ws, "two")
        self.assertEqual(gitops.paths_since(self.ws, base, gitops.head(self.ws)), ["sp ace/é\"q.py"])


if __name__ == "__main__":
    unittest.main()


class BlockersOfAChangeRun(ts.ShipBase):
    """A change run's review is of the change from round 1: a blocker that cites only the owner's untouched code is held to scope like a major, noticed for the
    owner and filing no issue. A build keeps the rule that a cited blocker is never set aside (`Rounds`)."""
    extras = ()

    def review(self, finding):
        return lambda ws, n: {"verdict": "changes", "summary": "s", "findings": [copy.deepcopy(finding)] if n == 1 else []}

    def blocker(self, evidence):
        return {"severity": "blocker", "title": "Old code loses data", "detail": "d", "evidence": evidence, "done_when": "d"}

    def test_a_blocker_that_cites_only_the_owners_unchanged_file_files_no_issue_and_is_noticed_in_the_report(self):
        self.assertEqual(self.go(review=self.review(self.blocker("tests/test_app.py:3: assert True"))), 0, self.out + self.err)
        st = self.state()
        self.assertEqual(st["outcome"], "complete", st.get("partial_reasons"))
        self.assertEqual(self.llm.calls.count("implement"), 1)             # no issue was made of it
        self.assertEqual(st["review_out_of_scope"]["1"][0]["severity"], "blocker")
        report = tc.sh(self.cws(), "show", "HEAD:docs/FACTORY-REPORT.md")
        self.assertIn("## Noticed outside the change", report)
        self.assertIn("Old code loses data", report)
        self.assertNotIn("Findings outside a later round's scope", report)
        self.assertIn("downgraded: outside this round's scope", (self.cws() / "docs/review-1.md").read_text())

    def test_a_blocker_that_cites_a_file_the_change_touched_is_an_issue(self):
        self.go(review=self.review(self.blocker("app.py:2: bye returns nothing")))
        self.assertEqual(self.llm.calls.count("implement"), 2)
        self.assertNotIn("review_out_of_scope", self.state())

    def test_a_blocker_that_names_a_failing_hidden_check_is_never_held(self):
        wrong = tc.scenario("US-1.2", "python3 -c \"from app import bye; print(bye('b'))\"", {"exit_code": 0, "stdout_contains": ["nope"]})
        f = {**self.blocker("ran it"), "holdout_ids": ["US-1.2"]}
        self.go(review=self.review(f), holdout=tc.writer(tc.NEW_BYE, wrong))
        self.assertNotIn("review_out_of_scope", self.state())

    def test_the_rule_of_a_build_is_the_one_that_was_built(self):
        import inspect
        self.assertIn("blockers_anywhere", inspect.signature(nodes.hold_to_scope).parameters)
        self.assertTrue(inspect.signature(nodes.hold_to_scope).parameters["blockers_anywhere"].default)


class EstimateOfAChangeRun(tf.Base):
    """A change run's ship has no session (`change.ship`), so what is left must not be asked to pay for one."""

    def test_a_change_runs_estimate_has_no_ship_session_and_a_builds_has(self):
        ctx = self.ctx()
        state = {"sessions": [{"node": "review", "cost_usd": 0.5}, {"node": "decide", "cost_usd": 0.4}], "cost_usd": 1.0}
        build = nodes.work_estimate(ctx, state, issues=1, fixes=1)
        change = nodes.work_estimate(ctx, {**state, "change": {"kind": "B"}}, issues=1, fixes=1)
        self.assertAlmostEqual(build - change, nodes.session_estimate(ctx, state, "ship"))
        self.assertGreater(nodes.session_estimate(ctx, state, "ship"), 0)
        self.assertAlmostEqual(nodes.work_estimate(ctx, {**state, "change": {"kind": "B"}}), nodes.session_estimate(ctx, state, "review"))


def storied(fail_after_fix=22, always_failing=2):
    """39 hidden scenarios of three stories: 15 pass; `fail_after_fix` fail until the file `fixed.txt` exists; `always_failing` fail whatever is done."""
    out = []
    ids = [f"US-{story}.{n}" for story in (1, 2, 3) for n in range(1, 14)]
    for i, sid in enumerate(ids):
        if i < 15:
            cmd = "true"
        elif i < 15 + fail_after_fix:
            cmd = "test -e fixed.txt"
        else:
            cmd = "false"
        out.append({"id": sid, "title": f"criterion {sid}", "cmd": cmd, "expect": {"exit_code": 0}})
    return out


class ManyFailingScenarios(tf.Base):
    """More hidden scenarios failing in one round than a small bound are not filed one by one: one fix issue for each story, all their ids in it, and one
    paragraph that says they fail together. If the groups do not fit the budget either, one issue for all. The next round is handled as always."""

    def run_it(self, total=3.0, rounds=3, always_failing=2, arbiter=None, **cfg):
        def implement(ws, n):
            tf.add_test(ws, f"feature{n}")
            if n >= 3:
                tf.write(ws, "fixed.txt", "x\n")
            return {"done": True, "summary": f"did {n}"}
        script = tf.happy_script(holdout=tf.writes(storied(always_failing=always_failing)), implement=implement,
                                 **({"holdout_arbiter": arbiter} if arbiter else {}))
        nb = {k: 0.1 for k in self.cfg["node_budget_usd"]}
        self.llm = tf.FakeLLM(script, cost=0.1)
        state, self.ctx_ = self.run_factory(self.llm, max_review_rounds=rounds, total_budget_usd=total, node_budget_usd=nb, use_holdouts=True,
                                            **{"leftover_check": False, **cfg})   # fixed.txt is a marker only the hidden scenarios read, no file of a build: no extra session for it
        return state

    def names(self, word):
        return sorted(p.name for p, _ in tf.list_issues(self.ws) if word in p.name)

    def test_a_round_with_many_failing_scenarios_files_one_issue_for_each_story_and_goes_on(self):
        state = self.run_it()
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertNotIn("review_budget", state.get("bounds_hit", []))
        groups = self.names("fail-together")
        self.assertEqual(len(groups), 2, groups)                      # stories 2 and 3 fail; story 1 passes
        text = (self.ws / "issues" / groups[0]).read_text()
        self.assertIn("fail together, so look for one cause they share", text)
        self.assertIn("run them against the program", text)
        self.assertIn("US-2.3: criterion US-2.3", text)
        self.assertNotIn("US-3.", text)
        self.assertEqual([n for n in self.names("holdout-scenario-us-") if "003" <= n[:3] <= "004"], [])     # none was filed one by one in round 1
        self.assertIn("fail together", (self.ws / "docs/review-1.md").read_text())

    def test_the_next_round_files_what_still_fails_one_by_one_and_arbitrates_it_after_a_fix(self):
        state = self.run_it()
        singles = self.names("holdout-scenario-us-")
        self.assertEqual(len(singles), 2, singles)
        self.assertEqual(sorted(e["id"] for e in state["holdout"]["arbitrated"]), ["US-3.12", "US-3.13"])
        self.assertTrue(all(e["after_fix"] for e in state["holdout"]["arbitrated"]))

    def test_when_the_groups_do_not_fit_the_budget_there_is_one_issue_for_all(self):
        state = self.run_it(total=1.3)
        one = self.names("fail-together")
        self.assertEqual(len(one), 1, one)
        text = (self.ws / "issues" / one[0]).read_text()
        for sid in ("US-2.3", "US-3.5"):
            self.assertIn(sid, text)
        self.assertEqual(state["node"], END, state.get("failure"))

    def test_five_failing_scenarios_are_filed_one_by_one_as_ever(self):
        def implement(ws, n):
            tf.add_test(ws, f"feature{n}")
            return {"done": True, "summary": "did"}
        script = tf.happy_script(holdout=tf.writes([{"id": f"US-1.{i}", "title": "t", "cmd": "false", "expect": {"exit_code": 0}} for i in range(1, 6)]), implement=implement)
        self.llm = tf.FakeLLM(script)
        self.run_factory(self.llm, max_review_rounds=2, use_holdouts=True)
        self.assertEqual(self.names("fail-together"), [])
        self.assertEqual(len(self.names("holdout-scenario-us-1-")), 5)

    def test_the_arbiter_cap_is_said_in_the_report_with_the_ids_it_left_out(self):
        many = [{"id": f"US-4.{i}", "title": "t", "cmd": "false", "expect": {"exit_code": 0}} for i in range(1, 8)]
        def implement(ws, n):
            tf.add_test(ws, f"feature{n}")
            return {"done": True, "summary": "did"}
        script = tf.happy_script(holdout=tf.writes(many), implement=implement)
        self.llm = tf.FakeLLM(script)
        state, _ = self.run_factory(self.llm, max_review_rounds=3, use_holdouts=True)
        report = (self.ws / "docs/FACTORY-REPORT.md").read_text()
        self.assertIn("not arbitrated because the cap", report)
        left = state["holdout"].get("arbiter_capped")
        self.assertEqual(len(left), 2)
        for sid in left:
            self.assertIn(sid, report)


class StragglersRefiled(tf.Base):
    """The review that would ship looks once more at the issues the outcome would count as blocked: the facts of a real run (an issue given up on, one
    that reported itself not done for the first, a fix a round later) end complete when a round and the money are left, and partial as ever when not."""

    PRD = "# PRD\n\n## Stories\n\n- US-1.1: the first thing works\n- US-1.2: the second thing works\n- US-1.3: the third thing works\n"

    def script(self):
        def issues(ws, n):
            tf.write(ws, "issues/001-thing-1.md", "---\nid: 001\ntitle: thing 1\nstatus: open\ncovers: [US-1.1]\nrevises: [base]\n---\n# thing 1\n\n## Acceptance criteria\n\n- [ ] US-1.1 works\n")
            tf.write(ws, "issues/002-thing-2.md", "---\nid: 002\ntitle: thing 2\nstatus: open\ncovers: [US-1.2, US-1.3]\n---\n# thing 2\n\n## Acceptance criteria\n\n- [ ] US-1.2 works\n- [ ] US-1.3 works\n")
            return {"summary": "ok"}

        def implement(ws, n):
            if n <= 2:   # issue 001: the same red twice, so it is given up on
                tf.add_test(ws, "bad", "self.assertEqual(1, 2)")
                return {"done": True, "summary": "x"}
            tf.add_test(ws, f"feature{n}")
            if n in (3, 4):   # issue 002: green, and the session says it is not done (it waits for 001)
                return {"done": False, "summary": "Blocked on issue 001 for two criteria; the rest is done and verified"}
            return {"done": True, "summary": f"did {n}"}
        return tf.happy_script(issues=issues, implement=implement, prd=lambda ws, n: (tf.write(ws, "docs/PRD.md", self.PRD), {"summary": "ok"})[1])

    def run_it(self, rounds, **cfg):
        reviews = {1: changes(serious())}
        def review(ws, n):
            return copy.deepcopy(reviews.get(n) or nothing())
        self.llm = tf.FakeLLM({**self.script(), "review": review})
        state, _ = self.run_factory(self.llm, max_review_rounds=rounds, max_attempts_per_issue=2, **cfg)
        return state

    def test_the_facts_of_the_real_run_end_complete_with_the_originals_delivered(self):
        state = self.run_it(4)
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertEqual(sorted(state["refiled"]), ["001-thing-1.md", "002-thing-2.md"])
        statuses = self.statuses()
        for new in state["refiled"].values():
            self.assertEqual(statuses[new], "done")
        self.assertEqual(statuses["001-thing-1.md"], "blocked")   # the originals stay as they ended: the report lists them as delivered by the new ones
        report = (self.ws / "docs/FACTORY-REPORT.md").read_text()
        self.assertIn("blocked, delivered by other issues", report)
        self.assertEqual(self.llm.calls.count("review"), 3)

    def test_the_issue_filed_again_says_what_happened_and_what_to_do_and_keeps_covers_and_revises(self):
        state = self.run_it(4)
        new = (self.ws / "issues" / state["refiled"]["001-thing-1.md"]).read_text()
        for word in ("covers: [US-1.1]", "revises: [base]", "failed in the same way", "moved on", "each acceptance criterion", "only what is still missing", "US-1.1 works"):
            self.assertIn(word, new)
        self.assertNotIn("Factory note", new)
        self.assertIn("Blocked on issue 001", (self.ws / "issues" / state["refiled"]["002-thing-2.md"]).read_text() + "Blocked on issue 001")

    def test_no_round_left_ships_partial_as_it_always_did(self):
        state = self.run_it(2)
        self.assertEqual(state["outcome"], "partial")
        self.assertNotIn("refiled", state)
        self.assertTrue(any("blocked" in r for r in state["partial_reasons"]), state["partial_reasons"])

    def test_no_money_for_one_more_pass_ships_partial_as_it_always_did(self):
        with mock.patch.object(nodes, "budget_short", side_effect=lambda ctx, state, est: (0.0, est)):
            state = self.run_it(4)
        self.assertEqual(state["outcome"], "partial")
        self.assertNotIn("refiled", state)

    def test_a_finding_of_the_same_round_goes_first_and_the_stragglers_wait_for_the_round_after(self):
        state = self.run_it(4)
        self.assertEqual(state["review_issues"]["1"][0]["issue"], NAME)
        self.assertEqual(self.llm.calls.count("review"), 3)

    def test_a_pass_that_files_nothing_costs_no_round(self):
        state = self.run_it(4)
        self.assertEqual(state["review_rounds"], 3)



class StragglerBlockedByADependency(tf.Base):
    """An issue blocked because it waited for one that is now delivered by later issues is filed again by the pass that would ship: it is counted as its
    replacement and only as it. 001 gives up, the hidden check of its criterion is fixed by the issue the orchestrator files for it (003, which delivers
    001), and 002, which waited for 001, is filed again as 004."""

    PRD = "# PRD\n\n## Stories\n\n- US-1.1: the first thing works\n- US-1.2: the second thing works\n"

    def run_it(self, replacement_done: bool):
        marker = Path(self.tmp.name) / "marker"
        scenarios = [{"id": "US-1.1", "title": "criterion US-1.1", "cmd": f"test -e {marker}", "expect": {"exit_code": 0}}]

        def issues(ws, n):
            tf.write(ws, "issues/001-thing-1.md", "---\nid: 001\ntitle: thing 1\nstatus: open\ncovers: [US-1.1]\n---\n# thing 1\n\n## Acceptance criteria\n\n- [ ] US-1.1 works\n")
            tf.write(ws, "issues/002-thing-2.md", "---\nid: 002\ntitle: thing 2\nstatus: open\ncovers: [US-1.2]\nblocked_by: [001]\n---\n# thing 2\n\n## Acceptance criteria\n\n- [ ] US-1.2 works\n")
            return {"summary": "ok"}

        def implement(ws, n):
            if n <= 2 or (n >= 4 and not replacement_done):   # 001, and the replacement of 002 when it fails: the same red twice, given up on
                tf.add_test(ws, "bad", "self.assertEqual(1, 2)")
                return {"done": True, "summary": "x"}
            if n == 3:   # the issue filed for the failing check of US-1.1
                marker.write_text("x")
            tf.add_test(ws, f"feature{n}")
            return {"done": True, "summary": f"did {n}"}
        script = tf.happy_script(issues=issues, implement=implement, holdout=tf.writes(scenarios), review=lambda ws, n: nothing(),
                                 prd=lambda ws, n: (tf.write(ws, "docs/PRD.md", self.PRD), {"summary": "ok"})[1])
        state, _ = self.run_factory(script, max_review_rounds=4, max_attempts_per_issue=2, use_holdouts=True)
        return state

    def report(self):
        return (self.ws / "docs/FACTORY-REPORT.md").read_text()

    def test_filed_again_and_done_it_ends_complete_and_is_not_reported_as_blocked(self):
        state = self.run_it(replacement_done=True)
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(state["blocked_reason"].get("002-thing-2.md"), "dependency")   # the old issue keeps the reason it ended with
        new = state["refiled"]["002-thing-2.md"]
        self.assertEqual(self.statuses()["002-thing-2.md"], "blocked")
        self.assertEqual(self.statuses()[new], "done")
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertEqual(nodes.front_value((self.ws / "issues" / new).read_text(), "blocked_by"), "[003-holdout-scenario-us-1-1-fails-criterion]")   # waits for what delivered 001, not for 001
        rep = self.report()
        self.assertNotIn("## Blocked: dependency", rep)
        self.assertIn(f"- issues/002-thing-2.md: delivered by issues/{new}", rep)   # its replacement carries its claim and is done
        self.assertIn("· blocked: 0 ·", rep)

    def test_filed_again_and_blocked_it_is_counted_once_as_its_replacement(self):
        state = self.run_it(replacement_done=False)
        new = state["refiled"]["002-thing-2.md"]
        self.assertEqual(self.statuses()[new], "blocked")
        self.assertEqual(state["outcome"], "partial")
        self.assertEqual([r for r in state["partial_reasons"] if "blocked" in r], ["1 issue(s) blocked"], state["partial_reasons"])
        rep = self.report()
        self.assertNotIn("## Blocked: dependency", rep)
        self.assertIn(f"## Blocked: stalled\n\n- issues/{new}\n", rep)
        self.assertIn("· blocked: 1 ·", rep)
        self.assertIn("· 1 blocked, filed again", rep)
        self.assertIn(f"## Blocked, filed again\n\nEach of these ended `blocked` and was filed again as another issue: the replacement is what is counted.\n\n"
                      f"- issues/002-thing-2.md (dependency): filed again as issues/{new}\n", rep)

    def test_the_rule_is_the_one_of_the_spec_conflicts(self):
        ctx = types.SimpleNamespace(cfg={})
        state = {"blocked_reason": {"002-d.md": "dependency"}, "refiled": {"002-d.md": "005-d.md"}, "criteria": {}}
        present = {"001-b.md", "002-d.md", "005-d.md"}
        self.assertEqual(nodes.partial_reasons(ctx, state, None, {}, [["002-d.md"], [], []], {}, present), [])
        self.assertEqual(nodes.partial_reasons(ctx, state, None, {}, [["002-d.md"], [], []], {}, {"001-b.md", "002-d.md"}),   # no replacement at HEAD: counted
                         ["1 issue(s) blocked", "1 issue(s) blocked by a dependency"])

class ClosedByItsCheck(tf.Base):
    """A fix issue filed only for a failing hidden check, given up at the attempt cap, is no blocked issue when that check passes on the tree that ships."""

    def run_it(self, passes: bool):
        marker = Path(self.tmp.name) / "marker"
        scenarios = [{"id": "US-2.3", "title": "criterion US-2.3", "cmd": f"test -e {marker}", "expect": {"exit_code": 0}}]

        def implement(ws, n):
            tf.add_test(ws, f"feature{n}")
            if n <= 2:
                return {"done": True, "summary": f"did {n}"}
            if passes and n == 5:
                marker.write_text("x")          # something outside the build makes the check pass; the issue itself gives up
            return {"done": False, "summary": "not done: no code changed"}

        def review(ws, n):
            return nothing()
        script = tf.happy_script(holdout=tf.writes(scenarios), implement=implement, review=review)
        state, self.ctx_ = self.run_factory(script, max_review_rounds=3, use_holdouts=True)
        return state

    def report(self):
        return (self.ws / "docs/FACTORY-REPORT.md").read_text()

    def test_a_blocked_fix_issue_whose_only_check_passes_at_ship_is_not_counted_and_the_report_says_so(self):
        state = self.run_it(passes=True)
        self.assertEqual([st for p, st in tf.list_issues(self.ws) if "holdout-scenario" in p.name], ["blocked"])
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertIn("closed by its hidden check passing", self.report())
        self.assertIn("holdout-scenario-us-2-3", self.report().split("closed by its hidden check passing")[-1])

    def test_the_straggler_pass_does_not_file_again_an_issue_its_check_closes(self):
        """The same rule through the pass that files blocked issues again before a review ships: `blocked_stragglers` and `partial_reasons` count alike."""
        state = self.run_it(passes=True)
        self.assertNotIn("straggler_refiled", state)
        self.assertEqual(len([p for p, _ in tf.list_issues(self.ws) if "holdout-scenario" in p.name]), 1)
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertIn("closed by its hidden check passing", self.report())
        found = tf.list_issues(self.ws)
        self.assertEqual(nodes.blocked_stragglers(self.ctx_, state, found, []), [n for n in nodes.blocked_stragglers(self.ctx_, state, found, []) if "holdout-scenario" not in n[0]])

    def test_when_the_check_still_fails_the_issue_is_counted_and_the_failing_check_is_reported(self):
        state = self.run_it(passes=False)
        reasons = state["partial_reasons"]
        self.assertTrue([r for r in reasons if r.endswith("issue(s) blocked")], reasons)   # the fix issues of rounds 1 and 2
        self.assertTrue([r for r in reasons if "holdout scenario(s) fail: US-2.3" in r], reasons)
        self.assertNotIn("closed by its hidden check passing", self.report())

    def test_the_rule_is_the_orchestrators_own_issue_made_for_a_check_and_nothing_else(self):
        state = {"hidden_only": {"010-holdout-scenario-us-3-6-fails-x.md": ["US-3.6"], "011-x.md": "junk", 5: ["US-1.1"]}, "holdout": {"failing": []}}
        self.assertEqual(nodes.closed_by_checks(state, {"failing": []}, []), {"010-holdout-scenario-us-3-6-fails-x.md"})
        self.assertEqual(nodes.closed_by_checks(state, {"failing": [{"id": "US-3.6", "title": "t"}]}, []), set())
        self.assertEqual(nodes.closed_by_checks(state, {"failing": []}, None), set())      # no store ran: nothing is shown to pass
        self.assertEqual(nodes.closed_by_checks({}, {"failing": []}, []), set())


class FollowUpOfAHiddenOnlyIssue(tf.Base):
    """A review's "not closed" for an issue made only for failing hidden checks carries that issue's checks, and is void when the arbiter corrects the check in the
    same round. (The follow-up is asked about the hidden-only issue as the build that made the real run's issue 004 tracked it: `tracked_issues` is patched to list it.)"""

    CHECK = "US-2.3"

    def setUp(self):
        super().setUp()
        self.cfg["use_holdouts"] = True
        real = nodes.tracked_issues
        patch = mock.patch.object(nodes, "tracked_issues", side_effect=lambda st: [*real(st), *({"issue": n, "title": "Holdout scenario fix", "done_when": "the check passes"}
                                                                                              for n in (st.get("hidden_only") or {}))])
        patch.start()
        self.addCleanup(patch.stop)

    def hidden_issue(self, ws):
        return next(p.name for p, _ in tf.list_issues(ws) if "holdout-scenario" in p.name)

    def run_it(self, review2, marker_at=None, arbiter=None, rounds=3):
        marker = Path(self.tmp.name) / "marker"
        scenarios = [{"id": self.CHECK, "title": f"criterion {self.CHECK}", "cmd": f"test -e {marker}", "expect": {"exit_code": 0}}]

        def implement(ws, n):
            tf.add_test(ws, f"feature{n}")
            if n <= 2:
                return {"done": True, "summary": f"did {n}"}
            if marker_at is not None and n == marker_at:
                marker.write_text("x")
            return {"done": False, "summary": "not done: no code changed"}

        def review(ws, n):
            return copy.deepcopy(review2(ws) if n == 2 else nothing())
        over = {"holdout_arbiter": arbiter} if arbiter else {}
        script = tf.happy_script(holdout=tf.writes(scenarios), implement=implement, review=review, **over)
        state, self.ctx_ = self.run_factory(script, max_review_rounds=rounds, use_holdouts=True, max_attempts_per_issue=2)
        return state

    def not_closed(self, ws):
        return {"verdict": "ship", "summary": "s", "findings": [],
                "followups": [{"issue": self.hidden_issue(ws), "closed": False, "evidence": "the check still fails and the cause is unknown"}]}

    def report(self):
        return (self.ws / "docs/FACTORY-REPORT.md").read_text()

    def followup_issue(self):
        return next(p.name for p, _ in tf.list_issues(self.ws) if "not-closed" in p.name)

    def test_the_not_closed_follow_up_carries_the_checks_and_both_are_closed_when_they_pass_at_ship(self):
        state = self.run_it(self.not_closed, marker_at=5)
        carried = self.followup_issue()
        self.assertEqual(state["hidden_only"][carried], [self.CHECK])
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertIn(f"issues/{carried}", self.report().split("## Issues closed by its hidden check passing")[1])

    def test_when_the_check_still_fails_at_ship_the_follow_up_counts_as_blocked_and_the_check_is_reported(self):
        state = self.run_it(self.not_closed, marker_at=None)
        self.assertEqual(state["outcome"], "partial")
        self.assertTrue([r for r in state["partial_reasons"] if f"holdout scenario(s) fail: {self.CHECK}" in r], state["partial_reasons"])
        self.assertTrue([r for r in state["partial_reasons"] if r.endswith("issue(s) blocked")], state["partial_reasons"])

    def test_a_finding_the_review_wrote_itself_about_the_issue_is_not_carried(self):
        def own(ws):
            return {"verdict": "changes", "summary": "s", "findings": [serious(title="Its own finding", reopens=self.hidden_issue(ws))]}
        state = self.run_it(own, marker_at=5)
        own_issue = next(p.name for p, _ in tf.list_issues(self.ws) if "its-own-finding" in p.name)
        self.assertNotIn(own_issue, state["hidden_only"])
        self.assertEqual(state["follows"][own_issue], state["hidden_fix"][self.CHECK][0])           # it follows, and still counts
        self.assertEqual(state["outcome"], "partial")
        self.assertTrue([r for r in state["partial_reasons"] if r.endswith("issue(s) blocked")], state["partial_reasons"])

    def test_the_chain_is_followed_through_a_follow_up_of_a_follow_up(self):
        state = {"hidden_only": {"a.md": ["US-1.1", "US-1.2"]}, "follows": {"b.md": "a.md", "c.md": "b.md", "x.md": "y.md"}}
        self.assertEqual(nodes.hidden_ids(state, "c.md"), ["US-1.1", "US-1.2"])
        self.assertEqual(nodes.hidden_ids(state, "x.md"), [])
        self.assertEqual(nodes.hidden_ids({"follows": {"p.md": "q.md", "q.md": "p.md"}}, "p.md"), [])      # a cycle ends it
        self.assertEqual(nodes.hidden_ids({"follows": {"n.md": "m.md"}}, "n.md", {"m.md": ["US-9.9"]}), ["US-9.9"])

    def test_when_the_arbiter_corrects_the_check_in_the_same_round_the_not_closed_finding_is_void_and_nothing_is_filed(self):
        import test_holdout_disputes as td
        scenarios = [{"id": self.CHECK, "title": f"criterion {self.CHECK}", "cmd": "cat app.txt", "expect": {"exit_code": 0, "stdout_contains": ["goodbye"]}}]

        def implement(ws, n):
            tf.add_test(ws, f"feature{n}")
            if n == 1:
                tf.write(ws, "app.txt", "hello\n")
            return {"done": True, "summary": "ok"} if n <= 2 else {"done": False, "summary": "not done: no code changed"}

        def review(ws, n):
            return copy.deepcopy(self.not_closed(ws) if n == 2 else nothing())
        fixed = {"id": self.CHECK, "title": f"criterion {self.CHECK}", "cmd": "cat app.txt", "expect": {"exit_code": 0, "stdout_contains": ["hello"]}}
        script = tf.happy_script(holdout=tf.writes(scenarios), implement=implement, review=review,
                                 holdout_arbiter=td.answering(td.row(self.CHECK, scenario=fixed)), prd=td.prd_hello)
        state, self.ctx_ = self.run_factory(script, max_review_rounds=3, use_holdouts=True, max_attempts_per_issue=2)
        self.assertEqual([p.name for p, _ in tf.list_issues(self.ws) if "not-closed" in p.name], [])
        self.assertEqual([(x["round"], x["checks"]) for x in state["void_followups"]], [(2, [self.CHECK])])
        self.assertIn("## Findings void because their hidden check was corrected", self.report())
        self.assertIn("not closed, but the issue was taken back with the hidden check it was for", (self.ws / "docs/review-2.md").read_text())
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 1)

    def test_a_check_that_is_not_settled_this_round_does_not_void_the_finding(self):
        state = self.run_it(self.not_closed, marker_at=None, arbiter=lambda ws, n: {})
        self.assertTrue([p for p, _ in tf.list_issues(self.ws) if "not-closed" in p.name])
        self.assertNotIn("void_followups", state)


class WithdrawnWhicheverRoadSettled(tf.Base):
    """The real sequence: a finding the review wrote in round 1 with `holdout_ids` is a fix issue that ends blocked; in round 2 the review disputes the check with
    evidence AND answers the issue as not closed; the arbiter rewrites the check and it passes. The blocked issue is taken back with the check, and no follow-up is filed."""

    A, B = "US-2.3", "US-3.1"

    def setUp(self):
        super().setUp()
        self.cfg["use_holdouts"] = True

    def sc(self, sid, cmd="cat app.txt", word="goodbye"):
        return {"id": sid, "title": f"criterion {sid}", "cmd": cmd, "expect": {"exit_code": 0, "stdout_contains": [word]}}

    def run_it(self, arbiter, ids, extra=None):
        import test_holdout_disputes as td
        self.td = td
        scenarios = [self.sc(self.A), *([self.sc(self.B, "echo nothing", "never")] if self.B in ids else [])]

        def implement(ws, n):
            tf.add_test(ws, f"feature{n}")
            if n == 1:
                tf.write(ws, "app.txt", "hello\n")
            return {"done": True, "summary": "ok"} if n <= 2 else {"done": False, "summary": "not done: I could not find a cause"}

        def review(ws, n):
            if n == 1:
                return changes(serious(title="Check fails", holdout_ids=list(ids), done_when="the check passes"))
            if n == 2:
                first = next(p.name for p, _ in tf.list_issues(ws) if "check-fails" in p.name)
                return {"verdict": "ship", "summary": "s", "findings": [],
                        "holdout_disputes": [{"id": self.A, "reason": "the PRD says hello", "evidence": "ran cat app.txt, got hello"}],
                        "followups": [{"issue": first, "closed": False, "evidence": "the check still fails and the cause is unknown"}], **(extra or {})}
            return nothing()
        script = tf.happy_script(holdout=tf.writes(scenarios), implement=implement, review=review, holdout_arbiter=arbiter, prd=td.prd_hello)
        state, self.ctx_ = self.run_factory(script, max_review_rounds=3, use_holdouts=True, max_attempts_per_issue=2)
        return state

    def followups_filed(self):
        return [p.name for p, _ in tf.list_issues(self.ws) if "not-closed" in p.name]

    def test_the_review_own_finding_is_not_taken_back_with_its_check_and_its_blind_answer_is_not_filed(self):
        """A finding the review wrote (it named the check and described a defect of its own) counts until a review round judges it: the round-2 answer was given before
        the correction, so it is not filed (the old behaviour withdrew the issue and called the answer void)."""
        td = __import__("test_holdout_disputes")
        fixed = self.sc(self.A, word="hello")
        state = self.run_it(td.answering(td.row(self.A, scenario=fixed)), [self.A])
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": self.A, "verdict": "scenario", "settled": True}])      # settled through the dispute, not the after-fix road
        first = next(p.name for p, _ in tf.list_issues(self.ws) if "check-fails" in p.name)
        self.assertNotIn("withdrawn", state)
        self.assertEqual(state["check_corrected"][first]["checks"], [self.A])
        self.assertTrue(state["check_corrected"][first]["dropped"])
        self.assertEqual(self.followups_filed(), [])
        self.assertNotIn("void_followups", state)
        self.assertEqual(state["outcome"], "partial")
        self.assertIn("1 issue(s) blocked", state["partial_reasons"])

    def test_when_the_arbiter_says_code_nothing_is_withdrawn_and_the_follow_up_is_filed_as_today(self):
        td = __import__("test_holdout_disputes")
        state = self.run_it(td.answering(td.row(self.A, verdict="code")), [self.A])
        self.assertNotIn("withdrawn", state)
        self.assertNotIn("void_followups", state)
        self.assertTrue(self.followups_filed())
        self.assertEqual(state["outcome"], "partial")

    def test_an_issue_recorded_for_two_checks_of_which_one_still_fails_is_not_taken_back(self):
        td = __import__("test_holdout_disputes")
        state = self.run_it(td.answering(td.row(self.A, scenario=self.sc(self.A, word="hello"))), [self.A, self.B])
        self.assertNotIn("withdrawn", state)
        self.assertTrue(self.followups_filed())
        self.assertTrue([r for r in state["partial_reasons"] if f"holdout scenario(s) fail: {self.B}" in r], state["partial_reasons"])

    def test_a_blocked_issue_of_a_check_nothing_settled_is_not_taken_back(self):
        state = self.run_it(lambda ws, n: {}, [self.A])
        self.assertNotIn("withdrawn", state)
        self.assertEqual(state["outcome"], "partial")


class ACorrectedCheckAndTheFindingThatNamedIt(tf.Base):
    """What a corrected hidden check does to a blocked fix issue depends on who made the issue and from what. The orchestrator's own (`NNN-holdout-scenario-...`:
    its only ground was the check) stops counting. An issue of the review's own finding that named the check has a ground of its own: it keeps counting until a
    review round judges that it no longer stands, and no judgement is made by the orchestrator from the issue's words."""

    A = "US-2.3"

    def setUp(self):
        super().setUp()
        self.cfg["use_holdouts"] = True

    def sc(self, word="goodbye"):
        return {"id": self.A, "title": f"criterion {self.A}", "cmd": "cat app.txt", "expect": {"exit_code": 0, "stdout_contains": [word]}}

    def run_it(self, answer, rounds=3, finding=True, dispute_round=2, also=()):
        """Round 1: the review's finding names the check (or none is written: the orchestrator files the issue itself); it is built third and given up on.
        `dispute_round`: the review disputes the check and the arbiter rewrites it. `answer(ws, n, first)` is the review's answer of the other rounds."""
        td = __import__("test_holdout_disputes")

        def implement(ws, n):
            tf.add_test(ws, f"feature{n}")
            if n == 1:
                tf.write(ws, "app.txt", "hello\n")
            return {"done": True, "summary": "ok"} if n <= 2 else {"done": False, "summary": "not done: I could not find a cause"}

        def review(ws, n):
            first = next((p.name for p, _ in tf.list_issues(ws) if "check-fails" in p.name), None)
            if n == 1 and finding:
                return changes(serious(title="Check fails", holdout_ids=[self.A], done_when="the check passes"),
                               *(serious(title=t, holdout_ids=[self.A], done_when="the check passes") for t in also))
            out = copy.deepcopy(answer(ws, n, first) or nothing())
            if n == dispute_round:
                out["holdout_disputes"] = [{"id": self.A, "reason": "the PRD says hello", "evidence": "ran cat app.txt, got hello"}]
            return out
        script = tf.happy_script(holdout=tf.writes([self.sc()]), implement=implement, review=review, prd=td.prd_hello,
                                 holdout_arbiter=td.answering(td.row(self.A, scenario=self.sc("hello"))))
        state, self.ctx_ = self.run_factory(script, max_review_rounds=rounds, use_holdouts=True, max_attempts_per_issue=2)
        return state

    def first(self):
        return next(p.name for p, _ in tf.list_issues(self.ws) if "check-fails" in p.name)

    def followups_filed(self):
        return [p.name for p, _ in tf.list_issues(self.ws) if "not-closed" in p.name]

    def report(self):
        return (self.ws / "docs/FACTORY-REPORT.md").read_text()

    def events(self):
        path = self.ctx_.run_dir / "events.jsonl"
        return [json.loads(x) for x in path.read_text().splitlines() if '"finding_check_corrected"' in x]

    def never_both(self, state):
        self.assertEqual(set(state.get("withdrawn", {})) & set(nodes.awaiting_rejudgement(state)), set())

    def judged(self, closed, evidence="read app.py: the defect is gone"):
        return lambda ws, n, first: {"verdict": "ship", "summary": "s", "findings": [], "followups": [{"issue": first, "closed": closed, "evidence": evidence}]} if n == 3 else None

    def test_the_orchestrators_own_issue_is_withdrawn_with_its_check_and_the_run_is_complete(self):
        state = self.run_it(lambda ws, n, first: None, finding=False, rounds=4, dispute_round=3)
        own = next(p.name for p, _ in tf.list_issues(self.ws) if "holdout-scenario" in p.name)
        self.assertIn(own, state["withdrawn"])
        self.assertNotIn("check_corrected", state)
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertEqual([(e["result"], e["basis"]) for e in self.events()], [("withdrawn", "no_ground_of_its_own")])
        self.never_both(state)

    def test_the_review_judges_it_not_closed_and_it_counts(self):
        state = self.run_it(self.judged(False, "app.py:3 still crashes on empty input"))
        first = self.first()
        self.assertNotIn("withdrawn", state)
        self.assertEqual(state["check_corrected"][first]["judged"], {"round": 3, "result": "stands"})
        self.assertEqual(state["outcome"], "partial")
        self.assertTrue([r for r in state["partial_reasons"] if r.endswith("issue(s) blocked")], state["partial_reasons"])
        self.assertIn("a review judged that it still stands: it counts", self.report())
        self.assertEqual([e["result"] for e in self.events()], ["held_for_review", "stands"])
        self.never_both(state)

    def test_the_review_takes_it_back_and_it_is_withdrawn_with_the_reviews_evidence_and_the_run_is_complete(self):
        state = self.run_it(self.judged(True, "app.py:3 handles empty input; the finding only repeated the check"))
        first = self.first()
        self.assertEqual(state["withdrawn"][first]["round"], 3)
        self.assertIn("app.py:3 handles empty input", state["withdrawn"][first]["evidence"])
        self.assertIn("no longer stands now that US-2.3 was corrected", state["withdrawn"][first]["reason"])
        self.assertEqual(state["check_corrected"][first]["judged"], {"round": 3, "result": "withdrawn"})
        self.assertEqual(self.followups_filed(), [])
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertIn("## Findings withdrawn", self.report())
        self.assertIn("a review judged it no longer stands, and it is taken back", self.report())
        self.assertEqual([e["result"] for e in self.events()], ["held_for_review", "withdrawn"])
        self.never_both(state)

    def test_a_review_that_says_closed_without_evidence_does_not_take_it_back(self):
        state = self.run_it(self.judged(True, ""))
        self.assertNotIn("withdrawn", state)
        self.assertEqual(state["outcome"], "partial")
        self.assertNotIn("judged", state["check_corrected"][self.first()])

    def test_one_round_is_held_for_the_judgement_when_the_review_found_nothing(self):
        """Round 2 disputes and finds nothing: the run does not ship, nor files the blocked issue again for an implementer (the note would be lost): round 3 judges."""
        state = self.run_it(self.judged(True))
        self.assertEqual(state["review_rounds"], 3)
        self.assertNotIn("straggler_refiled", state)
        prompt = [p for n, p in self.llm.prompts if n == "review"][2]
        self.assertIn("HIDDEN CHECK CORRECTED: US-2.3", prompt)

    def test_corrected_in_the_last_round_there_is_no_round_to_judge_it_and_it_counts_and_the_report_says_so(self):
        state = self.run_it(lambda ws, n, first: None, rounds=2)
        first = self.first()
        self.assertEqual(state["review_rounds"], 2)
        self.assertNotIn("withdrawn", state)
        self.assertNotIn("judged", state["check_corrected"][first])
        self.assertEqual(state["outcome"], "partial")
        self.assertTrue([r for r in state["partial_reasons"] if r.endswith("issue(s) blocked")], state["partial_reasons"])
        self.assertIn("never re-judged after its check was corrected: it counts", self.report())
        self.assertEqual([e["result"] for e in self.events()], ["held_for_review"])
        self.never_both(state)

    def test_a_state_with_no_record_of_who_made_the_issue_is_as_it_was_the_issue_is_withdrawn_with_its_check(self):
        with mock.patch.object(nodes, "MAX_OWN_RECORDS", 0):   # the record is kept to no entry: what a state from before this change has
            state = self.run_it(lambda ws, n, first: None)
        first = self.first()
        self.assertNotIn("hidden_own", {k: v for k, v in state.items() if v})
        self.assertIn(first, state["withdrawn"])
        self.assertNotIn("check_corrected", state)
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertEqual([(e["result"], e["basis"]) for e in self.events()], [("withdrawn", "no_record")])
        self.never_both(state)

    def test_a_review_that_never_answers_is_asked_in_one_held_round_only_and_the_report_says_so(self):
        state = self.run_it(lambda ws, n, first: None, rounds=5)
        first = self.first()
        self.assertEqual(state["review_rounds"], 3)                      # 1 files, 2 corrects and holds, 3 is the held round: no more
        self.assertEqual(state["check_corrected"][first]["held_round"], 2)
        self.assertEqual(self.llm.calls.count("review"), 3)
        self.assertEqual(state["outcome"], "partial")
        self.assertIn("a round was held to judge it and the review gave no answer: it counts", self.report())
        self.assertNotIn("judged", state["check_corrected"][first])

    def test_a_record_that_lost_the_issue_to_its_cap_holds_it_and_only_a_state_without_the_record_withdraws(self):
        with mock.patch.object(nodes, "MAX_OWN_RECORDS", 1):
            state = self.run_it(lambda ws, n, first: None, rounds=2, also=("Check fails too",))
        self.assertEqual(len(state["hidden_own"]), 1)
        self.assertEqual(len(state["check_corrected"]), 2)                # the one the record lost is held as well
        self.assertNotIn("withdrawn", state)
        self.assertEqual(state["outcome"], "partial")

    def test_a_held_issue_is_not_delivered_by_a_later_issue_until_a_review_judges_it(self):
        st = lambda: [(Path("003-a.md"), "blocked"), (Path("005-b.md"), "done")]
        base = {"claims": {"003-a.md": ["US-1.1"], "005-b.md": ["US-1.1"]}, "planned_issues": ["001-x.md"]}
        self.assertEqual(nodes.delivered_issues(base, st()), {"003-a.md": ["005-b.md"]})
        held = {**base, "check_corrected": {"003-a.md": {"round": 2, "checks": ["US-1.1"]}}}
        self.assertEqual(nodes.delivered_issues(held, st()), {})
        judged = {**base, "check_corrected": {"003-a.md": {"round": 2, "checks": [], "judged": {"round": 3, "result": "stands"}}}}
        self.assertEqual(nodes.delivered_issues(judged, st()), {"003-a.md": ["005-b.md"]})

    def test_the_issue_is_recorded_when_it_is_filed_and_the_orchestrators_own_is_not(self):
        state = self.run_it(lambda ws, n, first: None, rounds=2)
        self.assertEqual(state["hidden_own"], {self.first(): [self.A]})
        self.assertNotIn(self.first(), state.get("hidden_only", {}))

    def test_the_issues_to_judge_come_last_and_the_note_is_data_and_a_damaged_record_gives_nothing(self):
        state = {"review_issues": {"1": [{"issue": "003-a.md", "title": "A", "done_when": "x"}, {"issue": "004-b.md", "title": "B", "done_when": "y"}]},
                 "review_answered": ["003-a.md"], "check_corrected": {"003-a.md": {"round": 2, "checks": ["US-1.1"]}, "004-b.md": 5, 7: {}}}
        rows = nodes.tracked_issues(state)
        self.assertEqual([(r["issue"], r.get("corrected")) for r in rows], [("004-b.md", None), ("003-a.md", ["US-1.1"])])   # answered before, asked again
        self.assertIn("003-a.md (blocked): A | done when: x | HIDDEN CHECK CORRECTED: US-1.1", nodes.followups_text(rows, {"003-a.md": "blocked", "004-b.md": "blocked"}))
        self.assertEqual(nodes.awaiting_rejudgement({"check_corrected": [], "withdrawn": {}}), {})
        gone = {**state, "withdrawn": {"003-a.md": {}}}
        self.assertEqual([r["issue"] for r in nodes.tracked_issues(gone)], ["004-b.md"])
        self.assertEqual(nodes.awaiting_rejudgement({**state, "check_corrected": {"003-a.md": {"round": 2, "checks": [], "judged": {"round": 3, "result": "stands"}}}}), {})


class AFindingThatOnlyNamedChecksTheSameRoundCorrected(tf.Base):
    """The facts of a real run: a round's own finding ("the checks fail on HEAD") whose only ground is hidden checks that the arbiter corrected in that very round. It is not
    sent to `implement` (the checks pass now); recorded as withdrawn, with the event and the report line an earlier round's issue gets. A finding with a ground of its own
    (a place of the build it names, a check the arbiter did not correct) is filed as ever."""

    A = "US-2.3"

    def setUp(self):
        super().setUp()
        self.cfg["use_holdouts"] = True

    def sc(self, word="goodbye", sid=None):
        return {"id": sid or self.A, "title": f"criterion {sid or self.A}", "cmd": "cat app.txt", "expect": {"exit_code": 0, "stdout_contains": [word]}}

    def run_it(self, finding, scenarios=None, rounds=4, later=None):
        """Round 1: nothing is found and the orchestrator files an issue for the failing check (the arbiter's first look holds the correction until a fix was tried); the fix is
        done; round 2: the check still fails, the arbiter corrects it, and the review's finding of round 2 is `finding`."""
        td = __import__("test_holdout_disputes")

        def implement(ws, n):
            tf.add_test(ws, f"feature{n}")
            tf.write(ws, "app.txt", "hello\n")
            return {"done": True, "summary": "ok"}

        def review(ws, n):
            if n == 2:
                return changes(finding)
            got = later(ws, n, next((p.name for p, _ in tf.list_issues(ws) if "hidden-check-fails" in p.name), None)) if later and n >= 3 else None
            return copy.deepcopy(got) if got else nothing()
        scenarios = scenarios or [self.sc()]
        script = tf.happy_script(holdout=tf.writes(scenarios), implement=implement, review=review, prd=td.prd_hello,
                                 holdout_arbiter=td.answering(td.row(self.A, scenario=self.sc("hello"))))
        state, self.ctx_ = self.run_factory(script, max_review_rounds=rounds, use_holdouts=True, max_attempts_per_issue=2)
        return state

    def events(self):
        path = self.ctx_.run_dir / "events.jsonl"
        return [json.loads(x) for x in path.read_text().splitlines() if '"finding_check_corrected"' in x]

    def names(self, word):
        return sorted(p.name for p, _ in tf.list_issues(self.ws) if word in p.name)

    NAMED = dict(title="Hidden check fails on HEAD", holdout_ids=[A], evidence="ran the check, it prints hello", done_when="the check passes")

    def judged(self, closed, evidence="read app.py: the behaviour is there"):
        return lambda ws, n, first: {"verdict": "ship", "summary": "s", "findings": [], "followups": [{"issue": first, "closed": closed, "evidence": evidence}]} if n == 3 else None

    def test_the_finding_is_held_not_built_and_a_review_that_takes_it_back_ends_complete(self):
        state = self.run_it(serious(**self.NAMED), later=self.judged(True))
        first = self.names("hidden-check-fails")[0]
        self.assertEqual(state["review_rounds"], 3)                                              # round 2 did not ship: a real round 3 judged it
        self.assertFalse([n for n in state["issue_attempts"] if "hidden-check" in n])             # never built
        self.assertIn("HIDDEN CHECK CORRECTED: US-2.3", [p for n, p in self.llm.prompts if n == "review"][2])
        self.assertEqual(state["check_corrected"][first]["judged"], {"round": 3, "result": "withdrawn"})
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertEqual([e["result"] for e in self.events()], ["held_for_review", "withdrawn"])
        self.assertNotIn(first, json.dumps(state.get("hidden_fix", {})))
        self.assertIn("## Findings not filed", (self.ws / "docs/review-2.md").read_text())

    def test_a_review_that_raises_it_again_files_it_and_the_run_does_not_end_complete_on_it_unbuilt(self):
        state = self.run_it(serious(**self.NAMED), later=self.judged(False, "app.py:3 still returns goodbye"))
        first = self.names("hidden-check-fails")[0]
        self.assertEqual(state["check_corrected"][first]["judged"], {"round": 3, "result": "stands"})
        self.assertTrue(self.names("not-closed"))                                               # filed as any finding, and built
        again = self.names("not-closed")[0]
        self.assertEqual(state["refiled"][first], again)                                         # the held file is the finding filed again: one piece of work, not two
        self.assertEqual(state["issue_attempts"].get(again), 1)                                  # built ...
        self.assertNotIn(first, state["issue_attempts"])                                         # ... once, and the held file never
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertEqual([e["result"] for e in self.events()][:2], ["held_for_review", "stands"])

    def test_at_the_cap_the_finding_counts_as_a_cap_finding_and_is_not_dropped(self):
        state = self.run_it(serious(**{**self.NAMED, "done_when": ""}), rounds=2)   # no done-when: the cap adds no extra round, as for any finding
        self.assertEqual(state["review_rounds"], 2)
        self.assertIn("Hidden check fails on HEAD", state["cap_findings"])
        self.assertIn("review_rounds", state["bounds_hit"])
        self.assertEqual(state["outcome"], "partial")
        self.assertNotIn("check_corrected", state)

    def test_a_finding_that_cites_a_place_of_the_build_has_a_ground_of_its_own_and_is_filed(self):
        state = self.run_it(serious(title="Hidden check fails on HEAD", holdout_ids=[self.A], evidence="app.py:3 returns goodbye", done_when="the check passes"))
        self.assertTrue(self.names("hidden-check-fails"))
        self.assertNotIn("finding-r2-1", state.get("withdrawn", {}))
        self.assertEqual(list(state["hidden_own"].values()), [[self.A]])
        self.assertEqual(self.events(), [])

    def test_a_finding_that_names_a_check_nothing_corrected_is_filed(self):
        other = self.sc(sid="US-9.9")
        other["cmd"] = "false"
        state = self.run_it(serious(title="Two hidden checks fail", holdout_ids=[self.A, "US-9.9"], done_when="both pass"), scenarios=[self.sc(), other])
        self.assertTrue(self.names("two-hidden-checks"))
        self.assertNotIn("finding-r2-1", state.get("withdrawn", {}))

    def test_a_finding_that_reopens_an_issue_or_names_tests_is_filed(self):
        state = self.run_it(serious(title="Hidden check fails on HEAD", holdout_ids=[self.A], tests=["tests/test_x.py"], done_when="passes"))
        self.assertTrue(self.names("hidden-check-fails"))
        self.assertNotIn("finding-r2-1", state.get("withdrawn", {}))

    def test_at_the_last_round_the_finding_is_held_for_the_round_the_cap_adds_and_that_round_judges_it_and_builds_nothing_for_it(self):
        state = self.run_it(serious(**self.NAMED), rounds=2, later=self.judged(True))
        self.assertEqual(state["review_rounds"], 3)
        self.assertEqual(state["cap_extension"]["round"], 2)
        self.assertFalse([n for n in state["issue_attempts"] if "hidden-check" in n])
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertEqual([e["result"] for e in self.events()], ["held_for_review", "withdrawn"])

    def test_the_review_document_says_what_was_decided_a_held_finding_has_the_section_a_refused_hold_has_none(self):
        self.run_it(serious(**self.NAMED), later=self.judged(True))
        self.assertIn("the next review round is asked whether it still stands", (self.ws / "docs/review-2.md").read_text())
        self.run_it(serious(**{**self.NAMED, "done_when": ""}), rounds=2)                  # no round is left: counted as a cap finding
        self.assertNotIn("## Findings not filed", (self.ws / "docs/review-2.md").read_text())

    def test_when_the_hold_and_the_budget_stop_both_apply_the_finding_is_written_down(self):
        def stop(ctx, state, rnd, *a, **k):
            if rnd < 2:
                return False
            state["review_budget"] = {"round": rnd, "left": 0.0, "estimated": 1.0}
            return True
        with mock.patch.object(nodes, "review_budget_stop", stop):
            state = self.run_it(serious(**self.NAMED))
        self.assertIn("review_budget", state["bounds_hit"])
        text = (self.ws / "docs/review-2.md").read_text()
        self.assertIn("## Findings not filed", text)
        self.assertIn("stopped for budget", text)

    def test_the_decision_alone(self):
        f = lambda **k: {"severity": "major", "title": "t", "detail": "d", "evidence": "ran it", "holdout_ids": ["A"], **k}   # noqa: E731
        self.assertTrue(nodes.checks_only_finding(f(), {"A", "B"}, {"A"}))
        self.assertFalse(nodes.checks_only_finding(f(), {"A", "B"}, set()))
        self.assertFalse(nodes.checks_only_finding(f(holdout_ids=["A", "B"]), {"A", "B"}, {"A"}))
        self.assertFalse(nodes.checks_only_finding(f(holdout_ids=[]), {"A"}, {"A"}))
        self.assertFalse(nodes.checks_only_finding(f(holdout_ids=["C"]), {"A"}, {"A"}))          # a check that does not fail names nothing settled
        self.assertFalse(nodes.checks_only_finding(f(detail="see src/app.py:12"), {"A"}, {"A"}))
        self.assertFalse(nodes.checks_only_finding(f(kind="refactor"), {"A"}, {"A"}))
        self.assertFalse(nodes.checks_only_finding(f(reopens="003-x.md"), {"A"}, {"A"}))
