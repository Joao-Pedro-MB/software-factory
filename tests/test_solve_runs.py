"""`factory solve` from the request to the pull request, and after a pause, a failure or a base that moved. Offline: a fake model, a bare repository as `origin`
and a `gh` that only writes down what it was asked."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_bug_runs as tb
import test_change as tc
import test_factory as tf
from factory import change, solve

sh = tc.sh
URL = "https://github.com/o/r/pull/7"


class SolveBase(tb.BugBase):
    signoffs = False

    def setUp(self):
        super().setUp()
        sh(self.target, "config", "user.name", "Owner")
        sh(self.target, "config", "user.email", "owner@example.com")
        if self.signoffs:
            tf.write(self.target, "CONTRIBUTING.md", "All commits must include a Signed-off-by line (DCO).\n")
            sh(self.target, "add", "-A")
            sh(self.target, "commit", "-q", "-m", "contributing")
        self.origin = self.root / "origin.git"
        sh(self.root, "clone", "-q", "--bare", str(self.target), str(self.origin))
        sh(self.target, "remote", "add", "origin", str(self.origin))
        bin_, self.log = self.root / "bin", self.root / "gh.jsonl"
        bin_.mkdir()
        gh = bin_ / "gh"
        gh.write_text(f"#!/usr/bin/env python3\nimport json, os, sys\nopen({str(self.log)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
                      f"if os.path.exists({str(self.root / 'gh-down')!r}):\n    sys.exit('gh: not logged in')\nprint({URL!r})\n")
        gh.chmod(0o755)
        patch = mock.patch.dict(os.environ, {"PATH": f"{bin_}:{os.environ['PATH']}"})
        patch.start()
        self.addCleanup(patch.stop)
        self.slug = "farewell"

    def asked(self) -> list[list[str]]:
        return [json.loads(l) for l in self.log.read_text().splitlines()] if self.log.exists() else []

    def feature(self, ws, n):
        tf.write(ws, "app.py", tc.APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
        tf.add_test(ws, "bye")
        return {"done": True, "summary": "adds bye for @someone"}

    def solve(self, *argv, request="add a farewell", **over):
        script = self.script(**{"implement": self.feature, "holdout": tc.writer(tc.NEW_BYE, tc.BYE_B),
                                "review": lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []}, **over})
        return self.main("solve", str(self.target), "--request", request, "--slug", self.slug, *argv, script=script)


class OpensThePullRequest(SolveBase):
    def test_a_complete_run_pushes_its_branch_and_opens_one_pull_request(self):
        self.assertEqual(self.solve("--open-pr"), 0, self.out + self.err)
        self.assertEqual(sh(self.origin, "rev-parse", "factory/farewell"), sh(self.target, "rev-parse", "factory/farewell"))
        (args,) = self.asked()
        self.assertEqual(args[:2], ["pr", "create"])
        body = args[args.index("--body") + 1]
        self.assertIn("The project's tests pass", body)
        self.assertIn("2 tests, 1 before", body)
        self.assertIn("adds bye for", body)
        self.assertIn("`@someone`", body)   # nobody is notified by what a session wrote
        for private in ("$", "budget", "claude", "hidden"):
            self.assertNotIn(private, body.lower())
        self.assertIn(URL, self.out)
        self.assertEqual(self.main("resume", "farewell"), 0)
        self.assertEqual(len(self.asked()), 1)

    def test_without_the_flag_nothing_leaves_the_machine(self):
        self.assertEqual(self.solve(), 0, self.out + self.err)
        self.assertEqual(self.asked(), [])
        self.assertEqual(sh(self.origin, "for-each-ref", "refs/heads/factory"), "")

    def test_a_run_that_failed_and_was_resumed_still_ends_in_its_pull_request(self):
        self.cfg["max_node_retries"] = 0
        good = lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []}   # noqa: E731
        down = {"now": True}

        def review(ws, n):
            if down["now"]:
                raise change.nodes.AgentFailed("boom")
            return good(ws, n)
        self.assertEqual(self.solve("--open-pr", review=review), 1)
        self.assertEqual(self.asked(), [])
        down["now"] = False
        self.assertEqual(self.main("resume", "farewell", "--retry"), 0, self.out + self.err)
        self.assertEqual(len(self.asked()), 1)

    def test_a_pull_request_that_could_not_be_opened_is_said_and_opened_later_without_a_new_run(self):
        (self.root / "gh-down").touch()
        self.assertEqual(self.solve("--open-pr"), 2)
        self.assertIn("not logged in", self.out)
        self.assertIn("factory resume farewell", self.out)
        (self.root / "gh-down").unlink()
        before = len(self.llm.calls)
        self.assertEqual(self.main("resume", "farewell"), 0, self.out + self.err)
        self.assertEqual((len(self.llm.calls), self.state()["solve"]["pr_url"]), (before, URL))

    def test_a_base_that_moved_into_a_conflict_opens_nothing(self):
        other = self.root / "other"
        sh(self.root, "clone", "-q", str(self.origin), str(other))
        tf.write(other, "app.py", "def greet(name):\n    return f'hello {name}'\n\n\ndef shout(name):\n    return name.upper()\n")
        sh(other, "commit", "-q", "-am", "somebody else's work")

        def review(ws, n):   # it lands while the run is under way
            sh(other, "push", "-q", "origin", "HEAD:main")
            return {"verdict": "ship", "summary": "good", "findings": []}
        self.assertEqual(self.solve("--open-pr", review=review), 2)
        self.assertIn("merge conflicts", self.out)
        self.assertEqual(self.asked(), [])

    def test_commits_of_the_owner_that_are_not_pushed_are_not_published_with_it(self):
        tf.write(self.target, "private.txt", "not yet\n")
        sh(self.target, "add", "-A")
        sh(self.target, "commit", "-q", "-m", "mine")
        self.assertIn("push them first", str(self.solve("--open-pr")))
        self.assertEqual((self.llm.calls, self.asked()), ([], []))   # found before anything is spent
        self.assertEqual(sh(self.origin, "for-each-ref", "refs/heads/factory"), "")

    def test_a_base_that_lost_commits_while_the_run_was_under_way_opens_nothing(self):
        tf.write(self.target, "more.txt", "x\n")
        sh(self.target, "add", "-A")
        sh(self.target, "commit", "-q", "-m", "mine")
        sh(self.target, "push", "-q", "origin", "HEAD:main")

        def review(ws, n):
            sh(self.origin, "update-ref", "refs/heads/main", "refs/heads/main~1")
            return {"verdict": "ship", "summary": "good", "findings": []}
        self.assertEqual(self.solve("--open-pr", review=review), 2, self.out + self.err)
        self.assertIn("1 commit(s) of yours", self.out)
        self.assertEqual(self.asked(), [])

    def test_an_issue_that_is_cut_is_said_in_the_log(self):
        issue = solve.IssueData(ref="#3", title="farewell", body="z" * 9000)
        with mock.patch.object(solve, "fetch_issue", return_value=issue):
            self.assertEqual(self.solve("--issue", "3", request=""), 0, self.out + self.err)
        self.assertIn("solve: [cut here: 1000 of 9000 characters of the issue's description were left out]", self.out)

    def test_a_remote_that_cannot_be_reached_stops_before_anything_is_spent(self):
        sh(self.target, "remote", "set-url", "origin", str(self.root / "gone.git"))
        self.assertIn("git fetch", str(self.solve("--open-pr")))
        self.assertEqual(self.llm.calls, [])


class ForeignProject(SolveBase):
    def test_the_delivered_commits_are_named_by_the_ticket(self):
        issue = solve.IssueData(ref="#3", title="Say goodbye too.", body="please")
        with mock.patch.object(solve, "fetch_issue", return_value=issue):
            self.assertEqual(self.solve("--issue", "3", request=""), 0, self.out + self.err)
        log = sh(self.target, "log", "--format=%B", "main..factory/farewell")
        self.assertIn("Say goodbye too\n", log + "\n")
        self.assertNotIn("001-", log)
        tip = sh(self.target, "rev-parse", "factory/farewell")
        self.assertEqual(self.state()["change"]["delivered"]["sha"], tip)
        self.assertEqual(self.main("deliver", "farewell"), 0, self.out + self.err)
        self.assertEqual(sh(self.target, "rev-parse", "factory/farewell"), tip)

    def test_a_deleted_branch_or_another_name_gets_the_renamed_commits(self):
        self.assertEqual(self.solve(), 0, self.out + self.err)
        tip = sh(self.target, "rev-parse", "factory/farewell")
        sh(self.target, "branch", "-q", "-D", "factory/farewell")
        self.assertEqual(self.main("deliver", "farewell"), 0, self.out + self.err)
        self.assertEqual(sh(self.target, "rev-parse", "factory/farewell"), tip)
        self.assertEqual(self.main("deliver", "farewell", "--as", "factory/other"), 0, self.out + self.err)
        self.assertEqual(sh(self.target, "rev-parse", "factory/other"), tip)

    def test_a_kill_at_the_push_leaves_the_state_saying_where_the_branch_is(self):
        def killed(*a, **k):
            raise KeyboardInterrupt
        with mock.patch.object(solve, "_push_and_open", killed):
            try:
                self.solve("--open-pr")
            except KeyboardInterrupt:
                pass
        self.assertEqual(self.state()["change"]["delivered"]["sha"], sh(self.target, "rev-parse", "factory/farewell"))

    def test_commits_that_could_not_be_renamed_are_not_published(self):
        with mock.patch.object(solve.pr_ready, "rewrite_messages", return_value=""):
            self.assertEqual(self.solve("--open-pr"), 2, self.out + self.err)
        self.assertEqual(self.asked(), [])
        self.assertIn("could not be rewritten", self.out)

    def test_a_project_with_rules_about_ai_needs_the_flag_before_a_pull_request(self):
        tf.write(self.target, "AI_POLICY.md", "Pull requests made with AI tools must say so.\n")
        sh(self.target, "add", "-A")
        sh(self.target, "commit", "-q", "-m", "policy")
        sh(self.target, "push", "-q", "origin", "HEAD:main")
        self.assertIn("--ai-rules-read", str(self.solve("--open-pr")))
        self.assertEqual((self.llm.calls, self.asked()), ([], []))
        self.assertIn('AI_POLICY.md: "Pull requests made with AI tools', self.out)
        self.assertEqual(self.solve("--open-pr", "--ai-rules-read"), 0, self.out + self.err)
        self.assertEqual(len(self.asked()), 1)

    def test_a_closed_issue_is_refused_before_anything_is_spent(self):
        issue = solve.IssueData(ref="#3", title="farewell", body="x", state="closed", assignees=("ann",))
        with mock.patch.object(solve, "fetch_issue", return_value=issue):
            self.assertIn("--closed-ok", str(self.solve("--issue", "3", request="")))
            self.assertEqual(self.llm.calls, [])
            self.assertEqual(self.solve("--issue", "3", "--closed-ok", request=""), 0, self.out + self.err)
        self.assertIn("assigned to ann", self.out)

    def test_a_fork_compares_with_upstream_and_opens_the_pull_request_there(self):
        upstream = self.root / "upstream.git"
        sh(self.root, "clone", "-q", "--bare", str(self.target), str(upstream))
        sh(self.target, "remote", "add", "upstream", str(upstream))
        tf.write(self.target, "news.txt", "x\n")
        sh(self.target, "add", "-A")
        sh(self.target, "commit", "-q", "-m", "upstream's news")
        sh(self.target, "push", "-q", "upstream", "HEAD:main")   # upstream has it and the fork has not: nothing to push first
        urls = {"origin": "https://github.com/me/r.git", "upstream": "https://github.com/o/r.git"}
        with mock.patch.object(solve, "_remote_url", lambda repo, name: urls[name]):
            self.assertEqual(self.solve("--open-pr"), 0, self.out + self.err)
        (args,) = self.asked()
        self.assertEqual((args[args.index("--repo") + 1], args[args.index("--head") + 1]), ("o/r", "me:factory/farewell"))
        self.assertEqual(sh(self.origin, "rev-parse", "factory/farewell"), sh(self.target, "rev-parse", "factory/farewell"))


class NamesSkips(SolveBase):
    def test_the_pull_request_names_each_new_skip_by_place_and_reason(self):
        def implement(ws, n):
            out = self.feature(ws, n)
            (ws / "note.py").write_text("# never call pytest.skip( here @someone\n")
            return out
        self.assertEqual(self.solve("--open-pr", implement=implement), 0, self.out + self.err)
        (args,) = self.asked()
        body = args[args.index("--body") + 1]
        self.assertIn("Skips this change adds:\n- `note.py:1`: it starts like a comment", body)
        self.assertNotRegex(body, r"(?<!`)@someone")


class SignsOff(SolveBase):
    signoffs = True

    def test_the_sign_offs_move_the_record_of_the_branch_too_and_are_told(self):
        self.assertEqual(self.solve(), 0, self.out + self.err)
        self.assertIn("Signed-off-by: Owner", sh(self.target, "log", "-1", "--format=%B", "factory/farewell"))
        self.assertEqual(self.state()["change"]["delivered"]["sha"], sh(self.target, "rev-parse", "factory/farewell"))
        self.assertIn("sign-offs", self.out)


class Bugs(SolveBase):
    def test_an_issue_with_a_bug_label_is_reproduced_first_and_the_pull_request_says_so(self):
        issue = solve.IssueData(ref="#12", title="greet keeps spaces", body="greet(' a ')", labels=("kind/bug",))
        with mock.patch.object(solve, "fetch_issue", return_value=issue):
            rc = self.solve("--issue", "12", "--open-pr", request="", diagnose=tb.reproduce, prd=tc.prd_writer(tc.change_prd(kind="fix", changes="greet")), implement=self.fix,
                            holdout=tc.writer(tb.STRIPS, tb.STRIPS_TAB))
        self.assertEqual(rc, 0, self.out + self.err)
        body = self.asked()[0][self.asked()[0].index("--body") + 1]
        self.assertIn("Closes #12", body)
        self.assertIn("**Cause.** app.py:2 uses the name as it was given", body)
        self.assertIn("`tests/test_repro.py` reproduces the bug", body)

    def test_which_labels_mean_a_bug(self):
        def bug(*labels):
            return solve.is_bug(solve.IssueData(ref="#1", title="t", body="", labels=labels))
        self.assertTrue(all(bug(x) for x in ("bug", "Bug", "kind/bug", "type: regression", "bug 🐛")))
        self.assertFalse(any(bug(x) for x in ("enhancement", "debugger", "ladybug-ui")))
        yes = ("bug", "Bug", "kind/bug", "type: bug", "type::bug", "C-bug", "T-bug", "bug report", "confirmed bug", ":bug: bug", "regression", "type: regression", "defect")
        no = ("not a bug", "docs bug", "debugging", "bug bounty", "bugfix wanted?", "needs bug report")
        self.assertEqual({x: bug(x) for x in (*yes, *no)}, {**dict.fromkeys(yes, True), **dict.fromkeys(no, False)})


class IssueOfAnotherRepository(unittest.TestCase):
    def ref(self, origin: str, url: str) -> str:
        real = subprocess.run

        def run(cmd, *a, **k):
            if cmd[0] == "git":
                return real(cmd, *a, **k)
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"title": "t", "body": "b"}), "")
        with tempfile.TemporaryDirectory() as d:
            real(["git", "init", "-q", d], check=True)
            real(["git", "remote", "add", "origin", origin], cwd=d, check=True)
            with mock.patch.object(solve.subprocess, "run", run):
                return solve.fetch_issue(url, Path(d)).ref

    def test_the_pull_request_names_the_repository_when_it_is_another(self):
        url = "https://github.com/up/stream/issues/5"
        for origin, want in (("https://github.com/me/fork.git", "up/stream#5"), ("git@github.com:me/fork.git", "up/stream#5"), ("ssh://git@github.com/me/fork", "up/stream#5"),
                             ("git@github.com:Up/Stream.git", "#5"), ("https://github.com/up/stream", "#5"), ("/srv/git/stream.git", "up/stream#5"), ("work:up/other", "up/stream#5"),
                             ("git@github.com-work:me/fork.git", "up/stream#5"), ("ssh://git@ssh.github.com:443/me/fork.git", "up/stream#5"), ("https://ghe.corp/me/fork", "up/stream#5")):
            self.assertEqual(self.ref(origin, url), want, origin)
        self.assertEqual(self.ref("git@gitlab.com:me/fork.git", "https://gitlab.com/group/sub/proj/-/issues/5"), "group/sub/proj#5")


class Bounds(unittest.TestCase):
    def test_what_the_operator_wrote_is_refused_and_never_cut(self):
        with self.assertRaisesRegex(ValueError, "90021 characters.*limit is 19800"):
            solve.compose_request(request="x" * 90_000)
        with tempfile.TemporaryDirectory() as d:
            ref = Path(d) / "ref.md"
            ref.write_text("a" * 7000)
            with self.assertRaisesRegex(ValueError, "7000 characters; the limit is 6000"):
                solve.read_references([ref])

    def test_a_long_issue_is_cut_with_a_line_that_says_how_much(self):
        for body, request, left in ((9000, "", 1000), (8000, "y" * 14_800, None)):
            said: list[str] = []
            issue = solve.IssueData(ref="#1", title="t", body="z" * body, comments=("c" * 900,) * 5)
            got = solve.compose_request(request=request, issue=issue, said=said)
            self.assertLessEqual(len(got), change.MAX_REQUEST)
            self.assertIn(request, got)
            (line,) = said
            self.assertIn(line, got)
            self.assertIn(f"{left or body - got.count('z')} of {body} characters of the issue's description were left out", line)


if __name__ == "__main__":
    unittest.main()
