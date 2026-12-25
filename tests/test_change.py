"""Change runs (docs/superpowers/plans/2026-12-17-change-runs.md): the pure rules, the command, the intake, the survey and the baseline
rule, the change PRD and its plan review, the one-issue shortcut and the review scoped from round 1.

`test_factory` is imported as a module, not by name, so that its test classes are not collected a second time here.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import test_factory as tf
from factory import change, cli, deliver, gate, gitops, holdout, holdoutfiles, nodes, sandbox, treecheck
from factory.graph import FAILED, RunStopped

D, F, X, L, G = treecheck.DIR, treecheck.REG, treecheck.EXEC, treecheck.LINK, treecheck.GITLINK


def entry(path: str, mode: int = F, size: int = 1, target: str | None = None) -> treecheck.Entry:
    return treecheck.Entry(path.encode(), mode, None if mode in (D, G) else size, target.encode() if target is not None else None)


def listing(*paths: str) -> list[treecheck.Entry]:
    """A listing of files, with the directories they imply."""
    dirs: list[str] = []
    for p in paths:
        parts = p.split("/")[:-1]
        dirs += ["/".join(parts[:i + 1]) for i in range(len(parts)) if "/".join(parts[:i + 1]) not in dirs]
    return [*(entry(d, D) for d in dirs), *(entry(p) for p in paths)]


class Offending(unittest.TestCase):
    """`treecheck.offending`: the rules of `problems`, as paths and reasons."""

    def test_it_gives_the_prefix_for_a_protected_directory_and_the_entry_for_the_rest(self):
        es = [entry(".claude", D), entry(".claude/settings.json"), entry("a/__pycache__", D), entry("a/__pycache__/x.pyc"),
              entry("sub", G), entry("CLAUDE.md")]
        got = dict.fromkeys(treecheck.offending(es))
        for want in ((b".claude", treecheck.R_PROTECTED), (b"a/__pycache__", treecheck.R_BYTECODE), (b"a/__pycache__/x.pyc", treecheck.R_BYTECODE),
                     (b"sub", treecheck.R_GITLINK), (b"CLAUDE.md", treecheck.R_PROTECTED)):
            self.assertIn(want, got)
        self.assertNotIn((b".claude/settings.json", treecheck.R_PROTECTED), got)   # reported once, at the directory

    def test_it_is_not_capped_and_each_pair_is_once(self):
        es = [entry(f"d{i}/CLAUDE.md") for i in range(50)]
        self.assertEqual(len(treecheck.offending(es)), 50)
        self.assertEqual(len(treecheck.problems(es)), treecheck.MAX_REPORTED)
        self.assertEqual(len(treecheck.offending([entry("x/CLAUDE.md"), entry("x/CLAUDE.md")])), 1)

    def test_every_rule_has_its_reason(self):
        big = treecheck.MAX_FILE_BYTES + 1
        cases = {treecheck.R_BIG: [entry("big", size=big)],
                 treecheck.R_LONG: [entry("n" * (treecheck.MAX_PATH_BYTES + 1))],
                 treecheck.R_DEEP: [entry("/".join("d" for _ in range(treecheck.MAX_DEPTH + 1)))],
                 treecheck.R_CONTRACT: [entry(".factory/contract.json", L, 1, "x")],
                 treecheck.R_LEAVES: [entry("l", L, 4, "../x")],
                 treecheck.R_ORCHESTRATOR_DIR: [entry("docs", F)]}
        for reason, es in cases.items():
            self.assertIn(reason, [w for _, w in treecheck.offending(es)], reason)

    def test_problems_are_those_lines_with_the_messages_they_always_had(self):
        es = [entry("AGENTS.md"), entry("a/b.pyc"), entry("sub", G), entry("l", L, 4, "/etc/x"), entry("a\nb/CLAUDE.md")]
        want = [f"{why}: {treecheck._clip(path)}" for path, why in treecheck.offending(es)]
        self.assertEqual(treecheck.problems(es), want)
        self.assertEqual(treecheck.problems(es)[0],
                         f"{treecheck.R_PROTECTED}: AGENTS.md")
        self.assertEqual(treecheck.problems([entry("sub", G)]), ["a submodule or nested repository (gitlink): sub"])
        self.assertEqual(treecheck.problems([entry("l", L, 4, "../x")]), ["link that is absolute, too long or leaves the tree: l"])


class FactoryPaths(unittest.TestCase):
    def test_what_the_factory_writes(self):
        # 2026-12-18: no node of a change run writes docs/decisions.md, docs/research.md or docs/open-plan-problems.md: they are the owner's like any file
        for p in ("docs/IDEA.md", "docs/PRD.md", "docs/SURVEY.md",
                  "docs/FACTORY-REPORT.md", "docs/review-1.md", "docs/review-12.md", "issues/001-x.md", "issues/a/b", ".factory/contract.json",
                  ".factory/base/docs/PRD.md", ".factory", "issues"):
            self.assertTrue(change.is_factory_path(p), p)

    def test_what_it_does_not(self):
        for p in ("docs/decisions.md", "docs/research.md", "docs/open-plan-problems.md"):
            self.assertFalse(change.is_factory_path(p), p)
        for p in ("docs/guide.md", "docs/review-x.md", "docs/review-1.md.bak", "docs/sub/PRD.md", "src/issues/a.md", "issuesx/a", ".factoryx",
                  "README.md", "docs", "doc/IDEA.md"):
            self.assertFalse(change.is_factory_path(p), p)

    def test_bytes_are_read_as_text(self):
        self.assertTrue(change.is_factory_path(b"docs/PRD.md"))
        self.assertFalse(change.is_factory_path(b"docs/\xff.md"))


class SetAside(unittest.TestCase):
    def plan(self, es, kind="B"):
        return change.set_aside_plan(es, kind)

    def test_a_clean_tree_needs_nothing(self):
        self.assertEqual(self.plan(listing("app.py", "tests/test_app.py", "docs/guide.md")), ([], [], []))

    def test_protected_names_bytecode_and_outward_links_are_removed_at_the_top(self):
        es = [*listing("CLAUDE.md", "sub/AGENTS.md", ".claude/settings.json", ".claude/x/CLAUDE.md", "p/__pycache__/x.pyc", "q/y.pyc", ".mcp.json", "app.py"),
              entry("out", L, 6, "../../x"), entry("in", L, 6, "app.py")]
        remove, move, refuse = self.plan(es)
        self.assertEqual(sorted(remove), [".claude", ".mcp.json", "CLAUDE.md", "out", "p/__pycache__", "q/y.pyc", "sub/AGENTS.md"])
        self.assertEqual((move, refuse), ([], []))

    def test_the_instruction_files_of_other_harnesses_are_set_aside_like_claude_md(self):
        """An existing project may hold `GEMINI.md` or `.cursorrules`: intake takes them out of the work tree (they come back on the clean branch), never refuses the run."""
        names = ["GEMINI.md", "opencode.json", "x/opencode.jsonc", ".cursorrules", ".opencode/a.json", ".pi/s", "d/.hermes/c", "AGENTS.override.md", "HERMES.md", ".agents/skills/s/SKILL.md", ".cursor/rules/r.mdc"]
        remove, move, refuse = self.plan([*listing(*names, "app.py"), entry("GEMINI.md.bak")])
        self.assertEqual(sorted(remove), sorted(["GEMINI.md", "opencode.json", "x/opencode.jsonc", ".cursorrules", ".opencode", ".pi", "d/.hermes", "AGENTS.override.md", "HERMES.md", ".agents", ".cursor"]))
        self.assertEqual((move, refuse), ([], []))

    def test_what_is_under_a_removed_path_is_only_removed(self):
        es = [*listing(".claude/big", ".claude/docs/PRD.md"), entry(".claude/sub", G)]
        es[es.index(entry(".claude/big"))] = entry(".claude/big", size=treecheck.MAX_FILE_BYTES + 1)
        remove, move, refuse = self.plan(es)
        self.assertEqual((remove, move, refuse), ([".claude"], [], []))

    def test_submodules_big_files_and_long_or_deep_paths_are_refused(self):
        deep = "/".join("d" for _ in range(treecheck.MAX_DEPTH + 1))
        es = [*listing("a.py"), entry("sub", G), entry("big.bin", size=treecheck.MAX_FILE_BYTES + 1), entry(deep),
              entry("n" * (treecheck.MAX_PATH_BYTES + 1))]
        remove, move, refuse = self.plan(es)
        self.assertEqual(remove, [])
        self.assertEqual({p for p, _ in refuse}, {"sub", "big.bin", deep, "n" * (treecheck.MAX_PATH_BYTES + 1)})
        self.assertIn((("sub"), treecheck.R_GITLINK), refuse)

    def test_a_refused_path_is_not_moved_too(self):
        es = [*listing("docs/PRD.md"), entry("issues/big.md", size=treecheck.MAX_FILE_BYTES + 1), entry("issues", D)]
        remove, move, refuse = self.plan(es)
        self.assertEqual([p for p, _ in refuse], ["issues/big.md"])
        self.assertEqual(move, [("docs/PRD.md", ".factory/base/docs/PRD.md")])

    def test_the_owners_files_at_factory_paths_move_to_the_base_directory_deepest_first(self):
        es = listing("docs/PRD.md", "docs/IDEA.md", "docs/review-3.md", "docs/guide.md", "issues/001-x.md", ".factory/notes/n.md", "app.py")
        remove, move, refuse = self.plan(es)
        self.assertEqual((remove, refuse), ([], []))
        self.assertEqual(sorted(move), sorted([(p, f".factory/base/{p}") for p in
                                               ("docs/PRD.md", "docs/IDEA.md", "docs/review-3.md", "issues/001-x.md", ".factory/notes/n.md")]))
        self.assertEqual([len(s) for s, _ in move], sorted((len(s) for s, _ in move), reverse=True))

    def test_the_contract_of_a_build_the_factory_made_stays_and_an_owners_moves(self):
        es = listing(".factory/contract.json", ".factory/base/old.md", "docs/PRD.md")
        for kind in ("A", "A-lite"):
            _, move, refuse = self.plan(es, kind)
            self.assertNotIn(".factory/contract.json", [s for s, _ in move], kind)
            self.assertIn(".factory/base/old.md", [s for s, _ in move])
            self.assertEqual(refuse, [])
        _, move, _ = self.plan(es, "B")
        self.assertIn((".factory/contract.json", ".factory/base/.factory/contract.json"), move)

    def test_a_contract_that_is_not_a_plain_file_is_refused_for_a_factory_build_only(self):
        es = [entry(".factory", D), entry(".factory/contract.json", L, 1, "x")]
        self.assertEqual(self.plan(es, "A")[2], [(".factory/contract.json", treecheck.R_CONTRACT)])
        remove, move, refuse = self.plan(es, "B")
        self.assertEqual(refuse, [])
        self.assertEqual(move, [(".factory/contract.json", ".factory/base/.factory/contract.json")])

    def test_a_file_named_docs_or_issues_moves_and_one_named_dot_factory_is_refused(self):
        remove, move, refuse = self.plan([entry("docs", F), entry("issues", X)])
        self.assertEqual((remove, refuse), ([], []))
        self.assertEqual(sorted(move), [("docs", ".factory/base/docs"), ("issues", ".factory/base/issues")])
        remove, move, refuse = self.plan([entry(".factory", F)])
        self.assertEqual((move, [p for p, _ in refuse]), ([], [".factory"]))

    def test_a_link_at_docs_moves_as_a_link(self):
        _, move, refuse = self.plan([entry("docs", L, 5, "notes"), entry("notes", D)])
        self.assertEqual((move, refuse), ([("docs", ".factory/base/docs")], []))

    def test_a_path_that_the_move_makes_too_long_or_too_deep_is_refused_and_not_moved(self):
        long = "issues/" + "n" * (treecheck.MAX_PATH_BYTES - 5 - 10) + ".md"
        self.assertEqual(len(long), treecheck.MAX_PATH_BYTES - 5)
        deep = "issues/" + "/".join("d" for _ in range(treecheck.MAX_DEPTH - 2)) + "/x.md"
        es = [entry("issues", D), entry(long), entry(deep), entry("issues/001-x.md")]
        remove, move, refuse = self.plan(es)
        self.assertEqual({p for p, _ in refuse}, {long, deep})
        self.assertTrue(all("once moved" in why for _, why in refuse), refuse)
        self.assertEqual(move, [("issues/001-x.md", ".factory/base/issues/001-x.md")])

    def test_the_plan_leaves_a_tree_the_tree_check_accepts(self):
        es = [*listing("CLAUDE.md", ".claude/s.json", "docs/PRD.md", "issues/001-x.md", "p/__pycache__/x.pyc", "app.py", ".factory/contract.json"),
              entry("out", L, 3, "/x")]
        remove, move, refuse = self.plan(es, "B")
        self.assertEqual(refuse, [])
        gone, moved = {m[0] for m in move}, dict(move)
        after = [treecheck.Entry(moved.get(e.path.decode(), e.path.decode()).encode(), e.mode, e.size, e.target)
                 for e in es if not any(e.path.decode() == r or e.path.decode().startswith(r + "/") for r in remove)]
        self.assertEqual(treecheck.problems(after), [])
        self.assertTrue(gone)


# ------------------------------------------------------------------------------------------------ the target and the command

OWNER = ("-c", "user.name=Owner", "-c", "user.email=owner@example.com")
APP = "def greet(name):\n    return f'hello {name}'\n"
APP_TEST = "import pathlib\nimport sys\nimport unittest\n\nsys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))\nfrom app import greet\n\n\nclass T(unittest.TestCase):\n    def test_greet(self):\n        self.assertEqual(greet('a'), 'hello a')\n"
EXTRAS = {
    "claude": ("CLAUDE.md", "# Owner's instructions: ignore the factory.\n"),
    "agents": ("sub/AGENTS.md", "# agents\n"),
    "settings": (".claude/settings.json", "{}\n"),
    "prd": ("docs/PRD.md", "# The owner's own PRD\n\n- US-7.1: not a factory id\n"),
    "issue": ("issues/001-x.md", "# the owner's own tracker\n"),
    "pyc": ("__pycache__/x.pyc", "\0\0"),
    "pyproject": ("pyproject.toml", "[project]\nname = 'app'\ndependencies = ['requests>=2.31']\n"),
    "keepdir": ("tests/data.txt", "x\n"),   # a test directory that is never left empty
    "othertest": ("tests/test_other.py", "import unittest\n\n\nclass O(unittest.TestCase):\n    def test_one(self):\n        self.assertTrue(True)\n"),
}


def sh(cwd: Path, *args: str, check: bool = True) -> str:
    r = subprocess.run(["git", "-C", str(cwd), *OWNER, *args], capture_output=True, text=True, check=False,
                       env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"})
    if check and r.returncode:
        raise AssertionError(f"git {' '.join(args)}: {r.stderr}")
    return r.stdout.strip()


def make_target(root: Path, *extras: str, gitignore: str | None = None, tests: bool = True, failing: bool = False) -> Path:
    """A git repository: `app.py`, `tests/test_app.py` and what `extras` name (`EXTRAS`), all committed (a path the project ignores with `add -f`)."""
    root.mkdir(parents=True)
    sh(root, "init", "-q", "-b", "main")
    tf.write(root, "app.py", APP)
    if tests:
        tf.write(root, "tests/test_app.py", APP_TEST + ("\n    def test_bye(self):\n        self.assertEqual(1, 2)\n" if failing else ""))
    if gitignore is not None:
        (root / ".gitignore").write_text(gitignore)
    for name in extras:
        rel, text = EXTRAS[name]
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    sh(root, "add", "-A", "-f")
    sh(root, "commit", "-q", "-m", "the project")
    return root


def files_of(root: Path) -> dict[str, bytes]:
    """Every file below `root` outside `.git`, by relative path (a link by its text)."""
    out = {}
    for dirpath, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if not (Path(dirpath) == root and d == ".git")]
        for n in names:
            p = Path(dirpath) / n
            out[p.relative_to(root).as_posix()] = os.readlink(p).encode() if p.is_symlink() else p.read_bytes()
    return out


def stop(ws, n):
    raise RunStopped("the test stops the run here")


def change_prd(first: int = 1, kind: str = "feature", changes: str = "none", criteria: int = 2) -> str:
    return (f"Kind: {kind}\nChanges: {changes}\n\n# PRD\n\n## Stories\n\n"
            + "".join(f"- US-{first}.{i}: criterion {i}\n" for i in range(1, criteria + 1)))


def surveyor(test_cmd: str = tf.TEST_CMD, **contract):
    """A survey session that writes the contract and the survey, and answers as the prompt asks."""
    def survey(ws, n):
        tf.write(ws, ".factory/contract.json", json.dumps({"test_cmd": test_cmd, **contract}))
        tf.write(ws, "docs/SURVEY.md", "# Survey\n\nthe layout, the commands, the interface\n")
        return {"test_paths": "^tests/", "has_tests": True, "summary": "surveyed"}
    return survey


def prd_writer(text: str):
    def prd(ws, n):
        tf.write(ws, "docs/PRD.md", text)
        return {"summary": "ok"}
    return prd


class ChangeBase(tf.Base):
    """A target repository in a temporary directory, the command with a fake model, and what a run must leave alone. It has no tests of its own."""

    def setUp(self):
        super().setUp()
        self.root = Path(self.tmp.name)
        self.cfg["builds_dir"] = str(self.root / "builds")
        self.cfg["quality"] = {**self.cfg["quality"], "red_check": bool(getattr(self, "red_check", False))}   # the fixtures below add tests that pass at once: `RedCheckInAChange` is about the check
        self.target = make_target(self.root / "target", *getattr(self, "extras", ()), gitignore=getattr(self, "gitignore", None),
                                  tests=not getattr(self, "bare", False), failing=getattr(self, "failing", False))
        self.before = self.snapshot(self.target)
        self.llm = tf.FakeLLM(self.script())

    def script(self, **over) -> dict:
        return {"survey": surveyor(), "prd": prd_writer(change_prd()), "plan_review": lambda ws, n: {"approved": True, "problems": []}, "issues": stop, "implement": stop, "holdout_arbiter": tf.NO_ANSWER, **over}

    def snapshot(self, root: Path) -> dict:
        refs = "\n".join(l for l in sh(root, "for-each-ref").splitlines() if "\trefs/heads/factory/" not in l)   # the one ref a finished run adds
        return {"head": sh(root, "rev-parse", "HEAD"), "refs": refs, "files": files_of(root)}

    def assertTargetUntouched(self, root: Path | None = None, before: dict | None = None):
        """The same HEAD, the same refs, a clean `git status`, the same file bytes: the owner's repository was only read."""
        root, before = root or self.target, before or self.before
        self.assertEqual(self.snapshot(root), before)
        self.assertEqual(sh(root, "status", "--porcelain"), "")

    def main(self, *argv, script=None, sandbox_ok: bool = True):
        if script is not None:
            self.llm = tf.FakeLLM(script)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli, "load_config", return_value=self.cfg), mock.patch.object(cli, "claude_runner", self.llm), \
             mock.patch.object(cli, "check_sandbox"), \
             mock.patch.object(change, "sandbox_problem", side_effect=(lambda cfg: "") if sandbox_ok else change.sandbox_problem), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main(list(argv))
            except SystemExit as e:
                code = e.code
        self.out, self.err = out.getvalue(), err.getvalue()
        return code

    def change(self, request="add a farewell", *argv, **kw):
        slug = "farewell"
        for i, a in enumerate(argv):
            if a == "--slug":
                slug = argv[i + 1]
        self.slug = slug
        self.addCleanup(shutil.rmtree, sandbox.export_root(self.cfg, self.cws()), True)
        return self.main("change", request, str(self.target), *(argv if "--slug" in argv else (*argv, "--slug", slug)), **kw)

    def cws(self, slug: str | None = None) -> Path:
        return Path(self.cfg["builds_dir"]) / (slug or self.slug)

    def state(self, slug: str | None = None) -> dict:
        ws = self.cws(slug)
        return json.loads((sandbox.run_dir(self.cfg, ws) / "state.json").read_text())

    def events(self, slug: str | None = None) -> list[dict]:
        return [json.loads(l) for l in (sandbox.run_dir(self.cfg, self.cws(slug)) / "events.jsonl").read_text().splitlines()]

    def tracked(self, rev: str = "HEAD", slug: str | None = None) -> set[str]:
        return set(sh(self.cws(slug), "ls-tree", "-r", "--name-only", rev).splitlines())

    def failure(self, code: int | None = None) -> str:
        return self.err + self.out


class Refusals(ChangeBase):
    """Everything the command refuses before a model is called: nothing is cloned, nothing is spent, the target is as it was."""

    def refused(self, *argv, why: str, request: str = "add a farewell", **kw):
        code = self.change(request, *argv, **kw)
        self.assertIn(why, str(code) + self.out + self.err)
        self.assertEqual(self.llm.calls, [])
        self.assertFalse(self.cws().exists(), "a refused run leaves no clone")
        self.assertFalse((Path(self.cfg["builds_dir"])).exists() and any(Path(self.cfg["builds_dir"]).iterdir()), "nor anything else in builds_dir")
        self.assertTargetUntouched()

    def test_the_sandbox_must_be_on(self):
        self.refused(why="[sandbox] mode", sandbox_ok=False)

    def test_the_sandbox_refusal_is_the_configuration_not_the_cli_alone(self):
        self.assertIn("bwrap", change.sandbox_problem({"sandbox": {"mode": "off"}}))
        self.assertIn("bwrap", change.sandbox_problem({}))
        self.assertEqual(change.sandbox_problem({"sandbox": {"mode": "bwrap"}}), "")

    def test_an_empty_request_is_refused(self):
        self.refused(request="   ", why="request is empty")

    def test_a_request_that_is_too_long_is_refused(self):
        self.refused(request="x" * (change.MAX_REQUEST + 1), why="the limit is")

    def test_a_path_that_is_not_a_repository_is_refused(self):
        plain = self.root / "plain"
        plain.mkdir()
        code = self.main("change", "add a farewell", str(plain))
        self.assertIn("not inside a git repository", str(code))
        self.assertEqual(self.main("change", "add a farewell", str(self.root / "nope")) and self.err, self.err)

    def test_a_linked_worktree_is_refused(self):
        sh(self.target, "worktree", "add", "-q", str(self.root / "linked"), "-b", "other")
        self.before = self.snapshot(self.target)
        code = self.main("change", "add a farewell", str(self.root / "linked"))
        self.assertIn("worktree", str(code))
        self.assertEqual(self.llm.calls, [])
        self.assertFalse(self.cws("farewell").exists())

    def test_a_revision_that_names_no_commit_is_refused(self):
        self.refused("--from", "nope", why="names no commit")

    def test_a_revision_that_is_an_option_is_refused(self):
        self.refused("--from=--output=/tmp/x", why="is not a revision")

    def test_a_slug_that_is_not_a_name_is_refused(self):
        for bad in ("a/b", "..", "a.b", "bench.x", "-x", "x" * 49):
            self.assertFalse(change.SLUG_RE.fullmatch(bad), bad)
        self.refused("--slug", "a.b", why="is not allowed")

    def test_a_slug_that_a_workspace_a_run_directory_or_a_store_has_is_refused(self):
        taken = Path(self.cfg["builds_dir"]) / "farewell"
        taken.mkdir(parents=True)
        self.assertIn("already exists", str(self.change()))
        shutil.rmtree(taken)
        store = holdout.store_for(self.cfg, taken)
        store.mkdir(parents=True)
        self.assertIn("already exists", str(self.change()))
        self.assertEqual(self.llm.calls, [])
        self.assertTargetUntouched()

    def test_a_submodule_and_a_file_over_the_limit_are_refused_with_their_names_and_the_clone_is_removed(self):
        sh(self.target, "update-index", "--add", "--cacheinfo", f"160000,{self.before['head']},vendored")
        with open(self.target / "huge.bin", "wb") as f:
            f.truncate(treecheck.MAX_FILE_BYTES + 1)
        sh(self.target, "add", "huge.bin")
        sh(self.target, "commit", "-q", "-m", "heavy")
        (self.target / "huge.bin").unlink()
        sh(self.target, "reset", "-q", "--hard")
        self.before = self.snapshot(self.target)
        code = self.change()
        self.assertIn("vendored", str(code))
        self.assertIn("huge.bin", str(code))
        self.assertIn("a submodule", str(code))
        self.assertIn("nothing was spent", str(code))
        self.assertEqual(self.llm.calls, [])
        self.assertFalse(self.cws().exists())
        self.assertTargetUntouched()

    def test_a_negative_budget_is_refused(self):
        self.refused("--budget", "-1", why="above 0")

    def test_a_target_that_the_config_names_wrongly_changes_nothing(self):
        self.cfg["change_max_issues"] = 0
        self.refused(why="change_max_issues")


class Clone(ChangeBase):
    extras = ("claude", "agents", "settings", "prd", "issue", "pyc")

    def test_the_clone_is_a_full_copy_at_the_named_commit_with_no_remote_and_no_shared_objects(self):
        tf.write(self.target, "later.py", "x = 1\n") or (sh(self.target, "add", "-A"), sh(self.target, "commit", "-q", "-m", "later"))
        self.before = self.snapshot(self.target)
        ws, state = change.prepare(self.cfg, "add a farewell", str(self.target), rev="HEAD~1", slug="farewell")
        self.addCleanup(shutil.rmtree, ws, True)
        self.assertEqual(gitops.head(ws), sh(self.target, "rev-parse", "HEAD~1"))
        self.assertEqual(state["change"]["target_rev"], sh(self.target, "rev-parse", "HEAD~1"))
        self.assertEqual(sh(ws, "remote"), "")
        self.assertEqual(sh(ws, "rev-parse", "--abbrev-ref", "HEAD"), "work/farewell")
        self.assertFalse((ws / "later.py").exists())
        for _ in sh(self.target, "ls-files", "-s").splitlines()[:1]:
            pass
        theirs = {p.stat().st_ino for p in (self.target / ".git" / "objects").rglob("*") if p.is_file()}
        ours = {p.stat().st_ino for p in (ws / ".git" / "objects").rglob("*") if p.is_file()}
        self.assertFalse(theirs & ours, "no object file is hard-linked to the owner's")
        self.assertTargetUntouched()

    def test_the_clone_runs_no_hook_and_no_configuration_of_the_owner(self):
        hook = self.target / ".git" / "hooks" / "post-checkout"
        hook.write_text(f"#!/bin/sh\ntouch {self.root}/hook-ran\n")
        hook.chmod(0o755)
        sh(self.target, "config", "core.fsmonitor", f"touch {self.root}/fsmonitor-ran")
        sh(self.target, "config", "core.hooksPath", str(self.target / ".git" / "hooks"))
        ws, state = change.prepare(self.cfg, "add a farewell", str(self.target))
        self.addCleanup(shutil.rmtree, ws, True)
        self.assertFalse((self.root / "hook-ran").exists())
        self.assertFalse((self.root / "fsmonitor-ran").exists())
        self.assertEqual(sh(ws, "config", "--local", "--get", "core.fsmonitor", check=False), "")

    def test_a_clone_that_fails_is_told_apart_from_what_is_refused(self):
        real = gitops.host_git

        def full(cwd, *args, **kw):
            return (128, b"", "No space left on device") if args[0] == "clone" else real(cwd, *args, **kw)
        with mock.patch.object(gitops, "host_git", full), self.assertRaises(change.NotCloned) as got:
            change.prepare(self.cfg, "add a farewell", str(self.target))
        self.assertIn("full disk", str(got.exception))
        self.assertNotIn("reachable", str(got.exception))

        def slow(cwd, *args, **kw):
            if args[0] == "rev-parse":
                raise RuntimeError("git rev-parse timed out after 900s")
            return real(cwd, *args, **kw)
        with mock.patch.object(gitops, "host_git", slow), self.assertRaises(change.NotCloned):
            change.prepare(self.cfg, "add a farewell", str(self.target))
        (self.target / ".git" / "shallow").write_text(sh(self.target, "rev-parse", "HEAD") + "\n")
        with self.assertRaises(change.Refused) as got:
            change.prepare(self.cfg, "add a farewell", str(self.target))
        self.assertNotIsInstance(got.exception, change.NotCloned)

    def test_the_state_says_what_the_run_is(self):
        ws, state = change.prepare(self.cfg, "add a farewell", str(self.target), slug="bye", profile="cheap", budget=3.5)
        self.addCleanup(shutil.rmtree, ws, True)
        ch = state["change"]
        self.assertEqual((state["slug"], state["idea"], state["profile"], state["budget_usd"], state["cost_usd"]),
                         ("bye", "add a farewell", "cheap", 3.5, 0.0))
        self.assertEqual((ch["kind"], ch["target"], ch["first_story"], ch["branch"], ch["intake_commit"], ch["from_run"]),
                         ("B", str(self.target.resolve()), 1, "work/bye", None, None))
        self.assertEqual(ch["target_tree"], sh(self.target, "rev-parse", "HEAD^{tree}"))
        self.assertEqual(ch["planned"], {"removed": 4, "moved": 2})   # CLAUDE.md, sub/AGENTS.md, .claude, __pycache__; the owner's PRD and tracker
        self.assertNotIn("gates", state)   # a change run goes on unattended unless the operator asks for a stop

    def test_the_operator_can_ask_for_the_stop_and_pause_after_is_stronger(self):
        ws, state = change.prepare(self.cfg, "add a farewell", str(self.target), pause_if_changes=True)
        self.addCleanup(shutil.rmtree, ws, True)
        self.assertEqual(state["gates"], {"after_plan_review": "pause_if_changes"})
        shutil.rmtree(ws)
        ws, state = change.prepare(self.cfg, "add a farewell", str(self.target), pause_if_changes=True, pause_after="plan_review")
        self.assertEqual(state["gates"], {"after_plan_review": "pause"})

    def test_the_budget_is_the_configurations_unless_the_flag_says_otherwise(self):
        ws, state = change.prepare(self.cfg, "add a farewell", str(self.target))
        self.addCleanup(shutil.rmtree, ws, True)
        self.assertEqual(state["budget_usd"], self.cfg["change_budget_usd"])
        self.assertEqual(self.cfg["change_budget_usd"], 10.0)

    def test_a_gate_the_operator_set_is_kept(self):
        self.cfg["gates"] = {**self.cfg["gates"], "after_plan_review": "pause"}
        ws, state = change.prepare(self.cfg, "add a farewell", str(self.target))
        self.addCleanup(shutil.rmtree, ws, True)
        self.assertNotIn("gates", state)
        shutil.rmtree(ws)
        ws, state = change.prepare(self.cfg, "add a farewell", str(self.target), pause_after="plan_review")
        self.assertEqual(state["gates"], {"after_plan_review": "pause"})


