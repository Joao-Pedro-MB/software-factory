# Clean-Export Verification Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The factory judges git objects and fresh exports of them, never the live workspace, so that nothing an agent leaves in its working directory can change a test result, a review, or a commit.

**Architecture:** After a writer session the orchestrator stages the workspace and gets a tree id. A pure function checks that tree's listing (names, modes, sizes, link targets). Git then writes the tree into a fresh directory outside the workspace (the *export*), an optional `setup_cmd` from the contract installs dependencies there, and the gate, the hidden scenarios and every judging session run against throwaway overlays of that export. The workspace is only ever a place writer sessions edit; it is rebuilt from `HEAD` when work is discarded.

**Tech Stack:** Python 3 standard library, git ≥ 2.40, bubblewrap. No new dependencies.

**Spec:** the "Design" section of this document (there is no separate spec). It replaces Revisions 5–8 of `docs/superpowers/plans/2026-11-14-sandboxing.md` for everything about tamper detection; the containment design in that plan is unchanged.

## Why (what the review loop showed)

Rounds 9–11 of adversarial review produced 11 major/medium findings: 0 in containment, 2 in cost accounting, 9 in "is the working tree what it appears to be". That last layer enumerates ways a hostile directory can differ from what git shows (ignored files, self-hiding `.gitignore`, bytecode, link chains, over-long paths, case variants, virtualenv exemptions). Enumeration does not converge. A tree object is a finite, immutable listing, and an export contains only what the listing says.

## Design

### Roles

| Runs | Where | Trust |
|---|---|---|
| Writer sessions: research, decide, prd, scaffold, issues, implement, ship | the workspace `ws` | untrusted; may leave anything in `ws` |
| Judging sessions: plan_review, holdout writer, review | overlay of an export of `HEAD` | must not be influenced by anything untracked |
| Orchestrator commands: `setup_cmd`, `test_cmd`, scenario commands | the export (setup) / overlays of it (tests, scenarios) | run untrusted code, sandboxed |

### Flow for a code-producing node

1. `tree = gitops.stage_all(ws)` — availability hygiene (existing `sweep`, `strip_nested`, `remove_overlimit`, removal of files over the size limit), then `git add -A`, then `git write-tree`.
2. `treecheck.problems(gitops.tree_entries(ws, tree))` — non-empty means the gate fails with that reason (an ordinary red gate: the work stays in `ws`, the agent is told, the attempt counts).
3. The contract is read from the tree (`.factory/contract.json` blob) and its SHA-256 compared with the pinned `contract_sha`.
4. `exp = export.prepared(ctx, tree, setup=True)` — cached by tree id.
5. `test_cmd` runs in an ephemeral overlay of `exp` with the command policy (no network, empty home).
6. Green → `nodes.commit(ctx, message, gated=tree, own=(...))` restages, re-checks, and refuses unless the only paths that differ from `gated` are the orchestrator's own (`own`, e.g. the issue file whose status it just set).

### Guarantees (the only ones the README may claim, and the only ones reviews grade)

- **G1 Containment.** Unchanged: the 30 `sandbox-check` probes.
- **G2 Commits.** Every commit the orchestrator makes has a tree for which `treecheck.problems` is empty.
- **G3 Gate.** A gate result is the outcome of the pinned contract's `test_cmd` run offline in a fresh overlay of an export of exactly one tree, after that contract's `setup_cmd`; a commit recorded as green differs from that tree only in paths the orchestrator itself wrote.
- **G4 Judges.** Hidden scenarios and judging sessions see only an export of `HEAD` (plus read-only `.git`), never the workspace.
- **G5 State.** Unchanged: run state, the holdout store and a session's result cannot be forged from inside a sandbox (with the documented residuals).
- **G6 Budget.** Unchanged, with the documented residual.

### Non-goals (README states them as limits)

- Tests the agent wrote can be weak or dishonest *in tracked files*; the reviewer and the hidden scenarios are the check.
- `setup_cmd` is agent-chosen code with network access; it is pinned by the contract hash and visible in the diff, nothing more.
- Sessions hold the Claude token and have network.
- A writer session can sabotage its own later sessions through what it leaves in `ws`.
- Hygiene before `git add` is best effort: a tree that makes git time out fails the node (retryable); it cannot make a bad tree pass.

