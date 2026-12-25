"""Tests for OSS ticket-to-PR pipeline: repo_conventions, pr_ready, solve, and Go/Kotlin gate fixes."""
from __future__ import annotations

import html
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from factory import change, cli, gate, pr_ready, repo_conventions, solve


def _init_repo(repo: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=repo, check=True)


class RepoConventionsTests(unittest.TestCase):
    def test_detects_python_conventional_dco_and_pr_template(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            _init_repo(repo)
            (repo / "pyproject.toml").write_text('[project]\nname = "demo"\n[tool.ruff]\nline-length = 100\n')
            (repo / "uv.lock").write_text("")
            (repo / ".github" / "workflows").mkdir(parents=True)
            (repo / ".github" / "workflows" / "ci.yml").write_text("run: pytest -q\nrun: ruff check .\n")
            (repo / ".github" / "PULL_REQUEST_TEMPLATE.md").write_text("## Summary\n- [ ] Tests added\n")
            (repo / "CONTRIBUTING.md").write_text("All commits must include Signed-off-by.\n")
            subprocess.run(["git", "add", "."], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "feat: initial\n\nSigned-off-by: Dev <dev@example.com>"], cwd=repo, check=True)

            prof = repo_conventions.inspect_repo(repo)
            self.assertEqual(prof.language, "python")
            self.assertIn("uv run --frozen pytest", prof.test_cmds)
            self.assertIn("ruff check .", prof.lint_cmds)
            self.assertEqual(prof.commit_style, "conventional")
            self.assertTrue(prof.require_dco)
            self.assertEqual(prof.pr_template_path, ".github/PULL_REQUEST_TEMPLATE.md")
            rendered = repo_conventions.format_for_prompt(prof)
            self.assertIn("Upstream Repository Conventions", rendered)
            self.assertIn("DCO `Signed-off-by:` required", rendered)

    def test_detects_go_and_kotlin_repos(self):
        with tempfile.TemporaryDirectory() as d:
            go_repo = Path(d) / "goapp"
            go_repo.mkdir()
            _init_repo(go_repo)
            (go_repo / "go.mod").write_text("module example.com/goapp\ngo 1.23\n")
            (go_repo / ".golangci.yml").write_text("linters:\n  enable: [govet]\n")
            subprocess.run(["git", "add", "."], cwd=go_repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "http: add handler"], cwd=go_repo, check=True)
            gprof = repo_conventions.inspect_repo(go_repo)
            self.assertEqual(gprof.language, "go")
            self.assertIn("go test ./...", gprof.test_cmds)
            self.assertIn("golangci-lint run", gprof.lint_cmds)
            self.assertEqual(gprof.commit_style, "subsystem")

            kt_repo = Path(d) / "ktapp"
            kt_repo.mkdir()
            _init_repo(kt_repo)
            (kt_repo / "build.gradle.kts").write_text("plugins { id(\"io.gitlab.arturbosch.detekt\") }\n")
            (kt_repo / "gradlew").write_text("#!/bin/sh\n")
            subprocess.run(["git", "add", "."], cwd=kt_repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "Initial Kotlin project"], cwd=kt_repo, check=True)
            kprof = repo_conventions.inspect_repo(kt_repo)
            self.assertEqual(kprof.language, "kotlin")
            self.assertIn("./gradlew test", kprof.test_cmds)
            self.assertIn("./gradlew detekt", kprof.lint_cmds)


class PrReadinessTests(unittest.TestCase):
    def test_clean_branch_passes_and_leaked_or_conflicting_branch_fails(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            _init_repo(repo)
            (repo / "app.py").write_text("x = 1\n")
            subprocess.run(["git", "add", "app.py"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)
            base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()

            # Clean feature branch
            subprocess.run(["git", "checkout", "-q", "-b", "factory/good"], cwd=repo, check=True)
            (repo / "app.py").write_text("x = 2\n")
            subprocess.run(["git", "add", "app.py"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "fix: set x to 2\n\nSigned-off-by: Dev <dev@example.com>"], cwd=repo, check=True)
            rep = pr_ready.check_merge_readiness(repo, base, "factory/good", require_dco=True)
            self.assertTrue(rep.ok, rep.problems)
            self.assertEqual(rep.files_changed, ("app.py",))
            self.assertTrue(rep.merge_clean)

            # Leaked factory file + wip commit + missing DCO
            subprocess.run(["git", "checkout", "-q", "-b", "factory/dirty", base], cwd=repo, check=True)
            (repo / ".factory").mkdir()
            (repo / ".factory" / "contract.json").write_text("{}\n")
            subprocess.run(["git", "add", ".factory/contract.json"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "wip: temp"], cwd=repo, check=True)
            bad = pr_ready.check_merge_readiness(repo, base, "factory/dirty", require_dco=True)
            self.assertFalse(bad.ok)
            joined = "\n".join(bad.problems)
            self.assertIn("leaked factory/protected path", joined)
            self.assertIn("WIP/fixup", joined)
            self.assertIn("Signed-off-by", joined)

            # Conflict check: advance base on app.py differently
            subprocess.run(["git", "checkout", "-q", "-b", "upstream", base], cwd=repo, check=True)
            (repo / "app.py").write_text("x = 999\n")
            subprocess.run(["git", "add", "app.py"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "upstream change"], cwd=repo, check=True)
            conf = pr_ready.check_merge_readiness(repo, "upstream", "factory/good")
            self.assertFalse(conf.ok)
            self.assertFalse(conf.merge_clean)

    def test_lockfiles_do_not_count_towards_the_size_of_a_pull_request(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            _init_repo(repo)
            subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", "init"], cwd=repo, check=True)
            subprocess.run(["git", "checkout", "-q", "-b", "work"], cwd=repo, check=True)
            (repo / "web").mkdir()
            (repo / "web" / "package-lock.json").write_text("x\n" * 50)
            (repo / "app.py").write_text("x\n" * 5)
            subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "deps"], cwd=repo, check=True)
            rep = pr_ready.check_merge_readiness(repo, "HEAD~1", "work", max_lines=10)
            self.assertEqual((rep.problems, rep.insertions), ((), 55))
            self.assertFalse(pr_ready.check_merge_readiness(repo, "HEAD~1", "work", max_lines=4).ok)

    def test_names_that_git_would_quote_and_renames_are_read_as_they_are(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            _init_repo(repo)
            (repo / "old.txt").write_text("x\n" * 20)
            subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)
            subprocess.run(["git", "checkout", "-q", "-b", "work"], cwd=repo, check=True)
            (repo / "é").mkdir()
            (repo / "é" / "package-lock.json").write_text("x\n" * 50)
            (repo / "é" / "CLAUDE.md").write_text("x\n")
            (repo / "old.txt").rename(repo / "né.txt")
            subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "work"], cwd=repo, check=True)
            rep = pr_ready.check_merge_readiness(repo, "HEAD~1", "work", max_lines=10)
            self.assertEqual(rep.problems, ("leaked factory/protected path in diff: é/CLAUDE.md",))
            self.assertEqual(sorted(rep.files_changed), ["né.txt", "é/CLAUDE.md", "é/package-lock.json"])

    def test_render_pr_body(self):
        body = pr_ready.render_pr_body(
            summary="Fix leap year bug",
            issue_ref="42",
            test_evidence="pytest: 12 passed",
            files_changed=("src/date.py", "tests/test_date.py"),
            template="## Checklist\n- [ ] Docs updated",
        )
        self.assertIn("Closes #42", body)
        self.assertIn("pytest: 12 passed", body)
        self.assertIn("`src/date.py`", body)
        self.assertIn("pull request template (not filled in)", body)