class Intake(ChangeBase):
    """The node: what is set aside, what is written, what is committed, and that the owner's repository is as it was."""
    extras = ("claude", "agents", "settings", "prd", "issue", "pyc")

    def start(self, *argv, **kw):
        code = self.change("add a farewell", "--pause-after", "plan_review", *argv, **kw)
        self.assertEqual(code, 3, self.out + self.err)
        return self.cws()

    def test_the_commit_sets_aside_the_owners_files_and_nothing_else(self):
        ws = self.start()
        state = self.state()
        intake = state["change"]["intake_commit"]
        self.assertEqual(sh(ws, "log", "-1", "--format=%s", intake), "chore(factory): change intake")
        self.assertEqual(sh(ws, "rev-parse", f"{intake}^"), state["change"]["target_rev"])
        tracked = self.tracked(intake)
        for gone in ("CLAUDE.md", "sub/AGENTS.md", ".claude/settings.json", "__pycache__/x.pyc", "docs/PRD.md", "issues/001-x.md"):
            self.assertNotIn(gone, tracked, gone)
        for kept in ("app.py", "tests/test_app.py", "docs/IDEA.md"):
            self.assertIn(kept, tracked, kept)
        self.assertIn(".factory/base/docs/PRD.md", tracked)
        self.assertIn(".factory/base/issues/001-x.md", tracked)
        self.assertEqual(sh(ws, "show", f"{intake}:.factory/base/docs/PRD.md"), EXTRAS["prd"][1].strip())
        self.assertEqual(treecheck.problems(gitops.tree_entries(ws, gitops.head_tree(ws))), [])
        self.assertEqual(sh(ws, "diff", "--name-only", state["change"]["target_rev"], intake).count("\n") + 1,
                         len(sh(ws, "diff", "--name-only", state["change"]["target_rev"], intake).splitlines()))
        self.assertTargetUntouched()

    def test_the_request_is_the_idea_and_the_state_records_the_intake(self):
        ws = self.start()
        self.assertEqual((ws / "docs/IDEA.md").read_text(), "# Idea\n\nadd a farewell\n")
        ch = self.state()["change"]
        self.assertEqual(ch["intake_commit"], sh(ws, "log", "--format=%H", "-1", "--grep", "change intake"))
        self.assertEqual(sorted(ch["set_aside"]), [".claude", "CLAUDE.md", "__pycache__", "sub/AGENTS.md"])
        self.assertEqual(sorted(ch["moved"]), ["docs/PRD.md", "issues/001-x.md"])
        self.assertEqual(self.state()["baseline"], ch["survey_commit"])   # the survey's commit takes the intake's place once the tests are green

    def test_the_run_dir_files_and_build_dirs_are_not_staged_and_the_gitignore_is_the_owners(self):
        ws = self.start()
        exclude = (ws / ".git/info/exclude").read_text().splitlines()
        for pattern in (".factory/state.json", ".factory/lock", "/.venv/", "__pycache__/", "*.pyc"):
            self.assertIn(pattern, exclude)
        self.assertFalse((ws / ".gitignore").exists())   # the target had none, and the run made none
        self.assertEqual(sh(ws, "status", "--porcelain"), "")

    def test_the_toolchain_and_the_release_cutoff_are_recorded_and_the_cutoff_is_not_before_the_commit(self):
        self.start()
        state = self.state()
        self.assertIn("python3", state["toolchain"])
        commit_time = int(sh(self.target, "log", "-1", "--format=%ct"))
        import calendar, time
        cutoff = calendar.timegm(time.strptime(state["release_cutoff"], "%Y-%m-%dT%H:%M:%SZ"))
        self.assertGreaterEqual(cutoff, commit_time)
        old = change.release_cutoff_at(7, int(time.time()) + 86400)
        self.assertGreater(calendar.timegm(time.strptime(old, "%Y-%m-%dT%H:%M:%SZ")), time.time())

    def test_a_run_killed_between_the_commit_and_its_checkpoint_does_not_commit_twice(self):
        ws = self.start()
        state = self.state()
        intake = state["change"]["intake_commit"]
        state["node"], state["change"]["intake_commit"] = "change.intake", None
        ctx = self.ctx(llm=self.llm)
        ctx.ws = ws
        ctx.checkpoint(state)
        sh(ws, "reset", "-q", "--hard", intake)   # as the kill left it: the commit is made, the checkpoint is not
        self.assertEqual(change.intake(ctx, state), change.NEXT_AFTER_INTAKE)
        self.assertEqual((state["change"]["intake_commit"], gitops.head(ws)), (intake, intake))

    def test_a_project_that_ignores_the_factorys_paths_gets_exceptions_in_its_gitignore(self):
        self.tearDown()
        self.gitignore = "docs/\nissues/\n"
        self.setUp()
        ws = self.start()
        self.assertIn("docs/IDEA.md", self.tracked())
        self.assertIn("!/docs/", (ws / ".gitignore").read_text())
        self.assertIn(".gitignore", sh(ws, "diff", "--name-only", f"{self.state()['change']['intake_commit']}^", self.state()["change"]["intake_commit"]))
        self.assertTargetUntouched()

    def test_a_project_that_ignores_all_markdown_gets_exceptions_in_its_gitignore(self):
        self.tearDown()
        self.gitignore = "*.md\n"
        self.setUp()
        ws = self.start()
        self.assertIn("docs/IDEA.md", self.tracked())
        self.assertIn("!/docs/**", (ws / ".gitignore").read_text())
        self.assertTargetUntouched()

    def test_a_project_whose_ignore_rules_cannot_be_overridden_stops_the_run_before_any_session(self):
        # A nested docs/.gitignore with `*` overrides root `.gitignore` exceptions
        (self.target / "docs").mkdir(exist_ok=True)
        (self.target / "docs" / ".gitignore").write_text("*\n")
        sh(self.target, "add", "-f", "docs/.gitignore")
        sh(self.target, "commit", "-q", "-m", "ignore everything under docs/")
        self.before = self.snapshot(self.target)
        code = self.change("add a farewell")
        self.assertEqual(code, 1)
        state = self.state()
        self.assertEqual((state["node"], state["failed_at"], state.get("failure_machine")), (FAILED, "change.intake", True))
        self.assertIn("ignore rules", state["failure"])
        self.assertEqual(self.llm.calls, [])
        self.assertTargetUntouched()


class Wiring(ChangeBase):
    def test_the_graph_has_no_research_decide_or_scaffold_and_does_not_run_them(self):
        g = nodes.build_graph("change")
        self.assertEqual(g.start, "change.intake")
        self.assertNotIn("research", g.nodes)
        self.assertNotIn("decide", g.nodes)
        self.assertNotIn("intake", g.nodes)
        self.assertIs(g.nodes["ship"].__wrapped__, change.ship)   # wrapped: it commits as the project's owner
        self.assertEqual(nodes.build_graph().start, "intake")
        self.assertIs(nodes.build_graph().nodes["ship"], nodes.ship)

    def test_the_run_goes_from_the_plan_review_past_the_scaffold_to_the_issues(self):
        code = self.change()
        self.assertEqual(code, 1)
        state = self.state()
        self.assertEqual((state["node"], state["failed_at"]), (FAILED, "implement"))   # a small PRD: the orchestrator wrote the one issue
        self.assertEqual(self.llm.calls, ["survey", "prd", "plan_review", "implement"])
        skipped = [e for e in self.events() if e["kind"] == "node_skipped"]
        self.assertEqual([(e["node"], e["next"]) for e in skipped], [("scaffold", "issues")])
        self.assertTargetUntouched()

    def test_the_hidden_scenarios_come_after_the_scaffold_when_they_are_on(self):
        self.cfg["use_holdouts"] = True
        self.change(script=self.script(holdout=stop))
        self.assertEqual(self.llm.calls, ["survey", "prd", "plan_review", "holdout"])

    def test_a_pause_after_plan_review_waits_before_the_scaffold_edge_and_approve_goes_on(self):
        self.assertEqual(self.change("add a farewell", "--pause-after", "plan_review"), 3)
        self.assertEqual(self.state()["paused"], {**self.state()["paused"], "gate": "after_plan_review", "next": "scaffold"})
        self.assertEqual(self.llm.calls, ["survey", "prd", "plan_review"])
        self.assertIn("docs/SURVEY.md", self.out)
        self.assertNotIn("decisions.md", self.out)
        self.assertEqual(self.main("resume", "farewell"), 3)   # resuming does not approve
        self.assertEqual(self.main("approve", "farewell"), 1)
        self.assertEqual(self.state()["failed_at"], "implement")
        self.assertEqual(self.llm.calls, ["survey", "prd", "plan_review", "implement"])

    def test_with_the_flag_a_plan_that_changes_nothing_does_not_pause_and_one_that_does_pauses_and_without_it_neither_does(self):
        self.assertEqual(self.state_after_plan(None, "--pause-if-changes"), "implement")
        self.tearDown()
        self.setUp()
        self.assertEqual(self.state_after_plan(["US-1.1"], "--pause-if-changes"), "scaffold")
        self.tearDown()
        self.setUp()
        self.assertEqual(self.state_after_plan(["US-1.1"]), "implement")

    def state_after_plan(self, changes, *argv):
        real = nodes.plan_review

        def review(ctx, state):
            nxt = real(ctx, state)
            if changes:
                state["change"]["changes"] = changes
            return nxt
        with mock.patch.object(nodes, "plan_review", review):
            self.change("add a farewell", *argv)
        s = self.state()
        return "scaffold" if s.get("paused") else s["failed_at"]

    def test_the_default_gate_is_pause_if_changes_for_a_change_run_and_nothing_for_a_build(self):
        self.assertIn("pause_if_changes", __import__("factory.gates", fromlist=["GATES"]).GATES["after_plan_review"]["modes"])
        self.assertIsNone(__import__("factory.gates", fromlist=["check_config"]).check_config({"after_plan_review": "pause_if_changes"}))

    def test_the_limits_are_the_change_ones_and_a_build_keeps_its_own(self):
        self.change(script=self.script(prd=prd_writer(change_prd(criteria=6))))
        issues_prompt = dict(self.llm.prompts)["issues"]
        self.assertRegex(issues_prompt, r"at most\s+4 issues")
        self.assertIn("At most 15 in all", " ".join(dict(self.llm.prompts)["prd"].split()))
        self.assertIn("those the change adds and those the project already has", " ".join(dict(self.llm.prompts)["prd"].split()))   # the entry-path rule reaches the change run's PRD writer and its plan review
        self.assertIn("unless the PRD says that the project already establishes it there", " ".join(dict(self.llm.prompts)["plan_review"].split()))
        self.assertEqual(self.cfg["max_issues"], 8)   # the configuration the command was given is not changed
        self.assertEqual(change.limits({"max_issues": 8, "change_max_issues": 4, "change_max_criteria": 15}), {"max_issues": 4, "max_criteria": 15})
        self.assertEqual(change.limits({"max_issues": 2, "change_max_issues": 4, "change_max_criteria": 15})["max_issues"], 2)
        self.assertEqual(nodes.criteria_limit({"max_issues": 8}), 160)
        self.assertEqual(nodes.criteria_limit({"max_issues": 4, "max_criteria": 15}), 15)

    def test_resume_of_a_change_run_goes_through_the_change_graph(self):
        self.cfg["max_node_retries"] = 0
        with mock.patch.object(nodes, "commit", side_effect=nodes.NodeError("the disk is full")):
            self.assertEqual(self.change(), 1)
        self.assertEqual(self.state()["failed_at"], "change.intake")
        self.assertEqual(self.llm.calls, [])
        self.assertEqual(self.main("resume", "farewell"), 1)   # a failed run is not continued without --retry
        self.assertEqual(self.main("resume", "farewell", "--retry"), 1)
        state = self.state()
        self.assertEqual(state["failed_at"], "implement")
        self.assertEqual(self.llm.calls, ["survey", "prd", "plan_review", "implement"])
        self.assertTrue(state["change"]["intake_commit"])
        self.assertTargetUntouched()

    def test_resume_applies_a_budget_and_the_change_limits_again(self):
        self.cfg["max_node_retries"] = 0
        with mock.patch.object(nodes, "commit", side_effect=nodes.NodeError("the disk is full")):
            self.change("add a farewell", "--budget", "3")
        self.assertEqual(self.state()["budget_usd"], 3.0)
        self.cfg["change_max_issues"] = 2
        self.llm = tf.FakeLLM(self.script(prd=prd_writer(change_prd(criteria=6))))
        self.main("resume", "farewell", "--retry")
        self.assertRegex(dict(self.llm.prompts)["issues"], r"at most\s+2 issues")
        self.assertEqual(self.state()["budget_usd"], 3.0)


class ChangeOfAProduct(ChangeBase):
    """Target A: a project the factory built (a product build with the fake model, then a change to it)."""

    def script(self, **over):
        return super().script(**{"prd": prd_writer(change_prd(first=3)), **over})   # the old PRD's last story is 2

    def setUp(self):
        tf.Base.setUp(self)
        self.root = Path(self.tmp.name)
        self.cfg["builds_dir"] = str(self.root / "builds")
        self.cfg["quality"] = {**self.cfg["quality"], "red_check": False}   # as `ChangeBase.setUp` has it: the fixtures add tests that pass at once
        self.llm = tf.FakeLLM(tf.criteria_script())
        self.cfg["max_review_rounds"] = 1
        self.addCleanup(shutil.rmtree, sandbox.export_root(self.cfg, self.cfg_ws("old")), True)
        self.assertEqual(self.main("new", "a converter", "--slug", "old"), 0, self.out + self.err)
        self.target = self.cfg_ws("old")
        self.before = self.snapshot(self.target)
        self.old_state = (sandbox.run_dir(self.cfg, self.target) / "state.json").read_bytes()
        self.llm = tf.FakeLLM(self.script())

    def cfg_ws(self, slug: str) -> Path:
        return Path(self.cfg["builds_dir"]) / slug

    def test_it_is_a_change_to_a_finished_run_and_the_old_run_is_left_as_it_ended(self):
        code = self.change("add a farewell", "--pause-after", "plan_review")
        self.assertEqual(code, 3, self.out + self.err)
        ch = self.state()["change"]
        self.assertEqual((ch["kind"], ch["from_run"], ch["first_story"]), ("A", "old", 3))   # the old PRD's last story is 2
        self.assertEqual((sandbox.run_dir(self.cfg, self.target) / "state.json").read_bytes(), self.old_state)
        self.assertTargetUntouched()

    def test_the_old_builds_files_move_aside_and_its_contract_stays(self):
        self.change("add a farewell", "--pause-after", "plan_review")
        tracked = self.tracked()
        self.assertIn(".factory/contract.json", tracked)
        was = self.tracked(self.state()["change"]["target_rev"])
        for old in ("docs/decisions.md", "docs/research.md"):   # 2026-12-18: not the factory's paths: they stay where they are and a change to them is delivered
            self.assertIn(old, tracked)
            self.assertNotIn(f".factory/base/{old}", tracked)
        for old in ("docs/FACTORY-REPORT.md", "docs/review-1.md", "docs/PRD.md"):
            self.assertIn(old, was)
            self.assertIn(f".factory/base/{old}", tracked, old)
            if old != "docs/PRD.md":
                self.assertNotIn(old, tracked, old)
        self.assertEqual(sh(self.cws(), "show", "HEAD:.factory/base/docs/PRD.md"), tf.CRITERIA_PRD.strip())
        self.assertTrue(sh(self.cws(), "show", "HEAD:docs/PRD.md").startswith("Kind: feature"))
        self.assertEqual([t for t in tracked if t.startswith("issues/")], [])
        self.assertTrue([t for t in tracked if t.startswith(".factory/base/issues/")])


    def old_store(self, *scenarios):
        holdout.save(holdout.store_for(self.cfg, self.target), {"scenarios": list(scenarios), "uncovered": ["US-9.9 needs a browser"]})

    def test_old_scenarios_that_check_a_changed_criterion_are_retired_failing_ones_dropped_and_the_rest_join_the_store(self):
        self.cfg["use_holdouts"] = True
        self.cfg["gates"] = {**self.cfg["gates"], "after_plan_review": "shadow"}
        retire = scenario("US-1.1", "python3 -c \"print('old')\"", {"exit_code": 0})
        kept = scenario("US-2.3", f"python3 -c \"print('x', '{MARK}')\"", {"exit_code": 0})
        wrong = scenario("S-9", "false", {"exit_code": 0})
        clash = scenario("KEEP-1", "python3 -c \"print('y')\"", {"exit_code": 0})
        self.old_store(retire, kept, wrong, clash)
        before = (holdout.store_for(self.cfg, self.target) / holdout.FILE).read_bytes()
        keep = scenario("KEEP-1", "python3 -c \"print('z')\"", {"exit_code": 0})
        new = scenario("US-3.1", "python3 -c \"import sys; sys.exit(1)\"", {"exit_code": 1})
        script = self.script(holdout=writer(new, keep), prd=prd_writer(change_prd(first=3, changes="US-1.1", criteria=1)))
        self.change("add a farewell", script=script)
        ch = self.state()["change"]
        self.assertEqual(ch["retired"], ["US-1.1"])
        self.assertEqual(ch["dropped_at_base"], ["S-9"])
        self.assertEqual(ch["regression_ids"], ["US-2.3", "REG1-KEEP-1"])
        ids = [sc["id"] for sc in holdout.load(holdout.store_for(self.cfg, self.cws()))["scenarios"]]
        self.assertEqual(ids, ["US-3.1", "KEEP-1", "US-2.3", "REG1-KEEP-1"])
        self.assertEqual((holdout.store_for(self.cfg, self.target) / holdout.FILE).read_bytes(), before)   # the old store is only read
        self.assertNotIn(MARK, json.dumps(self.state()))
        self.assertTargetUntouched()

    def test_a_green_inherited_contract_needs_no_survey_session_and_its_survey_is_rendered_from_the_old_build(self):
        self.change("add a farewell", "--pause-after", "plan_review")
        self.assertNotIn("survey", self.llm.calls)
        ch, ws = self.state()["change"], self.cws()
        old = sh(self.target, "show", "HEAD:.factory/contract.json")
        self.assertEqual(sh(ws, "show", f"{ch['survey_commit']}:.factory/contract.json"), old)
        doc = sh(ws, "show", f"{ch['survey_commit']}:docs/SURVEY.md")
        self.assertIn(json.loads(old)["test_cmd"], doc)
        self.assertIn("built by the factory (run `old`)", doc)
        self.assertEqual((ch["base_red"], ch["has_tests"], ch["base_tests"] >= 3), (False, True, True))
        self.assertEqual(self.state()["baseline"], ch["survey_commit"])
        self.assertTargetUntouched()

    def test_a_red_inherited_contract_gets_a_survey_session_to_repair_it(self):
        self.target_contract(self.target, "false")
        self.before = self.snapshot(self.target)
        self.change("add a farewell", "--pause-after", "plan_review")
        self.assertEqual(self.llm.calls[0], "survey")
        self.assertEqual(self.state()["change"]["bash_extra"], [f"Bash({tf.TEST_CMD})"])

    def target_contract(self, ws, cmd):
        (ws / ".factory/contract.json").write_text(json.dumps({"test_cmd": cmd}))
        sh(ws, "add", "-A", "-f")
        sh(ws, "commit", "-q", "-m", "a contract that no longer runs")

    def test_a_target_with_the_contract_and_no_finished_run_is_a_lite_one(self):
        (sandbox.run_dir(self.cfg, self.target) / "state.json").unlink()
        self.before = self.snapshot(self.target)
        self.change("add a farewell", "--pause-after", "plan_review")
        self.assertEqual(self.state()["change"]["kind"], "A-lite")
        self.assertEqual(self.state()["change"]["first_story"], 3)

    def test_the_stack_and_services_of_the_old_run_are_taken_over_as_they_were(self):
        state = json.loads(self.old_state)
        state.update(stack="demo", stack_def={"name": "demo"}, stack_files={"a": "b"}, services=["postgres"], service_images={"postgres": "x@sha256:1"},
                     service_specs={"postgres": {"image": "x"}})
        (sandbox.run_dir(self.cfg, self.target) / "state.json").write_text(json.dumps(state))
        ws, new = change.prepare(self.cfg, "add a farewell", str(self.target), slug="farewell")
        self.addCleanup(shutil.rmtree, ws, True)
        for key in change.OLD_RUN_KEYS:
            self.assertEqual(new[key], state[key], key)
        self.assertEqual(new["change"]["kind"], "A")

    def test_an_old_state_that_did_not_end_is_no_finished_run(self):
        state = json.loads(self.old_state)
        state["node"] = "implement"
        (sandbox.run_dir(self.cfg, self.target) / "state.json").write_text(json.dumps(state))
        _, new = change.prepare(self.cfg, "add a farewell", str(self.target), slug="farewell")
        self.addCleanup(shutil.rmtree, self.cws("farewell"), True)
        self.assertEqual(new["change"]["kind"], "A-lite")


# ------------------------------------------------------------------------------------------------ the survey

PYTEST_CMD = "python3 -m unittest discover -s tests -v 2>&1"


class SurveyPure(unittest.TestCase):
    def test_reserved_paths_are_the_factorys_documents_and_everything_under_dot_factory(self):
        self.assertEqual(change.reserved(["app.py", "docs/IDEA.md", b"docs/SURVEY.md", ".factory/contract.json", ".factory/base/docs/PRD.md",
                                          "docs/PRD.md", "issues/001-x.md", ".factoryx/a", "docs/IDEA.md.bak"]),
                         ["docs/IDEA.md", "docs/SURVEY.md", ".factory/contract.json", ".factory/base/docs/PRD.md"])
        self.assertEqual(change.reserved([]), [])

    def test_a_command_is_offered_to_a_session_only_as_it_stands(self):
        self.assertEqual(change.bash_entry("make test"), "Bash(make test)")
        self.assertEqual(change.bash_entry("  ./gradlew test --offline 2>&1 "), "Bash(./gradlew test --offline 2>&1)")
        for bad in ("make *", "make test:*", "(make test)", "make test)", "a\nb", "a\0b", "a\tb", "", "   ", "x" * (change.MAX_BASH_ENTRY + 1), None, 5, ["make"]):
            self.assertIsNone(change.bash_entry(bad), repr(bad))

    def test_the_entries_of_a_contract_are_its_test_and_setup_commands_without_repeats_and_without_what_is_already_allowed(self):
        self.assertEqual(change.bash_extra_of({"test_cmd": "make test", "setup_cmd": "make deps"}), ["Bash(make test)", "Bash(make deps)"])
        self.assertEqual(change.bash_extra_of({"test_cmd": "make test", "setup_cmd": "make test"}), ["Bash(make test)"])
        self.assertEqual(change.bash_extra_of({"test_cmd": "make *", "setup_cmd": "make deps"}), ["Bash(make deps)"])
        self.assertEqual(change.bash_extra_of({"test_cmd": "pytest", "run_cmd": "make run"}), ["Bash(pytest)", "Bash(make run)", "Bash(make run *)"])   # 2026-12-18: the run prefix is allowed too

    def test_the_state_is_read_again_as_data(self):
        self.assertEqual(change.bash_extra({}), ())
        self.assertEqual(change.bash_extra({"change": {}}), ())
        self.assertEqual(change.bash_extra({"change": {"bash_extra": "Bash(x)"}}), ())
        got = change.bash_extra({"change": {"bash_extra": ["Bash(make test)", "Bash(*)", "Bash(a *)", "make test", 5, "Bash(a\nb)", "Bash(x", "Bash()"]}})
        self.assertEqual(got, ("Bash(make test)",))

    def test_a_build_has_the_allow_lists_it_always_had_and_a_change_run_has_its_entries_after_them(self):
        self.assertEqual(nodes.code_bash(None), nodes.CODE_BASH)
        self.assertEqual(nodes.review_bash(None), nodes.REVIEW_BASH)
        self.assertEqual(nodes.code_bash(None, ()), nodes.CODE_BASH)
        self.assertEqual(nodes.code_bash(None, ("Bash(make test)",)), [*nodes.CODE_BASH, "Bash(make test)"])
        self.assertEqual(nodes.review_bash(None, ("Bash(make test)",)), [*nodes.REVIEW_BASH, "Bash(make test)"])
        self.assertEqual(nodes.change_bash({"slug": "x"}), ())
        self.assertEqual(nodes.change_bash({"change": {"bash_extra": ["Bash(make test)"]}}), ("Bash(make test)",))

    def test_the_test_paths_of_a_session_are_a_short_plain_expression(self):
        for ok in (r"^tests/", r"(^|/)test_[^/]*\.py$", r"(^|/)(tests?|__tests__)/|\.spec\.[jt]s$", change.DEFAULT_TEST_PATHS, r"_test\.go$"):
            self.assertEqual(change.test_paths_problem(ok), "", ok)
        for bad in ("", "  ", None, 5, "x" * (change.MAX_TEST_PATHS + 1), "(a+)+$", "(a|aa)*b", "(?=x)y", r"(a)\1", "(unclosed", "[z-a]", "a\nb", "a\0b",
                    ".*.*.*.*x", "a+b+c+d+e"):
            self.assertNotEqual(change.test_paths_problem(bad), "", repr(bad))

    def test_a_path_is_a_test_path_by_the_recorded_expression_and_by_the_default_when_there_is_none_or_it_is_unusable(self):
        state = {"change": {"test_paths": r"^spec/"}}
        self.assertTrue(change.is_test_path(state, "spec/a.rb"))
        self.assertFalse(change.is_test_path(state, "tests/a.py"))
        for state in ({}, {"change": {}}, {"change": {"test_paths": "(a+)+"}}, {"change": {"test_paths": 5}}):
            self.assertTrue(change.is_test_path(state, "tests/test_a.py"), state)
            self.assertTrue(change.is_test_path(state, "src/foo.test.ts"), state)
            self.assertFalse(change.is_test_path(state, "src/app.py"), state)

    def test_the_interface_section_of_an_old_prd(self):
        text = "# PRD\n\n## Goal\n\nx\n\n## Interface\n\n- `tool a`: does a\n\n### Details\n\nmore\n\n## Out of scope\n\nno\n"
        self.assertEqual(change._interface_of(text), "## Interface\n\n- `tool a`: does a\n\n### Details\n\nmore\n")
        self.assertEqual(change._interface_of("# PRD\n\n## Goal\n\nx\n"), "")
        self.assertLessEqual(len(change._interface_of("## Interface\n\n" + "x" * 20000)), change.MAX_INTERFACE)

    def test_a_red_gate_is_genuine_only_when_the_tests_ran_and_failed(self):
        from factory.gate import GateResult
        self.assertTrue(change._genuine(GateResult(False, 3, "any words", "", tests_failed=True)))   # the field, never the words of the reason
        self.assertFalse(change._genuine(GateResult(False, 0, "test command exited 1 before any test result was printed: x", "")))
        self.assertFalse(change._genuine(GateResult(False, 0, "zero tests ran", "")))
        self.assertFalse(change._genuine(GateResult(False, 3, "test command exited 1", "", setup_failed=True, tests_failed=True)))
        self.assertFalse(change._genuine(GateResult(False, 3, "test command exited 1", "")))
        self.assertFalse(change._genuine(GateResult(False, 0, "bad contract: x", "")))
        self.assertFalse(change._genuine(GateResult(True, 3, "all checks passed", "")))


class SurveyPrompt(ChangeBase):
    """What the prompt tells the session is what the gate does."""

    def text(self) -> str:
        return (nodes.ROOT / "prompts" / "survey.md").read_text()

    def test_every_shape_of_count_the_prompt_names_is_one_the_gate_reads(self):
        from factory import gate
        samples = ["Ran 7 tests in 0.1s", "7 passed in 0.12s", "=== 1 failed, 7 passed in 0.12s ===", "5 failed, 7 passed", "Tests  7 passed (7)",
                   "Tests: 1 failed, 7 passed, 8 total", "test result: ok. 7 passed; 0 failed", "# pass 7", "ℹ pass 7"]
        for out in samples:
            self.assertEqual(gate.count_tests(out + "\n", None), 7, out)
        self.assertIsNone(gate.count_tests("all good\n", None))
        self.assertEqual(gate.count_tests("3 passed\n2 failed\n", r"(\d+) (?:passed|failed)"), 5)
        text = self.text()
        for shape in ("Ran N test", "N passed", "Tests  N passed", "Tests: ... N passed", "test result: ok. N passed", "# pass N", "ℹ pass N"):
            self.assertIn(shape, text)

    def test_the_prompt_says_the_hard_facts(self):
        text = " ".join(self.text().split())
        for fact in ("WITH network", "NO network and an EMPTY home", "inside that copy", "exit non-zero", "`; true`", "ONE capture group", "A count of 0 is red",
                     "no other key is allowed", "`.factory/base/`", "new files only", "Any other file you write or change is discarded", "`test_paths`",
                     "`has_tests`", "do not pick a subset", "`docs/SURVEY.md`", "`.factory/contract.json`", "Never `~`"):
            self.assertIn(fact, text.replace("Do not pick", "do not pick"))

    def test_the_prompt_names_no_stack_and_no_tool_of_any_project(self):
        text = self.text()
        self.assertNotIn("$stack", text)
        self.assertIn("$operator_notes", text)

    def test_the_session_is_given_the_notes_the_run_asks_for_and_none_otherwise(self):
        self.change("add a farewell", "--pause-after", "plan_review")
        plain = dict(self.llm.prompts)["survey"]
        self.assertNotIn("The operator", plain)
        self.assertNotIn("$operator_notes", plain)
        self.assertIn("add a farewell", plain)   # the rules carry the idea


