"""Files an implement session leaves behind and the orchestrator would commit: what the stacks' scaffold ignores (the outputs of the tools the gate
runs), and the files an attempt added that nothing refers to (`factory/leftovers.py`: told to the implementer once, listed for the review and in the
report). Every session is a fake one."""
from __future__ import annotations

import fnmatch
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import test_factory as tf
from factory import gitops, leftovers, nodes, stacks
from factory.graph import END
from factory.llm import LLMResult

ROOT = Path(__file__).resolve().parent.parent

# What each stack's own tools write in the workspace (an explicit list: the tools' names are not in the stack definition). Python: pytest-cov
# (`--cov` in factory-py-test) writes `.coverage` (and `.coverage.<host>.<pid>` for parallel data), mypy, ruff, pytest and import-linter their caches,
# hypothesis its example database. Go: `go test -c` a binary, `-coverprofile`/`-o` a profile. Kotlin: Gradle's project and user-home caches, Kotlin's
# session directory and the build output.
TOOL_OUTPUTS = {
    "python": [".coverage", ".coverage.host.123.456", "htmlcov/index.html", "coverage.xml", ".pytest_cache/v/cache", ".mypy_cache/3.13/x.json",
               ".ruff_cache/0.1/x", ".import_linter_cache/x.data", ".hypothesis/examples/x", "app.egg-info/PKG-INFO"],
    "go": ["vendor/modules.txt", "app.test", "cover.out", "cpu.prof"],
    "kotlin": [".gradle/8/x.bin", ".gradle-home/caches/x", ".kotlin/sessions/x", "build/classes/x.class"],
}
# and what the stacks keep: a name that looks like an output and is a project's file
KEPT = {"python": [".coveragerc", ".importlinter", "src/app/coverage.py", "tests/htmlcov_test.py"], "go": ["internal/app/x_test.go", "testdata/golden.out"],
        "kotlin": ["src/main/kotlin/app/build/Builder.kt", "build.gradle.kts"]}


def ignored(lines: str, paths: list[str]) -> dict[str, bool]:
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["git", "init", "-q", d], check=True)
        (Path(d) / ".gitignore").write_text(lines)
        return {p: subprocess.run(["git", "-C", d, "check-ignore", "-q", "--no-index", p]).returncode == 0 for p in paths}