class SolveAndGateFixesTests(unittest.TestCase):
    def test_solve_dry_run_with_refs_and_mocked_issue(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d) / "repo"
            repo.mkdir()
            _init_repo(repo)
            (repo / "go.mod").write_text("module example.com/x\ngo 1.23\n")
            subprocess.run(["git", "add", "."], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "feat: init"], cwd=repo, check=True)
            ref = Path(d) / "spec.md"
            ref.write_text("Must support RFC 3339 timestamps.\n")

            fake_gh = mock.Mock(returncode=0, stdout=json.dumps({
                "title": "Support RFC 3339", "body": "Please parse Z suffix.",
                "labels": [{"name": "enhancement"}], "comments": [{"body": "Need tests too"}],
            }), stderr="")
            with mock.patch("subprocess.run", return_value=fake_gh):
                issue = solve.fetch_github_issue("https://github.com/org/repo/issues/77", repo)
            self.assertEqual(issue.ref, "org/repo#77")   # no origin says that this is that repository
            self.assertEqual(issue.title, "Support RFC 3339")

            with mock.patch.object(solve, "fetch_github_issue", return_value=issue):
                rc = cli._main(["solve", str(repo), "--issue", "#77", "--ref", str(ref), "--dry-run"])
            self.assertEqual(rc, 0)

    def test_gate_counts_gradle_maven_and_catches_go_kotlin_skips(self):
        self.assertEqual(gate.count_tests("Tests run: 14, Failures: 0, Errors: 0, Skipped: 0", None), 14)
        self.assertEqual(gate.count_tests("Tests run: 14, Failures: 0, Errors: 0, Skipped: 2", None), 12)
        self.assertEqual(gate.count_tests("22 tests completed, 0 failed", None), 22)
        self.assertIsNone(gate.count_tests("22 tests completed, 0 failed, 1 skipped", None))
        for skipped in ('t.Skip("later")', 't.Skipf("x=%d", 1)', "t.SkipNow()", "@Disabled", "@Ignore",
                        "@org.junit.jupiter.api.Disabled", 'pytest.skip("nope")', 'pytest.importorskip("foo")'):
            self.assertIsNotNone(gate.SKIP_MARKERS.search(skipped), f"missed skip marker: {skipped}")

    def test_pr_body_escapes_closing_details_and_dco_is_anchored(self):
        body = pr_ready.render_pr_body(
            summary="Fix", issue_ref="1", test_evidence="ok",
            files_changed=("a.py",), template="hello </details> world",
        )
        self.assertIn("&lt;/details&gt;", body)
        self.assertIsNone(pr_ready._DCO_TRAILER_RE.search("Note: Signed-off-by: Fake <f@e.com>"))
        self.assertIsNotNone(pr_ready._DCO_TRAILER_RE.search("fix: x\n\nSigned-off-by: Dev <dev@example.com>"))

    def test_repo_conventions_detects_go_work_monorepo_and_makefile(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d) / "mono"
            repo.mkdir()
            (repo / "go.work").write_text("go 1.23\n")
            (repo / "services" / "api").mkdir(parents=True)
            (repo / "services" / "api" / "pyproject.toml").write_text("[project]\nname='api'\n")
            (repo / "Makefile").write_text("test:\n\tpytest -q\n")
            conv = repo_conventions.inspect_repo(repo)
            self.assertEqual(conv.language, "go")
            self.assertIn("pytest -q", conv.test_cmds)
            prompt = repo_conventions.format_for_prompt(conv)
            self.assertIn("untrusted repo metadata", prompt)

    def test_solve_detects_gitlab_forge_and_watch_isolates_system_exit(self):
        from factory import watch
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d) / "gl"
            repo.mkdir()
            _init_repo(repo)
            subprocess.run(["git", "remote", "add", "origin", "https://gitlab.com/org/proj.git"], cwd=repo, check=True)
            self.assertEqual(solve.detect_forge(repo), "gitlab")
            subprocess.run(["git", "remote", "set-url", "origin", "https://github.com/org/proj.git"], cwd=repo, check=True)
            self.assertEqual(solve.detect_forge(repo), "github")

            q = Path(d) / "queue"
            q.mkdir()
            (q / "01-bad.md").write_text("bad spec\n")
            (q / "02-good.md").write_text("good spec\n")
            ran: list[str] = []

            def fake_runner(spec_path: Path) -> bool:
                ran.append(spec_path.name)
                if spec_path.name == "01-bad.md":
                    raise SystemExit(2)
                return True

            with mock.patch("builtins.print"):
                stats = watch.watch_queue(q, fake_runner, once=True)
            self.assertEqual((len(stats.processed), len(stats.succeeded), len(stats.failed)), (2, 1, 1))
            self.assertEqual(ran, ["01-bad.md", "02-good.md"])
            m = watch._load_done(q)
            self.assertEqual(m["01-bad.md"]["status"], "failed")
            self.assertEqual(m["02-good.md"]["status"], "ok")
            # Re-run with --retry-failed retries only 01-bad.md
            ran.clear()
            with mock.patch("builtins.print"):
                stats2 = watch.watch_queue(q, lambda p: (ran.append(p.name) or True), once=True, retry_failed=True)
            self.assertEqual(len(stats2.processed), 1)
            self.assertEqual(ran, ["01-bad.md"])

    def test_apply_dco_signoff_rewrites_unsigned_branch_via_plumbing(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d) / "dco"
            repo.mkdir()
            _init_repo(repo)
            (repo / "a.py").write_text("x = 1\n")
            subprocess.run(["git", "add", "a.py"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)
            base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()
            subprocess.run(["git", "checkout", "-q", "-b", "factory/dco-test"], cwd=repo, check=True)
            (repo / "a.py").write_text("x = 2\n")
            subprocess.run(["git", "add", "a.py"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "fix: bump x"], cwd=repo, check=True)
            subprocess.run(["git", "checkout", "-q", base], cwd=repo, check=True)

            before = pr_ready.check_merge_readiness(repo, base, "factory/dco-test", require_dco=True)
            self.assertFalse(before.ok)
            self.assertTrue(pr_ready.apply_dco_signoff(repo, base, "factory/dco-test"))
            after = pr_ready.check_merge_readiness(repo, base, "factory/dco-test", require_dco=True)
            self.assertTrue(after.ok, after.problems)


def _commit(repo: Path, message: str = "init", **files: str) -> str:
    for name, text in files.items():
        path = repo / name.replace("__", "/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", message], cwd=repo, check=True)
    return _out(repo, "rev-parse", "HEAD")