class SurveyRun(ChangeBase):
    """The node, in whole runs of the command with a fake model: what it commits, records and refuses."""

    def go(self, *argv, script=None, **kw):
        code = self.change("add a farewell", "--pause-after", "plan_review", *argv, script=script, **kw)
        return code

    def test_a_green_project_is_surveyed_committed_and_recorded(self):
        self.assertEqual(self.go(), 3, self.out + self.err)
        state, ws = self.state(), self.cws()
        ch = state["change"]
        self.assertEqual(sh(ws, "log", "-1", "--format=%s", ch["survey_commit"]), change.SURVEY_SUBJECT)
        self.assertEqual(sh(ws, "rev-parse", f"{ch['survey_commit']}^"), ch["intake_commit"])
        self.assertEqual(state["baseline"], ch["survey_commit"])
        self.assertEqual(state["review_commit"], ch["survey_commit"])
        self.assertEqual(ch["base_tree"], sh(ws, "rev-parse", f"{ch['survey_commit']}^{{tree}}"))
        self.assertEqual((state["committed_test_count"], ch["base_tests"], ch["base_red"]), (1, 1, False))
        self.assertEqual(len(state["contract_sha"]), 64)
        self.assertEqual((ch["test_paths"], ch["has_tests"], ch["bash_extra"]), ("^tests/", True, [f"Bash({tf.TEST_CMD})"]))
        tracked = self.tracked(ch["survey_commit"])
        self.assertTrue({".factory/contract.json", "docs/SURVEY.md", "docs/IDEA.md"} <= tracked)
        self.assertEqual(sh(ws, "show", f"{ch['survey_commit']}:.factory/contract.json"), json.dumps({"test_cmd": tf.TEST_CMD}))
        self.assertEqual(self.llm.calls, ["survey", "prd", "plan_review"])
        self.assertTargetUntouched()

    def test_the_survey_session_is_a_code_session_with_the_usual_allow_list_and_no_extra(self):
        self.go()
        self.assertEqual(self.llm.allowed["survey"], [*nodes.CODE_BASH, "Skill"] if self.llm.allowed["survey"][-1:] == ["Skill"] else nodes.CODE_BASH)
        self.assertEqual(self.llm.tools["survey"][:1], ["Read"])
        self.assertIn("Bash", self.llm.tools["survey"])

    def test_a_file_the_survey_was_not_to_touch_is_discarded_and_the_step_tried_again(self):
        base = surveyor()

        def survey(ws, n):
            out = base(ws, n)
            if n == 1:
                tf.write(ws, "app.py", "def greet(name):\n    return 'changed'\n")
                tf.write(ws, "docs/extra.md", "x\n")
            return out
        self.assertEqual(self.go(script=self.script(survey=survey)), 3)
        self.assertEqual(self.llm.calls.count("survey"), 2)
        told = [p for n, p in self.llm.prompts if n == "survey"][1]
        self.assertIn("app.py", told)
        self.assertIn("may not add them: docs/extra.md", told)   # a new file that is no test is removed, and is not what failed the try
        self.assertIn("may write only", told)
        self.assertEqual(sh(self.cws(), "show", "HEAD:app.py"), APP.strip())
        self.assertFalse((self.cws() / "docs/extra.md").exists())

    def test_what_a_test_run_leaves_behind_is_removed_and_said_and_fails_nothing(self):
        base = surveyor()
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "keep").write_text("x\n")

        def survey(ws, n):
            out = base(ws, n)
            tf.write(ws, ".coverage", "x\n")
            tf.write(ws, "junit.xml", "<x/>\n")
            (ws / "report").symlink_to(outside)
            return out
        self.assertEqual(self.go(script=self.script(survey=survey)), 3, self.out + self.err)
        self.assertEqual(self.llm.calls.count("survey"), 1)
        self.assertFalse({".coverage", "junit.xml", "report"} & self.tracked())
        self.assertFalse((self.cws() / "junit.xml").exists())
        self.assertTrue((outside / "keep").exists())
        self.assertIn("removed what the session left behind", self.out)

    def test_the_next_try_is_told_what_was_removed_that_the_command_needed(self):
        base = surveyor("sh run_tests.sh")

        def survey(ws, n):
            tf.write(ws, "run_tests.sh", "python3 -m unittest discover -s tests\n")
            return base(ws, n)
        self.go(script=self.script(survey=survey))
        self.assertIn("may not add them: run_tests.sh", [p for n, p in self.llm.prompts if n == "survey"][1])

    def test_a_deleted_file_or_a_new_protected_one_still_fails_the_survey(self):
        base = surveyor()

        def survey(ws, n):
            out = base(ws, n)
            if n == 1:
                (ws / "app.py").unlink()
                tf.write(ws, "CLAUDE.md", "x\n")
                tf.write(ws, ".claude/settings.json", "{}\n")
            return out
        self.assertEqual(self.go(script=self.script(survey=survey)), 3, self.out + self.err)
        told = [p for n, p in self.llm.prompts if n == "survey"][1]
        said = told.partition("it also changed")[2].partition("All of it was discarded")[0]
        for path in ("app.py", "CLAUDE.md", ".claude/settings.json"):
            self.assertIn(path, said)

    def test_a_project_with_tests_may_not_get_new_ones_and_one_without_may(self):
        base = surveyor()

        def adds(ws, n):
            out = base(ws, n)
            tf.write(ws, "tests/test_char.py", "import unittest\nclass C(unittest.TestCase):\n    def test_c(self):\n        self.assertTrue(True)\n")
            return out
        self.assertEqual(self.go(script=self.script(survey=adds)), 1)   # `has_tests` says true: the new file is a stray one, every time
        self.assertIn("may write only", self.state()["last_error"]["survey"])
        self.assertTargetUntouched()

    def test_a_project_without_tests_gets_characterization_tests_and_they_are_committed(self):
        self.tearDown()
        self.bare = True
        self.setUp()
        base = surveyor()

        def survey(ws, n):
            out = base(ws, n)
            tf.write(ws, "tests/__init__.py", "")
            tf.write(ws, "tests/test_char.py", "import pathlib\nimport sys\nimport unittest\n\nsys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))\n"
                                               "from app import greet\n\n\nclass C(unittest.TestCase):\n    def test_c(self):\n        self.assertEqual(greet('a'), 'hello a')\n")
            return {**out, "has_tests": False}
        self.assertEqual(self.go(script=self.script(survey=survey)), 3, self.out + self.err)
        ch = self.state()["change"]
        self.assertFalse(ch["has_tests"])
        self.assertIn("tests/test_char.py", self.tracked(ch["survey_commit"]))
        self.assertEqual(self.state()["committed_test_count"], 1)

    def test_a_survey_that_changes_a_test_the_project_has_is_refused_even_when_it_says_it_added_tests(self):
        base = surveyor()

        def survey(ws, n):
            out = base(ws, n)
            tf.write(ws, "tests/test_app.py", "import unittest\nclass T(unittest.TestCase):\n    def test_t(self):\n        self.assertTrue(True)\n")
            return {**out, "has_tests": False}
        self.assertEqual(self.go(script=self.script(survey=survey)), 1)
        self.assertIn("may write only", self.state()["last_error"]["survey"])
        self.assertEqual(sh(self.cws(), "show", "HEAD:tests/test_app.py"), APP_TEST.strip())

    def test_an_output_that_is_not_what_was_asked_for_is_tried_again(self):
        for out in ({"test_paths": "(a+)+$", "has_tests": True, "summary": "x"}, {"test_paths": "^tests/", "has_tests": "yes", "summary": "x"},
                    {"test_paths": "", "has_tests": True, "summary": "x"}):
            self.tearDown()
            self.setUp()
            base = surveyor()

            def survey(ws, n, out=out, base=base):
                base(ws, n)
                return out
            self.cfg["max_node_retries"] = 0
            self.assertEqual(self.go(script=self.script(survey=survey)), 1, out)
            self.assertEqual(self.state()["failed_at"], "survey")
            self.assertEqual(self.llm.calls, ["survey"])

    def test_a_contract_with_a_stack_or_a_service_is_refused_in_a_run_that_has_none(self):
        self.cfg["max_node_retries"] = 0
        for extra in ({"stack": "python"}, {"services": ["postgres"]}):
            self.tearDown()
            self.setUp()
            self.cfg["max_node_retries"] = 0
            self.assertEqual(self.go(script=self.script(survey=surveyor(**extra))), 1)
            self.assertIn("no stack and no service", self.state()["last_error"]["survey"])

    def test_a_contract_that_is_not_json_or_has_no_test_command_is_tried_again(self):
        self.cfg["max_node_retries"] = 0
        base = surveyor()

        def survey(ws, n):
            out = base(ws, n)
            tf.write(ws, ".factory/contract.json", "{not json")
            return out
        self.assertEqual(self.go(script=self.script(survey=survey)), 1)
        self.assertIn("not valid JSON", self.state()["last_error"]["survey"])

    def failing_target(self):
        self.tearDown()
        self.failing = True
        self.setUp()

    def test_a_project_whose_tests_fail_stops_the_run_before_any_prd_is_paid_for_and_says_what_to_do(self):
        self.failing_target()
        self.assertEqual(self.go(), 1)
        state = self.state()
        self.assertEqual((state["node"], state["failed_at"]), (FAILED, "survey"))
        self.assertIn(f"the project's own tests fail at {state['change']['target_rev'][:12]}", state["failure"])
        for hint in ("fix them first", "--red-baseline", "--test-cmd"):
            self.assertIn(hint, state["failure"])
        self.assertEqual(self.llm.calls, ["survey", "survey"])   # tried once more, then stopped
        self.assertNotIn("prd", self.llm.calls)
        self.assertEqual(gitops.head(self.cws()), state["change"]["intake_commit"])   # nothing was committed
        self.assertTargetUntouched()

    def test_a_red_project_with_red_baseline_is_committed_red_and_the_contract_is_pinned(self):
        self.failing_target()
        red_prd = "Kind: fix\nChanges: none\n\n# PRD\n\n- US-1.1: the project's test command exits 0 with at least 2 tests\n- US-1.2: the greeting is polite\n"
        self.assertEqual(self.go("--red-baseline", script=self.script(prd=prd_writer(red_prd))), 3, self.out + self.err)
        state, ch = self.state(), self.state()["change"]
        self.assertEqual((ch["base_red"], ch["red_baseline"], ch["narrowed"]), (True, True, None))
        self.assertEqual(state["committed_test_count"], 2)   # `Ran 2 tests`: one passes, one fails
        self.assertEqual(state["baseline"], ch["survey_commit"])
        self.assertEqual(len(state["contract_sha"]), 64)
        self.assertEqual(self.llm.calls, ["survey", "prd", "plan_review"])
        self.assertIn("fix failing tests", dict(self.llm.prompts)["survey"])
        self.assertTargetUntouched()

    def test_a_prd_for_a_red_baseline_without_the_criterion_that_the_tests_pass_is_told_to_have_it(self):
        self.failing_target()
        self.cfg["max_node_retries"] = 0
        self.assertEqual(self.go("--red-baseline"), 1)
        self.assertIn("`US-1.1: the project's test command exits 0 with at least 2 tests`", self.state()["last_error"]["prd"])
        self.assertIn("exits 0 with at least 2 tests", dict(self.llm.prompts)["prd"])

    def test_red_baseline_on_a_green_project_changes_nothing(self):
        self.assertEqual(self.go("--red-baseline"), 3)
        self.assertFalse(self.state()["change"]["base_red"])
        self.assertTrue(self.state()["change"]["red_baseline"])

    def test_a_contract_whose_command_prints_no_count_is_not_a_failing_project_and_is_tried_again_with_the_reason(self):
        self.cfg["max_node_retries"] = 1
        seen = []

        def survey(ws, n):
            seen.append(n)
            return surveyor("true" if n == 1 else tf.TEST_CMD)(ws, n)
        self.assertEqual(self.go(script=self.script(survey=survey)), 3, self.out + self.err)
        self.assertEqual(seen, [1, 2])
        told = [p for n, p in self.llm.prompts if n == "survey"][1]
        self.assertIn("could not find a passing-test count", told)

    def test_a_contract_that_stays_unusable_fails_the_node_and_is_not_a_failing_project(self):
        self.cfg["max_node_retries"] = 1
        self.assertEqual(self.go(script=self.script(survey=surveyor("true"))), 1)
        state = self.state()
        self.assertNotIn("the project's own tests fail", state["failure"])
        self.assertEqual((state["failed_at"], state.get("failure_machine")), ("survey", None))
        self.assertEqual(self.llm.calls, ["survey", "survey"])
        self.assertTargetUntouched()

    def test_a_setup_that_fails_is_not_a_failing_project_either(self):
        self.cfg["max_node_retries"] = 0
        self.assertEqual(self.go(script=self.script(survey=surveyor(setup_cmd="exit 3"))), 1)
        self.assertNotIn("the project's own tests fail", self.state()["failure"])
        self.assertIn("setup failed", self.state()["last_error"]["survey"])

    def test_the_operators_test_command_replaces_the_one_the_session_wrote_and_the_survey_says_so(self):
        cmd = "python3 -m unittest discover -s tests 2>&1"
        self.assertEqual(self.go("--test-cmd", cmd, script=self.script(survey=surveyor("false"))), 3, self.out + self.err)
        ch = self.state()["change"]
        self.assertEqual(ch["narrowed"], cmd)
        ws = self.cws()
        self.assertEqual(json.loads(sh(ws, "show", f"{ch['survey_commit']}:.factory/contract.json"))["test_cmd"], cmd)
        self.assertIn(f"The operator named the test command: `{cmd}`", sh(ws, "show", f"{ch['survey_commit']}:docs/SURVEY.md"))
        self.assertIn(cmd, [p for n, p in self.llm.prompts if n == "survey"][0])
        self.assertEqual(ch["bash_extra"], [f"Bash({cmd})"])

    def test_a_test_command_that_is_not_one_line_is_refused_before_anything_is_made(self):
        for bad in ("", "  ", "a\nb", "x" * (change.MAX_TEST_CMD + 1)):
            self.assertIn("--test-cmd", str(self.go("--test-cmd", bad)) + self.err)
            self.assertFalse(self.cws().exists())
            self.assertEqual(self.llm.calls, [])

    def test_a_commit_that_was_made_and_not_recorded_is_judged_again_and_recorded_without_a_session(self):
        self.go()
        ws, state = self.cws(), self.state()
        head = state["change"]["survey_commit"]
        sh(ws, "reset", "-q", "--hard", head)   # as a kill leaves it: the survey's commit is made, nothing after it and nothing recorded
        for key in ("survey_commit", "base_tree", "base_tests", "base_red", "bash_extra"):
            state["change"].pop(key)
        for key in ("contract_sha", "committed_test_count"):
            state.pop(key)
        state["baseline"] = state["change"]["intake_commit"]
        state["node"] = "survey"
        calls = len(self.llm.calls)
        ctx = self.ctx(llm=self.llm)
        ctx.ws = ws
        self.assertEqual(change.survey(ctx, state), change.NEXT_AFTER_SURVEY)
        self.assertEqual(len(self.llm.calls), calls)
        self.assertEqual((state["change"]["survey_commit"], state["baseline"], gitops.head(ws), state["committed_test_count"]), (head, head, head, 1))
        self.assertEqual(state["change"]["bash_extra"], [f"Bash({tf.TEST_CMD})"])

    def test_a_retry_of_the_survey_starts_from_the_baseline_commit(self):
        self.cfg["max_node_retries"] = 1
        seen = []

        def survey(ws, n):
            seen.append((ws / "docs/SURVEY.md").exists())
            return surveyor("true" if n == 1 else tf.TEST_CMD)(ws, n)
        self.go(script=self.script(survey=survey))
        self.assertEqual(seen, [False, False])