class StackIgnore(unittest.TestCase):
    def lines(self, name: str) -> tuple[stacks.Stack, str]:
        stack = stacks.load(ROOT / "stacks", name)
        return stack, nodes.DEFAULT_GITIGNORE + "\n".join(stack.gitignore) + "\n"

    def test_every_stacks_scaffold_ignores_what_its_tools_write(self):
        for name, paths in TOOL_OUTPUTS.items():
            stack, text = self.lines(name)
            self.assertEqual([p for p, ok in ignored(text, paths).items() if not ok], [], name)

    def test_what_the_setup_writes_is_ignored_too(self):   # derived from the definition: the directories `setup_outputs` names
        for name in TOOL_OUTPUTS:
            stack, text = self.lines(name)
            made = [o + "x" for o in stack.setup_outputs]
            self.assertEqual([p for p, ok in ignored(text, made).items() if not ok], [], name)

    def test_project_files_are_not_ignored(self):
        for name, paths in KEPT.items():
            stack, text = self.lines(name)
            self.assertEqual([p for p, ok in ignored(text, paths).items() if ok], [], name)

    def test_the_lines_reach_the_gitignore_once_and_survive_a_rewrite(self):
        stack = stacks.load(ROOT / "stacks", "python")
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            ctx = SimpleNamespace(ws=ws)
            (ws / ".gitignore").write_text("/.venv/")   # no newline at its end
            nodes.ignore_stack_outputs(ctx, {}, stack)
            nodes.ignore_stack_outputs(ctx, {}, stack)
            have = (ws / ".gitignore").read_text().splitlines()
            self.assertEqual(have[0], "/.venv/")
            self.assertEqual([x for x in have if x == "/.coverage"], ["/.coverage"])
            (ws / ".gitignore").write_text("node_modules/\n")   # a session wrote its own
            nodes.ignore_stack_outputs(ctx, {}, stack)
            self.assertIn("/.coverage", (ws / ".gitignore").read_text().splitlines())

    def test_a_change_run_keeps_staging_what_the_project_tracks(self):   # a Go project that commits its vendor/
        stack = stacks.load(ROOT / "stacks", "go")
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            gitops.init(ws)
            (ws / "vendor").mkdir()
            (ws / "vendor/modules.txt").write_text("# x\n")
            tf.commit_all(ws)
            nodes.ignore_stack_outputs(SimpleNamespace(ws=ws), {"change": {"slug": "x"}}, stack)
            (ws / "vendor/new.go").write_text("package x\n")
            (ws / "cover.out").write_text("x")
            status = gitops.git(ws, "status", "--porcelain", "-uall")
            self.assertIn("vendor/new.go", status)      # not excluded: the delivered branch needs it
            self.assertNotIn("cover.out", status)       # a line the project tracks nothing of still applies

    def test_a_change_run_leaves_the_owners_gitignore_alone(self):
        stack = stacks.load(ROOT / "stacks", "python")
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            gitops.init(ws)
            (ws / ".gitignore").write_text("*.log\n")
            nodes.ignore_stack_outputs(SimpleNamespace(ws=ws), {"change": {"slug": "x"}}, stack)
            self.assertEqual((ws / ".gitignore").read_text(), "*.log\n")
            (ws / ".coverage").write_text("x")
            self.assertEqual(gitops.git(ws, "status", "--porcelain", "-uall"), "?? .gitignore")


def implement_leaving(*names: str, drop_at: int = 99, refer: bool = False, done: bool = True, red_at: int = 0):
    """An implement session that leaves `names` at the root until its `drop_at`th call (and a test that mentions them when `refer`), then removes them.
    `done`: what it says on the calls that leave them; `red_at`: the call that fails the gate instead."""
    def implement(ws, n):
        if n == red_at:
            tf.add_test(ws, "bad", "self.fail('red')")
            return {"done": True, "summary": "red"}
        (ws / "tests/test_bad.py").unlink(missing_ok=True)
        tf.add_test(ws, f"feature{n}")
        if n < drop_at:
            for name in names:
                tf.write(ws, name, "{}\n")
            if refer:
                tf.add_test(ws, "reads", "".join(f"open({name!r}); " for name in names) + "pass")
        else:
            for name in names:
                (ws / name).unlink(missing_ok=True)
        return {"done": done if n < drop_at else True, "summary": f"did {n}"}
    return implement


class Recorder(tf.FakeLLM):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.asked: list[tuple[str, str]] = []

    def __call__(self, prompt, *, model, **kw):
        self.asked.append((kw["log_path"].stem.split("-", 1)[1], model))
        return super().__call__(prompt, model=model, **kw)