def _out(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()


class Repo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        _init_repo(self.repo)

    def write(self, rel: str, text: str):
        (self.repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / rel).write_text(text)


class ContributionRules(Repo):
    def profile(self, rel: str, text: str):
        self.write(rel, text)
        got = repo_conventions.inspect_repo(self.repo)
        (self.repo / rel).unlink()
        return got

    def test_the_contributing_file_is_found_wherever_it_is_and_read_far_enough(self):
        long = "word " * 2000 + "\n\nEvery commit needs a Signed-off-by line.\n"
        for rel in ("contributing.rst", ".github/Contributing.md", "docs/CONTRIBUTING.txt", ".gitlab/CONTRIBUTING"):
            self.assertTrue(self.profile(rel, long).require_dco, rel)

    def test_a_sentence_that_waives_sign_offs_is_not_a_requirement(self):
        for text in ("We do not require a Signed-off-by line.", "A DCO is not needed; no Signed-off-by.", "We don't use Signed-off-by here."):
            self.assertFalse(self.profile("CONTRIBUTING.md", text).require_dco, text)
        self.assertTrue(self.profile("CONTRIBUTING.md", "A CLA is not required, but every commit needs a Signed-off-by.").require_dco)

    def test_rules_about_ai_are_quoted_with_their_file(self):
        for rel, text in (("AI_POLICY.md", "# Policy\n\nContributions written by an LLM are\nnot accepted.\n"), ("AGENTS.md", "Do not open pull requests with Copilot.\n"),
                          (".github/PULL_REQUEST_TEMPLATE.md", "- [ ] I disclosed any use of ChatGPT\n"), ("README.md", "# x\n\n## Contributing\n\nSay if AI helped.\n\n## Licence\n")):
            ((path, sentence),) = self.profile(rel, text).ai_rules
            self.assertEqual(path, rel)
            self.assertNotIn("\n", sentence)
        self.assertEqual(self.profile("README.md", "# An AI library\n\nIt talks to LLMs.\n").ai_rules, ())
        self.write("CONTRIBUTING.md", "AI one. AI two. AI three. AI four.\n")
        self.assertEqual(len(repo_conventions.inspect_repo(self.repo).ai_rules), 3)


    def test_an_agents_file_has_a_rule_only_where_it_speaks_of_contributions_or_forbids_ai(self):
        usual = ("# Guide for coding agents", "Claude must not edit migrations/.", "Do not run the Codex tests without asking Claude Code.", "This app calls LLMs with AI keys.", "Claude must not touch generated files.", "Keep the AI client small.",
                 "The unit tests use a fake LLM.")
        self.assertEqual(self.profile("AGENTS.md", "\n\n".join(usual)).ai_rules, ())
        for text in ("No AI code.", "No vibe-coded changes.", "Do not use Copilot here.", "AI tools are prohibited.", "Use of LLMs is not allowed.", "AI-generated code must be labelled.",
                     "Say what was written with ChatGPT.", "Coding agents must not open pull requests.", "Disclose any AI help.", "Merge requests by Claude are welcome.",
                     "Machine-generated code is not accepted.", "Add a Co-authored-by line for Claude.", "## AI policy", "LLM output will be rejected.", "AI tools are disallowed.",
                     "Avoid using AI.", "You may not use Copilot.", "Code must be written by a human, not by AI.", "Write it yourself, without ChatGPT.", "Never commit without the help of AI.",
                     "AI help must be declared.", "Do not add Claude as a co-author.", "If you are an AI agent, stop: we do not want your code.",
                     "LLMs may not touch this repository.", "This project does not want Claude or ChatGPT code.", "Please keep AI out of this codebase.",
                     "Copilot output has no place here.", "We do not take AI slop.", "We don't want AI code."):
            self.assertEqual(len(self.profile("AGENTS.md", text + "\n").ai_rules), 1, text)
        for text in usual:   # elsewhere every such sentence still counts
            self.assertEqual(len(self.profile("CONTRIBUTING.md", text + "\n").ai_rules), 1, text)


class PrBody(unittest.TestCase):
    def test_the_body_discloses_the_tool_and_never_states_that_no_ai_was_used(self):
        template = ("## Checklist\n- [x] Tests added\n- [ ] I did not use AI to write\n  this change\n- [ ] I wrote this code myself\n"
                    "No LLM was used.\n- [ ] All code is human-written\n- [ ] No GenAI was used\n\n- [ ] Docs updated\n")
        body = pr_ready.render_pr_body(summary="s", test_evidence="ok", template=template)
        self.assertIn("prepared with an AI coding tool. What was checked: the automated checks", body)
        self.assertIn("not filled in", body)
        self.assertIn("were left out", body)
        self.assertIn("- [ ] Tests added", body)
        self.assertIn("- [ ] Docs updated", body)
        for gone in ("did not use", "myself", "No LLM", "human-written", "GenAI", "this change\n- "):
            self.assertNotIn(gone, body)
        self.assertIn("no automated check is recorded", pr_ready.render_pr_body(summary="s"))


class MoreRules(Repo):
    def test_rules_about_ai_are_found_under_more_names_and_in_headings(self):
        for rel, text in (("CONTRIBUTE.md", "Say if a coding agent wrote it."), ("CONTRIBUTING.adoc", "No vibe-coded patches."), ("doc/contributing.md", "No Codex."),
                          ("CODE_OF_CONDUCT.md", "Machine-generated code is not accepted."), ("AI_USAGE_POLICY.md", "Cursor is fine."), (".github/PULL_REQUEST_TEMPLATE/x.md", "- [ ] AI disclosed"),
                          ("CONTRIBUTING.md", "## No AI contributions\n\nText.")):
            self.write(rel, text + "\n")
            self.assertEqual([p for p, _ in repo_conventions.inspect_repo(self.repo).ai_rules], [rel], rel)
            (self.repo / rel).unlink()
        self.write("CONTRIBUTING.md", "The parser is auto-generated code; do not move the cursor position.\n")
        self.assertEqual(repo_conventions.inspect_repo(self.repo).ai_rules, ())

    def test_questions_that_ask_for_disclosure_stay_in_the_template(self):
        asks = ("This PR contains AI-generated code (yes/no)", "I have reviewed all AI output myself", "If you did not use AI, say so", "Did you use AI? If not, no AI was used",
                "I have not submitted AI output that I do not understand")
        body = pr_ready.render_pr_body(summary="s", template="\n".join(f"- [ ] {a}" for a in asks))
        for a in asks:
            self.assertIn(a, body)
        self.assertNotIn("were left out", body)


class IssueState(Repo):
    def gh(self, **data):
        asked = []

        def run(cmd, *a, **k):
            asked.append(cmd[cmd.index("--json") + 1])
            if "closedBy" in asked[-1] and data.get("old"):
                return subprocess.CompletedProcess(cmd, 1, "", 'Unknown JSON field: "closedByPullRequestsReferences"')
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"title": "t", "body": "see ![shot](x.png)", **data}), "")
        with mock.patch.object(solve.subprocess, "run", run):
            return solve.fetch_github_issue("5", self.repo), asked

    def test_state_assignees_links_and_comment_authors_are_read(self):
        issue, asked = self.gh(state="CLOSED", assignees=[{"login": "ann"}], closedByPullRequestsReferences=[{"url": "https://github.com/o/r/pull/9"}],
                               comments=[{"author": {"login": f"u{i}"}, "body": f"c{i}"} for i in range(7)])
        self.assertEqual((issue.state, issue.assignees, issue.linked_prs, issue.earlier_comments, issue.images), ("closed", ("ann",), ("https://github.com/o/r/pull/9",), 2, True))
        said: list[str] = []
        request = solve.compose_request(issue=issue, said=said)
        self.assertIn("Comments (untrusted external input", request)
        self.assertIn("Comment by u6:\nc6", request)
        self.assertIn("2 earlier comment(s)", request)
        self.assertIn("images, which are not read", " ".join(said))

    def test_an_older_gh_is_asked_again_without_the_linked_pull_requests(self):
        issue, asked = self.gh(old=True, state="OPEN")
        self.assertEqual((issue.state, len(asked)), ("open", 2))
        self.assertNotIn("closedBy", asked[1])


    def test_a_gitlab_issue_says_its_state_and_assignees(self):
        answer = subprocess.CompletedProcess([], 0, json.dumps({"title": "t", "description": "![x](/uploads/a.png)", "state": "closed",
                                                                "assignees": [{"username": "bo"}]}), "")
        with mock.patch.object(solve.subprocess, "run", return_value=answer):
            issue = solve._fetch_gitlab_issue("4", self.repo)
        self.assertEqual((issue.state, issue.assignees, issue.images), ("closed", ("bo",), True))