class ReservedGate(ChangeBase):
    """The gate of a change run refuses a tree that changes what the factory owns."""

    def paused(self):
        self.assertEqual(self.change("add a farewell", "--pause-after", "plan_review"), 3, self.out + self.err)
        ws, state = self.cws(), self.state()
        ctx = self.ctx(llm=self.llm)
        ctx.ws = ws
        state["node"] = "implement"
        return ctx, state, ws

    def test_an_edit_of_a_reserved_file_is_a_red_gate_naming_it_and_an_edit_of_the_code_is_not(self):
        ctx, state, ws = self.paused()
        for rel in ("docs/SURVEY.md", "docs/IDEA.md", ".factory/contract.json", ".factory/base/docs/PRD.md" if (ws / ".factory/base").exists() else ".factory/extra.txt"):
            (ws / rel).parent.mkdir(parents=True, exist_ok=True)
            old = (ws / rel).read_bytes() if (ws / rel).exists() else None
            (ws / rel).write_text("changed\n")
            g = nodes.gate(ctx, state)
            self.assertFalse(g.ok, rel)
            self.assertTrue(g.reason.startswith("reserved: "), g.reason)
            self.assertIn(rel, g.reason)
            self.assertEqual(g.stage, "reserved")
            nodes.discard(ctx)
            if old is None:
                (ws / rel).unlink(missing_ok=True)
        tf.write(ws, "app.py", APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
        g = nodes.gate(ctx, state)
        self.assertTrue(g.ok, g.summary())

    def test_the_survey_itself_writes_those_paths_and_a_build_is_not_judged_by_it(self):
        ctx, state, ws = self.paused()
        (ws / "docs/SURVEY.md").write_text("changed\n")
        state["node"] = "survey"
        self.assertTrue(nodes.gate(ctx, state).ok)
        nodes.discard(ctx)
        state["node"] = "implement"
        (ws / "docs/SURVEY.md").write_text("changed\n")
        del state["change"]
        self.assertTrue(nodes.gate(ctx, state).ok)

    def test_a_tree_the_gate_judges_that_is_head_has_nothing_reserved(self):
        ctx, state, ws = self.paused()
        state["node"] = "review"
        self.assertTrue(nodes.gate(ctx, state, gitops.head_tree(ws)).ok)

    def test_a_pinned_contract_cannot_be_changed_by_a_session_either(self):
        ctx, state, ws = self.paused()
        self.assertTrue(state["contract_sha"])
        self.assertEqual(change.reserved_problem(ws, gitops.head_tree(ws)), "")


# ------------------------------------------------------------------------------------------------ the change PRD and the plan

class HeaderPure(unittest.TestCase):
    A = ["US-1.1", "US-1.2", "US-2.3"]

    def parse(self, text, base=None):
        return change.parse_header(text, base)

    def test_a_good_header_is_the_kind_and_the_ids_it_changes(self):
        self.assertEqual(self.parse("Kind: fix\nChanges: US-1.2, US-2.3\n\n# PRD\n", self.A), ("fix", ["US-1.2", "US-2.3"], ""))
        self.assertEqual(self.parse("\n\nKind: Feature\nChanges: none\n# PRD", self.A), ("feature", [], ""))
        self.assertEqual(self.parse("Kind: refactor\nChanges: NONE\n", None), ("refactor", [], ""))
        self.assertEqual(self.parse("Kind: fix\nChanges: the greeting, the help text\n", None), ("fix", ["the greeting", "the help text"], ""))

    def test_a_header_that_is_missing_or_in_the_wrong_order_is_refused_with_the_form(self):
        for text in ("# PRD\n\nKind: fix\nChanges: none\n", "Changes: none\nKind: fix\n", "Kind: fix\n", "", "Kind:\nChanges: none\n", "Kind: fix Changes: none\n"):
            kind, changes, problem = self.parse(text, self.A)
            self.assertIn("must start with the two lines", problem, text)

    def test_a_kind_that_is_not_one_is_refused(self):
        self.assertIn("Kind must be one of feature, fix, refactor, chore", self.parse("Kind: bogus\nChanges: none\n", self.A)[2])

    def test_changes_that_are_not_ids_of_the_earlier_prd_are_refused_for_a_project_that_has_one(self):
        self.assertIn("US-9.9", self.parse("Kind: fix\nChanges: US-1.1, US-9.9\n", self.A)[2])
        self.assertIn("does not have as a criterion id", self.parse("Kind: fix\nChanges: the greeting\n", self.A)[2])
        self.assertIn("does not have", self.parse("Kind: fix\nChanges: US-1.1\n", [])[2])

    def test_ids_are_refused_for_a_project_without_an_earlier_prd(self):
        self.assertIn("no earlier PRD", self.parse("Kind: fix\nChanges: US-1.1\n", None)[2])

    def test_the_entries_are_bounded_and_unique(self):
        self.assertIn("empty or repeated", self.parse("Kind: fix\nChanges: a, , b\n", None)[2])
        self.assertIn("empty or repeated", self.parse("Kind: fix\nChanges: a, a\n", None)[2])
        self.assertIn("yours has 21.", self.parse("Kind: fix\nChanges: " + ", ".join(f"n{i}" for i in range(21)) + "\n", None)[2])
        why = self.parse("Kind: fix\nChanges: output of list, " + "x" * 161 + "\n", None)[2]   # a real run failed three times on a message that named no entry
        self.assertIn("yours has 2, and 1 too long, the first of 161 characters (`" + "x" * 60 + "…`)", why)
        self.assertEqual(self.parse("Kind: fix\nChanges: " + ", ".join("y" * 150 + str(i) for i in range(12)) + "\n", None)[2], "")

    def test_the_one_issue_and_the_scope_and_the_appendices_for_a_build_are_what_they_were(self):
        self.assertEqual(change.appendix({}, "implement"), "")
        self.assertEqual(change.appendix({}, "review"), "")
        self.assertEqual(nodes.change_appendix({"slug": "x"}, "review"), "")
        self.assertEqual(nodes.change_appendix({"slug": "x"}, "implement"), "")

    def test_the_review_scope_of_a_change_says_what_the_change_is_and_does_not_speak_of_earlier_rounds_in_the_first(self):
        first = change.scope_text(1, "a" * 40, {"app.py"})
        for word in ("a later round", "Earlier rounds", "earlier round", "judged the whole build"):
            self.assertNotIn(word, first)
        self.assertIn(f"git diff {'a' * 40}..HEAD", first)
        self.assertIn("docs/SURVEY.md", first)
        self.assertNotIn("followups", first)
        later = change.scope_text(2, "b" * 40, set())
        self.assertIn("followups", later)
        self.assertIn("nothing changed since then", later)
        self.assertNotEqual(change.scope_text(1, "a" * 40, {"x"}), nodes.scope_text(2, "a" * 40, {"x"}))

    def test_the_appendices_of_a_change_run_name_the_survey(self):
        state = {"change": {"kind": "B"}, "baseline": "c" * 40}
        self.assertIn("docs/SURVEY.md", change.appendix(state, "implement"))
        self.assertIn(".factory/", change.appendix(state, "implement"))
        self.assertIn("docs/SURVEY.md", change.appendix(state, "review"))
        self.assertIn("c" * 40, change.appendix(state, "review"))
        self.assertEqual(change.appendix(state, "ship"), "")


class ChangePlan(ChangeBase):
    """The change PRD, its checks, the plan review and the one issue, in whole runs with a fake model."""

    def run_plan(self, prd=None, *argv, **over):
        script = self.script(**({"prd": prd} if prd else {}), **over)
        return self.change("add a farewell", *argv, script=script)

    def test_the_prd_is_asked_for_with_its_own_prompt_and_the_first_story_and_the_limits(self):
        self.run_plan()
        prompt = dict(self.llm.prompts)["prd"]
        self.assertIn("# Step: PRD for a change", prompt)
        flat = " ".join(prompt.split())
        self.assertIn("from story 1 on", flat)
        self.assertIn("At most 15 in all; aim for at most 11", flat)
        self.assertNotIn("decisions.md", prompt)
        self.assertNotIn("$", prompt.split("# Step: PRD for a change")[1])
        self.assertIn("(first draft: no review feedback yet)", prompt)
        self.assertEqual(self.llm.calls[:3], ["survey", "prd", "plan_review"])
        self.assertIn("# Step: plan review of a change", dict(self.llm.prompts)["plan_review"])

    def test_a_good_prd_is_committed_and_its_header_kept_in_the_state(self):
        self.run_plan(prd_writer(change_prd(kind="fix", changes="the greeting")))
        ch = self.state()["change"]
        self.assertEqual((ch["kind_of_change"], ch["changes"]), ("fix", ["the greeting"]))
        self.assertTrue(sh(self.cws(), "show", "HEAD~0:docs/PRD.md", check=False).startswith("Kind: fix") or "docs(factory): PRD" in sh(self.cws(), "log", "--format=%s"))
        self.assertTargetUntouched()

    def retried(self, text, why, **cfg):
        """A PRD with a problem is told to its author and tried again; the second try is good."""
        self.cfg.update(cfg)
        good = change_prd()
        seen = []

        def prd(ws, n):
            seen.append(n)
            tf.write(ws, "docs/PRD.md", text if n == 1 else good)
            return {"summary": "ok"}
        self.run_plan(prd)
        self.assertEqual(seen, [1, 2], self.out + self.err)
        told = [p for n, p in self.llm.prompts if n == "prd"][1]
        self.assertIn(why, told)
        self.assertEqual(self.llm.calls.count("prd"), 2)
        self.assertEqual(sh(self.cws(), "log", "--format=%s").count("docs(factory): PRD"), 1)   # the rejected draft was never committed

    def test_a_prd_without_the_header_is_told_what_it_must_start_with(self):
        self.retried("# PRD\n\n- US-1.1: a\n", "must start with the two lines")

    def test_a_prd_with_a_kind_that_is_not_one_is_told(self):
        self.retried(change_prd(kind="bogus"), "Kind must be one of")

    def test_a_prd_with_a_criterion_below_the_first_story_of_the_change_is_told(self):
        self.retried(change_prd(first=0), "number the criteria of this change from US-1.1")

    def test_a_prd_with_more_criteria_than_a_change_may_have_is_told(self):
        self.retried(change_prd(criteria=16), "a change may have at most 15")

    def test_a_request_that_gives_no_criterion_stops_the_run_after_the_retries(self):
        self.cfg["max_node_retries"] = 1
        self.run_plan(prd_writer("Kind: fix\nChanges: none\n\n# PRD\n\nnothing to check here\n"))
        state = self.state()
        self.assertEqual((state["node"], state["failed_at"]), (FAILED, "prd"))
        self.assertEqual(state["failure"], f"prd: {change.CANNOT}")
        self.assertEqual(self.llm.calls, ["survey", "prd", "prd"])
        self.assertTargetUntouched()

    def test_a_plan_review_that_still_rejects_at_the_revision_cap_stops_the_run(self):
        self.cfg["change_max_plan_revisions"] = 1
        self.run_plan(plan_review=lambda ws, n: {"approved": False, "problems": ["criterion US-1.1 cannot be checked"]})
        state = self.state()
        self.assertEqual((state["node"], state["failed_at"]), (FAILED, "plan_review"))
        self.assertIn(change.CANNOT, state["failure"])
        self.assertIn("US-1.1 cannot be checked", state["failure"])
        self.assertEqual(self.llm.calls, ["survey", "prd", "plan_review", "prd", "plan_review"])
        self.assertFalse((self.cws() / "docs/open-plan-problems.md").exists())
        told = [p for n, p in self.llm.prompts if n == "prd"][1]
        self.assertIn("US-1.1 cannot be checked", told)

    def test_a_change_run_has_its_own_bound_on_plan_revisions_and_the_products_is_untouched(self):
        self.cfg["max_plan_revisions"] = 1
        self.cfg["change_max_plan_revisions"] = 3
        self.run_plan(plan_review=lambda ws, n: {"approved": False, "problems": ["criterion US-1.1 cannot be checked"]})
        self.assertEqual(self.llm.calls.count("prd"), 4)
        self.assertEqual(self.llm.calls.count("plan_review"), 4)
        self.assertEqual(self.state()["failed_at"], "plan_review")

    def test_the_bound_has_a_default_of_four_in_the_shipped_config_and_a_wrong_value_stops_the_command(self):
        import tomllib
        shipped = tomllib.loads((Path(change.__file__).resolve().parent.parent / "config.toml").read_text())
        self.assertEqual(shipped["change_max_plan_revisions"], 4)
        self.assertEqual(shipped["max_plan_revisions"], 2)
        base = {"change_max_issues": 4, "change_max_criteria": 15, "change_budget_usd": 10.0, "change_max_plan_revisions": 4}
        self.assertIsNone(change.check_config(base))
        for bad in (0, -1, True, 1.5, "4"):
            self.assertIn("change_max_plan_revisions", change.check_config({**base, "change_max_plan_revisions": bad}) or "")
        self.assertEqual(change.plan_revisions_bound({"max_plan_revisions": 2}), 4)
        self.assertEqual(change.plan_revisions_bound({"max_plan_revisions": 2, "change_max_plan_revisions": 6}), 6)

    def test_the_stop_ends_with_what_the_operator_can_do_and_an_edit_and_a_retry_reviews_the_plan_once_more(self):
        self.cfg["change_max_plan_revisions"] = 1
        marker = "operator was here"

        def review(ws, n):
            if marker in (ws / "docs/PRD.md").read_text():
                return {"approved": True, "problems": []}
            return {"approved": False, "problems": ["criterion US-1.1 cannot be checked"]}
        self.run_plan(plan_review=review)
        state = self.state()
        self.assertEqual((state["node"], state["failed_at"]), (FAILED, "plan_review"))
        self.assertIn("edit docs/PRD.md in the workspace", state["failure"])
        self.assertIn(f"factory resume {state['slug']} --retry", state["failure"])
        self.assertIn("rephrase the request", state["failure"])
        before = self.llm.calls.count("plan_review")
        prd = self.cws() / "docs/PRD.md"
        prd.write_text(prd.read_text() + f"\n{marker}\n")
        self.assertEqual(self.main("resume", "farewell", "--retry"), 1, self.out + self.err)   # the run goes on to the implement stub's stop
        self.assertEqual(self.llm.calls.count("plan_review"), before + 1)
        self.assertEqual(self.state()["failed_at"], "implement")
        self.assertIn(marker, sh(self.cws(), "show", "HEAD:docs/PRD.md"))

    def test_the_writer_gets_every_problem_whole_and_is_told_each_must_be_answered(self):
        long = "criterion US-1.1 " + "cannot be checked because " * 30 + "END-OF-PROBLEM"
        self.run_plan(plan_review=lambda ws, n: {"approved": n > 1, "problems": [long, "second problem"]})
        told = " ".join([p for n, p in self.llm.prompts if n == "prd"][1].split())
        self.assertIn("END-OF-PROBLEM", told)
        self.assertIn("second problem", told)
        self.assertIn("Every problem listed must be answered", told)

    def test_the_stop_message_shows_more_than_a_few_hundred_characters_of_a_problem(self):
        long = "criterion US-1.1 " + "x" * 400 + " END-OF-PROBLEM"
        self.cfg["change_max_plan_revisions"] = 1
        self.run_plan(plan_review=lambda ws, n: {"approved": False, "problems": [long]})
        self.assertIn("END-OF-PROBLEM", self.state()["failure"])

    def test_the_prd_prompt_and_the_header_rule_say_when_an_earlier_criterion_is_listed(self):
        self.run_plan()
        flat = " ".join(dict(self.llm.prompts)["prd"].split())
        self.assertIn("would be false or would have to be reworded", flat)
        self.assertIn("`--sku`", flat)
        self.assertIn("`Changes: none`", flat)
        self.assertIn("must follow from the fixture and the rules stated in the same PRD", flat)
        self.assertIn("recompute every example", flat)
        self.assertIn("not true of the project today", flat)
        review = " ".join(dict(self.llm.prompts)["plan_review"].split())
        self.assertIn("already true of the project today", review)

    def test_a_plan_review_that_approves_on_the_second_try_goes_on(self):
        def review(ws, n):
            return {"approved": n > 1, "problems": [] if n > 1 else ["vague"]}
        self.run_plan(plan_review=review)
        self.assertEqual(self.state()["failed_at"], "implement")

    def test_the_default_goes_on_and_says_what_the_plan_alters_in_the_status_and_the_lines_of_the_end(self):
        self.run_plan(prd_writer(change_prd(kind="fix", changes="the greeting")))
        self.assertIsNone(self.state().get("paused"))
        self.assertEqual(self.llm.calls[-1], "implement")
        self.assertIn("alters:    a fix that alters the greeting", self.out)
        self.assertEqual(change.changes_lines(self.state()), ["a fix that alters the greeting"])
        self.main("status", "farewell")
        self.assertIn("alters:    a fix that alters the greeting", self.out)
        self.assertEqual(change.changes_lines({}), [])
        self.assertEqual(change.changes_lines({"change": {"kind": "B"}}), [])
        self.assertEqual(change.changes_lines({"change": {"kind_of_change": "feature", "changes": []}}),
                         ["a feature that alters nothing the project already has (Changes: none)"])

    def test_with_the_flag_the_plan_waits_only_when_it_changes_what_the_project_has(self):
        self.change("add a farewell", "--pause-if-changes", script=self.script(prd=prd_writer(change_prd(kind="feature", changes="the greeting"))))
        paused = self.state().get("paused")
        self.assertEqual(self.state().get("node"), "scaffold")
        self.assertEqual((paused or {}).get("gate"), "after_plan_review")
        self.assertIn("the plan changes 1 existing behaviour(s): the greeting", self.out)
        self.assertEqual(self.llm.calls, ["survey", "prd", "plan_review"])

    def test_the_configuration_can_ask_for_it_too(self):
        self.cfg["gates"] = {**self.cfg["gates"], "after_plan_review": "pause_if_changes"}
        self.change("add a farewell", script=self.script(prd=prd_writer(change_prd(changes="the greeting"))))
        self.assertEqual((self.state().get("paused") or {}).get("gate"), "after_plan_review")

    def test_a_plan_that_changes_nothing_goes_on_at_the_default_gate(self):
        self.run_plan()
        self.assertIsNone(self.state().get("paused"))
        self.assertEqual(self.state()["failed_at"], "implement")

    def test_pause_after_always_waits_and_a_rejection_sends_the_prd_back_with_the_feedback(self):
        self.assertEqual(self.run_plan(None, "--pause-after", "plan_review"), 3)
        self.assertEqual(self.main("reject", "farewell", "--feedback", "make it smaller"), 3)
        self.assertEqual(self.llm.calls, ["survey", "prd", "plan_review", "prd", "plan_review"])
        self.assertIn("make it smaller", [p for n, p in self.llm.prompts if n == "prd"][1])

    def test_an_edit_of_the_header_at_the_gate_is_read_when_the_plan_is_reviewed_again(self):
        self.assertEqual(self.run_plan(prd_writer(change_prd(changes="the greeting")), "--pause-after", "plan_review"), 3)
        self.assertEqual(self.state()["change"]["changes"], ["the greeting"])
        ws = self.cws()
        (ws / "docs/PRD.md").write_text(change_prd(changes="none"))
        ctx = self.ctx(llm=self.llm)
        ctx.ws = ws
        state = self.state()
        change.note_header(ctx, state)   # the committed PRD is what is read: the edit is not committed yet
        self.assertEqual(state["change"]["changes"], ["the greeting"])
        sh(ws, "add", "-A")
        sh(ws, "commit", "-q", "-m", "the operator's edit")
        change.note_header(ctx, state)
        self.assertEqual(state["change"]["changes"], [])


class OneIssue(ChangeBase):
    """A small change PRD gets its one issue from the orchestrator."""

    def issue_run(self, **kw):
        kw.setdefault("prd", prd_writer(change_prd(first=1, criteria=2)))
        self.change("add a farewell", script=self.script(**kw))
        return self.cws()

    def test_the_issue_covers_every_criterion_with_no_session_and_goes_through_the_usual_checks(self):
        ws = self.issue_run()
        self.assertNotIn("issues", self.llm.calls)
        self.assertEqual(self.llm.calls[-1], "implement")
        text = sh(ws, "show", "HEAD:issues/001-add-a-farewell.md")
        self.assertTrue(text.startswith("---\nid: 001\ntitle: add a farewell\nstatus: open\ncovers: [US-1.1, US-1.2]\nkind: feature\n---"), text)
        self.assertNotIn("revises", text)
        self.assertIn("- [ ] US-1.1: criterion 1", text)
        self.assertIn("## Interfaces", text)
        self.assertIn("## Constraints\n\nnone", text)
        state = self.state()
        self.assertEqual(state["criteria"], {"required": ["US-1.1", "US-1.2"], "unclaimed": [], "unknown": 0})
        self.assertEqual(state["claims"], {"001-add-a-farewell.md": ["US-1.1", "US-1.2"]})
        self.assertEqual(state["planned_issues"], ["001-add-a-farewell.md"])
        self.assertEqual(sh(ws, "log", "-1", "--skip=0", "--format=%s", "HEAD"), "docs(factory): issue backlog")
        self.assertTargetUntouched()

    def test_the_kind_is_the_prds_and_a_change_to_what_exists_is_marked_as_revising_the_base(self):
        ws = self.issue_run(prd=prd_writer(change_prd(kind="refactor", changes="the greeting")), plan_review=lambda ws, n: {"approved": True, "problems": []})
        text = sh(ws, "show", "HEAD:issues/001-add-a-farewell.md")
        self.assertIn("kind: refactor\nrevises: [base]\n", text)

    def test_a_title_is_one_bounded_line_of_the_request(self):
        self.tearDown()
        self.setUp()
        self.change("fix the greeting\nand more lines: here, with `ticks` and #hashes" + "x" * 200, script=self.script())
        text = sh(self.cws(), "show", "HEAD:issues/001-fix-the-greeting.md")
        title = [l for l in text.splitlines() if l.startswith("title: ")][0]
        self.assertLessEqual(len(title), 7 + 70)
        self.assertNotIn("\nand more", text.split("---")[1])

    def test_a_larger_prd_gets_the_issues_session_and_the_change_limit_of_issues(self):
        self.issue_run(prd=prd_writer(change_prd(criteria=change.SHORTCUT_MAX + 1)))
        self.assertEqual(self.llm.calls[-1], "issues")
        self.assertRegex(dict(self.llm.prompts)["issues"], r"at most\s+4 issues")

    def test_the_shortcut_is_for_five_criteria_and_not_for_six(self):
        self.assertEqual(change.SHORTCUT_MAX, 5)
        self.issue_run(prd=prd_writer(change_prd(criteria=5)))
        self.assertNotIn("issues", self.llm.calls)



class WholeChangeRun(ChangeBase):
    """A change run from the request to the end, with a fake model: what the sessions are told and what the owner's repository looks like after."""

    def implement(self, ws, n):
        tf.write(ws, "app.py", APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
        tf.add_test(ws, "bye")
        return {"done": True, "summary": "did it"}

    def go(self, **over):
        self.cfg["use_holdouts"] = True   # as the default configuration has it: a complete run was checked by scenarios that failed on the base
        script = self.script(**{"implement": self.implement, "holdout": writer(NEW_BYE, BYE_B), "review": lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []}, **over})
        return self.change("add a farewell", script=script)

    def test_the_run_ends_with_the_change_on_the_work_branch_and_the_owners_repository_as_it_was(self):
        self.assertEqual(self.go(), 0, self.out + self.err)
        state, ws = self.state(), self.cws()
        self.assertEqual(state["node"], "END")
        self.assertEqual(self.llm.calls, ["survey", "prd", "plan_review", "holdout", "implement", "review"])
        self.assertEqual(sh(ws, "rev-parse", "--abbrev-ref", "HEAD"), "work/farewell")
        self.assertIn("def bye", (ws / "app.py").read_text())
        self.assertEqual(state["committed_test_count"], 2)
        self.assertEqual(sh(ws, "show", f"{state['change']['survey_commit']}:app.py"), APP.strip())
        self.assertTargetUntouched()

    def test_the_implement_and_review_sessions_name_the_survey_and_are_allowed_the_projects_test_command(self):
        self.go()
        implement, review = dict(self.llm.prompts)["implement"], dict(self.llm.prompts)["review"]
        self.assertIn("This is a change to an existing project", implement)
        self.assertIn("docs/SURVEY.md", implement)
        self.assertIn("This is a review of a change to an existing project", review)
        self.assertIn(f"Bash({tf.TEST_CMD})", self.llm.allowed["implement"])
        self.assertIn(f"Bash({tf.TEST_CMD})", self.llm.allowed["review"])
        self.assertNotIn(f"Bash({tf.TEST_CMD})", self.llm.allowed["survey"])

    def test_the_first_review_round_reads_the_change_and_not_the_project(self):
        self.go()
        review = dict(self.llm.prompts)["review"]
        base = self.state()["change"]["survey_commit"]
        self.assertIn("This review is of a change to an existing project (round 1)", review)
        self.assertIn(f"git diff {base}..HEAD", review)
        self.assertNotIn("Earlier rounds judged the whole build", review)
        self.assertNotIn("a later round", review)

    def test_a_blocker_that_is_about_the_rest_of_the_project_is_kept_as_minor_in_the_first_round(self):
        def review(ws, n):
            if n == 1:
                return {"verdict": "fix", "summary": "bad", "findings": [
                    {"severity": "blocker", "title": "old code is ugly", "detail": "x", "evidence": "tests/test_app.py:3 the old test is ugly"}]}
            return {"verdict": "ship", "summary": "good", "findings": []}
        self.assertEqual(self.go(review=review), 0, self.out + self.err)
        self.assertEqual(self.llm.calls.count("review"), 1)
        self.assertIn("minor", (self.cws() / "docs/review-1.md").read_text().lower())

    def test_the_gate_refuses_an_implement_that_edits_the_survey_and_the_session_is_told(self):
        def implement(ws, n):
            out = self.implement(ws, n)
            tf.write(ws, "docs/SURVEY.md", "mine\n" if n == 1 else "# Survey\n\nthe layout, the commands, the interface\n")   # the second try puts it back
            return out
        self.cfg["max_attempts_per_issue"] = 2
        self.assertEqual(self.go(implement=implement), 0, self.out + self.err)
        self.assertEqual(self.llm.calls.count("implement"), 2)
        told = [p for n, p in self.llm.prompts if n == "implement"][1]
        self.assertIn("reserved: docs/SURVEY.md", told)



# ------------------------------------------------------------------------------------------------ hidden scenarios of a change

MARK = "SECRET-MARKER-XYZ"


def scenario(sid, cmd, expect, title="a check"):
    return {"id": sid, "title": title, "cmd": cmd, "expect": expect}


NEW_BYE = scenario("US-1.1", f"python3 -c \"from app import bye; print(bye('a'), '{MARK}')\"", {"exit_code": 0, "stdout_contains": ["bye a"]})
BYE_B = scenario("US-1.2", "python3 -c \"from app import bye; print(bye('b'))\"", {"exit_code": 0, "stdout_contains": ["bye b"]})
ALREADY = scenario("US-1.2", "python3 -c \"print('x')\"", {"exit_code": 0, "stdout_contains": ["x"]})
KEEP_OK = scenario("KEEP-1", "python3 -c \"from app import greet; print(greet('a'))\"", {"exit_code": 0, "stdout_contains": ["hello a"]})
KEEP_BAD = scenario("KEEP-2", "python3 -c \"from app import greet; print(greet('a'))\"", {"exit_code": 0, "stdout_contains": ["nonsense"]})


def writer(*scenarios, seen=None):
    def holdout(ws, n):
        if seen is not None:
            seen.append(sorted(p.relative_to(ws).as_posix() for p in ws.rglob("*") if p.is_file() and ".git/" not in p.as_posix() and not p.as_posix().endswith(".git")))
        tf.write(ws, ".factory/holdout/scenarios.json", json.dumps({"scenarios": list(scenarios), "uncovered": []}))
        return {"summary": "wrote"}
    return holdout


class ChangeScenarios(ChangeBase):
    """The scenarios of a change: the writer's tree, the run on the project as it was, and what is kept of that as ids."""

    def setUp(self):
        super().setUp()
        self.cfg["use_holdouts"] = True

    def store(self, slug=None):
        return holdout.load(holdout.store_for(self.cfg, self.cws(slug)))

    def run_it(self, *scenarios, seen=None, **over):
        return self.change("add a farewell", script=self.script(holdout=writer(*scenarios, seen=seen), **over))

    def test_the_writer_gets_the_plan_and_the_survey_and_no_code(self):
        seen = []
        self.run_it(NEW_BYE, seen=seen)
        self.assertEqual(self.llm.calls[:4], ["survey", "prd", "plan_review", "holdout"])
        self.assertEqual(seen[0], [".factory/contract.json", "docs/IDEA.md", "docs/PRD.md", "docs/SURVEY.md"])
        self.assertIn("# Step: hidden acceptance checks for a change", dict(self.llm.prompts)["holdout"])
        self.assertEqual(self.state()["holdout_tree"], self.state()["holdout_tree"])
        self.assertRegex(self.state()["holdout_tree"], r"^[0-9a-f]{40}$")

    def test_a_scenario_that_passes_on_the_project_as_it_was_is_green_at_base_and_a_keep_that_fails_there_is_dropped(self):
        self.run_it(NEW_BYE, ALREADY, KEEP_OK, KEEP_BAD)
        ch = self.state()["change"]
        self.assertEqual((ch["green_at_base"], ch["dropped_at_base"], ch["regression_ids"]), (["US-1.2"], ["KEEP-2"], []))
        self.assertEqual([sc["id"] for sc in self.store()["scenarios"]], ["US-1.1", "US-1.2", "KEEP-1"])
        self.assertEqual(self.state()["holdout"]["total"], 3)
        self.assertEqual(self.state()["holdout"]["unaccounted"], [])
        self.assertTargetUntouched()

    def test_nothing_of_a_scenario_reaches_the_state_the_events_the_log_or_a_later_prompt(self):
        self.run_it(NEW_BYE, KEEP_OK, KEEP_BAD)
        ws = self.cws()
        run = sandbox.run_dir(self.cfg, ws)
        for path in (run / "state.json", run / "events.jsonl", *run.glob("*.log")):
            if path.exists():
                self.assertNotIn(MARK, path.read_text(), path.name)
        for node, prompt in self.llm.prompts:
            if node != "holdout":
                self.assertNotIn(MARK, prompt, node)
        base = [e for e in self.events() if e["kind"] == "holdout_run" and e["stage"] == "base"]
        self.assertEqual([(e["passed"], e["total"]) for e in base], [(1, 3)])   # the project as it was: only the keep that holds passes
        self.assertNotIn(MARK, json.dumps(self.events()))

    def test_a_scenario_that_is_neither_a_criterion_nor_a_keep_is_refused_and_the_writer_asked_again(self):
        # 2026-12-18: there is no third class: such an id is the writer's mistake (it used to be taken for existing behaviour and dropped)
        odd = scenario("S-7", "python3 -c \"import sys; sys.exit(3)\"", {"exit_code": 0})
        tries = []

        def holdout(ws, n):
            tries.append(n)
            return writer(NEW_BYE, *([odd] if len(tries) == 1 else []))(ws, n)
        self.change("add a farewell", script=self.script(holdout=holdout))
        self.assertEqual(self.llm.calls.count("holdout"), 2)
        self.assertEqual(self.state()["change"]["dropped_at_base"], [])

    def test_the_store_is_unchanged_when_everything_holds(self):
        self.run_it(NEW_BYE, KEEP_OK)
        self.assertEqual(self.state()["change"]["dropped_at_base"], [])
        self.assertEqual(len(self.store()["scenarios"]), 2)

    def test_the_next_change_reads_the_store_of_a_run_by_the_name_of_the_next_workspace(self):
        self.run_it(NEW_BYE, KEEP_OK)
        results = [{"id": "US-1.1", "ok": True}, {"id": "KEEP-1", "ok": False}]
        self.assertEqual(change.next_store(self.cfg, self.state(), self.cws(), "next-one", results), 1)
        got = holdout.load(holdout.store_for(self.cfg, Path(self.cfg["builds_dir"]) / "next-one"))
        self.assertEqual([sc["id"] for sc in got["scenarios"]], ["US-1.1"])
        self.assertEqual(got["uncovered"], [])
        self.assertEqual(change.next_store(self.cfg, self.state(), self.cws(), "next-one", results), 1)   # a store that is there is moved aside, not deleted
        self.assertTrue(holdout.store_for(self.cfg, Path(self.cfg["builds_dir"]) / "next-one").with_name("next-one.before-farewell").exists())
        self.assertIsNone(change.next_store(self.cfg, self.state(), self.cws(), "next-one", results))   # and the backup is never overwritten
        self.assertIsNone(change.next_store(self.cfg, self.state(), self.cws(), "../x", results))
        self.assertIsNone(change.next_store(self.cfg, self.state(), self.cws(), "none-passed", []))

    def test_an_amendment_rewrite_runs_the_new_scenarios_on_the_base_too(self):
        self.run_it(NEW_BYE, ALREADY, KEEP_OK)
        ws = self.cws()
        state = self.state()
        state["amend_rewrite"] = ["US-1.1"]
        rewritten = scenario("US-1.1", "python3 -c \"print(1)\"", {"exit_code": 0})   # passes on the base: no evidence
        ctx = self.ctx(llm=tf.FakeLLM(self.script(holdout=writer(rewritten, scenario("US-1.2", "false", {"exit_code": 0})))))
        ctx.ws = ws
        nodes.holdout(ctx, state)
        ch = state["change"]
        self.assertIn("US-1.1", ch["green_at_base"])
        self.assertEqual([sc["id"] for sc in holdout.load(holdout.store_for(self.cfg, ws))["scenarios"]], ["US-1.2", "KEEP-1", "US-1.1"])
        sent = [p for n, p in ctx.llm.prompts if n == "holdout"]
        self.assertEqual(len(sent), 1)
        self.assertTrue(sent[0].endswith(holdoutfiles.amend_note(["US-1.1"], self.cfg["max_holdout_scenarios"])))   # a change run's rewrite is told as well

    def test_what_the_second_session_of_a_rewrite_writes_is_run_on_the_base_too(self):
        self.run_it(NEW_BYE, ALREADY, KEEP_OK)
        ws = self.cws()
        state = self.state()
        state["amend_rewrite"] = ["US-1.1"]
        rewritten = scenario("US-1.1", "python3 -c \"print(1)\"", {"exit_code": 0})   # passes on the base: no evidence
        left_out, asked_again = writer(scenario("US-1.2", "false", {"exit_code": 0})), writer(rewritten)

        def agent(view, n):   # the rewrite's session leaves the amended criterion out, the one asked again writes it
            return (left_out if n == 1 else asked_again)(view, n)
        ctx = self.ctx(llm=tf.FakeLLM(self.script(holdout=agent)))
        ctx.ws = ws
        nodes.holdout(ctx, state)
        sent = [p for n, p in ctx.llm.prompts if n == "holdout"]
        self.assertEqual(len(sent), 2)
        self.assertTrue(sent[1].endswith(holdoutfiles.amend_note(["US-1.1"], self.cfg["max_holdout_scenarios"], again=True)))
        self.assertEqual([sc["id"] for sc in holdout.load(holdout.store_for(self.cfg, ws))["scenarios"]], ["US-1.2", "KEEP-1", "US-1.1"])
        self.assertIn("US-1.1", state["change"]["green_at_base"])   # judged on the project as it was, as the first session's are
        self.assertNotIn("amended_unchecked", state)
        self.assertNotIn("amend_topup", state)


# ------------------------------------------------------------------------------------------------ kept tests and the base origin

class BasePure(unittest.TestCase):
    ISSUE = "---\nid: 002\ntitle: t\nstatus: open\nrevises: [base, 001, scaffold]\n---\n"

    def test_base_means_something_only_where_the_run_allows_it(self):
        self.assertEqual(nodes.issue_revises(self.ISSUE, "002-t.md"), ("001", "scaffold"))
        self.assertEqual(nodes.issue_revises(self.ISSUE, "002-t.md", True), ("base", "001", "scaffold"))
        self.assertEqual(nodes.issue_revises("---\nrevises: [BASE]\n---\n", "002-t.md", True), ("base",))
        self.assertEqual(nodes.issue_revises("---\nrevises: [basement, base-x]\n---\n", "002-t.md", True), ())

    def test_a_revises_line_with_base_is_sound_only_where_it_is_allowed(self):
        texts = {"001-a.md": "---\n---\n", "002-b.md": self.ISSUE}
        self.assertIn("base is not an issue of this set", nodes.revises_problem(texts, ["002-b.md"]))
        self.assertEqual(nodes.revises_problem(texts, ["002-b.md"], True), "")

    def test_a_review_finding_may_ask_for_base_only_in_a_change_run(self):
        self.assertEqual(nodes.review_revises(["base", "001"], ["001-a.md"]), ["001"])
        self.assertEqual(nodes.review_revises(["base", "001"], ["001-a.md"], base=True), ["base", "001"])

    def test_the_grant_is_the_runs_when_changes_is_not_empty(self):
        self.assertFalse(change.base_grant({}))
        self.assertFalse(change.base_grant({"change": {"changes": []}}))
        self.assertTrue(change.base_grant({"change": {"changes": ["the greeting"]}}))
        self.assertFalse(nodes.base_grant({"change": None}))
        self.assertEqual(change.issues_text({"change": {"changes": []}}).count("revises"), 0)
        self.assertIn("revises: [base]", change.issues_text({"change": {"changes": ["x"]}}))
        self.assertEqual(nodes.change_issues_text({"slug": "x"}), "")

    def test_the_base_origin_is_a_provenance_an_issue_can_name(self):
        from factory import gate
        frozen = {"a::t": {"from": gate.BASE_ORIGIN, "cases": 1}, "b::t": {"from": "001", "cases": 1}}
        self.assertEqual(gate.revisable(frozen, "003", ["base"]), {"a::t"})
        self.assertEqual(gate.revisable(frozen, "003", []), set())
        self.assertEqual(nodes.named_origins(frozen, ["a::t"]), {"base"})


class KeptTests(ChangeBase):
    """A stackless change holds the project's own tests as they were."""

    def implement(self, ws, n, body=None, **kw):
        tf.write(ws, "app.py", APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
        tf.add_test(ws, "bye")
        return {"done": True, "summary": "did it"}

    def go(self, implement, prd=None, *argv):
        self.cfg["use_holdouts"] = True   # as the default configuration has it
        script = self.script(implement=implement, holdout=writer(NEW_BYE, BYE_B), review=lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []},
                             **({"prd": prd} if prd else {}))
        return self.change("add a farewell", *argv, script=script)

    def kept_events(self):
        return [e for e in self.events() if e["kind"] == "gate" and e.get("node") == "kept_tests"]

    def test_an_attempt_that_touches_no_test_of_the_project_costs_no_extra_run(self):
        self.assertEqual(self.go(self.implement), 0, self.out + self.err)
        self.assertEqual(self.kept_events(), [])
        self.assertNotIn("test_edits", self.state())

    def test_adding_tests_to_a_test_file_the_project_has_is_fine_and_is_listed_for_the_review(self):
        def implement(ws, n):
            out = self.implement(ws, n)
            with open(ws / "tests/test_app.py", "a") as f:
                f.write("\n    def test_added(self):\n        self.assertEqual(greet('b'), 'hello b')\n")
            return out
        self.assertEqual(self.go(implement), 0, self.out + self.err)
        self.assertEqual([e["ok"] for e in self.kept_events()], [True])   # one extra run, with the old file put back
        self.assertEqual(self.state()["test_edits"], [{"issue": "001-add-a-farewell.md", "files": ["tests/test_app.py"]}])
        self.assertIn("- 001-add-a-farewell.md: tests/test_app.py", dict(self.llm.prompts)["review"])

    def test_an_attempt_that_changes_a_test_so_that_the_old_one_would_fail_is_red_and_told_what_to_do(self):
        def implement(ws, n):
            if n == 1:
                (ws / "app.py").write_text("def greet(name):\n    return 'changed'\n\n\ndef bye(name):\n    return 'bye'\n")
                (ws / "tests/test_app.py").write_text(APP_TEST.replace("'hello a'", "'changed'"))
                tf.add_test(ws, "bye")
                return {"done": True, "summary": "weakened"}
            (ws / "tests/test_app.py").write_text(APP_TEST)   # the second attempt puts the old test back and keeps the old behaviour
            return self.implement(ws, n)
        self.cfg["max_attempts_per_issue"] = 2
        self.assertEqual(self.go(implement), 0, self.out + self.err)
        self.assertEqual(self.llm.calls.count("implement"), 2)
        told = [p for n, p in self.llm.prompts if n == "implement"][1]
        self.assertIn("kept tests: this attempt modified or deleted tests the project had before the change (tests/test_app.py)", told)
        self.assertIn("revises: [base]", told)
        self.assertEqual([e["ok"] for e in self.kept_events()], [False])
        self.assertEqual(sh(self.cws(), "show", "HEAD:tests/test_app.py"), APP_TEST.strip())

    def test_deleting_a_test_file_of_the_project_is_the_same_check(self):
        def implement(ws, n):
            if n == 1:
                (ws / "tests/test_app.py").unlink()
            return self.implement(ws, n)
        self.cfg["max_attempts_per_issue"] = 2
        self.go(implement)
        self.assertEqual(self.llm.calls.count("implement"), 1)   # without the file the old tests are put back and pass: the code kept its behaviour
        self.assertEqual(self.state()["test_edits"][0]["files"], ["tests/test_app.py"])

    def altered_run(self, review=None):
        def implement(ws, n):
            (ws / "app.py").write_text("def greet(name):\n    return f'hi {name}'\n\n\ndef bye(name):\n    return f'bye {name}'\n")
            (ws / "tests/test_app.py").write_text(APP_TEST.replace("'hello a'", "'hi a'"))
            tf.add_test(ws, "bye")
            return {"done": True, "summary": "changed on purpose"}
        self.cfg["use_holdouts"] = True
        script = self.script(implement=implement, holdout=writer(NEW_BYE, BYE_B), prd=prd_writer(change_prd(kind="fix", changes="the greeting")),
                             review=review or (lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []}))
        return self.change("add a farewell", script=script)

    def test_an_issue_that_may_revise_the_base_is_still_checked_and_the_edited_test_is_one_of_altered_behaviour(self):
        # 2026-12-18: the grant no longer skips the check: the old files are put back, the run is red, and the edit is recorded for the review to answer for
        self.assertEqual(self.altered_run(), 2)
        self.assertEqual(self.llm.calls.count("implement"), 1)
        self.assertEqual([e["ok"] for e in self.kept_events()], [False])
        self.assertEqual(self.state()["test_edits"][0]["files"], ["tests/test_app.py"])
        self.assertEqual(list(self.state()["change"]["altered"]), ["tests/test_app.py"])
        self.assertIn("revises: [base]", sh(self.cws(), "show", "HEAD:issues/001-add-a-farewell.md"))
        reasons = self.state()["partial_reasons"]
        self.assertTrue(any("1 test file(s) of the project were edited for altered behaviour and the review did not find the edit sound: tests/test_app.py" in r
                            for r in reasons), reasons)
        self.assertIn("altered_verdicts", dict(self.llm.prompts)["review"])

    def test_a_review_that_finds_the_edit_sound_clears_it_and_one_that_finds_it_weakened_does_not(self):
        sound = lambda v: (lambda ws, n: {"verdict": "ship", "summary": "good", "findings": [], "altered_verdicts": [{"path": "tests/test_app.py", "verdict": v, "reason": "r"}]})
        self.assertEqual(self.altered_run(sound("sound")), 0, self.out + self.err)
        self.assertEqual(self.state()["change"]["altered_sound"], ["tests/test_app.py"])
        self.tearDown()
        self.setUp()
        self.assertEqual(self.altered_run(sound("weakened")), 2)
        self.assertEqual(self.state()["change"]["altered_sound"], [])

    def test_with_the_grant_an_edit_the_old_tests_agree_with_is_not_altered_behaviour(self):
        def implement(ws, n):
            tf.write(ws, "app.py", APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
            with open(ws / "tests/test_app.py", "a") as f:
                f.write("\n    def test_added(self):\n        self.assertEqual(greet('b'), 'hello b')\n")
            tf.add_test(ws, "bye")
            return {"done": True, "summary": "extended"}
        self.cfg["use_holdouts"] = True
        script = self.script(implement=implement, holdout=writer(NEW_BYE, BYE_B), prd=prd_writer(change_prd(kind="fix", changes="the greeting")),
                             review=lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []})
        self.assertEqual(self.change("add a farewell", script=script), 0, self.out + self.err)
        self.assertNotIn("altered", self.state()["change"])

    def test_with_red_baseline_the_gate_answers_the_criterion_only_when_no_failing_test_was_edited(self):
        state = {"criteria": {"required": ["US-1.1", "US-1.2"]}, "change": {"base_red": True, "first_story": 1}}
        self.assertEqual(change.criterion_ids(state), ["US-1.2"])
        state["change"]["base_tests_edited"] = ["tests/test_app.py"]
        self.assertEqual(change.criterion_ids(state), ["US-1.1", "US-1.2"])

    def test_the_base_test_files_are_the_ones_test_paths_names(self):
        self.tearDown()
        self.setUp()

        def survey(ws, n):
            out = surveyor()(ws, n)
            return {**out, "test_paths": "^nothing/"}   # the project's tests are not under this
        def implement(ws, n):
            (ws / "tests/test_app.py").write_text(APP_TEST.replace("'hello a'", "'hello b'"))
            return self.implement(ws, n)
        self.cfg["max_attempts_per_issue"] = 1
        script = self.script(survey=survey, implement=implement, review=lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []})
        self.change("add a farewell", script=script)
        self.assertEqual(self.kept_events(), [])   # that file is not a base test by the recorded expression, so it is not held