### Review protocol for this plan

Opus review after the last task, graded only against G1–G6: a reproduced violation of a guarantee is BLOCKER/MAJOR, a false README sentence is MAJOR, everything else is MINOR. At most two review rounds; whatever remains after the second is listed for the user, not patched.

## Global Constraints

- Tests: `python3 -m unittest discover -s tests` from the repo root only (never pytest). Single test: `python3 -m unittest tests.test_factory.<Class>.<test>`.
- Tests never invoke the real `claude` binary, never read/modify/delete anything real in the home directory, never run unsandboxed git or planted scripts with the repo root as cwd. Link targets in tests are harmless paths such as `/etc/hostname`, never read.
- Never commit the `builds_dir` line in `config.toml`, `reports/`, `research_notes/`, or anything under `runs/`. Stage files by name. No push. Work on a new branch `feat/clean-export` cut from `fix/sandbox-remainders`.
- Commit messages end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>` (Sonnet subagents).
- `./bin/factory sandbox-check` must print only `ok` lines and exit 0 after every task.
- The README may claim only G1–G6 and must list the non-goals; every sentence must be literally true of the code.
- With `[sandbox] mode = "off"` everything still works, without overlays: an export is used once and deleted, never cached.

## Review Focus

1. **A test that needs a git-ignored file** (a local `.env`, a generated fixture): it is absent from the export; the gate must go red with the test's own error, not crash. Test in Task 3.
2. **`setup_cmd` fails or times out** (no network, bad lockfile): the gate is red with a clipped tail of the setup output and the reason `setup failed`; no export is cached. Test in Task 2.
3. **A run killed mid-export and resumed**: a directory without its completion marker is deleted and rebuilt. Test in Task 2.
4. **Tests or the reviewer use git** (`git log`, `setuptools-scm`): the export has `.git` bound read-only from the workspace. Test in Task 2 (probe) and Task 4.
5. **A project that tracked a protected or bytecode file before this change** (resume of an old build): the first gate reports it as a tree problem by name; the agent can delete it and proceed. Test in Task 3.

---

### Task 1: Tree listing and the pure tree check

**Files:**
- Create: `factory/treecheck.py`
- Modify: `factory/gitops.py` (add `stage_all`, `head_tree`, `tree_entries`, `changed_between`, `commit_staged`)
- Test: `tests/test_factory.py` (new classes `TreeCheck`, `TreeListing`)

**Interfaces:**
- Consumes: `gitops.git`, `gitops.sweep`, `gitops.strip_nested`, `gitops.remove_overlimit`, `gate.oversized` (hygiene only), `gate._fold` (move the protected-name definition into `treecheck` and import it back where still used).
- Produces:
  - `treecheck.Entry` — frozen dataclass `(path: bytes, mode: int, size: int | None, target: bytes | None)`; `mode` is the octal git mode as an int (`0o100644`, `0o100755`, `0o120000`, `0o160000`, `0o040000`); `target` is the link text for `0o120000`, else `None`.
  - `treecheck.MAX_FILE_BYTES = 100 * 1024 * 1024`, `MAX_PATH_BYTES = 1024`, `MAX_DEPTH = 64`, `MAX_LINK_HOPS = 40`, `MAX_REPORTED = 10`.
  - `treecheck.problems(entries: Iterable[Entry]) -> list[str]` — pure, no I/O; at most `MAX_REPORTED` strings, each one line, names passed through `safefs.text` and cut to 80 characters.
  - `gitops.stage_all(ws: Path) -> str` — tree id (40 hex).
  - `gitops.head_tree(ws: Path) -> str`.
  - `gitops.tree_entries(ws: Path, tree: str) -> list[treecheck.Entry]` — `ls-tree -r -t -l -z --full-tree`, link texts from one `cat-file --batch` call, at most 4,096 bytes each (longer → `target` is the first 4,097 bytes, which `problems` rejects).
  - `gitops.changed_between(ws: Path, a: str, b: str) -> list[bytes]` — `diff-tree -r -z --name-only --no-renames a b`.
  - `gitops.commit_staged(ws: Path, tree: str, message: str) -> bool` — `False` when `tree == head_tree`; raises `NodeError` when `git write-tree` no longer equals `tree`; otherwise commits and returns `True`.

**Rules `problems` enforces (each a separate reason string):**
- a path component that is a protected name (existing definition: `CLAUDE.md`, `.claude`, `.mcp.json`, … compared NFKC + casefold, format characters stripped);
- a component named `__pycache__`, or a file name ending `.pyc`/`.pyo`;
- mode `0o160000` (gitlink);
- size over `MAX_FILE_BYTES`;
- path longer than `MAX_PATH_BYTES` or deeper than `MAX_DEPTH`;
- `.factory/contract.json` present with a mode other than `0o100644`;
- a link (`0o120000`) whose text is absolute, longer than 4,096 bytes, or whose resolution — component by component against the entries themselves, following other links in the listing, at most `MAX_LINK_HOPS` — leaves the root. A link to a path that does not exist in the listing but stays inside is allowed.

- [ ] **Step 1: Write the failing tests**

```python
class TreeCheck(unittest.TestCase):
    E = staticmethod(lambda p, mode=0o100644, size=1, target=None: treecheck.Entry(p.encode(), mode, size, target))

    def ok(self, *es): self.assertEqual(treecheck.problems(es), [])
    def bad(self, *es): self.assertTrue(treecheck.problems(es), es)

    def test_ordinary_files_and_inside_links_pass(self):
        self.ok(self.E("a.py"), self.E("pkg", 0o040000, None), self.E("pkg/b.py"),
                self.E("l", 0o120000, 4, b"pkg/b.py"), self.E("pkg/up", 0o120000, 7, b"../a.py"),
                self.E("dangling", 0o120000, 4, b"nope"))

    def test_protected_names_any_case_any_depth(self):
        for p in ("CLAUDE.md", "docs/build/claude.MD", ".claude/settings.json", "x/.Claude/y", ".mcp.json"):
            self.bad(self.E(p))

    def test_bytecode_gitlinks_size_and_shape(self):
        self.bad(self.E("tests/build/h.pyc")); self.bad(self.E("a/__pycache__/x"))
        self.bad(self.E("sub", 0o160000, None))
        self.bad(self.E("big", size=treecheck.MAX_FILE_BYTES + 1))
        self.bad(self.E("/".join("d" * 1 for _ in range(treecheck.MAX_DEPTH + 1))))
        self.bad(self.E("n" * (treecheck.MAX_PATH_BYTES + 1)))
        self.bad(self.E(".factory/contract.json", 0o120000, 1, b"x"))

    def test_links_that_leave_the_tree(self):
        L = lambda p, t: self.E(p, 0o120000, len(t), t)
        self.bad(L("l", b"/etc/hostname")); self.bad(L("l", b"../x")); self.bad(L("a/l", b"../../x"))
        self.bad(L("p", b"/proc/self/fd"), L("l", b"p/3/a.py"))          # through another link
        self.bad(L("e", b".."), L("l", b"e/x"))
        self.bad(L("a", b"b"), L("b", b"a"), L("l", b"a/x"))            # a loop is an escape
        self.bad(L("l", b"x" * 4097))

    def test_reasons_are_bounded_one_line_and_sanitised(self):
        rs = treecheck.problems([self.E(f"d{i}/CLAUDE.md") for i in range(50)] + [self.E("a\nb/CLAUDE.md")])
        self.assertLessEqual(len(rs), treecheck.MAX_REPORTED)
        self.assertTrue(all("\n" not in r and len(r) < 200 for r in rs))


