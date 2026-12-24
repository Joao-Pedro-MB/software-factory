"""`factory change --revise RUN_OR_BRANCH "<feedback>"` (`factory/revise.py`): a delivered change is continued with the reviewer's feedback, on the same branch, through the real
command with a fake model and real git. `test_change_ship` is imported as a module so that its classes are not collected a second time here."""
from __future__ import annotations

import re
import shutil
import subprocess
import unittest
from unittest import mock

import test_change as tc
import test_change_ship as ts
import test_factory as tf
from factory import change, changereview, holdout, nodes, planlines, revise, sandbox

sh = tc.sh
BRANCH = "refs/heads/factory/farewell"
FEEDBACK = "rename the flag, and cover the empty name too"


def bye2_check(sid="US-2.1"):
    return tc.scenario(sid, "python3 -c \"from app import bye2; print(bye2('c'))\"", {"exit_code": 0, "stdout_contains": ["bye2 c"]})


class ReviseBase(ts.ShipBase):
    def setUp(self):
        super().setUp()
        self.cfg["use_holdouts"] = True

    def implement2(self, ws, n):
        tf.write(ws, "app.py", (ws / "app.py").read_text() + "\n\ndef bye2(name):\n    return f'bye2 {name}'\n")
        tf.add_test(ws, "bye2")
        return {"done": True, "summary": "did the feedback"}

    def first(self):
        self.assertEqual(self.go(), 0, self.out + self.err)
        self.before = self.snapshot(self.target)   # the ref the first run made is part of what a revision starts from
        self.first_sha = sh(self.target, "rev-parse", BRANCH)

    def revise(self, what="farewell", feedback=FEEDBACK, *argv, slug="farewell-rev1", changes="none", scenarios=None, **over):
        self.slug = slug
        self.addCleanup(shutil.rmtree, sandbox.export_root(self.cfg, self.cws(slug)), True)
        script = self.script(**{"implement": self.implement2, "holdout": tc.writer(*(scenarios if scenarios is not None else [bye2_check()])),
                                "prd": tc.prd_writer(tc.change_prd(first=2, kind="fix", changes=changes, criteria=1)), "review": ts.REVIEW_OK, **over})
        return self.main("change", feedback, str(self.target), "--revise", what, *argv, script=script)

    def refs(self):
        return sh(self.target, "for-each-ref", "--format=%(refname) %(objectname)")