class LeftoverFiles(tf.Base):
    def history(self) -> str:
        return gitops.git(self.ws, "log", "--all", "--name-only", "--format=")

    def subjects(self) -> list[str]:
        return gitops.git(self.ws, "log", "--format=%s").splitlines()

    def tracked(self) -> list[str]:
        return gitops.git(self.ws, "ls-files").splitlines()

    def told(self) -> list[str]:
        return [p for n, p in self.llm.prompts if n == "implement" and "nothing in the repository refers to" in p]

    def test_a_file_nothing_refers_to_is_committed_with_the_green_work_and_one_extra_session_removes_it(self):
        state, ctx = self.run_factory(tf.happy_script(implement=implement_leaving("tmp.json", drop_at=2)))
        self.assertEqual(state["node"], END)
        self.assertEqual(self.llm.calls.count("implement"), 3)   # issue 1: the attempt and the extra session; issue 2: its attempt
        self.assertEqual(len(self.told()), 1)
        self.assertNotIn("tmp.json", self.tracked())
        self.assertIn("tests/test_feature1.py", self.tracked())
        self.assertIn("wip: 001-thing-1", self.subjects())          # the green attempt was committed before anyone was told
        self.assertIn("tmp.json", self.history())
        self.assertEqual(state["issue_attempts"], {"001-thing-1.md": 1, "002-thing-2.md": 1})   # the extra session is no attempt
        self.assertEqual(state["leftover_told"]["001-thing-1.md"], ["tmp.json"])
        self.assertEqual(set(self.statuses().values()), {"done"})
        self.assertNotIn("Files nothing refers to", (self.ws / "docs/FACTORY-REPORT.md").read_text())   # gone from HEAD: nothing to list
        kinds = [json.loads(l)["kind"] for l in (ctx.run_dir / "events.jsonl").read_text().splitlines()]
        self.assertIn("leftovers_told", kinds)

    def test_the_retry_note_names_a_command_the_session_may_run(self):
        self.run_factory(tf.happy_script(implement=implement_leaving("tmp.json", drop_at=2)))
        text = self.told()[0]
        offered = [c for c in re.findall(r"`((?:python3|find) [^`]*)`", text) if "<path>" in c]
        self.assertEqual([c.split()[0] for c in offered], ["python3", "find"])   # the interpreter first, find as the alternative
        self.assertIn("tmp.json", text)
        allowed = [b[len("Bash("):-1] for b in nodes.CODE_BASH]
        for cmd in offered:
            self.assertTrue(any(fnmatch.fnmatch(cmd.replace("<path>", "tmp.json"), pattern) for pattern in allowed), cmd)
        self.assertNotIn("/tmp/", text)

    def test_the_extra_session_that_keeps_the_file_ends_the_issue_done_and_lists_it(self):
        state, ctx = self.run_factory(tf.happy_script(implement=implement_leaving("tmp.json")))
        self.assertEqual(state["node"], END)
        self.assertEqual(self.llm.calls.count("implement"), 3)
        self.assertEqual(len(self.told()), 1)                     # told once
        self.assertIn("tmp.json", self.tracked())
        self.assertEqual(state["leftovers"]["001-thing-1.md"], ["tmp.json"])
        self.assertIn("- tmp.json", [p for n, p in self.llm.prompts if n == "review"][0])
        kinds = [json.loads(l)["kind"] for l in (ctx.run_dir / "events.jsonl").read_text().splitlines()]
        self.assertIn("leftovers_kept", kinds)

    def test_a_red_extra_session_loses_nothing_and_never_blocks_the_issue(self):
        state, _ = self.run_factory(tf.happy_script(implement=implement_leaving("tmp.json", red_at=2)), max_attempts_per_issue=2)
        self.assertEqual(state["node"], END)
        self.assertNotIn("001-thing-1.md", state.get("blocked_reason", {}))
        self.assertEqual(self.statuses()["001-thing-1.md"], "done")
        self.assertIn("tests/test_feature1.py", self.tracked())     # attempt 1's work is in the history
        self.assertNotIn("tests/test_bad.py", self.tracked())
        self.assertIn("tmp.json", self.tracked())
        self.assertEqual(state["leftovers"]["001-thing-1.md"], ["tmp.json"])
        self.assertIn("- tmp.json", [p for n, p in self.llm.prompts if n == "review"][0])
        self.assertIn("- tmp.json", (self.ws / "docs/FACTORY-REPORT.md").read_text())
        self.assertEqual(state["issue_attempts"]["001-thing-1.md"], 1)

    def test_a_green_attempt_that_says_not_done_is_committed_as_wip_and_nobody_is_told(self):
        state, _ = self.run_factory(tf.happy_script(implement=implement_leaving("tmp.json", drop_at=99, done=False)))
        self.assertEqual(state["node"], END)
        self.assertIn("wip: 001-thing-1", self.subjects())
        self.assertEqual(self.told(), [])
        self.assertEqual(state.get("leftover_told", {}), {})
        self.assertIn("tmp.json", self.tracked())
        self.assertEqual(state["leftovers"]["001-thing-1.md"], ["tmp.json"])

    def test_the_extra_session_is_not_escalated_and_not_counted(self):
        base = self.cfg["models"].get("implement", self.cfg["models"]["default"])
        top = "claude-opus-5-5"
        llm = Recorder(tf.happy_script(implement=implement_leaving("tmp.json", drop_at=2)))
        state, _ = self.run_factory(llm, escalation={"implement": [base, top]})
        self.assertEqual(state["node"], END)
        self.assertEqual([m for n, m in llm.asked if n == "implement"], [base, base, base])
        self.assertNotIn("escalated_attempts", state)

    def test_a_file_a_test_refers_to_is_no_candidate(self):
        state, _ = self.run_factory(tf.happy_script(implement=implement_leaving("fixture.json", refer=True)))
        self.assertEqual(self.llm.calls.count("implement"), 2)
        self.assertNotIn("leftovers", state)

    def test_a_deliverable_the_issue_names_is_no_candidate(self):
        def issues(ws, n):
            tf.write(ws, "issues/001-thing-1.md", "---\nid: 001\ntitle: thing 1\nstatus: open\n---\n# thing 1\n\nFiles: `export.json` is written at the root.\n")
            tf.write(ws, "issues/002-thing-2.md", "---\nid: 002\ntitle: thing 2\nstatus: open\n---\n# thing 2\n")
            return {"summary": "ok"}
        state, _ = self.run_factory(tf.happy_script(issues=issues, implement=implement_leaving("export.json")))
        self.assertEqual(self.llm.calls.count("implement"), 2)
        self.assertIn("export.json", self.tracked())
        self.assertNotIn("leftovers", state)

    def test_with_no_run_left_for_the_extra_session_the_file_is_committed_and_listed(self):
        state, _ = self.run_factory(tf.happy_script(implement=implement_leaving("tmp.json")), max_implement_runs=2)
        self.assertEqual(self.llm.calls.count("implement"), 2)
        self.assertEqual(self.told(), [])
        self.assertIn("tmp.json", self.tracked())
        review = [p for n, p in self.llm.prompts if n == "review"][0]
        self.assertIn("Files nothing refers to: check", review)
        self.assertIn("- tmp.json", review)
        report = (self.ws / "docs" / "FACTORY-REPORT.md").read_text()
        self.assertIn("## Files nothing refers to\n\nAdded by implement attempts", report)
        self.assertIn("- tmp.json", report)

    def test_a_budget_the_guard_would_refuse_is_never_asked_for_the_extra_session(self):
        script = tf.happy_script(implement=implement_leaving("tmp.json"))
        self.llm = tf.FakeLLM(script, cost=0.1)   # seven sessions are paid for when the first attempt ends: 0.7 spent, and the guard wants 0.8 for the extra one and what follows
        state, _ = self.run_factory(self.llm, total_budget_usd=1.4, node_budget_usd={k: 0.1 for k in self.cfg["node_budget_usd"]})
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(self.llm.calls.count("implement"), 2)
        self.assertEqual(self.told(), [])
        self.assertIn("- tmp.json", (self.ws / "docs" / "FACTORY-REPORT.md").read_text())

    def test_the_switch_off_is_what_it_was(self):
        state, _ = self.run_factory(tf.happy_script(implement=implement_leaving("tmp.json")), leftover_check=False)
        self.assertEqual(self.llm.calls.count("implement"), 2)
        self.assertIn("tmp.json", self.tracked())
        self.assertNotIn("leftovers", state)
        self.assertNotIn("Files nothing refers to", [p for n, p in self.llm.prompts if n == "review"][0])
        self.assertNotIn("Files nothing refers to", (self.ws / "docs" / "FACTORY-REPORT.md").read_text())

    def events(self, ctx) -> list[dict]:
        return [json.loads(l) for l in (ctx.run_dir / "events.jsonl").read_text().splitlines()]

    def test_a_failing_extra_session_does_not_fail_the_run_and_the_issue_is_done_on_its_commit(self):
        impl = implement_leaving("tmp.json", drop_at=99)

        def implement(ws, n):
            if n == 2:
                return LLMResult(ok=False, error="boom", cost_usd=0.01, ran=True)   # the extra session fails for a reason of its own
            return impl(ws, n)
        state, ctx = self.run_factory(tf.happy_script(implement=implement), max_node_retries=0)
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(self.statuses()["001-thing-1.md"], "done")
        self.assertEqual(state["issue_attempts"]["001-thing-1.md"], 1)
        self.assertIn("tmp.json", self.tracked())
        self.assertEqual(state["leftovers"]["001-thing-1.md"], ["tmp.json"])
        kinds = [e["kind"] for e in self.events(ctx)]
        self.assertIn("leftovers_kept", kinds)
        self.assertNotIn("issue_hint_exhausted", kinds)

    def test_what_the_extra_session_adds_itself_is_in_the_event_as_in_the_state(self):
        def implement(ws, n):
            tf.add_test(ws, f"feature{n}")
            tf.write(ws, "tmp.json", "{}\n")
            if n == 2:
                tf.write(ws, "other.json", "{}\n")
            return {"done": True, "summary": "ok"}
        state, ctx = self.run_factory(tf.happy_script(implement=implement))
        kept = [e for e in self.events(ctx) if e["kind"] == "leftovers_kept"][0]
        self.assertEqual(sorted(kept["files"]), ["other.json", "tmp.json"])
        self.assertEqual(sorted(state["leftovers"]["001-thing-1.md"]), ["other.json", "tmp.json"])

    def test_the_run_cap_marks_an_issue_that_waits_for_its_extra_session_done_not_blocked(self):
        impl = implement_leaving("tmp.json", drop_at=2)

        def implement(ws, n):
            if n == 2:
                raise KeyboardInterrupt   # the run is stopped while the extra session works
            return impl(ws, n)
        state = {"slug": "app", "idea": "a test app", "cost_usd": 0.0}
        with self.assertRaises(KeyboardInterrupt):
            self.run_factory(tf.happy_script(implement=implement), state=state)
        self.assertEqual(state["gate_failure_kind"]["001-thing-1.md"], "leftovers")
        state, _ = self.run_factory(tf.happy_script(implement=impl), state=state, max_implement_runs=1)
        statuses = self.statuses()
        self.assertEqual(statuses["001-thing-1.md"], "done")
        self.assertEqual(statuses["002-thing-2.md"], "blocked")
        self.assertEqual(state["blocked_reason"], {"002-thing-2.md": "run_cap"})
        self.assertNotIn("001-thing-1.md", state.get("gate_failure_kind", {}))

    def committed_base(self, files: dict[str, str]) -> str:
        gitops.init(self.ws)
        for name, text in files.items():
            tf.write(self.ws, name, text)
        tf.commit_all(self.ws)
        return gitops.head_tree(self.ws)

    def test_the_list_is_bounded(self):
        head = self.committed_base({"README.md": "# app\n"})
        for i in range(30):
            tf.write(self.ws, f"junk{i:02}.json", "{}\n")
        tree = gitops.stage_all(self.ws)
        self.assertEqual(leftovers.find(self.ws, head, tree), [f"junk{i:02}.json" for i in range(leftovers.MAX_LISTED)])
        self.assertEqual(leftovers.find(self.ws, head, tree, issue_text="junk00.json and junk01.json are asked for"), [f"junk{i:02}.json" for i in range(2, 22)])

    def test_what_a_build_adds_in_the_places_it_has_is_no_candidate_for_the_three_stacks_layouts(self):
        head = self.committed_base({"README.md": "# app\n", "go.mod": "module x\n", "internal/domain/a.go": "package domain\n",
                                    "src/app/a.py": "x = 1\n", "tests/test_a.py": "x = 1\n",
                                    "src/main/kotlin/app/A.kt": "package app\n", "src/main/resources/application.properties": "a=b\n"})
        added = ["internal/adapters/csvsource/decode.go", "go.sum", "internal/adapters/csvsource/testdata/in.csv",       # Go: a second package, a lock file, a fixture of it
                 "src/app/sub/c.py", "src/app/sub/__init__.py", "src/app/py.typed", "tests/data/sample.json",         # Python: a new package, its marker, test data
                 "src/main/kotlin/app/util/Top.kt", "src/main/resources/db/migration/V1__init.sql", "build.gradle.kts",   # Kotlin: top-level functions, a first migration, the build file
                 "scratch.py", "NOTES.md"]                                                                              # at the root: code, a document
        for name in added:
            tf.write(self.ws, name, "x\n")
        tree = gitops.stage_all(self.ws)
        self.assertEqual(leftovers.find(self.ws, head, tree, test_paths="^tests/|_test\\.go$|(^|/)testdata/", neutral_paths=r"^(go\.mod|go\.sum|build\.gradle\.kts)$"), [])

    def test_data_at_the_root_and_in_a_new_directory_is_a_candidate(self):
        head = self.committed_base({"README.md": "# app\n", "src/app/a.py": "x = 1\n"})
        for name in ("bad.json", "doc0.json", "scratch/out.csv"):
            tf.write(self.ws, name, "x\n")
        self.assertEqual(leftovers.find(self.ws, head, gitops.stage_all(self.ws)), ["bad.json", "doc0.json", "scratch/out.csv"])

    def test_a_tracked_file_of_a_data_kind_at_the_root_hides_no_later_one(self):
        head = self.committed_base({"README.md": "# app\n", "renovate.json": "{}\n", "notes.md": "x\n"})
        for name in ("bad.json", "dup.json", "more.md"):
            tf.write(self.ws, name, "x\n")
        self.assertEqual(leftovers.find(self.ws, head, gitops.stage_all(self.ws)), ["bad.json", "dup.json"])   # a document at a root that has documents still belongs

    def test_a_leftover_already_listed_makes_no_place_for_the_next(self):
        head = self.committed_base({"README.md": "# app\n", "src/app/a.py": "x = 1\n", "scratch/out.csv": "x\n", "tmp.cfg": "x\n"})
        tf.write(self.ws, "scratch/b.csv", "x\n")
        tf.write(self.ws, "more.cfg", "x\n")
        tree = gitops.stage_all(self.ws)
        self.assertEqual(leftovers.find(self.ws, head, tree), [])
        self.assertEqual(leftovers.find(self.ws, head, tree, known=["scratch/out.csv", "tmp.cfg"]), ["more.cfg", "scratch/b.csv"])

    def test_a_source_file_at_the_root_is_a_candidate_when_the_stack_says_where_source_lives(self):
        head = self.committed_base({"README.md": "# app\n", "src/app/a.py": "x = 1\n"})
        for name in ("check_cli.py", "src/app/b.py", "src/app/sub/c.py"):
            tf.write(self.ws, name, "x = 2\n")
        tree = gitops.stage_all(self.ws)
        self.assertEqual(leftovers.find(self.ws, head, tree), [])                          # no stack, or one that does not say: root source stays exempt
        self.assertEqual(leftovers.find(self.ws, head, tree, root_source=True), ["check_cli.py"])
        ctx = SimpleNamespace(ws=self.ws, cfg={})
        self.assertEqual(nodes.leftover_files(ctx, {}, "", tree, stacks.load(ROOT / "stacks", "python")), ["check_cli.py"])
        self.assertEqual(nodes.leftover_files(ctx, {}, "", tree, None), [])

    def test_a_file_that_was_in_the_previous_commit_is_never_a_candidate(self):   # the owner's files of a change run
        head = self.committed_base({"old.txt": "{}\n", "README.md": "# app\n"})
        tf.write(self.ws, "new.json", "{}\n")
        tf.write(self.ws, "old.txt", "changed\n")
        self.assertEqual(leftovers.find(self.ws, head, gitops.stage_all(self.ws)), ["new.json"])