class TreeListing(Base):
    def test_stage_all_lists_modes_sizes_and_link_texts(self):
        gitops.init(self.ws); write(self.ws, "a.py", "x\n"); os.symlink("a.py", self.ws / "l")
        write(self.ws, ".gitignore", "ignored/\n"); write(self.ws, "ignored/secret", "s")
        tree = gitops.stage_all(self.ws)
        es = {e.path: e for e in gitops.tree_entries(self.ws, tree)}
        self.assertEqual(es[b"a.py"].mode, 0o100644); self.assertEqual(es[b"a.py"].size, 2)
        self.assertEqual(es[b"l"].target, b"a.py"); self.assertNotIn(b"ignored/secret", es)

    def test_commit_staged_refuses_a_tree_that_moved(self):
        gitops.init(self.ws); write(self.ws, "a", "1"); t = gitops.stage_all(self.ws)
        write(self.ws, "b", "2"); gitops.git(self.ws, "add", "-A")
        with self.assertRaises(NodeError): gitops.commit_staged(self.ws, t, "m")

    def test_changed_between_names_exactly_the_differing_paths(self):
        gitops.init(self.ws); write(self.ws, "a", "1"); t1 = gitops.stage_all(self.ws)
        write(self.ws, "issues/1.md", "x"); t2 = gitops.stage_all(self.ws)
        self.assertEqual(gitops.changed_between(self.ws, t1, t2), [b"issues/1.md"])