class Continues(ReviseBase):
    def test_a_revision_adds_commits_to_the_delivered_branch_and_rewrites_nothing(self):
        self.first()
        main_before = sh(self.target, "rev-parse", "main")
        self.assertEqual(self.revise(), 0, self.out + self.err)
        now = sh(self.target, "rev-parse", BRANCH)
        self.assertNotEqual(now, self.first_sha)
        self.assertEqual(subprocess.run(["git", "-C", str(self.target), "merge-base", "--is-ancestor", self.first_sha, now]).returncode, 0)
        self.assertEqual(sh(self.target, "rev-parse", f"{now}^").count("\n"), 0)
        self.assertIn("def bye2", sh(self.target, "show", f"{BRANCH}:app.py"))
        self.assertIn("def bye(", sh(self.target, "show", f"{BRANCH}:app.py"))   # what the first run delivered is still there
        self.assertEqual(sh(self.target, "rev-parse", "main"), main_before)       # the owner's branch is never written
        self.assertEqual(sh(self.target, "status", "--porcelain"), "")
        self.assertEqual([l.split()[0] for l in self.refs().splitlines() if "factory/" in l], [BRANCH])   # no second branch
        st = self.state("farewell-rev1")
        self.assertEqual(st["change"]["target_rev"], self.first_sha)
        self.assertEqual(st["change"]["delivered"], {"ref": BRANCH, "sha": now})
        self.assertEqual(st["outcome"], "complete")
        self.assertIn("revision 1 of farewell", self.out)

    def test_the_feedback_is_the_request_and_a_feedback_file_works(self):
        self.first()
        note = self.root / "feedback.md"
        note.write_text(FEEDBACK + "\n")
        self.assertEqual(self.revise("factory/farewell", f"@{note}"), 0, self.out + self.err)
        st = self.state("farewell-rev1")
        self.assertIn(FEEDBACK, st["idea"])
        self.assertNotIn("add a farewell", st["idea"])   # the fidelity units are the feedback's, not the earlier request's
        self.assertIn(FEEDBACK, (self.cws("farewell-rev1") / "docs" / "IDEA.md").read_text())

    def test_the_earlier_criteria_are_put_beside_the_new_ones_and_the_prd_writer_is_told(self):
        self.first()
        told = []

        def prd(ws, n):
            told.append((ws / ".factory/base/docs/PRD.md").read_text())
            return tc.prd_writer(tc.change_prd(first=2, kind="fix", criteria=1))(ws, n)
        self.assertEqual(self.revise(prd=prd), 0, self.out + self.err)
        self.assertIn("US-1.1", told[0])
        self.assertIn("add a farewell", told[0])
        self.assertTrue(any("revision 1 of the change" in text for node, text in self.llm.prompts if node == "prd"))

    def test_the_hidden_checks_of_the_earlier_run_are_asked_again_and_the_ones_the_feedback_changes_are_retired(self):
        self.first()
        self.assertEqual(self.revise(changes="US-1.2"), 0, self.out + self.err)
        ids = [sc["id"] for sc in holdout.load(holdout.store_for(self.cfg, self.cws("farewell-rev1")))["scenarios"]]
        self.assertIn("US-1.1", ids)        # regression: still in force
        self.assertNotIn("US-1.2", ids)     # `Changes:` named it
        self.assertIn("US-2.1", ids)        # the new criterion's own
        self.assertEqual(self.state("farewell-rev1")["change"]["retired"], ["US-1.2"])

    def test_every_earlier_check_stays_without_a_changes_line(self):
        self.first()
        self.assertEqual(self.revise(), 0, self.out + self.err)
        ids = [sc["id"] for sc in holdout.load(holdout.store_for(self.cfg, self.cws("farewell-rev1")))["scenarios"]]
        self.assertEqual(sorted(ids), ["US-1.1", "US-1.2", "US-2.1"])

    def test_a_regression_that_fails_keeps_the_revision_from_ending_complete(self):
        self.first()

        def breaks(ws, n):
            tf.write(ws, "app.py", tc.APP + "\n\ndef bye2(name):\n    return f'bye2 {name}'\n")   # bye() of the first change is gone
            tf.add_test(ws, "bye2")
            return {"done": True, "summary": "oops"}
        code = self.revise(implement=breaks)
        self.assertNotEqual(code, 0, self.out + self.err)
        self.assertEqual(self.state("farewell-rev1")["outcome"], "partial")

    def test_the_write_up_shows_it_as_revision_one_with_the_feedback(self):
        self.first()
        self.assertEqual(self.revise(), 0, self.out + self.err)
        text = (self.cws("farewell-rev1") / changereview.WHERE).read_text()
        for needle in ("Revision 1", "farewell", "add a farewell", FEEDBACK, "nothing delivered before is rewritten"):
            self.assertIn(needle, text)

    def test_a_revision_of_a_revision_is_found_by_the_branch_and_counts_on(self):
        self.first()
        self.assertEqual(self.revise(), 0, self.out + self.err)
        second = sh(self.target, "rev-parse", BRANCH)

        def implement3(ws, n):
            tf.write(ws, "app.py", (ws / "app.py").read_text() + "\n\ndef bye3(name):\n    return f'bye3 {name}'\n")
            tf.add_test(ws, "bye3")
            return {"done": True, "summary": "more"}
        self.slug = "farewell-rev2"
        self.addCleanup(shutil.rmtree, sandbox.export_root(self.cfg, self.cws("farewell-rev2")), True)
        script = self.script(implement=implement3, prd=tc.prd_writer(tc.change_prd(first=3, kind="fix", criteria=1)), review=ts.REVIEW_OK,
                             holdout=tc.writer(tc.scenario("US-3.1", "python3 -c \"from app import bye3; print(bye3('d'))\"", {"exit_code": 0, "stdout_contains": ["bye3 d"]})))
        self.assertEqual(self.main("change", "one more thing", str(self.target), "--revise", "factory/farewell", script=script), 0, self.out + self.err)
        r = self.state("farewell-rev2")["change"]["revises"]
        self.assertEqual((r["n"], r["slug"], r["tip"], r["root"]), (2, "farewell-rev1", second, "farewell"))
        self.assertIn("US-2.1", r["prd"])
        self.assertEqual(subprocess.run(["git", "-C", str(self.target), "merge-base", "--is-ancestor", second, BRANCH]).returncode, 0)
        ids = [sc["id"] for sc in holdout.load(holdout.store_for(self.cfg, self.cws("farewell-rev2")))["scenarios"]]
        self.assertEqual(sorted(ids), ["US-1.1", "US-1.2", "US-2.1", "US-3.1"])

    def test_an_interrupted_delivery_of_a_revision_is_delivered_again_by_factory_deliver(self):
        self.first()
        self.assertEqual(self.revise("farewell", FEEDBACK, "--no-deliver"), 0, self.out + self.err)
        self.assertEqual(sh(self.target, "rev-parse", BRANCH), self.first_sha)
        self.assertEqual(self.main("deliver", "farewell-rev1"), 0, self.out + self.err)
        self.assertNotEqual(sh(self.target, "rev-parse", BRANCH), self.first_sha)
        self.assertIn("def bye2", sh(self.target, "show", f"{BRANCH}:app.py"))

    def test_a_partial_run_is_revised_without_its_failing_criterion_and_the_revision_is_not_complete(self):
        self.assertEqual(self.go(implement=lambda ws, n: (tf.write(ws, "app.py", tc.APP + "\n\ndef bye(name):\n    return f'bye {name}' if name == 'a' else 'x'\n"),
                                                        tf.add_test(ws, "bye"), {"done": True, "summary": "did part"})[2]) in (0, 2), True)
        self.assertEqual(self.state()["outcome"], "partial", self.out + self.err)
        partial = sh(self.target, "rev-parse", "refs/heads/factory/farewell-partial")
        self.assertEqual(self.revise(), 2, self.out + self.err)   # US-1.2 (the `b` check) of the first run is still asked and still fails
        st = self.state("farewell-rev1")
        self.assertEqual(st["outcome"], "partial")
        self.assertIn("US-1.2", st["change"]["regression_ids"])
        self.assertEqual(sh(self.target, "rev-parse", "refs/heads/factory/farewell-partial"), partial)

    def test_a_kind_b_revision_may_name_a_phrase_beside_an_id_in_changes(self):
        ok = change.parse_header("Kind: fix\nChanges: US-1.2, the --name flag\n", ["US-1.1", "US-1.2"], phrases=True)
        self.assertEqual(ok, ("fix", ["US-1.2", "the --name flag"], ""))
        bad = change.parse_header("Kind: fix\nChanges: US-9.9, the --name flag\n", ["US-1.1", "US-1.2"], phrases=True)
        self.assertIn("US-9.9", bad[2])
        self.assertIn("does not have", change.parse_header("Kind: fix\nChanges: the --name flag\n", ["US-1.1"])[2])   # a project of the factory's: ids only, as before

    def test_a_partial_revision_leaves_the_delivered_branch_as_it_was_and_goes_to_a_partial_branch(self):
        self.first()
        with mock.patch.object(nodes, "partial_reasons", return_value=["1 issue(s) blocked"]):
            self.assertEqual(self.revise(), 2, self.out + self.err)
        self.assertEqual(sh(self.target, "rev-parse", BRANCH), self.first_sha)
        self.assertEqual(self.state("farewell-rev1")["change"]["delivered"]["ref"], "refs/heads/factory/farewell-rev1-partial")
        self.assertEqual(sh(self.target, "rev-parse", "refs/heads/factory/farewell-rev1-partial^"), self.first_sha)