class ExtraSessionKeepsItsOwnNames(tf.StackedRunHelpers):
    """The extra session told about leftovers is exempt from the test-first check under a `why` of its own, and its not-green ending is no hint's."""

    def run_it(self, second):
        def implement(ws, n):
            if n == 1:
                tf.honest(ws)
                tf.write(ws, "tmp.json", "{}\n")
                return {"done": True, "summary": "did 1"}
            if n == 2:
                return second(ws)
            tf.add_test(ws, f"more{n}")
            return {"done": True, "summary": f"did {n}"}
        state, ctx = self.run_stack_build(self.script(implement=implement))
        self.assertEqual(state["node"], END, state.get("failure"))
        return state, [json.loads(l) for l in (ctx.run_dir / "events.jsonl").read_text().splitlines()]

    def test_the_red_check_event_says_leftover_tidy(self):
        def second(ws):
            (ws / "tmp.json").unlink()
            return {"done": True, "summary": "tidy"}
        state, events = self.run_it(second)
        self.assertEqual(state["red_checks"]["001-thing-1.md"][-1], "exempt")
        whys = [e.get("why") for e in events if e["kind"] == "red_check" and e["issue"] == "001-thing-1.md"]
        self.assertEqual(whys, [None, "leftover_tidy"])
        self.assertNotIn("hidden_hint", whys)

    def test_a_red_extra_session_emits_no_hint_event(self):
        def second(ws):
            tf.add_test(ws, "bad", "self.fail('red')")
            return {"done": True, "summary": "red"}
        state, events = self.run_it(second)
        kinds = [e["kind"] for e in events]
        self.assertNotIn("issue_hint_exhausted", kinds)
        self.assertIn("leftovers_kept", kinds)


