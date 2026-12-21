"""The write-up of a change run for whoever decides on the merge (`factory/changereview.py`): where it is, what it says and what it never says. A fake model,
real git, a real test gate. `test_change_ship` is imported as a module, so that its classes are not collected a second time here."""
from __future__ import annotations

import json
import re
import unittest
from unittest import mock

import test_change as tc
import test_change_ship as ts
import test_factory as tf
from factory import changereview, nodes

sh = tc.sh


class ReviewBase(ts.ShipBase):
    def review(self) -> str:
        return (self.cws() / changereview.WHERE).read_text()


class TheWriteUp(ReviewBase):
    def test_it_is_beside_the_report_on_the_work_branch_and_never_on_the_delivered_branch(self):
        self.assertEqual(self.go(), 0, self.out + self.err)
        ws = self.cws()
        self.assertEqual(sh(ws, "show", f"HEAD:{changereview.WHERE}"), self.review().rstrip("\n"))
        self.assertEqual(sh(ws, "log", "-1", "--format=%s"), "docs(factory): factory report")
        self.assertNotIn(changereview.WHERE, sh(ws, "ls-tree", "-r", "--name-only", "refs/heads/change/farewell").splitlines())
        self.assertNotIn(changereview.WHERE, sh(self.target, "ls-tree", "-r", "--name-only", "refs/heads/factory/farewell").splitlines())
        self.assertTargetUntouched()

    def test_it_names_the_request_the_branch_the_files_the_issue_and_the_counts_the_state_has(self):
        self.go()
        text, state, t = self.review(), self.state(), str(self.target)
        ch = state["change"]
        for want in ("# Change review: farewell", "**Outcome:** complete", "**Request:** add a farewell", "`factory/farewell` (delivered, local)",
                     f"The project's own tests: {ch['base_tests']} at the base, {state['committed_test_count']} on the work branch",
                     "`app.py`: +", "`tests/test_bye.py`: +", "2 files", "feat: 001-add-a-farewell: did it",
                     "Hidden checks: 2/2 pass on the change", "| US-1.1 |", "fails (as it should)", "PASS",
                     f"git -C {t} log --oneline {ch['target_rev'][:12]}..factory/farewell", f"git -C {t} merge factory/farewell",
                     f"git -C {t} branch -D factory/farewell", "nothing was pushed"):
            self.assertIn(want, text)
        self.assertNotIn("PARTIAL", text)
        self.assertNotIn("push ", text.replace("nothing was pushed", ""))
        self.assertLess(text.index("## What changed"), text.index("## How it was verified"))
        self.assertLess(text.index("## How it was verified"), text.index("## What the review found"))
        self.assertLess(text.index("## What the review found"), text.index("## What is not verified"))
        self.assertLess(text.index("## What is not verified"), text.index("## Inspect, merge or discard"))

    def test_the_insertions_are_what_git_says(self):
        self.go()
        ch = self.state()["change"]
        stat = sh(self.target, "diff", "--shortstat", ch["target_rev"], "refs/heads/factory/farewell")
        nums = [int(x) for x in re.findall(r"(\d+) (?:file|insertion|deletion)", stat)]
        files, ins, dels = (nums + [0, 0, 0])[:3]
        self.assertIn(f"{files} files, {ins} insertions(+), {dels} deletions(-)", self.review())

    def test_a_partial_delivery_says_so_before_anything_else_and_gives_the_reasons(self):
        with mock.patch.object(nodes, "partial_reasons", return_value=["1 issue(s) blocked", "2 criteria have no hidden check"]):
            self.assertEqual(self.go(), 2, self.out + self.err)
        text = self.review()
        self.assertIn("**Outcome:** partial", text)
        self.assertLess(text.index("PARTIAL"), text.index("**Outcome:**"))
        self.assertLess(text.index("PARTIAL"), text.index("**Request:**"))
        self.assertLess(text.index("1 issue(s) blocked"), text.index("**Request:**"))
        self.assertIn("`factory/farewell-partial` (delivered, local)", text)
        self.assertEqual(text.count("2 criteria have no hidden check"), 2)   # at the top, and under what is not verified

    def test_the_review_rounds_and_what_became_of_a_finding_are_in_it(self):
        def review(ws, n):
            if n == 1:
                return {"verdict": "changes", "summary": "one thing", "findings": [
                    {"severity": "major", "title": "no farewell for an empty name", "detail": "d", "evidence": "app.py:3 returns 'bye '", "done_when": "bye of '' is handled"}]}
            return {"verdict": "ship", "summary": "good", "findings": []}
        calls = []

        def implement(ws, n):
            calls.append(n)
            return self.implement(ws, n) if n == 1 else (tf.add_test(ws, "bye_empty") or {"done": True, "summary": "handled the empty name"})
        self.assertEqual(self.go(review=review, implement=implement), 0, self.out + self.err)
        text = self.review()
        self.assertIn("Round 1: changes, 1 finding", text)
        self.assertIn("[major] no farewell for an empty name", text)
        self.assertIn("Round 2: ship, 0 findings", text)
        self.assertRegex(text, r"filed as issues/\d+-[a-z0-9-]+\.md .*: done")
        self.assertIn("handled the empty name", text)

    def test_it_is_pointed_to_by_status_and_by_the_lines_the_command_ends_with(self):
        self.go()
        path = str(self.cws() / changereview.WHERE)
        self.assertIn(f"review:    {path}", self.out)
        self.assertEqual(self.main("status", "farewell"), 0)
        self.assertIn(f"review:    {path}", self.out)

    def test_a_branch_not_delivered_says_why_and_how_to_deliver_it(self):
        self.go("--no-deliver")
        text = self.review()
        self.assertIn("(NOT delivered)", text)
        self.assertIn("Nothing was delivered: --no-deliver", text)
        self.assertIn("factory deliver farewell", text)

    def test_nothing_of_a_hidden_check_but_its_id_title_and_verdict_is_in_it(self):
        self.go()
        text = self.review()
        self.assertNotIn(tc.MARK, text)
        for scenario in (tc.NEW_BYE, tc.BYE_B):
            self.assertNotIn(scenario["cmd"], text)
            self.assertNotIn(json.dumps(scenario["expect"]), text)
        self.assertNotIn("stdout_contains", text)
        self.assertNotIn("bye a", text.replace("bye a handled", ""))
        for path in (self.cws() / ".factory").rglob("*"):
            if path.is_file() and path.name == "CHANGE-REVIEW.md":
                self.assertNotIn(tc.MARK, path.read_text())
        self.assertNotIn(tc.MARK, json.dumps(self.events()))