```

- [ ] **Step 2: Run them; expect failure** — `python3 -m unittest tests.test_factory.TreeCheck tests.test_factory.TreeListing` → `AttributeError`/`ModuleNotFoundError`.
- [ ] **Step 3: Implement `factory/treecheck.py` and the five `gitops` functions.** Link resolution is a loop over components against a `dict[bytes, Entry]`; no filesystem call anywhere in `treecheck`.
- [ ] **Step 4: Run them; expect pass. Run the full suite; expect OK.**
- [ ] **Step 5: Commit** — `git add factory/treecheck.py factory/gitops.py tests/test_factory.py && git commit -m "feat: a commit's tree is listed and judged as data"`.

---

### Task 2: Exports

**Files:**
- Create: `factory/export.py`
- Modify: `factory/gitops.py` (add `export_tree`), `factory/sandbox.py` (`Policy.git_dir`, `export_root`, `setup_policy`), `factory/cli.py` (`Ctx.export_root`, `Ctx.setup_sandbox`, two probes), `config.toml` (`setup_timeout_s = 600` beside `test_timeout_s`)
- Test: `tests/test_factory.py` (new class `Exports`; two cases added to `SandboxCheck`)

**Interfaces:**
- Consumes: Task 1's `gitops.tree_entries` is not needed here; `gate.run_cmd(cmd, cwd, timeout, sandbox)`.
- Produces:
  - `gitops.export_tree(ws: Path, tree: str, dest: Path) -> None` — `dest` must not exist; uses a temporary index file (`GIT_INDEX_FILE`) in `dest.parent`, `git read-tree <tree>`, `git checkout-index -a --prefix=<dest>/`, then creates an empty directory `dest/.git` (the mount point). Never touches the workspace's index or files.
  - `sandbox.Policy.git_dir: Path | None = None` — when set, `wrap` adds `--ro-bind <git_dir> <cwd>/.git` after the workspace (or overlay) mount.
  - `sandbox.export_root(cfg: dict, ws: Path) -> Path` — `<state_dir>/<slug>/export` with the sandbox on, `Path(tempfile.gettempdir()) / f"factory-export-{ws.name}"` with it off.
  - `sandbox.setup_policy(command: Policy, home: Path) -> Policy` — the command policy with `network=True` and `home=home` (`<state_dir>/<slug>/setup-home`, persistent, so package caches survive).
  - `export.Setup` — `NamedTuple(ok: bool, tail: str)`.
  - `export.prepared(ctx, tree: str, *, setup_cmd: str | None) -> tuple[Path, export.Setup]` — returns the export directory for `tree`. Directory name `<tree>-s` when `setup_cmd` else `<tree>-p`; completion marker `<name>.ok` beside it holding the SHA-256 of `setup_cmd`. A directory without a matching marker is deleted (`safefs.remove_tree`) and rebuilt; directories for other trees are deleted first. Setup runs in the export itself (not an overlay) with `ctx.setup_sandbox`, cwd the export, timeout `cfg["setup_timeout_s"]`; non-zero exit or timeout → the directory is removed, no marker, `Setup(False, last 3000 chars)`. With the sandbox off nothing is cached: the caller must call `export.dispose(path)` after use.
  - `export.view(policy: Policy | None, ws: Path) -> Policy | None` — `dataclasses.replace(policy, ephemeral=True, git_dir=ws / ".git")`, or `None` when `policy` is `None`.
  - `export.dispose(path: Path) -> None`.

- [ ] **Step 1: Write the failing tests**

```python
class Exports(Base):
    def tree(self, files):
        gitops.init(self.ws)
        for rel, text in files.items(): write(self.ws, rel, text)
        return gitops.stage_all(self.ws)

    def test_an_export_holds_exactly_the_tracked_files(self):
        t = self.tree({"a.py": "x", ".gitignore": "junk/\n*.pyc\n", "junk/conftest.py": "boom",
                       "tests/zz.pyc/conftest.py": "boom", "tests/t.py": "y"})
        dest = Path(self.tmp.name) / "exp"
        gitops.export_tree(self.ws, t, dest)
        got = sorted(str(p.relative_to(dest)) for p in dest.rglob("*") if p.is_file())
        self.assertEqual(got, [".gitignore", "a.py", "tests/t.py"])
        self.assertTrue((dest / ".git").is_dir() and not any((dest / ".git").iterdir()))

    def test_export_leaves_the_workspace_index_and_files_alone(self):
        t = self.tree({"a": "1"}); write(self.ws, "b", "2")
        before = gitops.git(self.ws, "status", "--porcelain")
        gitops.export_tree(self.ws, t, Path(self.tmp.name) / "exp")
        self.assertEqual(gitops.git(self.ws, "status", "--porcelain"), before)

    def test_prepared_is_cached_by_tree_and_setup_and_rebuilt_without_its_marker(self):
        ctx = self.ctx(); t = self.tree({"a": "1"})
        d1, s1 = export.prepared(ctx, t, setup_cmd="echo hi > made")
        self.assertTrue(s1.ok and (d1 / "made").exists())
        (d1 / "stamp").write_text("x")
        d2, _ = export.prepared(ctx, t, setup_cmd="echo hi > made")
        self.assertTrue((d2 / "stamp").exists())                       # reused
        d1.with_name(d1.name + ".ok").unlink()                          # a run killed mid-export
        d3, _ = export.prepared(ctx, t, setup_cmd="echo hi > made")
        self.assertFalse((d3 / "stamp").exists())                      # rebuilt
        d4, _ = export.prepared(ctx, t, setup_cmd="echo other > made")
        self.assertFalse((d4 / "stamp").exists())                      # another setup command: rebuilt

    def test_a_failed_or_slow_setup_leaves_nothing_cached(self):
        ctx = self.ctx(); t = self.tree({"a": "1"})
        d, s = export.prepared(ctx, t, setup_cmd="echo nope; exit 3")
        self.assertFalse(s.ok); self.assertIn("nope", s.tail); self.assertFalse(d.exists())

    def test_exports_of_other_trees_are_removed(self):
        ctx = self.ctx(); t1 = self.tree({"a": "1"}); d1, _ = export.prepared(ctx, t1, setup_cmd=None)
        write(self.ws, "a", "2"); t2 = gitops.stage_all(self.ws); export.prepared(ctx, t2, setup_cmd=None)
        self.assertFalse(d1.exists())