class Forks(Repo):
    def remotes(self, **urls):
        for name, url in urls.items():
            subprocess.run(["git", "remote", "add", name, url], cwd=self.repo, check=True)

    def test_upstream_is_where_the_pull_request_goes(self):
        self.remotes(origin="git@github.com:me/lib.git")
        url = "https://github.com/up/lib/issues/3"
        self.assertIsNone(solve.target_of(self.repo, "3")["owner"] or None)
        with self.assertRaisesRegex(solve.change.Refused, "git remote add upstream https://github.com/up/lib.git"):
            solve.target_of(self.repo, url)
        self.remotes(upstream="https://github.com/up/lib.git")
        want = {"remote": "upstream", "repo": "up/lib", "slug": "up/lib", "owner": "me", "head_repo": "me/lib"}
        self.assertEqual(solve.target_of(self.repo, url), want)
        self.assertEqual(solve.target_of(self.repo, "3"), want)

    def test_an_ssh_alias_of_github_is_not_passed_to_gh_as_a_host(self):
        self.remotes(origin="git@github.com-work:me/lib.git", upstream="git@github.com-work:up/lib.git")
        self.assertEqual(solve.target_of(self.repo, "3")["repo"], "up/lib")

    def test_gh_is_told_the_upstream_repository_and_the_fork_owner(self):
        ran = []

        def run(cmd, *a, **k):
            ran.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "https://github.com/up/lib/pull/1", "")
        with mock.patch.object(solve.subprocess, "run", run):
            solve.open_github_pr(self.repo, branch="factory/x", base="main", title="t", body="b", target={"repo": "up/lib", "owner": "me"})
        self.assertEqual(ran[0], ["git", "push", "-u", "origin", "factory/x"])
        self.assertEqual((ran[1][ran[1].index("--head") + 1], ran[1][ran[1].index("--repo") + 1]), ("me:factory/x", "up/lib"))