class Conventions(ReviseBase):
    """The project's own CONVENTIONS.md is one of its files in a revision and a refresh too."""

    def setUp(self):
        super().setUp()
        (self.target / "CONVENTIONS.md").write_text("use tabs\n")
        sh(self.target, "add", "-f", "CONVENTIONS.md")
        sh(self.target, "commit", "-q", "-m", "conventions")
        self.before = self.snapshot(self.target)

    def test_a_revision_and_a_refresh_that_brings_the_owners_new_one_end_complete(self):
        self.first()
        self.assertEqual(self.revise(), 0, self.out + self.err)
        self.assertEqual(sh(self.target, "show", f"{BRANCH}:CONVENTIONS.md"), "use tabs")
        (self.target / "CONVENTIONS.md").write_text("use spaces\n")
        sh(self.target, "commit", "-q", "-am", "the owner changes the conventions")
        self.slug = "farewell-ref2"
        self.addCleanup(shutil.rmtree, sandbox.export_root(self.cfg, self.cws(self.slug)), True)
        kept = tc.scenario("US-3.1", "python3 -c \"from app import greet; print(greet('a'))\"", {"exit_code": 0, "stdout_contains": ["hello a"]})
        prd = "Kind: chore\nChanges: none\n\n# PRD\n\n## Stories\n\n- US-3.1: the project's test command exits 0 with at least 3 tests\n"
        script = self.script(implement=lambda ws, n: {"done": True, "summary": "nothing to do"}, holdout=tc.writer(kept), prd=tc.prd_writer(prd), review=ts.REVIEW_OK)
        self.assertEqual(self.main("change", "--refresh", "factory/farewell", str(self.target), script=script), 0, self.out + self.err)
        self.assertEqual(sh(self.target, "show", f"{BRANCH}:CONVENTIONS.md"), "use spaces")