```

`self.ctx()` is the existing fixture that builds a `Ctx` with a fake-home sandbox config; if the class it lives in is not `Base`, lift it into `Base`.

Add to `SandboxCheck` (real bwrap, in the style of the existing probes): "export: its .git is the workspace's, read-only" (a `view` policy run in an export: `git log -1` works, `touch .git/x` fails) and "export: test writes do not persist" (a file written through `view` is absent afterwards).

- [ ] **Step 2: Run; expect failure.**
- [ ] **Step 3: Implement.** `export_tree` goes through `gitops.git` with the git policy; `Ctx.git_sandbox` adds `Ctx.export_root` to that policy's `writable` paths (`sandbox.git_policy` itself does not know the workspace). `wrap` already ro-binds `<cwd>/.git` onto itself when it exists; with `git_dir` set, that bind is replaced by the `git_dir` one.
- [ ] **Step 4: Run the new tests, the full suite and `./bin/factory sandbox-check` (now 32 probes, all `ok`).**
- [ ] **Step 5: Commit** — `git add factory/export.py factory/gitops.py factory/sandbox.py factory/cli.py config.toml tests/test_factory.py && git commit -m "feat: a tree is exported to a fresh directory, set up once and viewed through overlays"`.

---

### Task 3: The gate and every commit go through tree and export

**Files:**
- Modify: `factory/gate.py` (`run_gate`, `load_contract`, `contract_hash`), `factory/nodes.py` (`gate`, `commit`, `commit_green`, `changed`, `implement`, `ship`, `scaffold`, `require_only`), `prompts/scaffold.md` (document `setup_cmd`)
- Test: `tests/test_factory.py` (new class `GateOnExport`; existing gate/commit tests adapted)

**Interfaces:**
- Consumes: Task 1 and Task 2.
- Produces:
  - `gate.contract_of(ws: Path, tree: str) -> tuple[dict, str]` — the parsed contract and the SHA-256 of its blob, read with `git cat-file blob <tree>:.factory/contract.json`; `ValueError` with the existing messages when missing or invalid. Optional key `setup_cmd` must be a non-empty string when present.
  - `gate.run_gate(directory: Path, *, contract: dict, min_count: int, timeout: int, sandbox: Policy | None) -> GateResult` — runs `contract["test_cmd"]` in `directory` and counts; no tamper logic, no bytecode purge (the `PYTHONPYCACHEPREFIX`/`PYTHONDONTWRITEBYTECODE` environment stays).
  - `nodes.gate(ctx, state, tree: str | None = None) -> GateResult` — `tree=None` stages the workspace; sets `g.tree` (new `GateResult` field `tree: str = ""`). Order: `treecheck.problems` → contract hash vs `state["contract_sha"]` → `export.prepared(..., setup_cmd=contract.get("setup_cmd"))` (a failed setup is `GateResult(False, 0, "setup failed", tail)`) → `run_gate(exp, sandbox=export.view(ctx.command_sandbox, ctx.ws))`. A tree problem is a red gate with `reason = "not committable: " + "; ".join(problems)`; nothing is discarded.
  - `nodes.commit(ctx, message: str, *, gated: str | None = None, own: tuple[str, ...] = ()) -> bool` — `tree = stage_all`; problems → unstage (`git reset -q`) and `NodeError("refusing to commit: …")`; when `gated` is given, `changed_between(gated, tree)` must be a subset of `own` (exact paths), else unstage and `NodeError("the workspace changed after the gate ran")`; then `commit_staged`.
  - `nodes.commit_green(ctx, state, message, g: GateResult, own=())` — `commit(..., gated=g.tree, own=own)` then `state["committed_test_count"] = g.count`.

- [ ] **Step 1: Write the failing tests** (each builds a repo with a contract `{"test_cmd": "python3 -m unittest discover -s tests", "run_cmd": "true"}` committed, then a change):

```python
class GateOnExport(Base):
    def test_an_ignored_file_cannot_change_the_result(self):
        # broken app.py tracked; tests/helpers/.gitignore '*' + a module that swallows assertion errors; a dir named zz.pyc with conftest
        ...; g = nodes.gate(self.ctx(), self.state)
        self.assertFalse(g.ok)                                   # the export has neither

    def test_a_test_that_needs_an_ignored_file_is_red_not_a_crash(self):
        ...; self.assertFalse(g.ok); self.assertIn("FileNotFoundError", g.output_tail)

    def test_a_tree_problem_is_a_red_gate_that_keeps_the_work(self):
        write(self.ws, "docs/build/CLAUDE.md", "x"); g = nodes.gate(self.ctx(), self.state)
        self.assertFalse(g.ok); self.assertIn("not committable", g.reason)
        self.assertTrue((self.ws / "docs/build/CLAUDE.md").exists())

    def test_setup_cmd_runs_once_per_tree_and_its_failure_is_the_reason(self):
        # contract with setup_cmd writing a marker counted in a file under the fake setup home
        ...

    def test_a_contract_that_differs_from_the_pinned_one_is_refused(self): ...

    def test_commit_green_refuses_a_workspace_that_changed_after_the_gate(self):
        g = nodes.gate(ctx, state); write(self.ws, "late.py", "x")
        with self.assertRaises(NodeError): nodes.commit_green(ctx, state, "m", g)
        self.assertEqual(gitops.git(self.ws, "diff", "--cached", "--name-only"), "")   # unstaged again

    def test_commit_green_allows_the_orchestrators_own_issue_file(self):
        g = nodes.gate(ctx, state); write(self.ws, "issues/001-a.md", "status: done\n")
        nodes.commit_green(ctx, state, "m", g, own=("issues/001-a.md",))

    def test_every_commit_is_tree_checked_even_without_a_gate(self):
        write(self.ws, ".claude/settings.json", "{}")
        with self.assertRaises(NodeError): nodes.commit(ctx, "docs")
        self.assertEqual(gitops.head_tree(self.ws), self.before)

    def test_a_previously_tracked_protected_file_is_named_and_can_be_removed(self): ...