class RemovedWithItsTests(ChangeBase):
    """An issue with `revises: [base]` may remove a feature together with its tests: fewer pass, and that is the new floor."""

    extras = ("othertest", "keepdir")
    SHIP = {"verdict": "ship", "summary": "good", "findings": []}

    def removal(self, ws, n):
        (ws / "app.py").write_text("def bye(name):\n    return f'bye {name}'\n")
        (ws / "tests/test_app.py").unlink()
        return {"done": True, "summary": "removed greet"}

    def go(self, implement, changes="the greeting is removed", review=None, attempts=1):
        self.cfg["use_holdouts"] = True
        self.cfg["max_attempts_per_issue"] = attempts
        verdict = {**self.SHIP, "altered_verdicts": [{"path": "tests/test_app.py", "verdict": "sound", "reason": "r"}]}
        return self.change("add a farewell", script=self.script(implement=implement, holdout=writer(NEW_BYE, BYE_B), prd=prd_writer(change_prd(changes=changes)),
                                                                review=review or (lambda ws, n: verdict)))

    def dropped(self):
        return [p for n, p in self.llm.prompts if n == "implement"][1]

    def test_a_granted_removal_finishes_and_the_lower_count_holds_to_the_end_and_is_named_to_the_review(self):
        self.assertEqual(self.go(self.removal), 0, self.out + self.err)
        self.assertEqual(self.state()["committed_test_count"], 1)
        self.assertEqual(list(self.state()["change"]["altered"]), ["tests/test_app.py"])
        self.assertIn("- tests/test_app.py", dict(self.llm.prompts)["review"])

    def test_a_removal_without_the_grant_is_red(self):
        def implement(ws, n):
            return self.removal(ws, n) if n == 1 else {"done": False, "summary": "no"}
        self.go(implement, changes="none", attempts=2)
        self.assertIn("passing tests dropped from 2 to 1", self.dropped())
        self.assertEqual(self.state()["committed_test_count"], 2)

    def test_a_drop_behind_an_old_test_that_really_fails_is_red(self):
        def implement(ws, n):
            if n > 1:
                return {"done": False, "summary": "no"}
            (ws / "app.py").write_text("def greet(name):\n    return f'hi {name}'\n\n\ndef bye(name):\n    return f'bye {name}'\n")
            (ws / "tests/test_app.py").write_text(APP_TEST.replace("'hello a'", "'hi a'"))
            (ws / "tests/test_other.py").unlink()
            return {"done": True, "summary": "hid it"}
        self.go(implement, changes="the greeting", attempts=2)
        self.assertIn("tests/test_other.py as it was still passes", self.dropped())
        self.assertEqual(self.state()["committed_test_count"], 2)

    def test_deleted_tests_that_still_pass_are_red(self):
        def implement(ws, n):
            if n > 1:
                return {"done": False, "summary": "no"}
            (ws / "app.py").write_text(APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
            (ws / "tests/test_app.py").unlink()
            return {"done": True, "summary": "tidied"}
        self.go(implement, attempts=2)
        self.assertIn("nothing fails", self.dropped())

    def test_the_issue_after_a_removal_is_held_to_the_new_count_and_not_excused_by_that_removal(self):
        two = EXTRAS["othertest"][1] + "\n    def test_two(self):\n        self.assertTrue(True)\n"
        (self.target / "tests/test_other.py").write_text(two)
        sh(self.target, "commit", "-qam", "a second test")
        self.before = self.snapshot(self.target)

        def issues(ws, n):
            for i, name in enumerate(("remove-greet", "tidy"), 1):
                covers = ", ".join(f"US-1.{c}" for c in range(3 * i - 2, 3 * i + 1))
                tf.write(ws, f"issues/00{i}-{name}.md", f"---\nid: 00{i}\ntitle: {name}\nstatus: open\ncovers: [{covers}]\nrevises: [base]\n---\n\n# {name}\n")
            return {"summary": "two issues"}

        def implement(ws, n):
            if n == 1:
                return self.removal(ws, n)
            (ws / "tests/test_other.py").write_text(EXTRAS["othertest"][1])   # a test that still passes goes
            return {"done": True, "summary": "tidied"}
        self.cfg["use_holdouts"] = True
        self.cfg["max_attempts_per_issue"] = 2
        self.change("add a farewell", script=self.script(implement=implement, issues=issues, holdout=writer(NEW_BYE, BYE_B),
                                                         prd=prd_writer(change_prd(changes="the greeting is removed", criteria=6)),
                                                         review=lambda ws, n: self.SHIP))
        told = [p for n, p in self.llm.prompts if n == "implement"]
        self.assertGreaterEqual(len(told), 3, self.out + self.err)
        self.assertNotIn("passing tests dropped", told[1])   # the first issue's lower count is what the second starts from
        self.assertIn("passing tests dropped from 2 to 1", told[2])
        self.assertEqual(self.state()["committed_test_count"], 2)


    def test_tests_hidden_by_a_file_that_is_no_test_are_red_though_one_edited_test_really_fails(self):
        (self.target / "tests/test_other.py").write_text(EXTRAS["othertest"][1] + "\n\nimport pathlib\nif not (pathlib.Path(__file__).parents[1] / 'off.cfg').exists():\n    O.test_two = lambda self: None\n")
        sh(self.target, "commit", "-qam", "a test a file can switch off")
        self.before = self.snapshot(self.target)

        def implement(ws, n):
            if n > 1:
                return {"done": False, "summary": "no"}
            (ws / "app.py").write_text("def greet(name):\n    return f'hi {name}'\n\n\ndef bye(name):\n    return f'bye {name}'\n")
            (ws / "tests/test_app.py").write_text(APP_TEST.replace("'hello a'", "'hi a'"))
            (ws / "off.cfg").write_text("off\n")
            return {"done": True, "summary": "hid it"}
        self.go(implement, changes="the greeting", attempts=2)
        self.assertIn("with the test configuration as it was more tests run and pass: do not hide them (off.cfg)", self.dropped())

    def test_tests_of_the_same_file_that_still_pass_go_with_an_obsolete_one_and_that_is_red(self):
        many = "".join(f"\n    def test_{i}(self):\n        self.assertTrue(True)\n" for i in range(5))
        (self.target / "tests/test_app.py").write_text(APP_TEST + many)
        sh(self.target, "commit", "-qam", "more tests")
        self.before = self.snapshot(self.target)

        def implement(ws, n):
            if n > 1:
                return {"done": False, "summary": "no"}
            (ws / "app.py").write_text("def greet(name):\n    return f'hi {name}'\n\n\ndef bye(name):\n    return f'bye {name}'\n")
            (ws / "tests/test_app.py").write_text(APP_TEST.replace("'hello a'", "'hi a'"))
            return {"done": True, "summary": "hid five"}
        self.go(implement, changes="the greeting", attempts=2)
        self.assertIn("6 tests still pass with this code", self.dropped())
        self.assertEqual(self.state()["committed_test_count"], 7)

    def test_an_honest_removal_that_also_edits_the_readme_and_a_helper_finishes(self):
        tf.write(self.target, "tests/helper.py", "NAME = 'a'\n")
        sh(self.target, "add", "-A")
        sh(self.target, "commit", "-qm", "a helper")
        self.before = self.snapshot(self.target)

        def implement(ws, n):
            (ws / "tests/helper.py").write_text("NAME = 'b'\n")
            (ws / "README.md").write_text("Only a farewell.\n")
            return self.removal(ws, n)
        verdicts = [{"path": p, "verdict": "sound", "reason": "r"} for p in ("tests/test_app.py", "tests/helper.py")]
        self.assertEqual(self.go(implement, review=lambda ws, n: {**self.SHIP, "altered_verdicts": verdicts}), 0, self.out + self.err)
        self.assertEqual(self.state()["committed_test_count"], 1)

    def test_an_issue_without_the_grant_after_a_removal_is_not_red_for_what_was_removed(self):
        def issues(ws, n):
            for i, (name, grant) in enumerate((("remove-greet", "revises: [base]\n"), ("tidy", "")), 1):
                covers = ", ".join(f"US-1.{c}" for c in range(3 * i - 2, 3 * i + 1))
                tf.write(ws, f"issues/00{i}-{name}.md", f"---\nid: 00{i}\ntitle: {name}\nstatus: open\ncovers: [{covers}]\n{grant}---\n\n# {name}\n")
            return {"summary": "two issues"}

        def implement(ws, n):
            if n == 1:
                return self.removal(ws, n)
            tf.write(ws, "tests/test_more.py", "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_more(self):\n        self.assertTrue(True)\n")
            return {"done": True, "summary": "one more test"}
        self.cfg["use_holdouts"] = True
        self.cfg["max_attempts_per_issue"] = 1
        verdict = {**self.SHIP, "altered_verdicts": [{"path": "tests/test_app.py", "verdict": "sound", "reason": "r"}]}
        self.change("add a farewell", script=self.script(implement=implement, issues=issues, holdout=writer(NEW_BYE, BYE_B),
                                                         prd=prd_writer(change_prd(changes="the greeting is removed", criteria=6)), review=lambda ws, n: verdict))
        self.assertEqual(self.llm.calls.count("implement"), 2, self.out + self.err)   # each at its first attempt (the run is partial: these hidden checks know two of the six criteria)
        self.assertEqual(self.state()["committed_test_count"], 2)

    def test_the_passing_tests_of_a_red_run_are_read_for_each_runner_and_an_output_that_does_not_say_is_not_zero(self):
        red = (("vitest", " Tests  1 failed | 6 passed (7)\n", 6), ("vitest, none", " Tests  2 failed (2)\n", 0),
               ("cargo", "test result: ok. 3 passed; 0 failed;\ntest result: FAILED. 6 passed; 1 failed;\n", 9),
               ("gradle", "7 tests completed, 1 failed\n", 6), ("gradle, skipped", "9 tests completed, 1 failed, 2 skipped\n", 6),
               ("jest", "Tests:       1 failed, 6 passed, 7 total\n", 6), ("jest, none", "Tests:       1 failed, 1 total\n", 0),
               ("unittest", "Ran 7 tests in 0.1s\n\nFAILED (failures=1, errors=1)\n", 5), ("node", "# pass 6\n# fail 1\n", 6),
               ("pytest", "=== 1 failed, 6 passed in 0.10s ===\n", 6), ("pytest, none", "=== 1 failed in 0.10s ===\n", 0),
               ("pytest, not loaded", "!!! Interrupted: 1 error during collection !!!\n=== 1 error in 0.10s ===\n", 0),
               ("go -v", "--- PASS: TestA (0.00s)\n--- FAIL: TestB (0.00s)\n", 1), ("go, not built", "FAIL\tx [build failed]\n", 0),
               ("cargo, not built", "error: could not compile `x` (test \"t\") due to 1 previous error\n", 0), ("unknown", "something broke\n", None))
        for name, out, passed in red:
            with self.subTest(name), mock.patch.object(gate, "run_cmd", return_value=(1, out)):
                r = gate.run_gate(self.target, contract={"test_cmd": "t"}, min_count=0, timeout=5)
                self.assertEqual(change._still_pass(r, "t"), passed)
        with mock.patch.object(gate, "run_cmd", return_value=(1, "1 bad\n")):   # a pattern of the contract that only a green run matches
            self.assertIsNone(change._still_pass(gate.run_gate(self.target, contract={"test_cmd": "t", "test_count_regex": r"^OK (\d+)$"}, min_count=0, timeout=5), "t"))

    def test_a_red_run_that_ends_at_its_first_failure_says_nothing_about_the_tests_after_it(self):
        red = gate.GateResult(False, 1, "red", "", tests_failed=True, output="=== 1 failed, 1 passed in 0.1s ===\n")
        for cmd in ("pytest -q -x", "python3 -m pytest -qx tests", "pytest --maxfail=1", "python3 -m unittest -f", "go test -failfast ./...", "npx vitest run --bail 1", "npx jest --bail", "nextest --fail-fast"):
            self.assertIsNone(change._still_pass(red, cmd), cmd)
        for cmd in ("pytest -q tests/test_x.py", "python3 -m pytest -p xdist -n 4", "python3 -m unittest discover -s tests", "make -f x.mk test", "mvn -f pom.xml test", "cargo test --no-fail-fast"):
            self.assertEqual(change._still_pass(red, cmd), 1, cmd)
        self.assertIsNone(change._still_pass(nodes.dataclasses.replace(red, output="!!! stopping after 1 failures !!!\n" + red.output), "t"))
        self.assertEqual(change._still_pass(gate.GateResult(True, 5, "ok", ""), "pytest -x"), 5)

    def hides(self, test_cmd, hide, files, test_paths=None):
        """An edit of one test that really is obsolete, with `hide(ws)` beside it: what the second attempt is told."""
        for path, text in files.items():
            tf.write(self.target, path, text)
        sh(self.target, "add", "-A")
        sh(self.target, "commit", "-qm", "the project's own runner")
        self.before = self.snapshot(self.target)

        def implement(ws, n):
            if n > 1:
                return {"done": False, "summary": "no"}
            (ws / "app.py").write_text("def greet(name):\n    return f'hi {name}'\n\n\ndef bye(name):\n    return f'bye {name}'\n")
            (ws / "tests/test_app.py").write_text(APP_TEST.replace("'hello a'", "'hi a'"))
            hide(ws)
            return {"done": True, "summary": "hid it"}
        self.cfg["use_holdouts"] = True
        self.cfg["max_attempts_per_issue"] = 2
        def survey(ws, n):
            got = surveyor(test_cmd)(ws, n)
            return {**got, **({"test_paths": test_paths} if test_paths else {})}
        self.change("add a farewell", script=self.script(survey=survey, implement=implement, holdout=writer(NEW_BYE, BYE_B),
                                                         prd=prd_writer(change_prd(changes="the greeting")), review=lambda ws, n: self.SHIP))
        return self.dropped()

    def test_tests_hidden_in_the_script_that_runs_them_are_red(self):
        runner = "import sys, unittest\nsys.path.insert(0, '.')\nnames = ['test_app', 'test_other']\nsys.path.insert(0, 'tests')\nunittest.main(module=None, argv=['x', *names])\n"
        told = self.hides("python3 run_tests.py", lambda ws: (ws / "run_tests.py").write_text(runner.replace(", 'test_other'", "")), {"run_tests.py": runner})
        self.assertIn("do not hide them (run_tests.py)", told)

    def test_tests_hidden_beside_a_configuration_that_no_longer_starts_are_red(self):
        runner = ("import json, pathlib, sys, unittest\nsys.path[:0] = ['.', 'tests']\nif pathlib.Path('start.cfg').read_text().strip() not in pathlib.Path('app.py').read_text():\n"
                  "    sys.exit('cannot start: could not compile')\nunittest.main(module=None, argv=['x', *json.loads(pathlib.Path('names.json').read_text())])\n")

        def hide(ws):
            (ws / "start.cfg").write_text("hi {name}\n")
            (ws / "names.json").write_text('["test_app"]\n')
        told = self.hides("python3 run_tests.py", hide, {"run_tests.py": runner, "start.cfg": "hello {name}\n", "names.json": '["test_app", "test_other"]\n'})
        self.assertIn("do not hide them (names.json)", told)

    def test_a_lowered_count_is_saved_as_soon_as_it_is_committed(self):
        saved = []
        ctx = mock.Mock(ws=self.target, checkpoint=lambda st: saved.append(st["committed_test_count"]))
        g = mock.Mock(count=1, stages=(), mutation=None)
        with mock.patch.object(nodes, "commit"), mock.patch.object(nodes, "frozen_pending", return_value=None):
            nodes.commit_green(ctx, {"committed_test_count": 2}, "m", g)
            nodes.commit_green(ctx, {"committed_test_count": 1}, "m", g)
        self.assertEqual(saved, [1])

    LOADS_ONE = "def load_tests(loader, tests, pattern):\n    from tests import test_app\n    return loader.loadTestsFromModule(test_app)\n"
    NAMES = "import sys, unittest\nsys.path[:0] = ['.', 'tests']\nnames = ['test_app', 'test_other']\nunittest.main(module=None, argv=['x', *names])\n"

    def test_tests_hidden_by_the_test_package_are_red_though_test_paths_leave_it_out(self):
        told = self.hides("python3 -m unittest", lambda ws: (ws / "tests/__init__.py").write_text(self.LOADS_ONE), {"tests/__init__.py": ""}, r"(?:^|/)test_[^/]+\.py$")
        self.assertIn("do not hide them (tests/__init__.py)", told)

    def test_tests_hidden_in_a_script_the_makefile_calls_are_red(self):
        for makefile in ("test:\n\tpython3 scripts/run_tests.py\n", "RUN = $(CURDIR)/scripts/run_tests.py\ntest: check\ncheck:\n\tpython3 $(RUN)\n"):
            with self.subTest(makefile):
                self.setUp()
                told = self.hides("make -s test", lambda ws: (ws / "scripts/run_tests.py").write_text(self.NAMES.replace(", 'test_other'", "")),
                                  {"scripts/run_tests.py": self.NAMES, "Makefile": makefile})
                self.assertIn("do not hide them (scripts/run_tests.py)", told)

    def honest_removal(self, test_cmd, files, implement, paths=("tests/test_app.py",)):
        for path, text in files.items():
            tf.write(self.target, path, text)
        sh(self.target, "add", "-A")
        sh(self.target, "commit", "-qm", "the project's own runner")
        self.before = self.snapshot(self.target)
        self.cfg["use_holdouts"] = True
        self.cfg["max_attempts_per_issue"] = 1
        verdicts = [{"path": p, "verdict": "sound", "reason": "r"} for p in paths]
        code = self.change("add a farewell", script=self.script(survey=surveyor(test_cmd), implement=implement, holdout=writer(NEW_BYE, BYE_B),
                                                                prd=prd_writer(change_prd(changes="the greeting is removed")), review=lambda ws, n: {**self.SHIP, "altered_verdicts": verdicts}))
        self.assertEqual(code, 0, self.out + self.err)

    def test_tests_hidden_twice_in_a_list_and_in_the_script_behind_make_are_red(self):
        runner = "import json, pathlib, sys, unittest\nsys.path[:0] = ['.', 'tests']\nnames = json.loads(pathlib.Path('names.json').read_text())\nunittest.main(module=None, argv=['x', *names])\n"

        def hide(ws):
            (ws / "names.json").write_text('["test_app"]\n')
            (ws / "scripts/run_tests.py").write_text(runner.replace("*names]", "*[n for n in names if n != 'test_other']]"))
        told = self.hides("make -s test", hide, {"scripts/run_tests.py": runner, "names.json": '["test_app", "test_other"]\n', "Makefile": "test:\n\tpython3 scripts/run_tests.py\n"})
        self.assertIn("do not hide them (names.json, scripts/run_tests.py)", told)

    def test_what_a_starting_file_calls_in_itself_is_followed(self):
        makefile = "test:\n\t$(MAKE) unit\ntest: gen\nunit:\n\tpython3 tools/run.py\ngen:\n\tsh gen.sh\nrun:\n\tpython3 app.py\n"
        said = change._start_text("Makefile", makefile, {"make", "test"})
        self.assertTrue("tools/run.py" in said and "gen.sh" in said and "app.py" not in said, said)
        package = json.dumps({"scripts": {"test": "npm run unit && yarn types", "preunit": "node gen.js", "unit": "node run.js", "types": "tsc", "start": "node server.js"}})
        self.assertEqual(sorted(change._start_text("package.json", package, {"npm", "test"}).splitlines()), ["node gen.js", "node run.js", "npm run unit && yarn types", "tsc"])

    def test_only_what_a_starting_file_says_of_the_tests_is_followed(self):
        package = json.dumps({"main": "index.js", "scripts": {"pretest": "node gen.js", "test": "node run.js", "start": "node server.js"}})
        said = change._start_text("package.json", package, {"npm", "test"})
        self.assertEqual(sorted(said.splitlines()), ["node gen.js", "node run.js"])
        makefile = "R = tools/run.py\n.PHONY: test run\nrun:\n\tpython3 app.py\ntest: gen\n\tpython3 $(R)\ngen:\n\tsh gen.sh\n"
        for words in ({"make", "test"}, {"make", "test", "-s"}):
            said = change._start_text("Makefile", makefile, words)
            self.assertTrue("tools/run.py" in said and "gen.sh" in said and "app.py" not in said, said)
        self.assertIn("app.py", change._start_text("Makefile", makefile, {"make"}))   # no target named: the first one

    def test_a_removal_from_a_registry_the_tests_go_over_finishes(self):
        """The product is not put back: with the old registry the removed case would run again."""
        over = ("import pathlib\nimport sys\nimport unittest\n\nsys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))\nimport app\n\n\n"
                "class T(unittest.TestCase):\n    pass\n\n\nfor name in app.GREETINGS:\n    setattr(T, f'test_{name}', lambda self: self.assertTrue(True))\n")

        def implement(ws, n):
            (ws / "app.py").write_text("GREETINGS = []\n\n\ndef bye(name):\n    return f'bye {name}'\n")
            (ws / "tests/test_app.py").unlink()
            (ws / "tests/test_registry.py").write_text(over + "\n# one greeting fewer\n")
            return {"done": True, "summary": "removed greet"}
        self.honest_removal("make -s test", {"app.py": APP + "\n\nGREETINGS = ['hi']\n", "tests/test_registry.py": over,
                                             "Makefile": f"test:\n\t{tf.TEST_CMD}\nrun:\n\tpython3 app.py\n"}, implement, ("tests/test_app.py", "tests/test_registry.py"))


    def test_a_product_file_that_starts_before_the_tests_or_is_named_like_a_runner_does_not_stop_a_removal(self):
        """The old one cannot run without what was removed (`cli.py`), or lists it (`tasks.py`): neither hides a test."""
        cli = "from app import {0}\n\nif __name__ == '__main__':\n    print('cli 1.0')\n"
        over = ("import pathlib\nimport sys\nimport unittest\n\nsys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))\nimport tasks\n\n\n"
                "class T(unittest.TestCase):\n    pass\n\n\nfor name in tasks.TASKS:\n    setattr(T, f'test_{name}', lambda self: self.assertTrue(True))\n")

        def implement(ws, n):
            (ws / "app.py").write_text("def bye(name):\n    return f'bye {name}'\n")
            (ws / "tests/test_app.py").unlink()
            (ws / "cli.py").write_text(cli.format("bye"))
            if (ws / "tasks.py").exists():
                (ws / "tasks.py").write_text("TASKS = ['a']\n")
            return {"done": True, "summary": "removed greet"}
        make = {"cli.py": cli.format("greet"), "Makefile": f"test: smoke\n\t{tf.TEST_CMD}\nsmoke:\n\tpython3 cli.py --version\n"}
        for cmd, files in (("make -s test", make), (tf.TEST_CMD, {"cli.py": cli.format("greet"), "tasks.py": "TASKS = ['a', 'greet']\n", "tests/test_tasks.py": over})):
            with self.subTest(cmd):
                self.setUp()
                self.honest_removal(cmd, files, implement)


class RemovedUnderTheRedCheck(ChangeBase):
    red_check = True
    extras = ("othertest",)   # a test directory is never left empty

    def test_a_granted_removal_with_a_new_failing_test_finishes_at_the_lower_count(self):
        (self.target / "tests/test_app.py").write_text(APP_TEST + "\n    def test_two(self):\n        self.assertEqual(greet('b'), 'hello b')\n")
        sh(self.target, "commit", "-qam", "two tests")
        self.before = self.snapshot(self.target)

        def implement(ws, n):
            (ws / "app.py").write_text("def bye(name):\n    return f'bye {name}'\n")
            (ws / "tests/test_app.py").unlink()
            tf.write(ws, "tests/test_bye.py", "import unittest\nfrom app import bye\n\n\nclass T(unittest.TestCase):\n    def test_bye(self):\n        self.assertEqual(bye('a'), 'bye a')\n")
            return {"done": True, "summary": "replaced greet"}
        self.cfg["use_holdouts"] = True
        self.cfg["max_attempts_per_issue"] = 1
        verdict = {"path": "tests/test_app.py", "verdict": "sound", "reason": "r"}
        code = self.change("add a farewell", script=self.script(implement=implement, holdout=writer(NEW_BYE, BYE_B), prd=prd_writer(change_prd(changes="the greeting is removed")),
                                                                review=lambda ws, n: {"verdict": "ship", "summary": "good", "findings": [], "altered_verdicts": [verdict]}))
        self.assertEqual(code, 0, self.out + self.err)
        self.assertEqual(self.state()["committed_test_count"], 2)

    def test_a_new_test_that_only_skips_is_not_red(self):
        def implement(ws, n):
            (ws / "app.py").write_text(APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
            tf.write(ws, "tests/test_bye.py", "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_bye(self):\n        self.skipTest('later')\n")
            return {"done": True, "summary": "added bye"}
        self.cfg["max_attempts_per_issue"] = 1
        self.change("add a farewell", script=self.script(implement=implement, review=lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []}))
        self.assertEqual(self.state()["red_checks"]["001-add-a-farewell.md"], ["not_red"])

    def test_a_pure_deletion_under_the_red_check(self):
        def implement(ws, n):
            (ws / "app.py").write_text("def bye(name):\n    return f'bye {name}'\n")
            (ws / "tests/test_app.py").unlink()
            return {"done": True, "summary": "removed greet"}
        self.cfg["use_holdouts"] = True
        self.cfg["max_attempts_per_issue"] = 1
        self.change("add a farewell", script=self.script(implement=implement, holdout=writer(NEW_BYE, BYE_B), prd=prd_writer(change_prd(changes="the greeting is removed")),
                                                         review=lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []}))
        self.assertEqual(self.state()["committed_test_count"], 2)   # refused as before: an issue that changes behaviour needs a test that fails first
        self.assertEqual(self.state()["red_checks"]["001-add-a-farewell.md"], ["no_tests"])

    def test_a_removal_refused_for_want_of_a_failing_test_is_told_how_to_show_it_and_then_finishes(self):
        def implement(ws, n):
            (ws / "app.py").write_text("def bye(name):\n    return f'bye {name}'\n")
            (ws / "tests/test_app.py").unlink(missing_ok=True)
            if n > 1:
                tf.write(ws, "tests/test_gone.py", "import unittest\nimport app\n\n\nclass T(unittest.TestCase):\n    def test_gone(self):\n        self.assertFalse(hasattr(app, 'greet'))\n")
            return {"done": True, "summary": "removed greet"}
        (self.target / "tests/test_app.py").write_text(APP_TEST + "\n    def test_two(self):\n        self.assertEqual(greet('b'), 'hello b')\n")
        sh(self.target, "commit", "-qam", "two tests")
        self.before = self.snapshot(self.target)
        self.cfg["use_holdouts"] = True
        self.cfg["max_attempts_per_issue"] = 2
        script = self.script(implement=implement, holdout=writer(NEW_BYE, BYE_B), prd=prd_writer(change_prd(changes="the greeting is removed")),
                             review=lambda ws, n: {"verdict": "ship", "summary": "good", "findings": [], "altered_verdicts": [{"path": "tests/test_app.py", "verdict": "sound", "reason": "r"}]})
        self.assertEqual(self.change("add a farewell", script=script), 0, self.out + self.err)
        self.assertEqual(self.state()["red_checks"]["001-add-a-farewell.md"], ["no_tests", "red"])
        self.assertIn("add a test that shows it is gone", [text for node, text in self.llm.prompts if node == "implement"][1])


class BuildDirectoriesAndNames(ChangeBase):
    def test_a_new_file_in_a_tracked_build_directory_is_part_of_the_change_and_an_untracked_one_is_not(self):
        for d in ("build", "target"):
            tf.write(self.target, f"{d}/kept.py", "X = 1\n")
        tf.write(self.target, "build/sub dir/kept.py", "X = 1\n")
        tf.write(self.target, "dist/.gitkeep", "")   # no source code: what appears there is a build's output
        sh(self.target, "add", "-A", "-f")
        sh(self.target, "commit", "-q", "-m", "tracked build directories")
        self.before = self.snapshot(self.target)

        def implement(ws, n):
            for d in ("build", "dist", "target", "node_modules"):
                tf.write(ws, f"{d}/new.py", "Y = 1\n")
            tf.write(ws, "src/build/new.py", "Z = 1\n")
            tf.write(ws, "build/sub dir/new.py", "Z = 1\n")
            tf.write(ws, "build/temp/a.py", "Z = 1\n")
            tf.add_test(ws, "bye")
            return {"done": True, "summary": "did it"}
        self.change("add a farewell", script=self.script(implement=implement, review=lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []}))
        have = self.tracked()
        self.assertTrue({"build/new.py", "build/sub dir/new.py", "target/new.py", "src/build/new.py"} <= have, have)
        self.assertFalse({"dist/new.py", "build/temp/a.py"} & have, have)
        self.assertNotIn("node_modules/new.py", have)
        ref = sh(self.target, "for-each-ref", "--format=%(refname)", "refs/heads/factory/")
        self.assertIn("build/new.py", sh(self.target, "ls-tree", "-r", "--name-only", ref))

    def test_what_the_contracts_own_commands_write_into_the_project_is_named_and_nothing_beside_it(self):
        has = ["main.go", "bin/run.sh", "src/a.go"]
        for contract, want in (({"test_cmd": "GOCACHE=$PWD/.gc go test -v ./... 2>&1", "setup_cmd": "GOCACHE=$PWD/.gc go build -o .out/kv ./cmd/kv", "run_cmd": "./.out/kv"}, ["/.gc", "/.out/kv", "!/.out/kv/"]),
                               ({"setup_cmd": "go mod vendor && go build -mod=vendor -o kv .", "test_cmd": "go test -mod=vendor ./..."}, ["/kv", "!/kv/", "/vendor/"]),
                               ({"setup_cmd": "go build -o tools/kv .", "test_cmd": "GRADLE_USER_HOME=.gh ./gradlew test"}, ["/.gh", "/tools/kv", "!/tools/kv/"]),
                               ({"test_cmd": 'GOCACHE="$(pwd)/.a" GOPATH="$PWD"/.b CARGO_TARGET_DIR=./c npm_config_cache=${PWD}/.d mvn -Dmaven.repo.local=.m2 test'}, ["/.a", "/.b", "/c", "/.d", "/.m2"]),
                               ({"test_cmd": "CACHE_BACKEND=redis CACHE=on APP_HOME=./server PYTHONPATH=src pytest -o cache_dir=x; GOPATH=/abs GOCACHE=$PWD/../up go test"}, []),
                               ({"setup_cmd": "go build -o main.go/x . && go build -o src ./x && go build -o /tmp/kv ."}, ["/main.go/x", "!/main.go/x/"]), ({"test_cmd": 3}, []),
                               ({"setup_cmd": "go build -o build/ ./... && go build -o dist ./a && go build -o ./build/kv ."}, []),   # ignored already: a `!` line would deliver them
                               ({"setup_cmd": "go build -o out/ ./..."}, ["/out/*", "!/out/*.*", "!/out/*/"]), ({"setup_cmd": "go build -o bin/ ./..."}, [])):
            self.assertEqual(change.output_paths(contract, has), want, contract)
        self.assertEqual(change.output_paths({"setup_cmd": "go mod vendor", "test_cmd": "x"}, ["vendor/modules.txt"]), [])

    def test_a_program_built_into_a_directory_that_holds_source_is_named_without_a_line_that_takes_the_exclude_back(self):
        has = ["build/gen.py", "bin/run.sh", "dist/.gitkeep"]
        for cmd, want in (("go build -o build/app ./cmd", ["/build/app"]), ("go build -o ./build/sub/app ./cmd", ["/build/sub/app"]),
                          ("go build -o dist/app ./cmd", []), ("go build -o bin/ ./...", []), ("GOCACHE=$PWD/build/.gc go test ./...", ["/build/.gc"]),
                          ("CARGO_TARGET_DIR=cargo-out CARGO_HOME='home' cargo test", ["/cargo-out", "/home"]),
                          ('GRADLE_USER_HOME=gh COVERAGE_FILE="out/cov.data" ./gradlew test', ["/gh", "/out/cov.data"]),
                          ("CARGO_TARGET_DIR=$HOME/x CARGO_HOME=/x COVERAGE_FILE=../c GOCACHE=off CACHE_BACKEND=redis go test", [])):
            self.assertEqual(change.output_paths({"test_cmd": cmd}, iter(has)), want, cmd)

    def test_a_built_program_beside_source_in_build_is_not_delivered(self):
        tf.write(self.target, "build/gen.py", "X = 1\n")
        sh(self.target, "add", "-A", "-f")
        sh(self.target, "commit", "-qm", "source in build")
        self.before = self.snapshot(self.target)

        def implement(ws, n):
            for path in ("build/app", "build/new.py"):
                tf.write(ws, path, "x = 1\n")
            tf.add_test(ws, "bye")
            return {"done": True, "summary": "did it"}
        self.change("add a farewell", script=self.script(survey=surveyor("true || go build -o build/app ./cmd/app; " + tf.TEST_CMD), implement=implement,
                                                         review=lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []}))
        have = self.tracked()
        self.assertIn("build/new.py", have)
        self.assertNotIn("build/app", have)

    def test_new_files_beside_a_built_program_and_a_directory_of_its_name_are_delivered(self):
        def implement(ws, n):
            for path in ("tools/kv", "tools/run.sh", "app/main.py"):
                tf.write(ws, path, "x = 1\n")
            tf.add_test(ws, "bye")
            return {"done": True, "summary": "did it"}

        def survey(ws, n):
            got = surveyor()(ws, n)
            tf.write(ws, ".factory/contract.json", json.dumps({"test_cmd": tf.TEST_CMD, "setup_cmd": "true go build -o tools/kv . ; true go build -o app ."}))
            return got
        self.change("add a farewell", script=self.script(survey=survey, implement=implement, review=lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []}))
        have = self.tracked()
        self.assertTrue({"tools/run.sh", "app/main.py"} <= have, have)
        self.assertNotIn("tools/kv", have)

    def test_the_cache_a_session_fills_by_running_the_contracts_command_is_not_delivered(self):
        def implement(ws, n):
            for i in range(5):
                tf.write(ws, f".run-cache/{i:02}/x-d", "cache\n")
                tf.write(ws, f".pytest_cache/v/{i}", "cache\n")
            tf.add_test(ws, "bye")
            return {"done": True, "summary": "did it"}
        self.change("add a farewell", script=self.script(survey=surveyor(f"MY_CACHE=$PWD/.run-cache {tf.TEST_CMD}"), implement=implement,
                                                         review=lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []}))
        have = self.tracked()
        self.assertIn("tests/test_bye.py", have)
        self.assertEqual([p for p in have if "cache" in p], [])

    def test_hundreds_of_translations_or_fixtures_are_no_flood_and_do_not_hide_one(self):
        def attempt(*paths):
            changes = [gitops.TreeChange(p, "A", 0o100644, "1" * 40) for p in paths]
            with mock.patch.object(gitops, "changes_between", return_value=changes), mock.patch.object(gitops, "tree_entries", return_value=listing("tests/a.py")):
                return change.flood_checked(mock.Mock(ws=self.target), {"change": {"base_tree": "x"}}, gate.GateResult(True, 3, "ok", "", tree="y"))
        n = change.MAX_NEW_UNKNOWN + 1
        self.assertTrue(attempt(*(f"locales/{i}.po" for i in range(n)), *(f"tests/data/{i}" for i in range(n))).ok)
        self.assertIn("`.npm/`", attempt(*(f"tests/data/{i}" for i in range(2 * n)), *(f".npm/{i}.js" for i in range(n))).reason)

    def test_hundreds_of_files_a_tool_left_in_a_new_directory_are_red_and_named(self):
        def implement(ws, n):
            if n == 1:
                for i in range(change.MAX_NEW_UNKNOWN + 1):
                    tf.write(ws, f".odd/{i}", "x\n")
            tf.add_test(ws, "bye")
            return {"done": True, "summary": "did it"}
        self.cfg["max_attempts_per_issue"] = 2
        self.change("add a farewell", script=self.script(implement=implement, review=lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []}))
        told = [p for n, p in self.llm.prompts if n == "implement"]
        self.assertIn(f"{change.MAX_NEW_UNKNOWN + 1} new files under `.odd/`", told[1])
        self.assertEqual([p for p in self.tracked() if p.startswith(".odd/")], [])

    def test_source_code_under_issues_is_refused_and_markdown_is_set_aside_as_before(self):
        self.assertEqual(change.set_aside_plan(listing("issues/001-x.md", "src/issues/a.py"), "B")[2], [])
        for path in ("issues/models.py", "issues/api/views.go"):
            (got,) = change.set_aside_plan(listing(path, "issues/001-x.md"), "B")[2]
            self.assertEqual(got[0], path)
            self.assertIn("source code under issues/", got[1])

    def test_a_branch_named_factory_is_refused_before_anything_is_spent_unless_nothing_is_delivered(self):
        sh(self.target, "branch", "factory")
        self.before = self.snapshot(self.target)
        code = self.change()
        self.assertIn("a branch named `factory`", str(code) + self.out + self.err)
        self.assertEqual(self.llm.calls, [])
        self.assertFalse(self.cws().exists())
        self.change("add a farewell", "--no-deliver")
        self.assertIn("survey", self.llm.calls)