class Refresh(ReviseBase):
    def setUp(self):
        super().setUp()
        self.cfg["fidelity_check"] = True   # the check is what these tests are about (it is off in the default test configuration)

    def owner_commits(self, name, text):
        (self.target / name).write_text(text)
        sh(self.target, "add", name)
        sh(self.target, "commit", "-q", "-m", f"the owner adds {name}")
        return sh(self.target, "rev-parse", "HEAD")

    def refresh(self, *argv, slug="farewell-ref1", **over):
        self.slug = slug
        self.addCleanup(shutil.rmtree, sandbox.export_root(self.cfg, self.cws(slug)), True)
        kept = tc.scenario("US-2.1", "python3 -c \"from app import greet; print(greet('a'))\"", {"exit_code": 0, "stdout_contains": ["hello a"]})
        prd = "Kind: chore\nChanges: none\n\n# PRD\n\n## Stories\n\n- US-2.1: the project's test command exits 0 with at least 2 tests\n"
        script = self.script(**{"implement": lambda ws, n: {"done": True, "summary": "nothing to do"}, "holdout": tc.writer(kept),
                                "prd": tc.prd_writer(prd), "review": ts.REVIEW_OK, **over})
        return self.main("change", "--refresh", "factory/farewell", *argv, str(self.target), script=script)

    def contains(self, older, newer):
        return subprocess.run(["git", "-C", str(self.target), "merge-base", "--is-ancestor", older, newer]).returncode == 0

    def test_a_clean_merge_is_delivered_as_a_merge_commit_on_the_branch(self):
        self.first()
        base = self.owner_commits("other.py", "X = 1\n")
        self.assertEqual(self.refresh(), 0, self.out + self.err)
        now = sh(self.target, "rev-parse", BRANCH)
        self.assertNotEqual(now, self.first_sha)
        self.assertTrue(self.contains(self.first_sha, now) and self.contains(base, now))
        merge = self.state("farewell-ref1")["change"]["revises"]["merge"]
        self.assertEqual(sh(self.target, "rev-list", "--parents", "-n", "1", merge["commit"]).split()[1:], [self.first_sha, base])   # the tip is the first parent: nothing was rewritten
        self.assertEqual(sh(self.target, "show", f"{BRANCH}:other.py"), "X = 1")
        self.assertIn("def bye(", sh(self.target, "show", f"{BRANCH}:app.py"))
        self.assertEqual(sh(self.target, "rev-parse", "main"), base)   # the owner's branch is as the owner left it
        self.assertEqual(self.state("farewell-ref1")["outcome"], "complete")
        self.assertIn("Refresh 1", (self.cws("farewell-ref1") / changereview.WHERE).read_text())

    def plan_script(self, judged, seen, reviews):
        """A plan review that records the prompts of its own sessions, and a fidelity judge that would call every unit weakened."""
        def plan_review(ws, n):
            prompt = self.llm.prompts[-1][1]
            if "brief-to-spec fidelity check" in prompt or "request-to-spec fidelity check" in prompt:
                judged.append(prompt)
                units = [int(m) for m in re.findall(r"^(\d+)\. ", prompt.split("Give EVERY unit")[1], re.M)]
                return {"verdicts": [{"unit": u, "verdict": "weakened", "gap": "the hidden checks are not in the PRD"} for u in units]}
            seen.append(prompt)
            return reviews(len(seen))
        return plan_review

    def test_a_refresh_is_not_judged_against_its_own_generated_request(self):
        self.first()
        self.owner_commits("other.py", "X = 1\n")
        judged, seen = [], []
        self.assertEqual(self.refresh(plan_review=self.plan_script(judged, seen, lambda k: {"approved": True, "problems": []})), 0, self.out + self.err)
        self.assertEqual(judged, [])
        st = self.state("farewell-ref1")
        self.assertEqual(st["plan_revisions"], 0)
        self.assertEqual(st["fidelity"]["open"], {})
        self.assertIn("written by the factory", st["fidelity"]["skipped"])
        report = (self.cws("farewell-ref1") / "docs/FACTORY-REPORT.md").read_text()
        self.assertIn("written by the factory, not by an owner", report)
        self.assertIn("fixes `US-2.1`", seen[0])   # the plan review is told the first criterion is the factory's

    def test_a_refresh_with_conflicts_is_not_judged_either(self):
        self.first()
        self.owner_commits("app.py", tc.APP + "\n\ndef owner_fn():\n    return 'owner'\n")
        judged, seen = [], []

        def resolve(ws, n):
            tf.write(ws, "app.py", tc.APP + "\n\ndef bye(name):\n    return f'bye {name}'\n\n\ndef owner_fn():\n    return 'owner'\n")
            tf.add_test(ws, "merged")
            return {"done": True, "summary": "resolved"}
        self.assertEqual(self.refresh(implement=resolve, plan_review=self.plan_script(judged, seen, lambda k: {"approved": True, "problems": []})), 0, self.out + self.err)
        self.assertEqual(judged, [])

    def test_a_prd_sent_back_in_a_refresh_is_told_the_fixed_criterion_again(self):
        self.first()
        self.owner_commits("other.py", "X = 1\n")
        judged, seen, prompts = [], [], []
        prd = "Kind: chore\nChanges: none\n\n# PRD\n\n## Stories\n\n- US-2.1: the project's test command exits 0 with at least 2 tests\n"

        def write(ws, n):
            prompts.append(self.llm.prompts[-1][1])
            return tc.prd_writer(prd)(ws, n)
        reviews = lambda k: {"approved": True, "problems": []} if k > 1 else {"approved": False, "problems": ["US-2.1 states what is already true: remove it"]}
        self.assertEqual(self.refresh(prd=write, plan_review=self.plan_script(judged, seen, reviews)), 0, self.out + self.err)
        self.assertEqual(len(prompts), 2)
        fixed = "`US-2.1: the project's test command exits 0 with at least 2 tests`"
        self.assertIn(fixed, prompts[0])   # the first writing
        self.assertIn(fixed, prompts[1])   # and the revision
        self.assertIn("remove it", prompts[1])
        self.assertIn("keeps `US-2.1` exactly as above", prompts[1])
        self.assertNotIn("keeps `US-2.1` exactly as above", prompts[0])
        self.assertIn("hidden checks", prompts[0])

    def test_a_state_written_before_the_rule_with_an_open_unit_is_not_sent_back(self):
        state = {"change": {"revises": {"merge": {"base": "x", "commit": "y", "conflicts": []}}}, "fidelity": {
            "passes": 1, "sessions": 1, "open": {"2": {"verdict": "weakened", "gap": "g", "text": "t"}}, "unjudged": [], "units": 5, "carried": 0, "found": [2]}}
        self.assertEqual(nodes.fidelity_pass(mock.Mock(cfg={}), state, None), [])
        self.assertEqual(state["fidelity"]["open"], {})
        ctx = mock.Mock(cfg={})
        self.assertIn("written by the factory", " ".join(nodes.fidelity_summary_lines(ctx, state)))

    def test_a_refresh_state_written_before_resumed_past_the_plan_review_still_reports_no_open_unit(self):
        state = {"change": {"revises": {"merge": {"base": "x", "commit": "y", "conflicts": []}}}, "fidelity": {
            "passes": 1, "sessions": 1, "open": {"2": {"verdict": "weakened", "gap": "g", "text": "t"}}, "unjudged": [3], "units": 5, "carried": 0, "found": [2]},
            "open_plan_problems": [{"id": "OP-F2", "kind": "fidelity", "unit": 2, "text": "unit 2 weakened", "cites": []}]}
        ctx = mock.Mock(cfg={})
        self.assertEqual(planlines.fidelity_rows(state, report=True), [])
        self.assertEqual(planlines.open_problem_lines(state, []), [])
        self.assertIn("written by the factory", " ".join(planlines.fidelity_summary_lines(ctx, state)))
        self.assertIn("written by the factory", planlines.fidelity_oneline(ctx, state))
        revising = {**state, "change": {"revises": {"feedback": "x"}}}   # a revise run keeps the check: its open unit is reported
        self.assertTrue(planlines.fidelity_rows(revising, report=True))

    def test_a_revision_still_runs_the_fidelity_check(self):
        self.first()
        judged, seen = [], []
        feedback = "Rename the flag.\n\nCover the empty name too.\n\nKeep the exit codes."
        self.assertEqual(self.revise(feedback=feedback, plan_review=self.plan_script(judged, seen, lambda k: {"approved": True, "problems": []})), 0, self.out + self.err)
        self.assertTrue(judged)

    def breaking_base(self):
        """The owner's repository has cfg.py; the first change's bye uses it; the owner then changes it: a clean merge that breaks the earlier checks."""
        (self.target / "cfg.py").write_text("PREFIX = 'bye'\n")
        sh(self.target, "add", "cfg.py")
        sh(self.target, "commit", "-q", "-m", "cfg")

        def impl(ws, n):
            tf.write(ws, "app.py", "from cfg import PREFIX\n" + tc.APP + "\n\ndef bye(name):\n    return f'{PREFIX} {name}'\n")
            tf.add_test(ws, "bye")
            return {"done": True, "summary": "did it"}
        self.implement = impl
        self.first()
        self.owner_commits("cfg.py", "PREFIX = 'BYE'\n")

    def test_a_clean_merge_that_breaks_an_earlier_check_is_not_complete_and_the_branch_stays(self):
        self.breaking_base()
        self.assertNotEqual(self.refresh(), 0, self.out + self.err)
        st = self.state("farewell-ref1")
        self.assertNotEqual(st["outcome"], "complete")
        self.assertEqual(st["change"]["dropped_at_base"], [])
        self.assertEqual(sh(self.target, "rev-parse", BRANCH), self.first_sha)

    def test_an_implement_session_that_restores_the_behaviour_ends_complete(self):
        self.breaking_base()

        def restore(ws, n):
            tf.write(ws, "cfg.py", "PREFIX = 'bye'\n")
            tf.add_test(ws, "restored")
            return {"done": True, "summary": "restored"}
        self.assertEqual(self.refresh(implement=restore), 0, self.out + self.err)
        self.assertEqual(self.state("farewell-ref1")["outcome"], "complete")
        self.assertEqual(sh(self.target, "show", f"{BRANCH}:cfg.py"), "PREFIX = 'bye'")

    def test_a_branch_that_has_the_base_already_is_refused(self):
        self.first()
        self.assertIn("already contains", str(self.refresh()))   # the owner's base has no commit the branch lacks
        self.assertEqual(self.llm.calls, [])
        self.assertFalse(self.cws("farewell-ref1").exists())

    def test_a_conflict_is_left_to_the_implement_session_which_gets_the_markers_and_both_logs(self):
        self.first()
        base = self.owner_commits("app.py", tc.APP + "\n\ndef owner_fn():\n    return 'owner'\n")   # both sides added a function at the end of app.py
        seen = []

        def resolve(ws, n):
            text = (ws / "app.py").read_text()
            seen.append(text)
            tf.write(ws, "app.py", tc.APP + "\n\ndef bye(name):\n    return f'bye {name}'\n\n\ndef owner_fn():\n    return 'owner'\n")
            tf.add_test(ws, "merged")
            return {"done": True, "summary": "resolved"}
        self.assertEqual(self.refresh(implement=resolve), 0, self.out + self.err)
        self.assertIn("<<<<<<<", seen[0])
        st = self.state("farewell-ref1")
        self.assertEqual(st["change"]["revises"]["merge"]["conflicts"], ["app.py"])
        self.assertIn("the owner adds app.py", st["idea"])
        self.assertIn("app.py", st["idea"])
        now = sh(self.target, "rev-parse", BRANCH)
        self.assertTrue(self.contains(self.first_sha, now) and self.contains(base, now))
        self.assertNotIn("<<<<<<<", sh(self.target, "show", f"{BRANCH}:app.py"))
        self.assertIn("owner_fn", sh(self.target, "show", f"{BRANCH}:app.py"))

    def test_conflict_markers_left_in_the_tree_do_not_make_a_complete_outcome(self):
        self.first()
        self.owner_commits("app.py", tc.APP + "\n\ndef owner_fn():\n    return 'owner'\n")

        def leave(ws, n):
            tf.add_test(ws, "unrelated")
            return {"done": True, "summary": "did not touch the conflict"}
        code = self.refresh(implement=leave)
        self.assertNotEqual(code, 0, self.out + self.err)
        self.assertEqual(sh(self.target, "rev-parse", BRANCH), self.first_sha)   # whatever the run ended as, the delivered branch is not made worse
        self.assertNotIn("delivered", self.state("farewell-ref1")["change"])

    def test_the_markers_check_names_the_files(self):
        ws = self.root / "w"
        ws.mkdir()
        sh(ws, "init", "-q", "-b", "main")
        tf.write(ws, "a.py", "<<<<<<< HEAD\nx\n=======\ny\n>>>>>>> base\n")
        tf.write(ws, "b.py", "fine\n")
        sh(ws, "add", "-A")
        sh(ws, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "m")
        state = {"change": {"revises": {"merge": {"conflicts": ["a.py", "b.py"]}}}}
        got = revise.merge_problems(ws, state, sh(ws, "rev-parse", "HEAD^{tree}"))
        self.assertEqual(len(got), 1)
        self.assertIn("a.py", got[0])
        self.assertNotIn("b.py", got[0])
        self.assertEqual(revise.merge_problems(ws, {"change": {}}, "x"), [])