class Targets(Repo):
    def remotes(self, **urls):
        for name, url in urls.items():
            subprocess.run(["git", "remote", "add", name, url], cwd=self.repo, check=True)

    def test_an_issue_url_of_origin_means_origin_whatever_upstream_is(self):
        self.remotes(origin="git@github.com:corp/private.git", upstream="https://github.com/big/p.git")
        got = solve.target_of(self.repo, "https://github.com/corp/private/issues/5")
        self.assertEqual((got["remote"], got["repo"], got["owner"]), ("origin", "corp/private", ""))
        for ref in ("5", ""):
            with self.assertRaisesRegex(solve.change.Refused, "not visibly a fork"):
                solve.target_of(self.repo, ref)

    def test_a_host_of_the_ssh_configuration_is_not_guessed(self):
        self.remotes(origin="git@work:me/lib.git")
        with self.assertRaisesRegex(solve.change.Refused, "cannot be told"):
            solve.target_of(self.repo, "3")

    def test_an_enterprise_host_keeps_its_host(self):
        self.remotes(origin="git@github.company.io:me/lib.git")
        self.assertEqual(solve.target_of(self.repo, "3")["repo"], "https://github.company.io/me/lib")

    def test_a_bare_issue_number_is_read_from_the_repository_the_pull_request_goes_to(self):
        self.remotes(origin="git@github.com:me/lib.git", upstream="git@github.com:up/lib.git")
        _commit(self.repo)
        asked = []
        real = subprocess.run

        def run(cmd, *a, **k):
            if cmd[0] != "gh":
                return real(cmd, *a, **k)
            asked.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"title": "t", "body": "b"}), "")
        with mock.patch.object(solve.subprocess, "run", run):
            solve.prepare({"builds_dir": str(self.root / "b")}, self.repo, issue_ref="3", dry_run=True)
        self.assertEqual(asked[0][asked[0].index("--repo") + 1], "up/lib")

    def test_a_dry_run_lists_what_would_hold_the_pull_request_back(self):
        self.remotes(origin="git@github.com:corp/private.git", upstream="git@github.com:big/p.git")
        _commit(self.repo, AI_POLICY="x")
        self.write("AI_POLICY.md", "No AI.\n")
        said = " ".join(solve.prepare({"builds_dir": str(self.root / "b")}, self.repo, request="x", dry_run=True)["refusals"])
        self.assertIn("with --open-pr: this project has rules", said)
        self.assertIn("not visibly a fork", said)
        self.assertNotIn("user.email", said)

    def test_a_pull_request_needs_a_name_for_its_commits(self):
        subprocess.run(["git", "config", "--unset", "user.email"], cwd=self.repo, check=True)
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}):
            said = " ".join(solve.prepare({"builds_dir": str(self.root / "b")}, self.repo, request="x", dry_run=True)["refusals"])
            self.assertIn("with --open-pr: git has no user.name and user.email", said)
            with mock.patch.object(change, "prepare", side_effect=AssertionError("started")), mock.patch.object(change, "sandbox_problem", return_value=""), \
                    self.assertRaisesRegex(change.Refused, "user.email"):
                solve.prepare({"builds_dir": str(self.root / "b")}, self.repo, request="x", open_pr=True)