class TheTable(ReviewBase):
    def test_a_kept_check_passes_on_the_project_as_it_was_and_the_words_of_a_title_stay(self):
        keep = tc.scenario("KEEP-1", "python3 -c \"from app import greet; print(greet('a'))\"", {"exit_code": 0, "stdout_contains": ["hello a"]}, title="an existing | greeting command")
        self.assertEqual(self.go(holdout=tc.writer(tc.NEW_BYE, tc.BYE_B, keep)), 0, self.out + self.err)
        rows = {l.split("|")[1].strip(): l for l in self.review().splitlines() if l.startswith("| US-") or l.startswith("| KEEP-")}
        self.assertIn("passes (behaviour the project had)", rows["KEEP-1"])
        self.assertIn("fails (as it should)", rows["US-1.1"])
        self.assertIn("an existing \\| greeting command", rows["KEEP-1"])   # the spaces stay, the bar that would break the row is escaped
        self.assertNotIn("existing?", self.review())

    def test_the_cell_keeps_words_and_escapes_only_what_breaks_a_row(self):
        from factory import changereview
        self.assertEqual(changereview._cell("a b|c\nd\\e"), "a b\\|c d\\\\e")


class Imports(unittest.TestCase):
    def test_each_module_imports_on_its_own_in_a_fresh_interpreter(self):
        import subprocess
        import sys
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        for mod in ("factory.changereview", "factory.tickets", "factory.change"):
            done = subprocess.run([sys.executable, "-B", "-c", f"import {mod}"], cwd=root, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, f"{mod}: {done.stderr[-300:]}")


if __name__ == "__main__":
    unittest.main()