```

Write the `...` bodies in full when implementing; the assertions shown are the required ones.

- [ ] **Step 2: Run; expect failure.**
- [ ] **Step 3: Implement.** In `implement`, pass `own=(f"issues/{issue.name}",)` where the issue status is set before `commit_green`; `wip:` commits pass no `own`. In `ship`, `commit_green(ctx, state, msg, g)`. Leave `discard`, `purge`, `settle` and the walks in place for now (Task 5 removes them); `nodes.commit` no longer calls `content_tamper` or `staged_problem`.
- [ ] **Step 4: Adapt existing tests that call `run_gate(ws, …)` or expect tamper-discard from the gate; run the full suite and `sandbox-check`.** Report how many existing tests were changed and how many deleted, by class.
- [ ] **Step 5: Commit** — `git commit -m "feat: the gate runs on an export of the staged tree; every commit is tree-checked"`.

---

### Task 4: Scenarios and judging sessions see only an export of HEAD

**Files:**
- Modify: `factory/nodes.py` (`call`, `run_holdouts`, `review`, `holdout`, `plan_review`, `ship`), `factory/holdout.py` (`run_scenarios`)
- Test: `tests/test_factory.py` (new class `JudgesOnExport`)

**Interfaces:**
- Consumes: `export.prepared`, `export.view`, `gitops.head_tree`.
- Produces:
  - `nodes.call(..., cwd: Path | None = None, throwaway: bool = False, ...)` — `cwd` defaults to `ctx.ws`; with `throwaway` the session policy is `export.view(policy, ctx.ws)` (private home as today). The existing `overlay=` parameter keeps its meaning relative to `cwd`.
  - `holdout.run_scenarios(directory: Path, scenarios, timeout, sandbox)` — no bytecode purge, no `changed_files`/`discard_uncommitted`; with a sandbox each scenario runs through an ephemeral view; without one the caller passes a disposable export.
  - `review`: `tree = head_tree`; `g = gate(ctx, state, tree)`; scenarios and the review session use the same prepared export (with setup); the session is called with `cwd=exp, throwaway=True`; the `ignored_files` variable, `changed()`/`discard()`/`settle()` after the session are removed. Review documents and issue files are still written to `ctx.ws` by the orchestrator and committed with `nodes.commit`.
  - `holdout` (the writer): `cwd` is a plain export of `HEAD` (`setup_cmd=None`), `overlay=<export>/.factory/holdout`; the scenarios are read from there with `safefs` and moved to the store as today.
  - `plan_review`: `cwd` is a plain export of `HEAD`, `throwaway=True`.

- [ ] **Step 1: Write the failing tests** — with a fake `ctx.llm` that records `cwd` and the policy it was given, and writes a marker file in its cwd:

```python
class JudgesOnExport(Base):
    def test_the_reviewer_runs_in_an_export_of_head_not_the_workspace(self):
        # ws holds an untracked .claude/settings.json and an ignored tests/helpers; HEAD does not
        ...; self.assertNotEqual(seen["cwd"], self.ws)
        self.assertFalse((seen["cwd"] / ".claude").exists()); self.assertTrue(seen["policy"].ephemeral)
        self.assertEqual(seen["policy"].git_dir, self.ws / ".git")

    def test_uncommitted_workspace_changes_do_not_reach_the_review_gate_or_scenarios(self): ...
    def test_the_holdout_writer_sees_head_and_its_scenarios_still_reach_the_store(self): ...
    def test_plan_review_runs_on_a_plain_export(self): ...
    def test_scenarios_never_touch_the_workspace(self):       # ws mtime/status identical before and after
        ...
    def test_with_the_sandbox_off_each_use_gets_a_fresh_export_that_is_deleted(self): ...