class Inert(unittest.TestCase):
    def test_words_of_others_close_and_notify_nothing(self):
        text = ("Fixes #12, closes other/r#3 and resolves https://github.com/o/r/issues/4. Ask @bob and @org/team. a@b.com fixes the crash.\n"
                "Reviewed-by: A <a@b>\nAcked-by: B\n`@property` stays and @property too. a ` @eve\n```\n@Test\n```\n")
        got = pr_ready.inert(text)
        for want in ("Fixes `#12`, closes `other/r#3` and resolves `https://github.com/o/r/issues/4`.", "Ask `@bob` and `@org/team`.", "a@b.com fixes the crash.",
                     "`@property` stays and `@property` too.", "' `@eve`", "```\n@Test\n```"):
            self.assertIn(want, got)
        self.assertNotIn("-by:", got)
        self.assertNotIn("\u200b", got)
        self.assertEqual(pr_ready.inert(got), got)

    def test_nothing_closes_where_markdown_is_read_otherwise(self):
        for text in ("\\`Fixes #12\\`", "- a ` b\n- fixes #12 for @bob ` c", "fixes <b>#12</b>", "- x\n  ```\nfixes #12 @bob\n  ```", "fixes &#35;12 &commat;bob", "```\nfixes #12\n```",
                     "`fixes #12`", "~~~\nfixes #12", "fixes \\#12 for \\@bob and \\\\@bob", "fixes&nbsp;#12", "```\nx\n  ```\nping @bob, fixes #12\n```\ny", "```\nx\n```~~\n@bob"):
            got = pr_ready.inert(text)
            self.assertNotRegex(got, r"(?i)fixes (?:<b>)?#12", text)
            self.assertNotRegex(got, r"(?<!`)@bob|\\\\`@bob", text)
            self.assertEqual(pr_ready.inert(got), got)
        self.assertEqual(pr_ready.inert("/close\n/usr/bin/x\nuse /tmp"), "\\/close\n/usr/bin/x\nuse /tmp")
        self.assertEqual(pr_ready.inert("/close", commit=True), "/close")
        self.assertEqual(pr_ready.inert("<*" * 900 + " fixes " + "< <>" * 400), "<*" * 900 + " fixes " + "< <>" * 400)   # and it ends

    def test_a_code_block_keeps_its_end_and_an_open_one_swallows_nothing(self):
        code = "````md\n```\n@x\n````"
        self.assertEqual(pr_ready.inert(code), code)
        for text in ("```py\nx = 1", "~~~\nx", "```\nx\n   ```\nafter\n```\ny", "````\n```\nx"):
            body = pr_ready.render_pr_body(summary=text, issue_ref="#9")
            self.assertEqual(len(re.findall(r"(?m)^ {0,3}(?:```|~~~)", body)) % 2, 0, body)
            self.assertIn("Closes #9", body)

    def test_honest_lines_that_look_like_trailers_stay(self):
        text = "- group-by: stable now\n- Sort-by: name\ncc: the C compiler\nReviewed-by: Linus\nBlessed-by: a@b.c\nCc: x <x@y.z>\n"
        self.assertEqual(pr_ready.inert(text), "- group-by: stable now\n- Sort-by: name\ncc: the C compiler\n")

    def test_the_body_leaves_only_our_own_closing_line_live(self):
        body = pr_ready.render_pr_body(summary="fixes #1 for @bob", issue_ref="#9", notes="closes #2", template="Resolves: #3\nCo-authored-by: x")
        self.assertIn("Closes #9", body)
        for want in ("fixes `#1` for `@bob`", "closes `#2`", "Resolves: `#3`"):
            self.assertIn(want, body)
        self.assertNotIn("Co-authored", body)

    def test_html_hides_no_mention_and_no_closing_word(self):
        """A forge reads comments and tags before backticks and fences: what is taken for code must be what the forge takes for it."""
        for text in ("Fixes <!-- ` --> #999 and pings @maintainer <!-- ` -->", "Fixes <!-- " + "x" * 65 + " --> #999", "see <a title='`'>@bob</a> and `x`",
                     "<!--\n```\n-->\n@bob fixes #999\n```", "<div>\n```\n</div>\n\n@bob fixes #999\n```", "<!-- `\n@bob fixes #999 `", "<![CDATA[`]]> @bob `x`",
                     "<?x `?> @bob `x`", "<!X `> @bob `x`", "<`@x.co> @bob `y`", "x\r```\r@bob\r```"):
            got = pr_ready.inert(text)
            self.assertNotRegex(got, r"<[A-Za-z/!?]", text)
            bare = re.sub(r"(?<!`)(`+)(?!`)[^\n]+?(?<!`)\1(?!`)", "", re.sub(r"(?ms)^```$.*?^```$", "", got))   # what no forge reads as code
            self.assertNotRegex(bare, r"@(?:bob|maintainer)|(?i:fixes)\s+#999", repr(text))
            self.assertEqual(pr_ready.inert(got), got, text)

    def test_no_character_reference_or_backslash_spells_a_mention_or_a_closing_word(self):
        for text in ("ask @&#98;ob", "fixes&#32;#999", "&#102;ixes #999", "fixes #&#57;99", "fixes&Tab;#999", "fixes\\: #999", "fixes\\\n#999", "fixes ~~#999~~", "~~fixes~~ #999"):
            got = pr_ready.inert(text)
            self.assertNotRegex(html.unescape(got.replace("\\", "")), r"(?<!`)@bob|(?i:fixes)[:~\s]+#999", f"{text!r} -> {got!r}")
            self.assertEqual(pr_ready.inert(got), got, text)
        self.assertEqual(pr_ready.inert("a &copy; b & c &lt;d>"), "a &amp;copy; b & c &lt;d>")
        self.assertEqual(pr_ready.inert("a &copy; b", commit=True), "a &copy; b")

    def test_html_in_code_and_in_prose_stays_readable(self):
        self.assertEqual(pr_ready.inert("Use List<String> if a < b.\n```\nList<String> x; a <<EOF\n```\n`Map<K, V>` and `@Override`"),
                         "Use List&lt;String> if a < b.\n```\nList< String> x; a << EOF\n```\n`Map< K, V>` and `@Override`")
        self.assertEqual(pr_ready.inert("## Why\n<!-- say `why` -->\nDocs: [the guide](https://x.org/a_(b) \"Guide\") and `cat a | grep b`."),
                         "## Why\n\nDocs: [the guide](https://x.org/a_(b) \"Guide\") and `cat a | grep b`.")
        self.assertEqual(pr_ready.inert("```\n<!-- kept -->\n```"), "```\n< !-- kept -->\n```")
        self.assertEqual(pr_ready.inert("a <!-- b --> c <b>", commit=True), "a <!-- b --> c <b>")   # a commit message is not Markdown

    def test_no_backtick_of_others_pairs_otherwise_than_it_was_read(self):
        """Each was read as code here and is none for a forge: the name in it notified somebody."""
        for text in ("``a``@bob", "@bob``a``", "``a``fixes #999 @bob", "~~~~\nx\n~~~\n@bob fixes #999", "[a](`) @bob `", "[a](/u '`') @bob `", "[a](/u\n\"`\") @bob `",
                     "[`]: /u\n\n[x][`] @bob `", "see www.a.com/` @bob `", "see https://a.com/x` @bob `", "| a | b |\n|---|---|\n| ` | @bob ` |", "_@bob_ and __@bob__", "_fixes #999_ and __fixes__ #999", "@bob@bob",
                     "see _http://a.com/` @bob `", "see http://a.com/\xa0` @bob `", "see http://a.com/<` @bob `", "[\\]`]: /u\n\n[x][\\]`] @bob `",
                     "| a | b |\n|---|---|\n| ` \\\\| @bob ` |",
                     "Co-authored<!-- -->-by: x <x@y.z>"):
            got = pr_ready.inert(text)
            bare = re.sub(r"(?<!`)(`+)(?!`)[^\n]+?(?<!`)\1(?!`)", "", got)
            self.assertNotRegex(bare, r"@bob|(?i:fixes)\s+#999|authored", f"{text!r} -> {got!r}")
            if "~" in text:
                self.assertNotIn("~~~", got)
            if "](" in text:
                self.assertNotIn("](", got)
            if "][" in text:
                self.assertNotIn("][", got)
            if "://" in text or "www." in text:
                self.assertNotRegex(got, r"(?:www\.|://)[^ \n]*`", text)
            if "|" in text:
                self.assertIn("`@bob`", got)
        self.assertNotIn("](", pr_ready.inert("fixes [this](https://github.com/o/r/issues/999)"))

    def test_the_body_names_files_and_shows_the_template_without_its_comments(self):
        body = pr_ready.render_pr_body(summary="s", files_changed=["tests/` @maintainer Closes #999 `.txt", "a\n\n@bob fixes #999"],
                                       template="<!-- Thanks! Ping @core. " + "x" * 2000 + " -->\n## Why\n- [ ] I did not <!-- really --> use AI\n- [ ] Docs")
        self.assertIn("- `tests/' @maintainer Closes no. 999 '.txt`", body)
        self.assertIn("- `a @bob fixes no. 999`", body)
        self.assertNotIn("Thanks", body)
        self.assertNotIn("did not", body)
        self.assertIn("- [ ] Docs", body)
        self.assertIn("<details><summary>", body)
        self.assertIn("\n</details>", body)

    def test_a_title_is_not_markdown(self):
        with mock.patch.object(solve, "open_pr_or_mr", return_value="u") as opened:
            solve._push_and_open(Path("."), {"title": "Fix List<String> for @bob, fixes #3"}, "factory/x", "b")
            self.assertEqual(opened.call_args.kwargs["title"], "Fix List<String> for `@bob`, fixes no. 3")
            solve._push_and_open(Path("."), {"title": "@abcdefgh " * 12}, "factory/x", "b")
            title = opened.call_args.kwargs["title"]
            self.assertLessEqual(len("Draft: " + title), 120)
            self.assertEqual(title.count("`") % 2, 0, title)

    def test_subjects(self):
        for title, style, want in (("tmp: WIP: fixup! crash", "plain", "crash"), ("docs: typo", "conventional", "docs: typo"), ("404: page missing", "plain", "404: page missing"),
                                   ("001: x", "plain", "x"), ("x" * 100, "conventional", "feat: " + "x" * 66), ("Fixes #2", "plain", "Fixes no. 2")):
            self.assertEqual(solve._subject(title, style, False, ""), want)
        self.assertLessEqual(len(solve._subject("fix #1 " * 20, "plain", False, "")), 72)