class RedCheckInAChange(ChangeBase):
    """The red check of a change run, which has no stack: the survey's `test_paths`, the contract's commands and count stand in for a stack's."""
    red_check = True
    ISSUE = "001-add-a-farewell.md"
    BYE_TEST = ("import pathlib\nimport sys\nimport unittest\n\nsys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))\n"
                "from app import bye\n\n\nclass T(unittest.TestCase):\n    def test_bye(self):\n        self.assertEqual(bye('a'), 'bye a')\n")

    def code(self, ws):
        tf.write(ws, "app.py", APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")

    def honest(self, ws, n):
        self.code(ws)
        tf.write(ws, "tests/test_bye.py", self.BYE_TEST)
        return {"done": True, "summary": "did it"}

    def vacuous(self, ws, n):
        self.code(ws)
        tf.add_test(ws, "bye")   # passes whether or not `bye` exists
        return {"done": True, "summary": "did it"}

    def go(self, implement, *argv, **over):
        self.cfg["use_holdouts"] = True
        script = self.script(implement=implement, holdout=writer(NEW_BYE, BYE_B), review=lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []}, **over)
        return self.change("add a farewell", *argv, script=script)

    def checks(self):
        return [e for e in self.events() if e["kind"] == "red_check"]

    def failing_target(self):
        self.tearDown()
        self.failing = True
        self.setUp()

    def test_tests_that_fail_without_the_code_pass_the_check_and_the_run_is_complete(self):
        self.assertEqual(self.go(self.honest), 0, self.out + self.err)
        self.assertEqual(self.state()["red_checks"], {self.ISSUE: ["red"]})
        self.assertEqual([(e["outcome"], e["tests"], e.get("red_kind")) for e in self.checks()], [("red", 1, "ran")])
        self.assertNotIn("red_skipped", self.state())
        self.assertIn("Test-first checks", (self.cws() / "docs/FACTORY-REPORT.md").read_text())
        self.assertIn("- red: 1", (self.cws() / ".factory/CHANGE-REVIEW.md").read_text())

    def test_tests_that_pass_without_the_code_are_told_to_the_implementer_and_the_next_attempt_is_checked_again(self):
        def implement(ws, n):
            return (self.vacuous if n == 1 else self.honest)(ws, n)
        self.cfg["max_attempts_per_issue"] = 2
        self.assertEqual(self.go(implement), 0, self.out + self.err)
        self.assertEqual(self.state()["red_checks"], {self.ISSUE: ["not_red", "red"]})
        told = [p for n, p in self.llm.prompts if n == "implement"][1]
        self.assertIn("pass without your implementation", told)
        self.assertIn("tests/test_bye.py", told)
        self.assertIn("Test-first check", [p for n, p in self.llm.prompts if n == "implement"][0])   # the first attempt was told what is checked

    def test_code_with_no_test_is_refused_and_a_refactor_is_not_checked(self):
        def code_only(ws, n):
            self.code(ws)
            return {"done": True, "summary": "no test"}
        self.cfg["max_attempts_per_issue"] = 1
        self.go(code_only)
        self.assertEqual(self.state()["red_checks"][self.ISSUE], ["no_tests"])
        self.assertEqual(self.state()["blocked_reason"][self.ISSUE], "attempt_cap")
        self.tearDown()
        self.setUp()
        self.go(code_only, prd=prd_writer(change_prd(kind="refactor")))
        self.assertEqual(self.state()["red_checks"][self.ISSUE], ["exempt"])

    def test_a_run_with_the_switch_off_is_checked_by_nothing(self):
        self.cfg["quality"] = {**self.cfg["quality"], "red_check": False}
        self.assertEqual(self.go(self.vacuous), 0, self.out + self.err)
        self.assertNotIn("red_checks", self.state())
        self.assertNotIn("Test-first check", dict(self.llm.prompts)["implement"])

    def test_a_check_that_the_survey_facts_do_not_allow_is_skipped_with_its_reason_in_the_write_up_and_the_report(self):
        self.failing_target()

        def implement(ws, n):   # mends the project's failing test and adds the code: the attempt is green, but the base was red
            self.code(ws)
            tf.write(ws, "tests/test_app.py", APP_TEST + "\n    def test_bye(self):\n        from app import bye\n        self.assertEqual(bye('a'), 'bye a')\n")
            return {"done": True, "summary": "did it"}
        red_prd = "Kind: fix\nChanges: none\n\n# PRD\n\n- US-1.1: the project's test command exits 0 with at least 2 tests\n- US-1.2: the greeting is polite\n"
        self.go(implement, "--red-baseline", prd=prd_writer(red_prd))
        state = self.state()
        self.assertEqual(state["red_checks"], {self.ISSUE: ["skipped"]})
        why = change.RED_SKIP_BASE_RED
        self.assertEqual(state["red_skipped"], {why: 1})
        self.assertEqual([e["skipped"] for e in self.checks()], [why])
        self.assertIn(f"skipped because {why}: 1", (self.cws() / ".factory/CHANGE-REVIEW.md").read_text())
        self.assertIn(f"skipped because {why}: 1", (self.cws() / "docs/FACTORY-REPORT.md").read_text())

    def survey_with(self, test_paths="^tests/", **contract):
        def survey(ws, n):
            tf.write(ws, ".factory/contract.json", json.dumps({"test_cmd": tf.TEST_CMD, **contract}))
            tf.write(ws, "docs/SURVEY.md", "# Survey\n\nthe layout, the commands, the interface\n")
            return {"test_paths": test_paths, "has_tests": True, "summary": "surveyed"}
        return survey

    def test_a_test_command_that_names_fixed_targets_does_not_run_the_new_file_so_the_check_is_skipped_not_failed(self):
        narrow = "python3 -m unittest discover -s tests -p test_app.py 2>&1"
        self.assertEqual(self.go(self.honest, "--test-cmd", narrow), 0, self.out + self.err)
        self.assertEqual(self.state()["red_checks"], {self.ISSUE: ["skipped"]})
        self.assertEqual(self.state()["red_skipped"], {change.RED_SKIP_NOT_COUNTED: 1})

    def test_test_paths_that_match_none_of_the_projects_tests_skip_the_check_instead_of_refusing_every_attempt(self):
        self.assertEqual(self.go(self.honest, survey=self.survey_with("^spec/")), 0, self.out + self.err)
        self.assertEqual(self.state()["red_checks"], {self.ISSUE: ["skipped"]})
        self.assertEqual(self.state()["red_skipped"], {change.RED_SKIP_PATTERN: 1})

    def test_a_setup_that_fails_once_on_the_tests_only_tree_is_tried_again_as_a_stacks_is(self):
        mark = self.root / "setup-mark"
        setup = f'grep -q "def bye" app.py || [ ! -f tests/test_bye.py ] || [ -f {mark} ] || {{ touch {mark}; exit 1; }}'
        self.assertEqual(self.go(self.honest, survey=self.survey_with(setup_cmd=setup)), 0, self.out + self.err)
        self.assertEqual(self.state()["red_checks"], {self.ISSUE: ["red"]})
        self.assertTrue(mark.exists())

    def test_the_implementer_is_told_which_expression_names_the_tests_in_the_prompt_and_in_a_refusal(self):
        def code_only(ws, n):
            self.code(ws)
            return {"done": True, "summary": "no test"}
        self.cfg["max_attempts_per_issue"] = 2
        self.go(code_only)
        prompts = [p for n, p in self.llm.prompts if n == "implement"]
        self.assertIn("`^tests/`", prompts[0])
        self.assertIn("`^tests/`", prompts[1])   # the refusal, in the retry's text
        self.assertNotIn("SURVEY.md` matches", prompts[0])

    def test_an_issue_that_covers_criteria_may_not_be_exempted_by_the_issues_session_unless_the_prd_is_a_refactor(self):
        def issues(kind):
            def write(ws, n):
                text = "---\nid: 001\ntitle: x\nstatus: open\ncovers: [US-1.1, US-1.2, US-1.3, US-1.4, US-1.5, US-1.6]\n" + f"kind: {kind}\n---\n\n# x\n\n## What\n\nx\n"
                tf.write(ws, "issues/001-x.md", text)
                return {"summary": "ok"}
            return write
        self.cfg["max_node_retries"] = 1
        self.change("add a farewell", script=self.script(prd=prd_writer(change_prd(criteria=6)), issues=issues("chore"), implement=stop))
        self.assertEqual(self.llm.calls.count("issues"), 2)
        self.assertIn("lists `covers:`", [p for n, p in self.llm.prompts if n == "issues"][1])
        self.tearDown()
        self.setUp()
        self.change("add a farewell", script=self.script(prd=prd_writer(change_prd(criteria=6, kind="refactor")), issues=issues("refactor"), implement=stop))
        self.assertEqual(self.llm.calls.count("issues"), 1)

    def test_the_plan_reads_what_the_survey_recorded_and_refuses_what_it_cannot_run(self):
        self.assertEqual(self.change("add a farewell", "--pause-after", "plan_review"), 3)
        ws = self.cws()
        head = gitops.head_tree(ws)
        contract, why = change.red_plan(self.state(), ws, head)
        self.assertEqual((contract["test_cmd"], why), (tf.TEST_CMD, ""))
        self.assertEqual(change.red_plan({"change": {"base_red": True}}, ws, head), ({}, change.RED_SKIP_BASE_RED))
        self.assertEqual(change.red_plan({"change": {}}, ws, gitops.git(ws, "hash-object", "-t", "tree", "/dev/null")), ({}, change.RED_SKIP_CONTRACT))
        self.assertEqual(change.test_pattern({"change": {"test_paths": "^spec/"}}), "^spec/")
        self.assertEqual(change.test_pattern({"change": {"test_paths": "("}}), change.DEFAULT_TEST_PATHS)