class HintExtraListsLeftovers(tf.ExperimentFlagsBase):
    def test_leftovers_added_on_a_hints_attempts_are_in_events_as_in_the_state(self):
        self.cfg["use_holdouts"] = True
        self.cfg["max_review_rounds"] = 0
        scenarios = [{"id": "US-1.1", "title": "t", "cmd": "test -f ok.txt", "expect": {"exit_code": 0}}]

        def implement(ws, n):
            tf.add_test(ws, f"feature{n}")
            tf.write(ws, "tmp.json", "{}\n")
            if n >= 2:
                tf.write(ws, "ok.txt", "x")
                tf.write(ws, "other.json", "{}\n")
            return {"done": True, "summary": f"did {n}"}
        state, ctx = self.run_with(tf.criteria_script(holdout=tf.writes(scenarios), implement=implement), per_issue_holdout=True)
        self.assertEqual(state["holdout_hint_used"], ["001-thing-1.md"])
        events = [json.loads(l) for l in (ctx.run_dir / "events.jsonl").read_text().splitlines()]
        kept = [e["files"] for e in events if e["kind"] == "leftovers_kept"]
        self.assertEqual(kept[0], ["tmp.json"])
        self.assertIn("other.json", kept[1])
        self.assertNotIn("leftovers_told", [e["kind"] for e in events])
        self.assertEqual(sorted(state["leftovers"]["001-thing-1.md"]), ["ok.txt", "other.json", "tmp.json"])


class StackChosenAtDecide(tf.StackedRunHelpers):
    def test_the_ignore_lines_are_committed_with_the_decision_and_the_prd_session_is_not_wasted(self):
        self.make(top={"bash_allow": ["Bash(demo *)"], "gitignore": ["/.coverage"]})
        state, _ = self.run_factory(self.script())
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(self.llm.calls.count("prd"), 1)
        decided = gitops.git(self.ws, "log", "--format=%H", "--grep=decisions and MVP scope").splitlines()[0]
        self.assertIn("/.coverage", gitops.git(self.ws, "show", f"{decided}:.gitignore").splitlines())


if __name__ == "__main__":
    unittest.main()