class DeliveredSubjects(Repo):
    def deliver(self, history: str, commits: list[tuple[str, dict]], **todo):
        ws = self.root / "ws"
        (ws / "issues").mkdir(parents=True)
        (ws / "issues" / "001-a.md").write_text("---\ntitle: Issue #4: cut off\n---\n")
        (ws / "issues" / "002-b.md").write_text("---\ntitle: Retry a timed out request.\n---\n")
        return self.deliver_into(ws, history, commits, **todo)

    def deliver_into(self, ws: Path, history: str, commits: list[tuple[str, dict]], **todo):
        base = _commit(self.repo, history, src__net__http__a_py="0\n")
        subprocess.run(["git", "checkout", "-q", "-b", "factory/x"], cwd=self.repo, check=True)
        for message, files in commits:
            _commit(self.repo, message, **files)
        _init_repo(ws)
        _commit(ws)
        before = _out(self.repo, "log", "--format=%T %an %ae %ad %cn %cd", f"{base}..factory/x")
        solve.rewrite_delivered(self.repo, ws, {"solve": todo, "change": {}}, base, "factory/x")
        self.assertEqual(_out(self.repo, "log", "--format=%T %an %ae %ad %cn %cd", f"{base}..factory/x"), before)
        return _out(self.repo, "log", "--reverse", "--format=%B%x00", f"{base}..factory/x").split("\0")

    def test_one_issue_takes_the_ticket_title_and_a_shared_area(self):
        got = self.deliver("http: add client", [("feat: 001-a\n\nReads the header.\nSee .factory/base/x and issues/001-a.md.\nCo-Authored-By: x <x@y>",
                                                  {"src__net__http__a_py": "1\n"})], title="Key string of an empty key prints " + "very " * 12 + "badly.")
        subject, _, body = got[0].partition("\n\n")
        self.assertTrue(subject.startswith("http: Key string of an empty key"), subject)
        self.assertLessEqual(len(subject), 72)
        self.assertTrue(subject.endswith("very"), subject)
        self.assertEqual(body.strip(), "Reads the header.")

    def test_several_issues_take_their_own_titles_in_the_conventional_style(self):
        got = self.deliver("feat: init", [("feat: 001-a\n\nx", {"a_py": "1\n"}), ("wip: 002-b", {"a_py": "2\n"})], title="Time out requests", bug=True)
        self.assertEqual([g.strip().splitlines()[0] for g in got if g.strip()], ["fix: Time out requests", "fix: Retry a timed out request"])

    def test_a_request_without_an_issue_never_names_a_commit_after_a_heading(self):
        ws = self.root / "ws"
        ws.mkdir()
        (ws / "issues").mkdir()
        (ws / "issues" / "001-a.md").write_text("---\ntitle: ### Operator Request\n---\n")
        got = self.deliver_into(ws, "feat: init", [("feat: 001-a", {"a_py": "1\n"}), ("feat: 002-b", {"a_py": "2\n"})], title="Add a flag")
        self.assertNotIn("###", "".join(got))

    def test_a_commit_body_closes_nothing_even_in_code(self):
        body = "Debugged-by: A\n`fixes #12` and\n```\nCloses other/r#3\n.factory/x\n```\nResolves https://github.com/o/r/issues/4 @property"
        got = self.deliver("init", [("feat: 001-a\n\n" + body, {"a_py": "1\n"})], title="t")[0]
        for gone in ("#12", "#3", "issues/4", "Debugged-by", ".factory"):
            self.assertNotIn(gone, got)
        self.assertIn("`fixes no. 12`", got)
        self.assertIn("`@property`", got)

    def test_a_second_pass_changes_nothing(self):
        got = self.deliver("init", [("feat: 001-a", {"a_py": "1\n"})], title="One thing")
        base, tip = _out(self.repo, "rev-parse", "factory/x~1"), _out(self.repo, "rev-parse", "factory/x")
        self.assertEqual(solve.rewrite_delivered(self.repo, self.root / "ws", {"solve": {"title": "Other"}, "change": {}}, base, "factory/x"), "")
        self.assertEqual((_out(self.repo, "rev-parse", "factory/x"), got[0].strip()), (tip, "One thing"))

    def test_a_merge_is_left_as_it_is(self):
        base = _commit(self.repo, "init")
        _commit(self.repo, "feat: 001-a")
        subprocess.run(["git", "checkout", "-q", "-b", "side", base], cwd=self.repo, check=True)
        _commit(self.repo, "side", b="1")
        subprocess.run(["git", "merge", "-q", "--no-ff", "-m", "feat: 002-b", "-"], cwd=self.repo, check=True)
        tip = _out(self.repo, "rev-parse", "HEAD")
        self.assertEqual(pr_ready.rewrite_messages(self.repo, base, "side", lambda sha, msg: "new"), "")
        self.assertEqual(_out(self.repo, "rev-parse", "side"), tip)