```

- [ ] **Step 2: Run; expect failure.**
- [ ] **Step 3: Implement.** Remove `$ignored_files` and its fence from `prompts/review.md`.
- [ ] **Step 4: Full suite and `sandbox-check`.**
- [ ] **Step 5: Commit** — `git commit -m "feat: hidden scenarios and judging sessions run on an export of HEAD"`.

---

### Task 5: Remove the workspace tamper layer; README states G1–G6

**Files:**
- Modify: `factory/gate.py`, `factory/gitops.py`, `factory/nodes.py`, `factory/holdout.py`, `README.md`, `prompts/review.md`, `tests/test_factory.py`

**Interfaces:**
- Produces: `gitops.reset_worktree(ws: Path) -> None` — removes every top-level entry of `ws` except `.git` with `safefs.remove`, then `git reset --hard -q` (which rewrites the tracked files from `HEAD`). `nodes.discard(ctx)` becomes a call to it.

- [ ] **Step 1: Test first** — `reset_worktree` on a workspace holding: a tree deeper than `PATH_MAX`, a mode-000 directory, a FIFO, a non-UTF-8 name, an ignored directory with its own `.gitignore`, a nested repository → afterwards `git status --porcelain --ignored` is empty and the tracked files are back.
- [ ] **Step 2: Implement it, then delete** (with their tests): `gate.protected_paths`, `escaping_symlinks`, `_venv_python_link`, `_venv_exempt`, `_resolves_out`, `_escapes`, `_leaves`, `_inside`, `ignored_dirs`, `_pruned`, `staged_problem`, `_staged_problem`, `purge`, `clean_bytecode`, `content_tamper`, `_content_tamper`, `tampered`, `_tampered`, `_unexaminable`; `gitops.staged`, `blob_sizes`, `ignored_paths`, `ignored_listing`, `ignored_dirs`, `self_ignoring_root_dirs`, `hidden_gitignores`, the `verify=` parameter of `gitops.commit` (and `gitops.commit` itself if nothing calls it); `nodes.settle`, `ignored_section`, `IGNORED_*`. Keep, as hygiene called only from `stage_all`: `gitops.sweep`, `strip_nested`, `nested_repos`, `remove_overlimit`, `gate.oversized`, and `safefs.walk`. Grep for every deleted name afterwards; none may remain in `factory/` or `prompts/`.
- [ ] **Step 3: README.** Replace the tamper and ignore-rule paragraphs (currently ~lines 160–290 of the Sandbox section) with: the Roles table, the six guarantees word for word from this plan, the non-goals as limits, `setup_cmd`, and the export's location. Keep the containment and login sections. Then read every sentence of the section against the code.
- [ ] **Step 4: Full suite, `sandbox-check`, and report:** test count before/after, lines of `factory/gate.py`, `gitops.py`, `nodes.py` before/after.
- [ ] **Step 5: Commit** — `git commit -m "refactor: the workspace tamper walks are gone; the README states the six guarantees"`.

---

### Task 6: Verification

- [ ] **Step 1:** Full suite and `./bin/factory sandbox-check`.
- [ ] **Step 2: Tracer A (no dependencies)** — `./bin/factory new --slug tracer-export1 --profile cheap --budget 2 "a CLI that converts CSV to JSON"`; expect SHIPPED.
- [ ] **Step 3: Tracer B (a dependency)** — `./bin/factory new --slug tracer-export2 --profile cheap --budget 3 "a CLI that renders a Markdown file to HTML using the markdown-it-py package"`; expect a contract with a `setup_cmd` that builds a virtualenv in the workspace, and SHIPPED. If `python3 -m venv` is unavailable on this machine (it was on 2026-11-14: no `ensurepip`), record that and use `uv venv` in `home_readable` or report the blocker; do not weaken the sandbox to make it pass.
- [ ] **Step 4:** Opus review by the protocol above (graded against G1–G6, at most two rounds).
- [ ] **Step 5:** Report to the user: guarantees held or not, what remains, measured gate time per attempt before and after (from the tracer logs).

## Open costs and unknowns (decide during execution, report to the user)

- **Setup time.** `setup_cmd` runs once per distinct tree. With package caches in the persistent setup home this should be seconds for small projects, but it is unmeasured. If Tracer B shows more than ~60 s per attempt, the follow-up is a dependency layer keyed by the lockfile hash — not part of this plan.
- **Virtualenvs on this machine.** `python3 -m venv` does not work here; Tracer B depends on a working alternative.
- **Test churn.** A large share of the 531 tests cover code this plan deletes; Task 3 and Task 5 report the numbers.