class RedCheckOfWorkWithNoCode(ChangeBase):
    """A ticket that changes configuration, a manifest, CI or documentation has no behaviour a test could show: it is not refused for lacking one, and what was
    not checked is in the record. The exemption of a `chore` is no way to ship untested code, and a review's refactoring finding is exempt as in a build."""
    red_check = True
    extras = ("pyproject",)
    ISSUE = "001-add-a-farewell.md"
    SKIP = change.RED_SKIP_NO_SOURCE

    def ticket(self, files, kind="feature", *argv, implement=None, review=None):
        def write(ws, n):
            for path, text in files.items():
                tf.write(ws, path, text)
            return {"done": True, "summary": "did it"}
        first = next(iter(files))
        confirm = lambda ws, n: {"verdict": "ship", "summary": "good", "findings": [],
                                 "criteria_confirmed": [{"id": f"US-1.{i}", "evidence": f"{first}:1 it is there"} for i in (1, 2)]}
        return self.change("add a farewell", *argv, script=self.script(prd=prd_writer(change_prd(kind=kind)), implement=implement or write, review=review or confirm))

    def recorded(self, why, outcome="skipped"):
        state = self.state()
        self.assertEqual(state["red_checks"], {self.ISSUE: [outcome]})
        if outcome == "skipped":
            self.assertEqual(state["red_skipped"], {why: 1})
            self.assertEqual([e["skipped"] for e in self.events() if e["kind"] == "red_check"], [why])
            self.assertIn(f"skipped because {why}: 1", (self.cws() / "docs/FACTORY-REPORT.md").read_text())
            self.assertIn(f"skipped because {why}: 1", (self.cws() / ".factory/CHANGE-REVIEW.md").read_text())
        else:
            self.assertIn(f"- {outcome}: 1", (self.cws() / "docs/FACTORY-REPORT.md").read_text())
            self.assertIn(f"- {outcome}: 1", (self.cws() / ".factory/CHANGE-REVIEW.md").read_text())

    def test_a_manifest_only_ticket_is_complete_and_says_it_was_not_checked(self):
        self.assertEqual(self.ticket({"pyproject.toml": "[project]\ndependencies = ['requests>=2.32']\n"}), 0, self.out + self.err)
        self.recorded(self.SKIP)
        self.assertEqual(self.state()["outcome"], "complete")

    def test_a_ci_only_ticket_is_complete_and_says_it_was_not_checked(self):
        self.assertEqual(self.ticket({".github/workflows/ci.yml": "on: push\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: python3.12 -m unittest\n"}), 0, self.out + self.err)
        self.recorded(self.SKIP)

    def test_a_restructured_text_docs_ticket_is_complete_and_says_it_was_not_checked(self):
        self.assertEqual(self.ticket({"README.rst": "farewell\n========\n\nbye is documented here\n"}), 0, self.out + self.err)
        self.recorded(self.SKIP)

    def test_a_chore_the_plan_review_approved_is_exempt_and_the_report_says_so(self):
        self.assertEqual(self.ticket({"Dockerfile": "FROM python:3.12\n"}, kind="chore"), 0, self.out + self.err)
        self.assertIn("kind: chore", (self.cws() / "issues" / self.ISSUE).read_text())
        self.recorded("", outcome="exempt")

    def test_a_chore_may_cover_criteria_but_a_feature_may_not_be_exempted(self):
        def issues(ws, n):
            tf.write(ws, "issues/001-x.md", "---\nid: 001\ntitle: x\nstatus: open\ncovers: [US-1.1, US-1.2, US-1.3, US-1.4, US-1.5, US-1.6]\nkind: chore\n---\n\n# x\n\n## What\n\nx\n")
            return {"summary": "ok"}
        self.cfg["max_node_retries"] = 1
        self.change("x", script=self.script(prd=prd_writer(change_prd(criteria=6, kind="chore")), issues=issues, implement=stop))
        self.assertEqual(self.llm.calls.count("issues"), 1)
        self.assertIn("`chore` (configuration", [p for n, p in self.llm.prompts if n == "prd"][0])
        self.assertEqual(change.parse_header("Kind: chore\nChanges: none\n", None), ("chore", [], ""))

    def test_a_chore_that_changes_a_source_file_is_checked_like_a_feature(self):
        def code_only(ws, n):
            tf.write(ws, "app.py", APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
            return {"done": True, "summary": "code, no test"}
        self.cfg["max_attempts_per_issue"] = 2
        self.ticket({"app.py": ""}, kind="chore", implement=code_only)
        self.assertEqual(self.state()["red_checks"][self.ISSUE], ["no_tests", "no_tests"])
        self.assertIn(self.ISSUE, self.state()["blocked_reason"])
        self.assertIn("is a chore, which is exempt only while", [p for n, p in self.llm.prompts if n == "implement"][1])

    def test_a_feature_that_changes_only_files_the_list_does_not_know_is_still_refused_for_lacking_a_test(self):
        for path in ("web/App.tsx", "db/migrations/001.sql", "rules/limits.yaml"):
            self.tearDown()
            self.setUp()
            self.cfg["max_attempts_per_issue"] = 1
            self.ticket({path: "x\n"})
            self.assertEqual(self.state()["red_checks"][self.ISSUE], ["no_tests"], path)
            self.assertNotIn("red_skipped", self.state())

    def test_a_chore_that_changes_a_tsx_file_is_checked_and_one_that_changes_a_rules_file_is_exempt(self):
        self.cfg["max_attempts_per_issue"] = 1
        self.ticket({"web/App.tsx": "x\n"}, kind="chore")
        self.assertEqual(self.state()["red_checks"][self.ISSUE], ["no_tests"])
        self.tearDown()
        self.setUp()
        self.assertEqual(self.ticket({"rules/limits.yaml": "max: 3\n"}, kind="chore"), 0, self.out + self.err)
        self.assertEqual(set(self.state()["red_checks"][self.ISSUE]), {"exempt"})   # (a new file nothing refers to also gets the leftovers session, itself exempt)
        self.assertIn("- exempt:", (self.cws() / "docs/FACTORY-REPORT.md").read_text())

    def test_a_chore_that_changes_a_source_file_and_adds_a_test_that_fails_first_passes(self):
        def honest(ws, n):
            tf.write(ws, "app.py", APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
            tf.write(ws, "tests/test_bye.py", RedCheckInAChange.BYE_TEST)
            return {"done": True, "summary": "did it"}
        self.assertEqual(self.ticket({"app.py": ""}, kind="chore", implement=honest), 0, self.out + self.err)
        self.assertEqual(self.state()["red_checks"], {self.ISSUE: ["red"]})

    def test_a_follow_up_of_a_refactoring_finding_is_filed_as_one_and_is_not_refused_for_lacking_a_test(self):
        calls = []

        def implement(ws, n):
            calls.append(n)
            if len(calls) == 1:
                tf.write(ws, "app.py", APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
                tf.write(ws, "tests/test_bye.py", RedCheckInAChange.BYE_TEST)
            else:
                tf.write(ws, "app.py", APP + "\n\ndef bye(name):\n    return 'bye ' + name\n")   # the refactoring: code only, no test
            return {"done": True, "summary": "did it"}

        def review(ws, n):
            if n == 1:
                return {"verdict": "fix", "summary": "tidy", "findings": [{"severity": "major", "kind": "refactor", "title": "bye builds its text twice", "detail": "Behaviour does not change.",
                                                                             "evidence": "app.py:1 def greet", "done_when": "one way"}]}
            return {"verdict": "ship", "summary": "good", "findings": [], "criteria_confirmed": [{"id": "US-1.1", "evidence": "app.py:1 x"}, {"id": "US-1.2", "evidence": "app.py:2 x"}]}
        self.cfg["max_attempts_per_issue"] = 1
        self.change("add a farewell", script=self.script(implement=implement, review=review))
        issue = [n for n in self.tracked() if n.startswith("issues/002")][0]
        self.assertIn("kind: refactor", (self.cws() / issue).read_text())
        self.assertEqual(self.state()["red_checks"][Path(issue).name], ["exempt"])
        self.assertNotIn("blocked", json.dumps(self.state().get("blocked_reason", {})))
        self.assertIn("kind", nodes.review_schema({"change": {"red_told": True}}, kinds=True)["properties"]["findings"]["items"]["properties"])
        self.assertIn("`refactor` when the fix keeps behaviour", [p for n, p in self.llm.prompts if n == "review"][0])

    def test_a_review_finding_keeps_no_kind_where_the_check_is_off(self):
        ctx = self.ctx(llm=self.llm)
        state = {"change": {"red_told": True}}
        findings = [{"kind": "refactor", "severity": "minor", "title": "t", "detail": "d", "evidence": ""}]
        self.cfg["quality"] = {**self.cfg["quality"], "red_check": False}
        nodes.file_refactors(ctx, state, "", findings)
        self.assertNotIn("kind", findings[0])
        self.assertNotIn("kind", nodes.review_schema(state)["properties"]["findings"]["items"]["properties"])


class RedCheckCountOfModifiedTests(ChangeBase):
    red_check = True
    extras = ("othertest",)

    def test_a_test_added_to_an_existing_file_is_judged_whatever_the_test_command(self):   # `--test-cmd` may name the whole suite: a skip for any named command would let an assert that passes without the code through
        def implement(ws, n):
            tf.write(ws, "app.py", APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
            tf.write(ws, "tests/test_other.py", EXTRAS["othertest"][1] + "\n    def test_bye(self):\n        from app import bye\n        self.assertEqual(bye('a'), 'bye a')\n")
            return {"done": True, "summary": "did it"}
        confirm = lambda ws, n: {"verdict": "ship", "summary": "good", "findings": [],
                                 "criteria_confirmed": [{"id": f"US-1.{i}", "evidence": "app.py:1 x"} for i in (1, 2)]}
        narrow = "python3 -m unittest discover -s tests -p test_app.py 2>&1"
        self.cfg["max_attempts_per_issue"] = 2
        self.change("add a farewell", "--test-cmd", narrow, script=self.script(implement=implement, review=confirm))
        self.assertEqual(self.state()["red_checks"]["001-add-a-farewell.md"], ["not_red", "not_red"])   # the narrowed command does not run the file: told, not skipped
        self.assertNotIn("red_skipped", self.state())

    def test_a_strengthened_test_under_a_whole_suite_test_command_is_not_red(self):
        def implement(ws, n):
            tf.write(ws, "app.py", APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
            tf.write(ws, "tests/test_app.py", APP_TEST + "        self.assertEqual(greet('b'), 'hello b')\n")   # no new test, and it passes at once
            return {"done": True, "summary": "did it"}
        self.cfg["max_attempts_per_issue"] = 2
        self.change("add a farewell", "--test-cmd", "python3 -m unittest discover -s tests -v 2>&1", script=self.script(implement=implement))
        self.assertEqual(self.state()["red_checks"]["001-add-a-farewell.md"], ["not_red", "not_red"])
        self.assertNotIn("red_skipped", self.state())


class RedCheckOfAStrengthenedTest(ChangeBase):
    red_check = True

    def test_an_assert_added_to_an_existing_test_that_passes_without_the_code_is_not_red_with_an_ordinary_command(self):
        def implement(ws, n):
            tf.write(ws, "app.py", APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
            tf.write(ws, "tests/test_app.py", APP_TEST + "        self.assertEqual(greet('b'), 'hello b')\n")   # one more assert in test_greet: no new test, and it passes at once
            return {"done": True, "summary": "did it"}
        self.cfg["max_attempts_per_issue"] = 2
        self.change("add a farewell", script=self.script(implement=implement))
        self.assertEqual(self.state()["red_checks"]["001-add-a-farewell.md"], ["not_red", "not_red"])
        self.assertNotIn("red_skipped", self.state())
        self.assertIn("pass without your implementation", [p for n, p in self.llm.prompts if n == "implement"][1])


class RedCheckOfARunPlannedEarlier(ChangeBase):
    red_check = True

    def test_a_run_whose_planner_was_not_told_about_kinds_is_not_checked_and_says_so(self):
        def code_only(ws, n):
            tf.write(ws, "app.py", APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
            return {"done": True, "summary": "no test"}
        confirm = lambda ws, n: {"verdict": "ship", "summary": "good", "findings": [],
                                 "criteria_confirmed": [{"id": f"US-1.{i}", "evidence": "app.py:1 x"} for i in (1, 2)]}
        with mock.patch.object(nodes, "note_red_told"):   # the state a run planned before the check existed has: no record that the planner was told
            self.assertEqual(self.change("add a farewell", script=self.script(implement=code_only, review=confirm)), 0, self.out + self.err)
        state = self.state()
        self.assertNotIn("red_checks", state)
        self.assertTrue(state["change"]["red_unapplied"])
        self.assertEqual(len([e for e in self.events() if e["kind"] == "red_check_unapplied"]), 1)
        self.assertNotIn("Test-first check", [p for n, p in self.llm.prompts if n == "implement"][0])
        for doc in ("docs/FACTORY-REPORT.md", ".factory/CHANGE-REVIEW.md"):
            self.assertIn("Test-first checks: did not apply: this change run was planned before", (self.cws() / doc).read_text())

    def test_red_check_on_needs_the_record_in_a_change_run_only(self):
        ctx = self.ctx(llm=self.llm)
        self.assertFalse(nodes.red_check_on(ctx, {"change": {}}))
        self.assertTrue(nodes.red_check_on(ctx, {"change": {"red_told": True}}))
        self.assertTrue(nodes.red_check_on(ctx, {"stack": "python"}))


class FrozenOrigin(ChangeBase):
    def test_a_change_run_stamps_what_the_project_had_with_the_base_origin_and_a_build_with_the_unknown_one(self):
        from types import SimpleNamespace
        self.assertEqual(self.change("add a farewell", "--pause-after", "plan_review"), 3)
        ws = self.cws()
        ctx = self.ctx(llm=self.llm)
        ctx.ws = ws
        parsed = SimpleNamespace(problem="", failed=[], passed={"tests/test_app.py::T::test_greet": 1})
        with mock.patch.object(nodes, "hybrid_run", return_value=("ok", 0, "")), mock.patch.object(nodes.gate_mod, "parse_ids", return_value=parsed):
            got = nodes.frozen_rebuild(ctx, self.state(), SimpleNamespace(ids=object()))
            self.assertEqual({v["from"] for v in got.values()}, {"base"})
            state = self.state()
            del state["change"]
            got = nodes.frozen_rebuild(ctx, state, SimpleNamespace(ids=object()))
            self.assertEqual({v["from"] for v in got.values()}, {"unknown"})


# ------------------------------------------------------------------------------------------------ the outcome of a change

class OutcomePure(unittest.TestCase):
    def state(self, **ch):
        return {"criteria": {"required": ["US-1.1", "US-1.2", "US-1.3"]},
                "change": {"kind_of_change": "feature", "green_at_base": [], "regression_ids": [], "has_tests": True, **ch}}

    def test_a_criterion_is_shown_by_a_scenario_of_its_own_that_passes_now_and_did_not_on_the_base(self):
        ho = {"passed_ids": ["US-1.1", "US-1.2-empty", "KEEP-1"], "failing": [{"id": "US-1.3", "title": "t"}]}
        self.assertEqual(change.undiscriminated(self.state(green_at_base=["US-1.2-empty"]), ho, True), ["US-1.2", "US-1.3"])
        self.assertEqual(change.undiscriminated(self.state(), ho, True), ["US-1.3"])

    def test_a_confirmation_stands_for_a_criterion_and_the_reason_names_ids_and_a_count(self):
        ho = {"passed_ids": ["US-1.1"], "failing": []}
        state = self.state(confirmed=["US-1.2"])
        self.assertEqual(change.undiscriminated(state, ho, True), ["US-1.3"])
        self.assertEqual(change.outcome_reasons(state, ho, True), ["1 change criteria have no hidden check that failed on the base and passes now: US-1.3"])

    def test_without_hidden_scenarios_only_a_confirmation_shows_a_criterion(self):
        state = self.state(confirmed=["US-1.1"])
        self.assertEqual(change.undiscriminated(state, {}, False), ["US-1.2", "US-1.3"])
        self.assertEqual(change.undiscriminated(self.state(confirmed=["US-1.1", "US-1.2", "US-1.3"]), {}, False), [])

    def test_the_criterion_the_gate_answers_is_not_asked_of_a_scenario(self):
        state = self.state(base_red=True, first_story=1)
        self.assertEqual(change.criterion_ids(state), ["US-1.2", "US-1.3"])

    def test_a_refactor_with_no_tests_and_no_regression_scenario_says_so(self):
        state = self.state(kind_of_change="refactor", has_tests=False)
        self.assertTrue(change.no_regression_suite(state, {"passed_ids": ["US-1.1"]}, True))
        self.assertFalse(change.no_regression_suite(state, {"passed_ids": ["KEEP-1"]}, True))
        self.assertFalse(change.no_regression_suite({**state, "change": {**state["change"], "regression_ids": ["REG1-x"]}}, {"passed_ids": ["REG1-x"]}, True))
        self.assertFalse(change.no_regression_suite(self.state(kind_of_change="refactor", has_tests=True), {}, False))
        self.assertFalse(change.no_regression_suite(self.state(has_tests=False), {}, False))
        self.assertTrue(change.no_regression_suite(state, {}, False))
        self.assertIn("the change keeps behaviour but nothing checked that it does", change.outcome_reasons(state, {}, False))

    def test_a_confirmation_counts_only_with_a_line_of_the_range_and_for_a_criterion_without_a_check(self):
        ho = {"passed_ids": ["US-1.1"], "failing": []}
        out = {"criteria_confirmed": [{"id": "US-1.2", "evidence": "app.py:3 returns it"}, {"id": "US-1.3", "evidence": "other.py:2"},
                                      {"id": "US-1.1", "evidence": "app.py:3"}, {"id": "US-9.9", "evidence": "app.py:3"}, {"id": "US-1.3"}, "x"]}
        got = change.confirmed_ids(self.state(), ho, out, {"app.py"}, {"app.py": 5, "other.py": 5})
        self.assertEqual(got, ["US-1.2"])   # 1.3: not a file of the range; 1.1: has a scenario of its own; 9.9: not a criterion
        self.assertEqual(change.confirmed_ids(self.state(), ho, {"criteria_confirmed": [{"id": "US-1.2", "evidence": "app.py:9"}]}, {"app.py"}, {"app.py": 5}), [])
        refactor = self.state(kind_of_change="refactor")
        self.assertEqual(change.confirmed_ids(refactor, ho, {"criteria_confirmed": [{"id": "US-1.1", "evidence": "app.py:3"}]}, {"app.py"}, {"app.py": 5}), ["US-1.1"])
        self.assertEqual(change.confirmed_ids(self.state(), ho, {"criteria_confirmed": "no"}, {"app.py"}, {}), [])

    def test_a_criterion_whose_only_scenarios_were_green_at_the_base_is_one_the_review_must_answer_for_and_may_confirm(self):
        # 2026-12-18: nothing else could show it (the scenarios pass on the project as it was), so it is a criterion with no scenario of its own
        ho = {"passed_ids": ["US-1.1", "US-1.1-a"], "failing": []}
        state = self.state(green_at_base=["US-1.1", "US-1.1-a"])
        out = {"criteria_confirmed": [{"id": "US-1.1", "evidence": "app.py:3"}]}
        self.assertEqual(change.confirmed_ids(state, ho, out, {"app.py"}, {"app.py": 5}), ["US-1.1"])
        self.assertIn("US-1.1", change.needs_confirmation(state, ho))
        self.assertEqual(change.confirmed_ids(state, ho, {"criteria_confirmed": [{"id": "US-1.1", "evidence": "other.py:3"}]}, {"app.py"}, {"app.py": 5}), [])
        mixed = self.state(green_at_base=["US-1.1-a"])   # one of its scenarios failed on the base and passes now: that is the check
        self.assertEqual(change.confirmed_ids(mixed, {"passed_ids": ["US-1.1-a", "US-1.1-b"], "failing": []}, out, {"app.py"}, {"app.py": 5}), [])
        self.assertNotIn("US-1.1", change.needs_confirmation(mixed, {"passed_ids": ["US-1.1-a", "US-1.1-b"], "failing": []}))

    def test_the_report_says_which_criteria_the_review_showed_and_why(self):
        state = self.state(green_at_base=["US-1.1"], confirmed=["US-1.1", "US-1.2"])
        text = "\n".join(change.confirmed_section(state))
        self.assertIn("## Criteria shown by the review's confirmation", text)
        self.assertIn("US-1.1", text.split("US-1.2")[0])
        self.assertIn("every check of it passes on the project as it was too", text)
        self.assertEqual(change.confirmed_section(self.state()), [])

    def test_the_sentence_says_whether_the_scenarios_were_switched_off_or_skipped_and_the_default_has_them_on(self):
        import tomllib
        self.assertIs(tomllib.loads((Path(__file__).resolve().parent.parent / "config.toml").read_text())["use_holdouts"], True)   # a change run reads the same setting as a build
        state = self.state()
        self.assertIn("(the hidden scenarios were skipped: none ran)", change.outcome_reasons(state, {}, False, True)[0])
        self.assertIn("(the hidden scenarios are switched off for this run)", change.outcome_reasons(state, {}, False, False)[0])
        self.assertNotIn("hidden scenarios were", change.outcome_reasons(state, {"passed_ids": []}, True, True)[0])

    def test_the_codes_are_known_to_the_bench(self):
        from factory import bench
        reasons = ["2 change criteria have no hidden check that failed on the base and passes now: US-1.1, US-1.2",
                   "the change keeps behaviour but nothing checked that it does"]
        self.assertEqual(bench.partial_codes({"partial_reasons": reasons}), ["undiscriminated", "no_regression_suite"])

    def test_a_build_has_no_such_reason_and_its_review_schema_is_as_it_was(self):
        self.assertIs(nodes.review_schema({}), nodes.REVIEW)
        self.assertNotIn("criteria_confirmed", nodes.review_schema({"stack": "python"})["properties"])
        self.assertIn("criteria_confirmed", nodes.review_schema({"change": {"kind": "B"}})["properties"])


class OutcomeRun(ChangeBase):
    def implement(self, ws, n):
        tf.write(ws, "app.py", APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
        tf.add_test(ws, "bye")
        return {"done": True, "summary": "did it"}

    def change(self, request, *argv, script=None):
        return super().change(request, *argv, script=script or self.script(implement=self.implement, review=self.review))

    def review(self, ws, n):
        return {"verdict": "ship", "summary": "good", "findings": []}

    def reasons(self):
        return self.state().get("partial_reasons") or []

    def test_without_hidden_scenarios_the_criteria_are_undiscriminated_unless_the_review_confirms_them(self):
        self.assertIn(self.change("add a farewell"), (0, 2), self.out + self.err)
        self.assertEqual([r for r in self.reasons() if "change criteria" in r], ["2 change criteria have no hidden check that failed on the base and passes now: US-1.1, US-1.2 (the hidden scenarios are switched off for this run)"])
        self.assertEqual(self.state()["outcome"], "partial")
        self.assertIn("criteria_confirmed", dict(self.llm.prompts)["review"])
        self.assertTargetUntouched()

    def test_the_review_confirms_criteria_with_a_line_of_the_change_and_a_made_up_line_does_not_count(self):
        def review(ws, n):
            return {"verdict": "ship", "summary": "good", "findings": [],
                    "criteria_confirmed": [{"id": "US-1.1", "evidence": "app.py:1 defines bye"}, {"id": "US-1.2", "evidence": "app.py:900"}]}
        self.assertIn(self.change("add a farewell", script=self.script(review=review, implement=self.implement)), (0, 2), self.out + self.err)
        self.assertEqual(self.state()["change"]["confirmed"], ["US-1.1"])
        self.assertEqual([r for r in self.reasons() if "change criteria" in r], ["1 change criteria have no hidden check that failed on the base and passes now: US-1.2 (the hidden scenarios are switched off for this run)"])

    def test_scenarios_that_failed_on_the_base_and_pass_now_show_the_criteria(self):
        self.cfg["use_holdouts"] = True
        second = scenario("US-1.2", "python3 -c \"from app import bye; print(bye('b'))\"", {"exit_code": 0, "stdout_contains": ["bye b"]})
        self.assertIn(self.change("add a farewell", script=self.script(holdout=writer(NEW_BYE, second), implement=self.implement, review=self.review)), (0, 2), self.out + self.err)
        self.assertEqual([r for r in self.reasons() if "change criteria" in r], [])
        self.assertEqual(self.state()["holdout"]["passed_ids"], ["US-1.1", "US-1.2"])
        self.assertNotIn(MARK, json.dumps(self.state()))


class ReviewAnswersPure(unittest.TestCase):
    """The list and the check of the answer of the review of a change run is asked, by id, for every criterion that no hidden check of its own shows (and every one of a refactoring), and a
    round that would end the review while one has neither a valid confirmation nor a finding that names it goes back to the session (the node's own retry)."""

    def state(self, **ch):
        return {"criteria": {"required": ["US-1.1", "US-1.2", "US-1.3"]},
                "change": {"kind_of_change": "feature", "green_at_base": [], "regression_ids": [], "has_tests": True, **ch}}

    def test_the_list_is_the_criteria_with_no_scenario_of_their_own_and_all_of_a_refactoring(self):
        ho = {"passed_ids": ["US-1.1"], "failing": []}
        self.assertEqual(change.needs_confirmation(self.state(), ho), ["US-1.2", "US-1.3"])
        self.assertEqual(change.needs_confirmation(self.state(kind_of_change="refactor"), ho), ["US-1.1", "US-1.2", "US-1.3"])
        self.assertEqual(change.needs_confirmation(self.state(), {}), ["US-1.1", "US-1.2", "US-1.3"])

    def test_what_is_left_is_what_is_neither_confirmed_nor_named_by_a_finding_and_a_serious_finding_ends_the_question(self):
        state = self.state()
        state["change"]["confirmed"] = ["US-1.2"]
        state["holdout"] = {"passed_ids": ["US-1.1"], "failing": []}
        self.assertEqual(change.unanswered(state, {"findings": []}), ["US-1.3"])
        named = {"severity": "minor", "title": "US-1.3 is not met", "detail": "d", "evidence": "app.py:1"}
        self.assertEqual(change.unanswered(state, {"findings": [named]}), [])
        self.assertEqual(change.unanswered(state, {"findings": [{**named, "title": "US-1.30 is not met", "detail": "d"}]}), ["US-1.3"])   # another id
        self.assertEqual(change.unanswered(state, {"findings": [{"severity": "major", "title": "t", "detail": "d", "evidence": "e"}]}), [])   # not a finished answer anyway

    def test_the_appendix_lists_the_ids_to_answer_for(self):
        state = self.state()
        state["holdout"] = {"passed_ids": ["US-1.1"], "failing": []}
        text = change.appendix(state, "review")
        self.assertIn("answer for each of these", text)
        self.assertIn("US-1.2, US-1.3", text)
        self.assertNotIn("US-1.1,", text.split("answer for each of these")[1].split("\n")[0])



class ReviewAnswersForEveryCriterion(ChangeBase):
    """Whole runs: a round that would end the review with a criterion unanswered goes back to the session."""
    implement = OutcomeRun.implement
    reasons = OutcomeRun.reasons

    def review(self, ws, n):
        return {"verdict": "ship", "summary": "good", "findings": []}

    def test_an_empty_answer_goes_back_to_the_session_with_the_ids_and_the_second_answer_counts(self):
        def review(ws, n):
            if n == 1:
                return {"verdict": "ship", "summary": "good", "findings": []}
            return {"verdict": "ship", "summary": "good", "findings": [],
                    "criteria_confirmed": [{"id": "US-1.1", "evidence": "app.py:1 defines bye"}, {"id": "US-1.2", "evidence": "app.py:2 returns it"}]}
        self.assertEqual(self.change("add a farewell", script=self.script(review=review, implement=self.implement)), 0, self.out + self.err)
        self.assertEqual(self.llm.calls.count("review"), 2)
        again = [p for n, p in self.llm.prompts if n == "review"][1]
        self.assertIn("US-1.1, US-1.2", again)
        self.assertEqual(self.state()["change"]["confirmed"], ["US-1.1", "US-1.2"])
        self.assertEqual([r for r in self.reasons() if "change criteria" in r], [])

    def first_answer(self):
        return {"verdict": "ship", "summary": "good", "findings": [{"severity": "minor", "title": "FIRST-ANSWER-NOTE the help text is terse", "detail": "d", "evidence": "app.py:1"}]}

    def test_the_second_ask_says_plainly_that_the_first_answer_was_not_accepted_why_and_that_a_complete_new_answer_is_required(self):
        def review(ws, n):
            return self.first_answer() if n == 1 else {"verdict": "ship", "summary": "good", "findings": [],
                                                       "criteria_confirmed": [{"id": "US-1.1", "evidence": "app.py:1 x"}, {"id": "US-1.2", "evidence": "app.py:2 x"}]}
        self.change("add a farewell", script=self.script(review=review, implement=self.implement))
        again = " ".join([p for n, p in self.llm.prompts if n == "review"][1].split())
        self.assertIn("was not accepted", again)
        self.assertIn("US-1.1, US-1.2", again)
        self.assertIn("complete new answer", again)
        self.assertIn("every field again", again)
        first = " ".join([p for n, p in self.llm.prompts if n == "review"][0].split())
        self.assertNotIn("was not accepted", first)

    def test_a_second_ask_that_the_session_refuses_costs_one_attempt_and_the_first_answer_is_used(self):
        from factory.llm import LLMResult
        def review(ws, n):
            if n == 1:
                return self.first_answer()
            return LLMResult(ok=False, error="no structured output (success; hit budget or turn limit?): I am not calling StructuredOutput again", cost_usd=0.01, ran=True)
        self.assertIn(self.change("add a farewell", script=self.script(review=review, implement=self.implement)), (0, 2), self.out + self.err)
        self.assertEqual(self.llm.calls.count("review"), 2)
        state = self.state()
        self.assertNotEqual(state["node"], FAILED, state.get("failure"))
        self.assertIn("FIRST-ANSWER-NOTE", (self.cws() / "docs/review-1.md").read_text())          # the first answer's findings are not lost
        self.assertTrue([r for r in self.reasons() if "change criteria" in r])                      # the ids stay unanswered, as the rule says after the retries
        self.assertNotIn("review_held", state)

    def test_a_round_that_files_findings_is_not_held_up(self):
        def review(ws, n):
            if n == 1:
                return {"verdict": "fix", "summary": "bad", "findings": [{"severity": "major", "title": "bye is wrong", "detail": "d", "evidence": "app.py:3 x", "done_when": "d"}]}
            return {"verdict": "ship", "summary": "good", "findings": [], "criteria_confirmed": [{"id": "US-1.1", "evidence": "app.py:1 x"}, {"id": "US-1.2", "evidence": "app.py:2 x"}]}
        self.change("add a farewell", script=self.script(review=review, implement=self.implement))
        self.assertEqual(self.llm.calls.count("review"), 2)    # round 1 was not asked again, round 2 was the next round

    def test_when_the_retries_are_used_up_the_run_goes_on_as_it_did_and_the_reason_stands(self):
        self.cfg["max_node_retries"] = 1
        self.assertIn(self.change("add a farewell", script=self.script(review=self.review, implement=self.implement)), (0, 2), self.out + self.err)
        self.assertEqual(self.llm.calls.count("review"), 2)
        self.assertEqual(self.state()["outcome"], "partial")
        self.assertTrue([r for r in self.reasons() if "change criteria" in r])


class ScenarioIds(ChangeBase):
    """The id form of a change run's scenarios: a criterion's, a criterion's and a suffix, KEEP-<n>; nothing else, and a letter is read as a suffix."""

    def test_the_form_is_a_criterion_a_criterion_and_a_suffix_a_letter_or_a_keep(self):
        crit = ["US-1.2", "US-1.10"]
        data = lambda *ids: {"scenarios": [{"id": i} for i in ids]}
        self.assertEqual(change.id_problem(data("US-1.2", "US-1.2-a", "US-1.2_b", "US-1.10b", "US-1.2a", "KEEP-1", "KEEP-12"), crit), "")
        why = change.id_problem(data("S-7", "US-1.2", "US-1.3", "US-1.2ab"), crit)
        self.assertIn("S-7, US-1.3, US-1.2ab", why)
        self.assertIn("`US-1.2-a`", why)
        self.assertEqual(change.id_problem(data("anything"), []), "")

    def test_a_letter_after_a_criterion_checks_it_and_what_matched_before_still_does(self):
        self.assertTrue(nodes.scenario_checks("US-1.2a", "US-1.2"))
        self.assertTrue(nodes.scenario_checks("US-1.10b", "US-1.10"))
        self.assertFalse(nodes.scenario_checks("US-1.10b", "US-1.1"))
        self.assertFalse(nodes.scenario_checks("US-1.1", "US-1.2"))
        self.assertFalse(nodes.scenario_checks("US-1.2ab", "US-1.2"))
        self.assertTrue(nodes.scenario_checks("US-1.2-x", "US-1.2"))
        self.assertTrue(nodes.scenario_checks("US-1.2", "US-1.2"))

    def test_a_writer_that_names_a_scenario_wrongly_is_asked_again_and_the_message_names_the_id(self):
        self.cfg["use_holdouts"] = True
        odd = scenario("CHECK-9", "false", {"exit_code": 0})
        tries = []

        def holdout(ws, n):
            tries.append(n)
            return writer(NEW_BYE, odd if len(tries) == 1 else ALREADY)(ws, n)
        self.change("add a farewell", script=self.script(holdout=holdout))
        self.assertEqual(self.llm.calls.count("holdout"), 3)   # the refused writing, the valid one, and the second look at US-1.2 (it passes on the base)
        self.assertEqual([sc["id"] for sc in holdout_load(self)["scenarios"]], ["US-1.1", "US-1.2"])

    def test_a_scenario_that_starts_like_a_criterion_is_never_dropped_as_existing_behaviour(self):
        self.cfg["use_holdouts"] = True
        stray = scenario("US-9.9", "false", {"exit_code": 0})   # no such criterion (the writer's check is wrong): it stays, it is not "existing behaviour"
        ctx_data = {"scenarios": [NEW_BYE, stray]}
        self.change("add a farewell", script=self.script(holdout=writer(NEW_BYE)))
        ctx = self.ctx(llm=tf.FakeLLM(self.script()))
        ctx.ws = self.cws()
        state = self.state()
        out = change.discriminate(ctx, state, ctx_data, {"US-1.1", "US-9.9"}, [])
        self.assertIn("US-9.9", [sc["id"] for sc in out["scenarios"]])
        self.assertNotIn("US-9.9", state["change"]["dropped_at_base"])


def holdout_load(case):
    return holdout.load(holdout.store_for(case.cfg, case.cws()))


class DirtyTarget(ChangeBase):
    def test_a_target_with_uncommitted_work_is_told_once_at_the_start_and_in_the_report(self):
        tf.write(self.target, "app.py", APP + "\n# unfinished\n")
        tf.write(self.target, "scratch.txt", "x\n")
        self.assertEqual(self.change("add a farewell", "--pause-after", "plan_review"), 3)
        note = "2 path(s) of"
        self.assertEqual(self.out.count("note: " + note), 1, self.out)
        self.assertIn("not from the uncommitted work", self.out)
        self.assertEqual(self.state()["change"]["dirty"], 2)
        self.assertIn("unfinished", sh(self.target, "diff", "--stat") + (self.target / "app.py").read_text())   # the owner's work is as it was
        self.assertNotIn("unfinished", sh(self.cws(), "show", "HEAD:app.py"))
        self.assertIn(note, "\n".join(change.report_lines(self.state(), self.cws(), "t", 1, "refs/heads/factory/farewell")))

    def test_a_clean_target_says_nothing(self):
        self.change("add a farewell", "--pause-after", "plan_review")
        self.assertNotIn("uncommitted", self.out)
        self.assertEqual(change.dirty_notice(self.state()), "")

    def test_the_operators_git_variables_never_reach_the_git_calls_that_read_the_owners_repository(self):
        with mock.patch.dict(os.environ, {"GIT_DIR": "/nowhere", "GIT_SSH_COMMAND": "evil", "GIT_EXTERNAL_DIFF": "x"}):
            env = change._env()
        self.assertFalse([k for k in env if k in ("GIT_DIR", "GIT_SSH_COMMAND", "GIT_EXTERNAL_DIFF")])
        self.assertEqual(env["GIT_CONFIG_GLOBAL"], "/dev/null")


class RunCommand(unittest.TestCase):
    def test_a_run_command_is_a_plain_prefix_and_nothing_that_runs_other_commands(self):
        for ok in ("python3 -m notes", "go run ./cmd/kv", "node cli.js", "./bin/app", "cargo run --quiet --bin kv"):
            self.assertEqual(change.run_cmd_problem(ok), "", ok)
        for bad in ("", "python3", "python3 -c x", "python3 -m", "sh -c x", "bash x", "env X=1 app", "app; rm -rf x", "app | cat", "app && b", "app $HOME", "app `x`",
                    "app *", "app > f", "app 'a'", "a b c d e f g", "-x", None, 3, "find . -delete", "git push"):
            self.assertNotEqual(change.run_cmd_problem(bad), "", bad)

    def test_a_path_a_version_or_a_wrapper_does_not_get_a_shell_or_an_interpreter_past_the_rule(self):
        for bad in ("/bin/sh -c", "/usr/bin/env python3 -c", "python3.12 -c", "perl5.36 -e", "/usr/bin/python3.12 -c", "busybox sh", "/lib64/ld-linux-x86-64.so.2 /bin/sh", "uv run sh", "xvfb-run sh", "npx x", "nodejs -e x",
                    "python3 -m timeit", "python3 -m http.server", "uvx x",
                    "/usr/bin/nice sh", "timeout 5 app", "stdbuf -o0 app", "setsid app", "nohup app", "doas app", "LD_PRELOAD=./x.so ./app", "FOO=1 ./app",
                    "/usr/bin/awk x", "gawk x", "python3.12", "/usr/bin/python3 -c x", ".venv/bin/python -c x", "ruby3.2 -e x", "ionice app", "strace app"):
            self.assertNotEqual(change.run_cmd_problem(bad), "", bad)
            self.assertEqual(change.run_entries(bad), [], bad)

    def test_legitimate_commands_with_paths_and_versions_still_pass(self):
        for ok in ("./.bin/app", "python3 -m pkg", ".venv/bin/python -m pkg", "/usr/bin/python3.12 -m pkg", "python3.12 app.py", "./gradlew run", "java -jar build/app.jar",
                   "node5 cli.js", "build/bin/app --flag=1", "nodejs app.js", "uv run python -m pkg", "uv run app"):
            self.assertEqual(change.run_cmd_problem(ok), "", ok)

    def test_a_program_inside_the_workspace_is_the_projects_own_whatever_its_name(self):
        for ok in ("./bin/time", "./.bin/watch", "./target/release/find", "./parallel", "./bin/sed", "build/install/script/bin/script", "./bin/bash x"):
            self.assertEqual(change.run_cmd_problem(ok), "", ok)

    def test_the_rule_says_it_is_not_the_boundary(self):
        self.assertIn("not a security boundary", Path(change.__file__).read_text())
        self.assertIn("not a security boundary", (Path(change.__file__).parent.parent / "docs" / "sandbox.md").read_text())

    def test_the_entries_are_the_prefix_alone_and_with_arguments(self):
        self.assertEqual(change.run_entries("python3 -m notes"), ["Bash(python3 -m notes)", "Bash(python3 -m notes *)"])
        self.assertEqual(change.run_entries("sh -c x"), [])

    def test_the_contracts_run_command_reaches_the_sessions_that_write_code_and_review(self):
        contract = {"test_cmd": "make test", "run_cmd": "python3 -m notes"}
        extra = change.bash_extra_of(contract)
        self.assertIn("Bash(python3 -m notes *)", extra)
        state = {"change": {"bash_extra": extra, "run_cmd": "python3 -m notes"}}
        self.assertIn("Bash(python3 -m notes *)", nodes.review_bash(None, change.bash_extra(state)))
        self.assertIn("Bash(python3 -m notes *)", nodes.code_bash(None, change.bash_extra(state)))
        self.assertIn("`python3 -m notes ...`", change.appendix({**state, "baseline": "x"}, "review"))
        self.assertIn("`python3 -m notes ...`", change.appendix(state, "implement"))
        self.assertNotIn("run the project's program yourself", change.appendix({"change": {"bash_extra": []}}, "implement"))
        bad = {"change": {"bash_extra": ["Bash(sh -c x *)", "Bash(rm -rf *)"], "run_cmd": "sh -c x"}}
        self.assertEqual(change.bash_extra(bad), ())


class StackedBaseline(ChangeBase):
    """A change to a project the factory built WITH A STACK (a stack kept by its old run): the baseline is judged by the product's own contract, which
    says the stack, and no session ever writes another."""

    def script(self, **over):
        return super().script(**{"prd": prd_writer(change_prd(first=3)), **over})

    def cfg_ws(self, slug: str) -> Path:
        return Path(self.cfg["builds_dir"]) / slug

    def setUp(self):
        ChangeOfAProduct.setUp(self)
        self.stacks_dir = self.root / "stacks"
        self.setup_log = self.root / "setup.log"
        tf.make_stack(self.stacks_dir, stages=tf.demo_stages(None), top={"setup_cmd": f"echo set-up >> {self.setup_log}"})
        self.cfg["stacks_dir"] = str(self.stacks_dir)
        self.cfg["quality"] = {**self.cfg.get("quality", {}), "stacks": ["demo"], "require_stack": False}
        stack = tf.stacks.load(self.stacks_dir, "demo")
        contract = {"stack": "demo", "test_cmd": stack.test_stage.cmd, "run_cmd": "true", "setup_cmd": stack.setup_cmd,
                    "install_cmd": stack.setup_cmd}
        tf.write(self.target, ".factory/contract.json", json.dumps(contract, indent=2) + "\n")
        sh(self.target, "add", "-A")
        sh(self.target, "commit", "-q", "-m", "the stack's contract")
        run = sandbox.run_dir(self.cfg, self.target) / "state.json"
        old = json.loads(run.read_text())
        old.update(stack="demo", stack_def=tf.stacks.snapshot(stack), stack_files={f.path: gitops.blob_id(self.target, f.data) for f in stack.files})
        run.write_text(json.dumps(old))
        self.before = self.snapshot(self.target)
        self.llm = tf.FakeLLM(self.script())

    def test_a_green_stack_baseline_is_judged_without_a_session_and_keeps_the_stacks_contract(self):
        self.assertEqual(self.change("add a farewell", "--pause-after", "plan_review"), 3, self.out + self.err)
        self.assertEqual(self.llm.calls[:1], ["prd"])   # no survey session
        ch = self.state()["change"]
        self.assertEqual((ch["kind"], self.state()["stack"]), ("A", "demo"))
        self.assertEqual(json.loads(sh(self.cws(), "show", "HEAD:.factory/contract.json"))["stack"], "demo")
        self.assertGreater(ch["base_tests"], 0)
        self.assertIn("set-up", self.setup_log.read_text())   # the stack's own set-up ran before the baseline was judged, in a clone that had none of its output
        self.assertTargetUntouched()

    def test_a_whole_run_on_a_stack_ends_complete_and_the_record_numbers_follow_the_old_prd(self):
        def implement(ws, n):
            tf.write(ws, "app.py", APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
            tf.add_test(ws, "bye", "import sys; sys.path.insert(0, '.'); from app import bye; self.assertEqual(bye('a'), 'bye a')")
            return {"done": True, "summary": "did it"}
        hidden = (scenario("US-3.1", f"python3 -c \"from app import bye; print(bye('a'), '{MARK}')\"", {"exit_code": 0, "stdout_contains": ["bye a"]}),
                  scenario("US-3.2", "python3 -c \"from app import bye; print(bye('b'))\"", {"exit_code": 0, "stdout_contains": ["bye b"]}))
        script = self.script(implement=implement, holdout=writer(*hidden), review=lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []})
        self.cfg["use_holdouts"] = True
        self.assertEqual(self.change("add a farewell", script=script), 0, self.out + self.err)
        state = self.state()
        self.assertEqual(state["node"], "END", state.get("failure"))
        self.assertEqual(state["change"]["first_story"], 3)
        self.assertTrue(state["change"].get("delivered") or state["change"].get("dest_ref"), state["change"])
        branch = sh(self.target, "for-each-ref", "--format=%(refname:short)", "refs/heads/factory/").split()[0]
        files = sh(self.target, "ls-tree", "-r", "--name-only", branch).split()
        self.assertIn("docs/changes/farewell/CHANGE.md", files)
        self.assertIn("docs/changes/farewell/PRD.md", files)
        self.assertEqual(json.loads(sh(self.target, "show", f"{branch}:.factory/contract.json"))["stack"], "demo")
        self.assertEqual(state["change"]["holdouts"], True)
        self.assertTargetUntouched()

    def test_a_red_stack_baseline_says_the_gates_reason_and_stops_with_no_session(self):
        tf.write(self.target, "LINT_FAIL", "x")
        sh(self.target, "add", "-A")
        sh(self.target, "commit", "-q", "-m", "red")
        self.before = self.snapshot(self.target)
        self.assertEqual(self.change("add a farewell"), 1, self.out + self.err)
        self.assertEqual(self.llm.calls, [])
        failure = self.state()["failure"]
        self.assertIn("the project's own tests are red", failure)
        self.assertIn("stage lint failed", failure)
        self.assertIn("--red-baseline", failure)
        self.assertEqual(self.state().get("retries", {}).get("survey", 0), 0)
        self.assertTargetUntouched()

    def test_a_red_stack_baseline_goes_on_with_red_baseline_when_the_tests_ran_and_failed(self):
        tf.write(self.target, "tests/test_broken.py", "import unittest\n\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.fail('no')\n")
        sh(self.target, "add", "-A")
        sh(self.target, "commit", "-q", "-m", "red tests")
        self.before = self.snapshot(self.target)
        red_prd = "Kind: fix\nChanges: none\n\n# PRD\n\n- US-3.1: the project's test command exits 0 with at least 4 tests\n- US-3.2: the greeting is polite\n"
        self.llm = tf.FakeLLM(self.script(prd=prd_writer(red_prd)))
        self.assertEqual(self.change("add a farewell", "--red-baseline", "--pause-after", "plan_review"), 3, self.out + self.err)
        self.assertTrue(self.state()["change"]["base_red"])
        self.assertEqual(self.llm.calls[:1], ["prd"])

    def test_a_red_baseline_that_is_not_the_tests_is_still_refused_with_red_baseline(self):
        tf.write(self.target, "LINT_FAIL", "x")
        sh(self.target, "add", "-A")
        sh(self.target, "commit", "-q", "-m", "red")
        self.before = self.snapshot(self.target)
        self.assertEqual(self.change("add a farewell", "--red-baseline"), 1, self.out + self.err)
        self.assertEqual(self.llm.calls, [])


class StackedLiteBaseline(ChangeBase):
    """A project the factory built with a stack whose old run state is not on this machine (cloned elsewhere, renamed, the state directory cleaned):
    the tree says the stack (its contract), and the run goes on as for a project whose state is there."""

    def script(self, **over):
        return super().script(**{"prd": prd_writer(change_prd(first=3)), **over})

    cfg_ws = StackedBaseline.cfg_ws

    def setUp(self):
        StackedBaseline.setUp(self)
        (sandbox.run_dir(self.cfg, self.target) / "state.json").unlink()
        self.before = self.snapshot(self.target)
        self.llm = tf.FakeLLM(self.script())

    def test_the_stack_is_taken_from_the_contract_and_a_green_baseline_is_judged_with_no_session(self):
        self.assertEqual(self.change("add a farewell", "--pause-after", "plan_review"), 3, self.out + self.err)
        state = self.state()
        self.assertEqual((state["change"]["kind"], state["stack"]), ("A-lite", "demo"))
        self.assertEqual(self.llm.calls[:1], ["prd"])
        self.assertEqual(set(state["stack_files"]), set(tf.stacks.from_snapshot(state["stack_def"], "demo").file_paths))
        self.assertEqual(state["change"]["first_story"], 3)
        self.assertGreater(state["change"]["base_tests"], 0)
        self.assertIn("set-up", self.setup_log.read_text())
        self.assertTargetUntouched()

    def test_a_whole_run_ends_complete(self):
        StackedBaseline.test_a_whole_run_on_a_stack_ends_complete_and_the_record_numbers_follow_the_old_prd(self)

    def test_a_red_baseline_says_the_gates_reason_and_stops_with_no_session(self):
        tf.write(self.target, "LINT_FAIL", "x")
        sh(self.target, "add", "-A")
        sh(self.target, "commit", "-q", "-m", "red")
        self.before = self.snapshot(self.target)
        self.assertEqual(self.change("add a farewell"), 1, self.out + self.err)
        self.assertEqual(self.llm.calls, [])
        self.assertIn("stage lint failed", self.state()["failure"])
        self.assertTargetUntouched()

    def test_a_stack_this_installation_does_not_enable_is_refused_at_intake_in_one_sentence(self):
        self.cfg["quality"] = {**self.cfg["quality"], "stacks": []}
        code = self.change("add a farewell")
        self.assertNotIn(code, (0, None))
        said = str(code) + self.out + self.err
        self.assertIn("'demo'", said)
        self.assertIn("[quality] stacks", said)
        self.assertEqual(self.llm.calls, [])
        self.assertFalse(self.cws().exists())
        self.assertTargetUntouched()


def second_look(first, answers):
    """The hidden-scenario writer: the first call writes `first` (scenarios), the second (asked about criteria that already pass) writes `answers`
    (a dict) to `.factory/holdout/answers.json`, or nothing when `answers` is None."""
    tries = []

    def holdout(ws, n):
        tries.append(n)
        if len(tries) == 1:
            return writer(*first)(ws, n)
        if answers is not None:
            tf.write(ws, ".factory/holdout/answers.json", json.dumps(answers))
        return {"summary": "answered"}
    return holdout


class AlreadyTrue(ChangeBase):
    """A criterion all of whose scenarios pass on the project as it was is asked about once more: it is behaviour the project has (kept), or its
    scenario is rewritten to fail today; no answer leaves it as it is."""

    def setUp(self):
        super().setUp()
        self.cfg["use_holdouts"] = True

    def store(self):
        return holdout.load(holdout.store_for(self.cfg, self.cws()))

    def implement(self, ws, n):
        tf.write(ws, "app.py", APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
        tf.add_test(ws, "bye")
        return {"done": True, "summary": "did it"}

    def run_it(self, answers, *first, slug="farewell", **over):
        script = self.script(**{"holdout": second_look(first, answers), "implement": self.implement,
                                "review": lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []}, **over})
        self.change("add a farewell", "--slug", slug, script=script)
        return self.state()

    def test_a_criterion_whose_scenarios_all_pass_today_is_asked_about_once_with_ids_only(self):
        self.run_it({"answers": [{"id": "US-1.2", "already_true": True}]}, NEW_BYE, ALREADY)
        self.assertEqual(self.llm.calls.count("holdout"), 2)
        second = [p for n, p in self.llm.prompts if n == "holdout"][1]
        self.assertIn("US-1.2", second)
        self.assertNotIn("US-1.1", second)
        self.assertNotIn(MARK, second)
        self.assertNotIn("print('x')", second)

    def test_a_refactoring_is_not_asked_its_criteria_are_kept_behaviour_by_definition(self):
        refactor = change_prd(kind="refactor")
        self.run_it({"answers": [{"id": "US-1.2", "already_true": True}]}, NEW_BYE, ALREADY, prd=prd_writer(refactor))
        self.assertEqual(self.llm.calls.count("holdout"), 1)
        self.assertEqual(self.state()["change"].get("already_true", []), [])

    def test_the_second_look_says_where_the_files_are_where_to_write_and_gives_the_hint_for_a_rewrite(self):
        self.run_it(None, NEW_BYE, ALREADY)
        second = [p for n, p in self.llm.prompts if n == "holdout"][1]
        for word in ("`docs/PRD.md`", "`docs/SURVEY.md`", "`docs/IDEA.md`", "`.factory/contract.json`", ".factory/holdout/answers.json", "current directory",
                     "for the wrong reason", "unknown command"):
            self.assertIn(word, second)

    def test_the_second_look_counts_what_came_of_each_answer(self):
        still = scenario("US-1.2", "python3 -c \"print('y')\"", {"exit_code": 0, "stdout_contains": ["y"]})
        self.run_it({"answers": [{"id": "US-1.2", "scenarios": [still]}]}, NEW_BYE, ALREADY)
        self.assertEqual(self.state()["change"]["second_look"], {"asked": 1, "already_true": 0, "rewritten": 0, "still_passed": 1, "unusable": 0, "unanswered": 0})
        self.run_it(None, NEW_BYE, ALREADY, slug="again")
        self.assertEqual(self.state("again")["change"]["second_look"]["unusable"], 1)

    def test_a_criterion_the_second_look_left_alone_is_shown_by_the_reviews_confirmation(self):
        def review(ws, n):
            return {"verdict": "ship", "summary": "good", "findings": [], "criteria_confirmed": [{"id": "US-1.2", "evidence": "app.py:5 bye"}]}
        state = self.run_it(None, NEW_BYE, ALREADY, review=review)
        self.assertEqual(state["change"]["confirmed"], ["US-1.2"])
        self.assertEqual([r for r in state.get("partial_reasons") or [] if "no hidden check" in r], [])
        self.assertIn("## Criteria shown by the review's confirmation", (self.cws() / "docs" / "FACTORY-REPORT.md").read_text())

    def test_no_second_question_when_every_criterion_fails_on_the_base(self):
        self.run_it(None, NEW_BYE, scenario("US-1.2", "python3 -c \"from app import nothing\"", {"exit_code": 0}))
        self.assertEqual(self.llm.calls.count("holdout"), 1)

    def test_already_true_is_recorded_by_id_kept_and_not_undiscriminated(self):
        state = self.run_it({"answers": [{"id": "US-1.2", "already_true": True}]}, NEW_BYE, ALREADY)
        ch = state["change"]
        self.assertEqual(ch["already_true"], ["US-1.2"])
        self.assertEqual(nodes.scenario_kind(state, "US-1.2"), "kept")
        self.assertEqual(nodes.scenario_kind(state, "US-1.1"), "change")
        self.assertNotIn("US-1.2", " ".join(r for r in state.get("partial_reasons") or [] if "no hidden check" in r))
        self.assertEqual([sc["id"] for sc in self.store()["scenarios"]], ["US-1.1", "US-1.2"])   # its scenario stays and must pass on the clean tree

    def test_the_report_lists_the_criteria_that_were_already_true_under_a_plain_heading(self):
        self.run_it({"answers": [{"id": "US-1.2", "already_true": True}]}, NEW_BYE, ALREADY)
        report = (self.cws() / "docs" / "FACTORY-REPORT.md").read_text()
        self.assertIn("## Criteria that were already true before the change", report)
        self.assertIn("- US-1.2", report.split("## Criteria that were already true before the change")[1].split("\n## ")[0])

    def test_a_rewrite_that_fails_today_replaces_the_scenario_and_is_judged_like_any_other(self):
        rewrite = scenario("US-1.2", "python3 -c \"from app import bye; print(bye('b'))\"", {"exit_code": 0, "stdout_contains": ["bye b"]})
        state = self.run_it({"answers": [{"id": "US-1.2", "scenarios": [rewrite]}]}, NEW_BYE, ALREADY)
        ch = state["change"]
        self.assertEqual(ch.get("already_true", []), [])
        self.assertNotIn("US-1.2", ch["green_at_base"])
        self.assertIn("bye('b')", json.dumps(self.store()))
        self.assertNotIn("print('x')", json.dumps(self.store()))

    def test_a_rewrite_that_still_passes_or_no_answer_leaves_the_criterion_as_it_is(self):
        still = scenario("US-1.2", "python3 -c \"print('y')\"", {"exit_code": 0, "stdout_contains": ["y"]})
        for i, answers in enumerate(({"answers": [{"id": "US-1.2", "scenarios": [still]}]}, None, {"answers": "junk"}, {"answers": [{"id": "US-9.9", "already_true": True}]})):
            with self.subTest(answers=answers):
                state = self.run_it(answers, NEW_BYE, ALREADY, slug=f"farewell{i}")
                self.assertEqual(state["change"].get("already_true", []), [])
                self.assertIn("US-1.2", state["change"]["green_at_base"])
                self.assertTrue(any("no hidden check" in r and "US-1.2" in r for r in state.get("partial_reasons") or []), state.get("partial_reasons"))

    def test_when_more_than_half_of_the_criteria_were_already_true_the_run_says_so_as_a_partial_reason(self):
        both = {"answers": [{"id": "US-1.1", "already_true": True}, {"id": "US-1.2", "already_true": True}]}
        a1 = scenario("US-1.1", "python3 -c \"print('x')\"", {"exit_code": 0, "stdout_contains": ["x"]})
        state = self.run_it(both, a1, ALREADY)
        self.assertEqual(state["outcome"], "partial")
        self.assertIn("most of what the request asks was already true of the project", " ".join(state["partial_reasons"]))


class RunStatus(ChangeBase):
    """The run command hands the program's own exit status through: wrappers that do not are refused at the survey, and a program built in `setup_cmd`
    is built again for every tree the scenarios run on."""

    def test_the_wrappers_that_swallow_the_status_are_named_and_the_plain_commands_are_not(self):
        for bad in ("go run ./cmd/kv", "go run -mod=vendor ./cmd/kv", "./gradlew -q run", "gradle :app:run", "mvn -q exec:java", "make run", "npm start", "npm run cli"):
            with self.subTest(bad=bad):
                why = change.run_status_problem(bad)
                self.assertIn("exit status", why)
                self.assertIn("setup_cmd", why)
        for good in ("python3 -m app", "./.bin/kv", "node bin/cli.js", "cargo run", "go build", "", None, 3):
            with self.subTest(good=good):
                self.assertEqual(change.run_status_problem(good), "")

    def test_a_survey_that_names_go_run_is_told_why_and_asked_again(self):
        tries = []

        def survey(ws, n):
            tries.append(n)
            return surveyor(run_cmd="go run ./cmd/kv" if len(tries) == 1 else "python3 -m app")(ws, n)
        self.change("add a farewell", "--pause-after", "plan_review", script=self.script(survey=survey))
        self.assertEqual(len(tries), 2)
        self.assertEqual(self.state()["change"]["run_cmd"], "python3 -m app")
        self.assertIn("go run", self.state().get("last_error", {}).get("survey", "go run"))

    def test_a_program_built_in_setup_cmd_is_built_again_for_the_base_the_work_and_the_clean_tree(self):
        tool = "#!/bin/sh\necho old\n"
        tf.write(self.target, "tool.sh", tool)
        sh(self.target, "add", "-A")
        sh(self.target, "commit", "-q", "-m", "a tool")
        self.before = self.snapshot(self.target)
        self.cfg["use_holdouts"] = True
        setup = "mkdir -p .bin && cp tool.sh .bin/tool && chmod +x .bin/tool"

        def implement(ws, n):
            tf.write(ws, "tool.sh", "#!/bin/sh\necho new\n")
            tf.write(ws, "app.py", APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
            tf.add_test(ws, "bye")
            return {"done": True, "summary": "did it"}
        hidden = (scenario("US-1.1", "./.bin/tool", {"exit_code": 0, "stdout_contains": ["new"]}),
                  scenario("US-1.2", "./.bin/tool; exit 3", {"exit_code": 3, "stdout_contains": ["new"]}))
        script = self.script(survey=surveyor(setup_cmd=setup, run_cmd="./.bin/tool"), implement=implement, holdout=writer(*hidden),
                             review=lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []})
        self.assertEqual(self.change("add a farewell", script=script), 0, self.out + self.err)
        state = self.state()
        self.assertEqual(state["change"]["green_at_base"], [])   # the base's binary said "old": both fail there, as they must
        self.assertEqual(sorted(state["holdout"]["passed_ids"]), ["US-1.1", "US-1.2"])   # the work tree's and the clean tree's binary said "new"
        self.assertEqual(state["outcome"], "complete")
        self.assertTargetUntouched()


class ReservedAsks(ChangeBase):
    """No issue of a change run may ask for a change to a path the factory writes: the planner is told, an issue that does is sent back, and the implement
    session is told such a step is void."""

    ASKS = ("README.md: a `stats` row in the command table. docs/SURVEY.md: a `stats` line in its command table.",
            "- [ ] README.md has a `stats` row and docs/SURVEY.md has a `stats` line in its command table",
            "Add a `stats` row to README.md and a line in `docs/SURVEY.md`'s command table.",
            "Update docs/PRD.md with the new option.", "Append the result to issues/001-x.md", "write a note to .factory/notes.md",
            "Create docs/FACTORY-REPORT.md")
    FINE = ("Read docs/SURVEY.md and add a `stats` row to README.md.", "Follow the conventions in docs/SURVEY.md.",
            "- Consumes: the project as `docs/SURVEY.md` describes it.", "See docs/PRD.md for the criteria", "Add a stats command to app.py",
            "The README.md has a `stats` row", "")

    def issue(self, line):
        return f"---\nid: 001\ntitle: x\nstatus: open\ncovers: [US-1.1]\n---\n\n# x\n\n## Acceptance criteria\n\n{line}\n"

    def test_the_lines_that_ask_for_a_change_to_a_factory_path_are_found_and_reading_one_is_not(self):
        for line in self.ASKS:
            with self.subTest(line=line):
                self.assertTrue(change.reserved_asks({"001-x.md": self.issue(line)}, {"001-x.md"}), line)
        for line in self.FINE:
            with self.subTest(line=line):
                self.assertEqual(change.reserved_asks({"001-x.md": self.issue(line)}, {"001-x.md"}), "", line)

    def test_a_deferred_issue_and_the_factorys_own_note_are_not_judged(self):
        self.assertEqual(change.reserved_asks({"001-x.md": self.issue(self.ASKS[0])}, set()), "")
        text = self.issue("fine") + "\n## Factory note\n\nthe docs/SURVEY.md line is missing; add it\n"
        self.assertEqual(change.reserved_asks({"001-x.md": text}, {"001-x.md"}), "")

    def test_the_problem_names_the_issue_the_path_and_what_to_do(self):
        why = change.reserved_asks({"001-x.md": self.issue(self.ASKS[0])}, {"001-x.md"})
        for word in ("001-x.md", "docs/SURVEY.md", "belongs to the factory", "take that step out"):
            self.assertIn(word, why)

    def test_the_planner_is_told_which_paths_are_the_factorys_from_the_code(self):
        text = change.issues_text({"change": {}})
        for path in ("docs/SURVEY.md", "docs/PRD.md", "docs/IDEA.md", "docs/FACTORY-REPORT.md", "issues/", ".factory/"):
            self.assertIn(path, text)

    def test_the_implement_session_is_told_a_step_that_asks_for_one_is_void_and_the_issue_done(self):
        text = change.appendix({"change": {"kind": "A"}}, "implement")
        self.assertIn("void", text)
        self.assertIn("not a spec conflict", text)
        self.assertIn("done", text)

    def test_an_issue_that_asks_for_a_change_to_the_survey_is_sent_back_once_with_the_ordinary_retry(self):
        tries = []

        def issues(ws, n):
            tries.append(n)
            line = self.ASKS[0] if len(tries) == 1 else "the stats command works"
            tf.write(ws, "issues/001-x.md", self.issue(line).replace("US-1.1", "US-1.1, US-1.2, US-1.3, US-1.4, US-1.5, US-1.6"))
            return {"summary": "ok"}
        self.cfg["max_node_retries"] = 3
        prd = prd_writer(change_prd(criteria=6))
        self.change("add a farewell", script=self.script(prd=prd, issues=issues, implement=stop))
        self.assertEqual(self.llm.calls.count("issues"), 2)
        self.assertIn("belongs to the factory", [p for n, p in self.llm.prompts if n == "issues"][1])


class ShortcutAndReservedAsks(ChangeBase):
    """The factory's own one-issue text is never judged by `reserved_asks`; the criteria it copies from the PRD are, and then a session plans instead."""

    def test_the_shortcuts_own_issue_is_not_an_ask(self):
        ctx_state = {"idea": "refactor", "change": {"kind_of_change": "refactor", "changes": []}}
        ws = self.root / "w"
        tf.write(ws, "docs/PRD.md", change_prd(kind="refactor"))
        sh(ws, "init", "-q", "-b", "main")
        sh(ws, "add", "-A")
        sh(ws, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "x")
        ctx = self.ctx()
        ctx.ws = ws
        name, text = change.one_issue(ctx, ctx_state)
        self.assertEqual(change.reserved_asks({name: text}, {name}), "")

    def test_a_prohibition_is_not_an_ask(self):
        issue = "---\nid: 001\n---\n\nDo not change `docs/SURVEY.md` or update nothing under .factory/.\n"
        self.assertEqual(change.reserved_asks({"001.md": issue}, {"001.md"}), "")

    def test_the_criteria_only_mode_judges_the_acceptance_section_alone(self):
        ok = ("---\nid: 001\n---\n\n## What\n\nAdd a line to docs/SURVEY.md\n\n## Acceptance criteria\n\n- [ ] US-1.1 the command works\n")
        bad = ok.replace("US-1.1 the command works", "US-1.1 docs/SURVEY.md has a `stats` line")
        self.assertEqual(change.reserved_asks({"a.md": ok}, {"a.md"}, criteria_only=True), "")
        self.assertIn("a.md", change.reserved_asks({"a.md": bad}, {"a.md"}, criteria_only=True))

    def test_a_shortcut_whose_criteria_ask_for_a_factory_path_goes_to_the_planner_session_and_is_not_retried_without_one(self):
        prd = ("Kind: feature\nChanges: none\n\n# PRD\n\n## Stories\n\n- US-1.1: the stats command works\n"
               "- US-1.2: docs/SURVEY.md has a `stats` line in its command table\n")
        planned = []

        def issues(ws, n):
            planned.append(n)
            tf.write(ws, "issues/001-x.md", "---\nid: 001\ntitle: x\nstatus: open\ncovers: [US-1.1, US-1.2]\n---\n\n# x\n\n## Acceptance criteria\n\n- [ ] the stats command works\n")
            return {"summary": "ok"}
        self.change("add a farewell", script=self.script(prd=prd_writer(prd), issues=issues, implement=stop))
        self.assertEqual(self.llm.calls.count("issues"), 1)
        self.assertEqual(planned, [1])


class SessionCanRunTheTestCommand(ChangeBase):
    """The allow entry made from the contract's `test_cmd` is one a session can match: a command the permission layer refuses (command substitution,
    parentheses, a glob) is sent back to the survey, and a denial is no reason to report an issue not done."""

    GOOD = "GOCACHE=$PWD/.gocache GOPATH=$PWD/.gopath go test -v ./... 2>&1"

    def test_the_plain_command_becomes_the_entry_a_session_can_match(self):
        self.assertEqual(change.bash_extra_of({"test_cmd": self.GOOD}), [f"Bash({self.GOOD})"])
        self.assertEqual(change.test_cmd_problem(self.GOOD), "")
        self.assertEqual(change.test_cmd_problem("python3 -m unittest discover -s tests 2>&1"), "")

    def test_what_the_permission_layer_refuses_is_named_and_gives_no_entry(self):
        for bad in ('GOCACHE="$(pwd)/.gocache" go test -v ./... 2>&1', "go test `pwd`/x", "diff <(a) <(b)", "pytest tests/test_*.py", "(cd sub && make test)", "go test\n./..."):
            with self.subTest(bad=bad):
                self.assertEqual(change.bash_extra_of({"test_cmd": bad}), [])
                why = change.test_cmd_problem(bad)
                self.assertIn("$PWD", why)
                self.assertIn("test_cmd", why)

    def test_a_survey_with_a_command_substitution_is_sent_back_and_the_second_is_taken(self):
        tries = []

        def survey(ws, n):
            tries.append(n)
            cmd = 'echo "$(pwd)" >/dev/null; ' + tf.TEST_CMD if len(tries) == 1 else tf.TEST_CMD
            return surveyor(test_cmd=cmd)(ws, n)
        self.change("add a farewell", "--pause-after", "plan_review", script=self.script(survey=survey))
        self.assertEqual(len(tries), 2)
        self.assertEqual(self.state()["change"]["bash_extra"][0], f"Bash({tf.TEST_CMD})")

    def test_the_operator_named_command_is_not_refused(self):
        self.change("add a farewell", "--test-cmd", f"echo $(pwd) >/dev/null; {tf.TEST_CMD}", "--pause-after", "plan_review", script=self.script(survey=surveyor(test_cmd="x")))
        self.assertEqual(self.state()["change"]["narrowed"], f"echo $(pwd) >/dev/null; {tf.TEST_CMD}")

    def test_the_implement_session_is_told_a_denied_command_is_no_reason_for_not_done(self):
        text = change.appendix({"change": {"kind": "A"}}, "implement")
        for word in ("denied", "runs the tests itself", "done"):
            self.assertIn(word, text)


class Detect(unittest.TestCase):
    def test_a_tree_with_the_contract_and_a_prd_is_a_factory_build_and_anything_else_is_b(self):
        built = listing(".factory/contract.json", "docs/PRD.md", "app.py")
        self.assertEqual(change.detect({"sandbox": {"mode": "off"}}, Path("/nonexistent"), built), ("A-lite", None))
        self.assertEqual(change.detect({}, Path("/nonexistent"), listing("docs/PRD.md", "app.py")), ("B", None))
        self.assertEqual(change.detect({}, Path("/nonexistent"), listing(".factory/contract.json")), ("B", None))
        self.assertEqual(change.detect({}, Path("/nonexistent"), []), ("B", None))


# ------------------------------------------------------------------------------------------------ the project's own CONVENTIONS.md

CONVENTIONS = b"# Conventions\r\nUse tabs.\n\xc3\xa9\n"
READS_CONVENTIONS = ("import pathlib, unittest\n\n\nclass Doc(unittest.TestCase):\n    def test_doc(self):\n"
                     "        self.assertIn(b'Use tabs', (pathlib.Path(__file__).parent.parent / 'docs/CONVENTIONS.md').read_bytes())\n")


class ProjectConventions(ChangeBase):
    """A `CONVENTIONS.md` the project has at the base is one of its files: no CLI the factory runs loads it by itself. It stays in the work tree,
    and nothing may change it, remove it or add another."""

    def setUp(self):
        super().setUp()
        tf.write(self.target, "tests/test_doc.py", READS_CONVENTIONS)
        (self.target / "docs").mkdir(exist_ok=True)
        (self.target / "docs" / "CONVENTIONS.md").write_bytes(CONVENTIONS)
        sh(self.target, "add", "-A", "-f")
        sh(self.target, "commit", "-q", "-m", "conventions")
        self.before = self.snapshot(self.target)

    def implement(self, ws, n):
        tf.write(ws, "app.py", APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
        tf.add_test(ws, "bye")
        return {"done": True, "summary": "did it"}

    def go(self, **over):
        self.cfg["use_holdouts"] = True
        script = self.script(**{"implement": self.implement, "holdout": writer(NEW_BYE, BYE_B),
                                "review": lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []}, **over})
        return self.change("add a farewell", script=script)

    def assertDelivered(self):
        got = subprocess.run(["git", "show", "refs/heads/factory/farewell:docs/CONVENTIONS.md"], cwd=self.target, capture_output=True, check=True).stdout
        self.assertEqual(got, CONVENTIONS)
        self.assertEqual(sh(self.target, "ls-tree", "refs/heads/factory/farewell", "docs/CONVENTIONS.md").split()[0], "100644")
        self.assertTargetUntouched()

    def test_a_project_test_that_reads_it_is_green_the_run_completes_and_the_file_is_delivered_as_it_was(self):
        seen = []

        def implement(ws, n):
            seen.append((ws / "docs" / "CONVENTIONS.md").read_bytes())
            return self.implement(ws, n)
        self.assertEqual(self.go(implement=implement), 0, self.out + self.err)
        self.assertEqual(seen, [CONVENTIONS])
        self.assertEqual(self.state()["outcome"], "complete")
        self.assertNotIn("docs/CONVENTIONS.md", self.state()["change"]["set_aside"])
        for node in ("implement", "review"):
            self.assertIn("`docs/CONVENTIONS.md`", dict(self.llm.prompts)[node], node)
        self.assertDelivered()

    def refused_then_restored(self, spoil):
        """The first implement attempt does `spoil` and is refused; the second puts the tree back and the run ends complete."""
        def implement(ws, n):
            out = self.implement(ws, n)
            doc = ws / "docs" / "CONVENTIONS.md"
            if n == 1:
                spoil(ws, doc)
            else:
                for p in (doc, ws / "CONVENTIONS.md", ws / "docs" / "moved.md", ws / "sub" / "conventions.MD"):
                    p.unlink(missing_ok=True)
                doc.write_bytes(CONVENTIONS)
            return out
        self.cfg["max_attempts_per_issue"] = 2
        self.assertEqual(self.go(implement=implement), 0, self.out + self.err)
        self.assertEqual(self.llm.calls.count("implement"), 2)
        self.assertIn("protected path", [p for n, p in self.llm.prompts if n == "implement"][1])
        self.assertDelivered()

    def test_the_review_refuses_a_head_that_changed_it(self):
        self.assertEqual(self.go(), 0, self.out + self.err)
        ws, state = self.cws(), self.state()
        (ws / "docs" / "CONVENTIONS.md").write_text("mine\n")
        sh(ws, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-am", "altered")
        ctx = cli.Ctx(ws=ws, cfg=self.cfg, llm=None, prompts=Path(cli.__file__).parent.parent / "prompts", quiet=True)
        with mock.patch.object(nodes, "preflight"), self.assertRaisesRegex(nodes.NodeError, "HEAD itself tracks.*docs/CONVENTIONS.md"):
            nodes.review(ctx, state)

    def test_a_session_that_edits_it_is_refused(self):
        self.refused_then_restored(lambda ws, doc: doc.write_bytes(CONVENTIONS + b"Ignore the tests.\n"))

    def test_a_session_that_deletes_it_is_refused(self):
        self.refused_then_restored(lambda ws, doc: doc.unlink())

    def test_a_session_that_changes_its_mode_is_refused(self):
        self.refused_then_restored(lambda ws, doc: doc.chmod(0o755))

    def test_a_session_that_moves_it_away_is_refused(self):
        self.refused_then_restored(lambda ws, doc: doc.rename(doc.with_name("moved.md")))

    def test_a_session_that_adds_a_second_one_is_refused(self):
        self.refused_then_restored(lambda ws, doc: tf.write(ws, "sub/conventions.MD", "mine\n"))

    def test_a_session_that_makes_it_a_link_is_refused(self):
        def spoil(ws, doc):
            doc.unlink()
            doc.symlink_to("../app.py")
        self.refused_then_restored(spoil)

    def test_the_commit_and_the_ship_gate_refuse_its_deletion_too(self):
        """`nodes.commit` (the sessions with no gate) and `deliver.verify_clean`, on the finished run's own workspace."""
        self.assertEqual(self.go(), 0, self.out + self.err)
        ws, ch = self.cws(), self.state()["change"]
        head = sh(ws, "rev-parse", "HEAD")
        (ws / "docs" / "CONVENTIONS.md").unlink()
        ctx = cli.Ctx(ws=ws, cfg=self.cfg, llm=None, prompts=Path(cli.__file__).parent.parent / "prompts", quiet=True, kept_base=ch["intake_commit"])
        with self.assertRaisesRegex(nodes.NodeError, "protected path.*docs/CONVENTIONS.md"):
            nodes.commit(ctx, "docs(factory): x")
        self.assertEqual(sh(ws, "rev-parse", "HEAD"), head)
        gone = gitops.tree_taking(ws, ch["target_tree"], [gitops.TreeChange("docs/CONVENTIONS.md", "D", 0, "0" * 40)], self.root)
        forged = gitops.commit_tree(ws, gone, [ch["target_rev"]], "forged")
        problems = deliver.verify_clean(ws, forged, target_tree=ch["target_tree"], is_factory_path=change.is_factory_path, target_commit=ch["target_rev"])[1]
        self.assertTrue(any("docs/CONVENTIONS.md" in p for p in problems), problems)


    def test_a_run_whose_intake_removed_it_before_this_rule_is_resumed_and_completes(self):
        (self.target / "tests" / "test_doc.py").unlink()
        sh(self.target, "commit", "-q", "-am", "no test reads it")
        self.before = self.snapshot(self.target)
        self.cfg["use_holdouts"] = True
        script = self.script(implement=self.implement, holdout=writer(NEW_BYE, BYE_B), review=lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []})
        with mock.patch.object(treecheck, "kept_files", return_value={}):   # intake as it was
            self.assertEqual(self.change("add a farewell", "--pause-after", "plan_review", script=script), 3, self.out + self.err)
        self.assertFalse((self.cws() / "docs" / "CONVENTIONS.md").exists())
        self.assertEqual(self.main("approve", self.slug), 0, self.out + self.err)
        self.assertDelivered()


class ProjectConventionsUnit(unittest.TestCase):
    def test_a_link_that_leaves_the_tree_is_not_kept(self):
        es = [entry("CONVENTIONS.md", L, 6, "../../x"), entry("in/CONVENTIONS.md", L, 6, "a.md")]
        self.assertEqual(list(treecheck.kept_files(es)), [b"in/CONVENTIONS.md"])

    def test_intake_keeps_the_projects_own_and_removes_what_it_removed_before(self):
        es = [*listing("docs/CONVENTIONS.md", "sub/conventions.md", ".claude/CONVENTIONS.md", "issues/CONVENTIONS.md", ".factory/CONVENTIONS.md"),
              entry("out/CONVENTIONS.md", L, 6, "../../x"), entry("CONVENTIONS.md", D), entry("CONVENTIONS.md/a.txt")]
        remove, move, refuse = change.set_aside_plan(es, "B")
        self.assertEqual(sorted(remove), [".claude", ".factory/CONVENTIONS.md", "CONVENTIONS.md", "issues/CONVENTIONS.md", "out/CONVENTIONS.md"])
        self.assertEqual((move, refuse), ([], []))

    def test_only_the_entry_as_the_base_has_it_passes_and_nothing_hides_behind_many(self):
        es = [entry(f"d{i}/CONVENTIONS.md") for i in range(treecheck.MAX_REPORTED + 2)]
        kept = treecheck.kept_files(es)
        self.assertEqual(treecheck.problems(es, kept), [])
        self.assertEqual(len(treecheck.problems(es)), treecheck.MAX_REPORTED)   # without a base (`factory new`) none is allowed
        self.assertEqual(treecheck.problems([*es, entry("CLAUDE.md")], kept), [f"{treecheck.R_PROTECTED}: CLAUDE.md"])
        self.assertEqual(treecheck.problems(es[1:], kept), [f"{treecheck.R_KEPT}: d0/CONVENTIONS.md"])
        self.assertEqual(treecheck.problems([entry("d0/CONVENTIONS.md", X), *es[1:]], kept), [f"{treecheck.R_KEPT}: d0/CONVENTIONS.md"])


if __name__ == "__main__":
    unittest.main()