class Refusals(ReviseBase):
    def refused(self, why, *args, **kw):
        code = self.revise(*args, **kw)
        self.assertIn(why, str(code) + self.out + self.err)
        self.assertEqual(self.llm.calls, [], "nothing was spent")
        self.assertFalse(self.cws("farewell-rev1").exists(), "no clone is left")

    def test_a_run_that_is_unknown_is_refused(self):
        self.first()
        self.refused("no run delivered", "nope")

    def test_a_run_that_delivered_nothing_is_refused(self):
        self.assertEqual(self.go("--no-deliver"), 0, self.out + self.err)
        self.refused("delivered nothing", "farewell")

    def test_a_branch_that_was_deleted_is_refused(self):
        self.first()
        sh(self.target, "branch", "-D", "factory/farewell")
        self.refused("no longer exists", "farewell")

    def test_an_owners_commit_on_the_branch_is_refused_and_says_what_to_pass(self):
        self.first()
        sh(self.target, "worktree", "prune")
        sh(self.target, "update-ref", BRANCH, sh(self.target, "commit-tree", f"{self.first_sha}^{{tree}}", "-p", self.first_sha, "-m", "the owner's own commit"))
        self.refused("Pass --accept-tip", "farewell")

    def test_accept_tip_builds_on_the_owners_commit_and_keeps_it(self):
        self.first()
        owner = sh(self.target, "commit-tree", f"{self.first_sha}^{{tree}}", "-p", self.first_sha, "-m", "the owner's own commit")
        sh(self.target, "update-ref", BRANCH, owner)
        self.assertEqual(self.revise("farewell", FEEDBACK, "--accept-tip"), 0, self.out + self.err)
        now = sh(self.target, "rev-parse", BRANCH)
        self.assertEqual(subprocess.run(["git", "-C", str(self.target), "merge-base", "--is-ancestor", owner, now]).returncode, 0)
        self.assertTrue(self.state("farewell-rev1")["change"]["revises"]["accepted_tip"])
        self.assertIn("--accept-tip", (self.cws("farewell-rev1") / changereview.WHERE).read_text())

    def test_a_rewritten_branch_is_refused_even_with_accept_tip(self):
        self.first()
        sh(self.target, "update-ref", BRANCH, sh(self.target, "rev-parse", "main"))
        self.refused("no longer contains", "farewell", FEEDBACK, "--accept-tip")

    def test_empty_feedback_and_another_repository_are_refused(self):
        self.first()
        self.refused("feedback is empty", "farewell", "   ")
        other = tc.make_target(self.root / "other")
        code = self.main("change", FEEDBACK, str(other), "--revise", "farewell", script=self.script())
        self.assertIn("not " + str(other), str(code) + self.out + self.err)

    def test_the_flags_that_do_not_fit(self):
        self.first()
        self.assertIn("--accept-tip is for --revise", str(self.main("change", FEEDBACK, str(self.target), "--accept-tip")))
        self.assertIn("--from", str(self.main("change", FEEDBACK, str(self.target), "--revise", "farewell", "--from", "main")))
        self.assertIn("--revise cannot be used with --queue", str(self.main("change", "--queue", str(self.root), "--revise", "farewell")))

    def test_a_run_that_has_not_finished_is_refused(self):
        self.assertNotEqual(self.change("add a farewell", script=self.script()), 0)   # stops at the first session
        self.refused("has not finished", "farewell")


class Units(unittest.TestCase):
    def test_a_run_that_is_not_a_revision_is_untouched_by_the_hooks(self):
        self.assertIsNone(revise.old_store({"holdout_dir": "/x"}, {}))
        self.assertIsNone(revise.tip_for({}, BRANCH))
        self.assertEqual(revise.review_lines({"change": {}}), [])
        self.assertEqual(revise.prd_note({"change": {}}), "")

    def test_the_tip_is_expected_only_on_its_own_branch(self):
        ch = {"revises": {"ref": BRANCH, "tip": "a" * 40}}
        self.assertEqual(revise.tip_for(ch, BRANCH), "a" * 40)
        self.assertIsNone(revise.tip_for(ch, "refs/heads/factory/other"))


if __name__ == "__main__":
    unittest.main()