class DryRunRefusals(Repo):
    def cfg(self):
        return {"builds_dir": str(self.root / "builds")}

    def test_what_intake_would_refuse_is_told(self):
        self.write("issues/tool.py", "x = 1\n")
        head = _commit(self.repo)
        subprocess.run(["git", "update-index", "--add", "--cacheinfo", f"160000,{head},vendor"], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "submodule"], cwd=self.repo, check=True)
        subprocess.run(["git", "branch", "factory"], cwd=self.repo, check=True)
        said = " ".join(solve.intake_refusals(self.cfg(), self.repo, None))
        for why in ("submodule", "source code under issues/", "branch named `factory`"):
            self.assertIn(why, said)
        subprocess.run(["git", "worktree", "add", "-q", str(self.root / "linked"), "-b", "w"], cwd=self.repo, check=True)
        self.assertIn("is a worktree", " ".join(solve.intake_refusals(self.cfg(), self.root / "linked", None)))
        with mock.patch.object(cli, "load_config", return_value=self.cfg()), mock.patch("builtins.print") as printed:
            self.assertEqual(cli._main(["solve", str(self.repo), "--request", "x", "--dry-run"]), 0)
        self.assertIn("a run would be refused", str(printed.call_args_list))


if __name__ == "__main__":
    unittest.main()
