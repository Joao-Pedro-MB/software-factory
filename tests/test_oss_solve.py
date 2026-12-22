"""Tests for OSS ticket-to-PR pipeline: repo_conventions, pr_ready, solve, and Go/Kotlin gate fixes."""
from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from factory import cli, gate, pr_ready, repo_conventions, solve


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
            self.assertIn("uv run pytest", prof.test_cmds)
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
        self.assertIn("Upstream PR Template Reference", body)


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
            self.assertEqual(issue.ref, "#77")
            self.assertEqual(issue.title, "Support RFC 3339")

            with mock.patch.object(solve, "fetch_github_issue", return_value=issue):
                rc = cli._main(["solve", str(repo), "--issue", "#77", "--ref", str(ref), "--dry-run"])
            self.assertEqual(rc, 0)

    def test_gate_counts_gradle_maven_and_catches_go_kotlin_skips(self):
        self.assertEqual(gate.count_tests("Tests run: 14, Failures: 0, Errors: 0, Skipped: 0", None), 14)
        self.assertEqual(gate.count_tests("22 tests completed, 0 failed", None), 22)
        for skipped in ('t.Skip("later")', 't.Skipf("x=%d", 1)', "t.SkipNow()", "@Disabled", "@Ignore"):
            self.assertIsNotNone(gate.SKIP_MARKERS.search(skipped), f"missed skip marker: {skipped}")


if __name__ == "__main__":
    unittest.main()
