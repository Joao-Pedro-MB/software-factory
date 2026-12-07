# Holdout Acceptance Scenarios Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the factory an acceptance check the implementer cannot see or edit: scenarios derived from the PRD, stored outside the build repo, executed by the orchestrator, and reported back as pass/fail only.

**Architecture:** A new `holdout` node runs after `scaffold`. A fresh agent session (a different model from the implementer) turns the PRD's acceptance criteria into a declarative `scenarios.json`: shell commands against the app's public interface plus expected exit codes and output. The orchestrator validates the file, moves it out of the workspace into a store the build agents are never told about, and runs the scenarios itself at `review` and `ship`. No agent-written runner code exists; the orchestrator is the runner. The reviewer and implementer only ever see scenario ids, titles and pass/fail.

**Tech Stack:** Python 3.11+ standard library (`subprocess`, `tempfile`, `json`, `unittest`), git, the `claude` CLI.

**Spec:** `reports/Claude autonomous development state of art.md`, section "What this means for a graph runner built on `claude -p`", first recommendation (holdout scenarios, protected gate inputs, re-run at ship). Builds on `docs/superpowers/plans/2026-11-14-gate-hardening.md`, already merged.

## Design decisions

- **Declarative scenarios, orchestrator-run.** A scenario is data, not code: `cmd`, optional `stdin` and fixture `files`, and an `expect` block. This is language-agnostic, needs no per-toolchain runner, and leaves nothing for an implementer to game. Limit: only behaviour observable from a shell command is covered. Criteria that cannot be expressed that way are listed by the holdout agent under `uncovered` and shown in the report.
- **Written before the code exists.** Scenarios come from the PRD's Interface section and the contract's `run_cmd`, so they cannot be validated when written. A wrong scenario must not deadlock the run, therefore:
- **Soft gate with teeth.** A failing scenario does not block shipping by itself. At review, every failing scenario must be either covered by a reviewer finding or disputed by the reviewer with evidence; any failing scenario that is neither becomes an issue automatically (id and title only). The existing `max_review_rounds` bound still applies. The ship report always states the pass rate and the failing and disputed ids.
- **Secrecy is by placement, not by sandbox.** The store lives outside the workspace and outside `builds_dir`, its path is never written into `state.json` or any prompt, and the holdout session's own log is moved there too. An agent with Bash could still find it by searching the home directory; closing that needs the sandbox plan (`denyRead`), which is next.
- **Degrade, don't fail.** If the holdout agent cannot produce a valid file within the node's retries, the run continues without holdouts and records `holdout_skipped` under "Bounds reached".

## Global Constraints

- Standard library only; no new dependencies.
- Tests use `unittest` and the existing `FakeLLM`; no test invokes the real `claude` binary. Run all: `python3 -m unittest discover -s tests 2>&1 | tail -20` (71 tests pass before this plan).
- Work on a branch `feat/holdout-scenarios`. Stage files by name; never stage `config.toml` as a whole (it carries an unrelated uncommitted `builds_dir` edit — stage only this plan's hunks), `reports/` or `research_notes/`.
- Conventional commits ending with a `Co-Authored-By:` line for the model doing the work.
- A `state.json` from before this plan must resume: no store on disk means holdouts are silently skipped.
- Nothing derived from a scenario's `cmd`, `stdin`, `files` or `expect` may reach the workspace, `state.json`, a prompt, or a workspace log. Only `id`, `title` and pass/fail may.
- Scenario ids match `^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$`. Scenario count is capped at `max_holdout_scenarios` (default 40); extra scenarios are dropped with a log line.

## Review Focus

1. **A scenario command that hangs or forks.** It must be killed with its whole process group after `holdout_scenario_timeout_s` and count as a failure, not stall the run. Test in Task 2.
2. **A scenario that writes into the workspace.** Files it creates or changes in the repo must be gone afterwards, and committed work must be untouched. Test in Task 2.
3. **Output that is not UTF-8 or is very large.** Decoding must not raise; captured output is capped at 1 MB per stream. Test in Task 2.
4. **Reusing a slug.** A new run with the slug of an earlier, deleted build must not pick up the old scenarios. Test in Task 3.
5. **Leak through the review issue.** An auto-created issue for a failing scenario must contain its id and title and nothing from `cmd`, `stdin`, `files` or `expect`. Test in Task 4.

## File Structure

| File | Change | Responsibility |
|---|---|---|
| `factory/holdout.py` | create | Scenario schema validation, the external store, the scenario runner |
| `factory/nodes.py` | modify | `holdout` node; holdout runs in `review` and `ship`; auto-issues; report section; graph wiring |
| `factory/cli.py` | modify | `Ctx.holdout_store` property |
| `prompts/holdout.md` | create | Instructions for the holdout agent |
| `prompts/prd.md`, `prompts/review.md` | modify | Criterion ids and outside-observable criteria; holdout results for the reviewer |
| `config.toml` | modify | `use_holdouts`, `holdout_dir`, limits, model and effort for the node |
| `tests/test_factory.py` | modify | `HoldoutSchema`, `HoldoutRunner`, `HoldoutNode`, `HoldoutReview` classes |
| `README.md` | modify | Graph diagram, node table, the holdout section |

---

### Task 1: Scenario schema and validation

**Files:**
- Create: `factory/holdout.py`
- Test: `tests/test_factory.py`

**Interfaces:**
- Produces: `holdout.validate(data: object, max_scenarios: int) -> dict` — returns `{"scenarios": [...], "uncovered": [str, ...]}` normalised, or raises `ValueError` naming the first problem.
- A scenario after validation: `{"id": str, "title": str, "cmd": str, "stdin": str, "files": {str: str}, "expect": dict}`.
- Allowed `expect` keys: `exit_code` (int), `stdout` (str, exact), `stdout_contains` (list[str]), `stdout_json` (any JSON value, compared after parsing), `stderr_contains` (list[str]), `files` ({relative path under the scenario temp dir: exact content}).

- [ ] **Step 1: Write the failing tests** (new class `HoldoutSchema(unittest.TestCase)`)

```python
from factory import holdout

OK = {"id": "US-1.1", "title": "converts a file", "cmd": "echo hi", "expect": {"exit_code": 0, "stdout": "hi\n"}}

def test_valid_file_is_normalised(self):
    out = holdout.validate({"scenarios": [OK], "uncovered": ["US-9.1 needs a browser"]}, 40)
    self.assertEqual(out["scenarios"][0]["stdin"], "")
    self.assertEqual(out["scenarios"][0]["files"], {})
    self.assertEqual(out["uncovered"], ["US-9.1 needs a browser"])

def test_rejections(self):
    bad = [
        ({"scenarios": []}, "at least one"),
        ({"scenarios": [OK, OK]}, "duplicate id"),
        ({"scenarios": [{**OK, "id": "../x"}]}, "id"),
        ({"scenarios": [{**OK, "cmd": "  "}]}, "cmd"),
        ({"scenarios": [{**OK, "expect": {}}]}, "expect"),
        ({"scenarios": [{**OK, "expect": {"stdout_matches": "x"}}]}, "stdout_matches"),
        ({"scenarios": [{**OK, "files": {"../evil": "x"}}]}, "files"),
        ({"scenarios": [{**OK, "files": {"/abs": "x"}}]}, "files"),
        ({"scenarios": [{**OK, "expect": {"exit_code": "0"}}]}, "exit_code"),
        ([OK], "object"),
    ]
    for data, word in bad:
        with self.assertRaises(ValueError, msg=str(data)) as e:
            holdout.validate(data, 40)
        self.assertIn(word, str(e.exception))

def test_extra_scenarios_are_dropped(self):
    many = [{**OK, "id": f"S-{i}"} for i in range(5)]
    self.assertEqual(len(holdout.validate({"scenarios": many}, 3)["scenarios"]), 3)
```

- [ ] **Step 2: Run to verify they fail** — `python3 -m unittest tests.test_factory.HoldoutSchema -v` — Expected: ImportError.
- [ ] **Step 3: Implement `validate`.** Fixture file names and `expect.files` keys must be relative, contain no `..` segment, and not start with `/`. `title` is required and non-empty. Unknown top-level scenario keys are an error.
- [ ] **Step 4: Run all tests** — Expected: pass.
- [ ] **Step 5: Commit** — `feat: holdout scenario schema`.

---

### Task 2: Scenario runner

**Files:**
- Modify: `factory/holdout.py`
- Test: `tests/test_factory.py`

**Interfaces:**
- Consumes: validated scenarios (Task 1); `gitops.changed_files`, `gitops.discard_uncommitted`.
- Produces: `holdout.run_scenarios(ws: Path, scenarios: list[dict], timeout: int) -> list[dict]` — one `{"id", "title", "ok": bool, "why": str}` per scenario, in order. `why` is for the human-facing results file only.
- Execution contract, per scenario: a fresh temp directory; fixture `files` written into it; the command run with `shell=True`, `cwd=ws`, its own process group, `stdin` piped, environment = current environment plus `HOLDOUT_TMP=<temp dir>`, `CI=1`, `NO_COLOR=1`; output decoded as UTF-8 with `errors="replace"` and truncated to 1,000,000 characters per stream; the temp directory removed afterwards.
- After all scenarios: if the workspace was clean before the run and is not clean now, call `gitops.discard_uncommitted(ws)`. If it was already dirty before the run, leave it untouched (never discard work the runner did not create). Callers only run holdouts on a clean tree: Task 4 runs them right after a commit.

- [ ] **Step 1: Write the failing tests** (new class `HoldoutRunner(Base)`; `setUp` does `gitops.init`, writes one file, commits)

```python
def run1(self, **sc):
    s = holdout.validate({"scenarios": [{"id": "S-1", "title": "t", **sc}]}, 40)["scenarios"]
    return holdout.run_scenarios(self.ws, s, timeout=5)[0]

def test_exit_code_and_exact_stdout(self):
    self.assertTrue(self.run1(cmd="printf 'hi\\n'", expect={"exit_code": 0, "stdout": "hi\n"})["ok"])
    r = self.run1(cmd="printf 'hi'", expect={"stdout": "hi\n"})
    self.assertFalse(r["ok"]); self.assertIn("stdout", r["why"])
    self.assertFalse(self.run1(cmd="exit 3", expect={"exit_code": 0})["ok"])

def test_contains_json_and_stderr(self):
    self.assertTrue(self.run1(cmd="echo '{\"a\": [1, 2]}'", expect={"stdout_json": {"a": [1, 2]}})["ok"])
    self.assertFalse(self.run1(cmd="echo nope", expect={"stdout_json": {"a": 1}})["ok"])
    self.assertTrue(self.run1(cmd="echo 'app: error: bad' >&2; exit 2",
                              expect={"exit_code": 2, "stderr_contains": ["app: error:"]})["ok"])
    self.assertFalse(self.run1(cmd="echo abc", expect={"stdout_contains": ["abc", "zzz"]})["ok"])

def test_stdin_and_fixture_files(self):
    self.assertTrue(self.run1(cmd="cat", stdin="a,b\n", expect={"stdout": "a,b\n"})["ok"])
    self.assertTrue(self.run1(cmd='cat "$HOLDOUT_TMP/in.csv"', files={"in.csv": "x\n"},
                              expect={"stdout": "x\n"})["ok"])
    self.assertTrue(self.run1(cmd='printf done > "$HOLDOUT_TMP/out.txt"',
                              expect={"files": {"out.txt": "done"}})["ok"])

def test_hanging_command_is_killed_and_fails(self):          # Review Focus 1
    t = time.time()
    r = holdout.run_scenarios(self.ws, holdout.validate({"scenarios": [
        {"id": "S-1", "title": "t", "cmd": "sleep 30 & sleep 30", "expect": {"exit_code": 0}}]}, 40)["scenarios"], timeout=1)[0]
    self.assertFalse(r["ok"]); self.assertIn("timed out", r["why"]); self.assertLess(time.time() - t, 10)

def test_workspace_is_left_clean(self):                       # Review Focus 2
    self.run1(cmd="echo junk > stray.txt; echo changed >> tracked.txt", expect={"exit_code": 0})
    self.assertEqual(gitops.changed_files(self.ws), [])
    self.assertFalse((self.ws / "stray.txt").exists())

def test_binary_and_huge_output_do_not_raise(self):           # Review Focus 3
    self.assertFalse(self.run1(cmd="printf '\\377\\376'", expect={"stdout": "x"})["ok"])
    self.assertTrue(self.run1(cmd="head -c 3000000 /dev/zero | tr '\\0' a", expect={"exit_code": 0})["ok"])
```

- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement `run_scenarios`.** Reuse the process-group kill pattern from `gate.run_cmd`. `why` names the first failed expectation and shows at most 300 characters of actual versus expected.
- [ ] **Step 4: Run all tests** — Expected: pass.
- [ ] **Step 5: Commit** — `feat: orchestrator-run holdout scenarios`.

---

### Task 3: The store and the `holdout` node

**Files:**
- Modify: `factory/holdout.py`, `factory/nodes.py`, `factory/cli.py`, `config.toml`, `prompts/prd.md`
- Create: `prompts/holdout.md`
- Test: `tests/test_factory.py`

**Interfaces:**
- Produces: `Ctx.holdout_store -> Path | None` — `Path(cfg["holdout_dir"]).expanduser() / ws.name` when `cfg.get("use_holdouts")`, else `None`. Never stored in state.
- Produces: `holdout.save(store: Path, data: dict) -> None`, `holdout.load(store: Path | None) -> dict | None` (None when the store or file is absent), `holdout.reset(store: Path) -> None` (delete the store directory if present).
- Produces: `nodes.HOLDOUT_FILE = ".factory/holdout/scenarios.json"`; node `holdout(ctx, state) -> "issues"`; state key `holdout: {"total": int, "uncovered": list[str]}`.
- Graph: `scaffold` returns `"holdout"` when `ctx.holdout_store` is set, else `"issues"`.

- [ ] **Step 1: Write the failing tests** (new class `HoldoutNode(Base)`; `setUp` sets `self.cfg["holdout_dir"]` to a temp path and `self.cfg["use_holdouts"] = True`; `Base.run_factory` builds `Ctx` from `self.cfg`; the default `happy_script` gains a `holdout` entry that writes a one-scenario file whose command passes)

```python
def test_scenarios_leave_the_workspace_and_never_enter_git(self):
    state, ctx = self.run_factory(happy_script())
    self.assertEqual(state["node"], END)
    self.assertFalse((self.ws / ".factory/holdout").exists())
    self.assertEqual(holdout.load(ctx.holdout_store)["scenarios"][0]["id"], "S-1")
    self.assertNotIn("scenarios.json", gitops.git(self.ws, "log", "--all", "--name-only", "--format="))
    self.assertEqual(state["holdout"]["total"], 1)
    self.assertNotIn("SECRET-MARKER", ctx.state_path.read_text())      # the fake scenario's cmd contains it
    self.assertEqual(list(ctx.log_dir.glob("*-holdout.json")), [])     # session log moved to the store

def test_call_order_includes_holdout_after_scaffold(self):
    self.run_factory(happy_script())
    self.assertEqual(self.llm.calls[4:6], ["scaffold", "holdout"])

def test_disabled_means_no_holdout_node(self):
    self.cfg["use_holdouts"] = False
    state, ctx = self.run_factory(happy_script())
    self.assertNotIn("holdout", self.llm.calls)
    self.assertIsNone(ctx.holdout_store)

def test_invalid_file_is_retried_then_skipped_not_failed(self):
    bad = lambda ws, n: (write(ws, HOLDOUT_FILE, '{"scenarios": []}'), {"summary": "x"})[1]
    state, ctx = self.run_factory(happy_script(holdout=bad), max_node_retries=1)
    self.assertEqual(state["node"], END)
    self.assertEqual(self.llm.calls.count("holdout"), 2)
    self.assertIn("holdout_skipped", state["bounds_hit"])
    self.assertIsNone(holdout.load(ctx.holdout_store))

def test_holdout_agent_may_only_write_its_file(self):
    def h(ws, n):
        write(ws, HOLDOUT_FILE, json.dumps({"scenarios": [PASSING]}))
        if n == 1: write(ws, "src/app.py", "x = 1\n")
        return {"summary": "x"}
    self.run_factory(happy_script(holdout=h))
    self.assertEqual(self.llm.calls.count("holdout"), 2)

def test_reused_slug_starts_with_an_empty_store(self):         # Review Focus 4
    store = Path(self.cfg["holdout_dir"]) / self.ws.name
    holdout.save(store, {"scenarios": [{"id": "OLD"}], "uncovered": []})
    self.cfg["use_holdouts"] = False
    state, ctx = self.run_factory(happy_script())
    self.assertFalse(store.exists())
```

- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement**

- `intake` calls `holdout.reset(...)` on `Path(cfg["holdout_dir"]).expanduser() / ws.name` whenever `holdout_dir` is configured, regardless of `use_holdouts`.
- `holdout` node, in order: `call(ctx, state, "holdout", "holdout", DONE, WRITE, max_scenarios=...)`; move the session log `ctx.log_dir/NNN-holdout.json` into the store (so nothing the agent wrote in its summary stays in the workspace); `require_only(ctx, HOLDOUT_FILE)`; parse and `validate`; `save` to the store; delete `.factory/holdout/` from the workspace; set `state["holdout"]`; return `"issues"`. On a missing or invalid file: delete `.factory/holdout/`, and if `state["retries"].get("holdout", 0) >= ctx.cfg["max_node_retries"]` call `bound_hit(state, "holdout_skipped")` and return `"issues"`, else raise `NodeError` with the validation message.
- `.factory/holdout/` is added to the `.gitignore` that `intake` writes, as a second line of defence against a commit.
- `config.toml`:

```toml
# Hidden acceptance scenarios: written from the PRD by a separate session, stored
# outside the build repo, run by the orchestrator at review and ship.
use_holdouts = true
holdout_dir = "~/.local/state/software-factory/holdouts"
max_holdout_scenarios = 40
holdout_scenario_timeout_s = 30
```

plus `holdout = "claude-opus-5-5"` under `[models]` and `holdout = "high"` under `[effort]`.

- `prompts/prd.md`, section 2: criteria are numbered `US-<story>.<n>`, and each must be checkable from outside the process: an exact command, its input, and the expected exit code and output.
- `prompts/holdout.md` must say, in this order: you are writing hidden acceptance checks and the team building the app will never see this file; read `docs/PRD.md` (Interface and acceptance criteria) and `run_cmd` in `.factory/contract.json`; write only `.factory/holdout/scenarios.json`; the exact JSON shape with one worked example covering `files`, `stdin`, `$HOLDOUT_TMP` and each `expect` key; rules — one scenario per acceptance criterion, id = the criterion id, title = a one-line restatement of the criterion with no expected values in it, commands use only the documented interface, write any output files under `$HOLDOUT_TMP`, prefer `stdout_json` or `stdout_contains` over exact `stdout` unless the PRD fixes the bytes, at most `$max_scenarios`; list criteria that cannot be checked from a shell command under `uncovered`; the returned summary must state only how many scenarios were written.

- [ ] **Step 4: Run all tests** — Expected: pass. Update `HappyPath.test_idea_to_tagged_release` only if its call list changes (it should not: `Base` leaves `use_holdouts` off unless a test turns it on; make `load_config` in tests default it off by setting `self.cfg["use_holdouts"] = False` in `Base.setUp`).
- [ ] **Step 5: Commit** — `feat: holdout node and external scenario store`.

---

### Task 4: Run holdouts at review and ship

**Files:**
- Modify: `factory/nodes.py` (`REVIEW` schema, `review`, `ship`), `prompts/review.md`, `README.md`
- Test: `tests/test_factory.py`

**Interfaces:**
- Consumes: `holdout.load`, `holdout.run_scenarios`, `Ctx.holdout_store`.
- Produces: `nodes.run_holdouts(ctx, state, stage: str) -> list[dict] | None` — None when there is no store; otherwise runs, writes the full results (including `why`) to `<store>/results-<stage>.json`, sets `state["holdout"]["passed"]` and `state["holdout"]["failing"] = [{"id", "title"}]`, and returns the results.
- `REVIEW` schema gains optional array `holdout_disputes`, items `{"id": str, "reason": str, "evidence": str}`; each finding gains optional `holdout_ids: [str]`.
- State key `holdout.disputed: [{"id", "reason"}]`.

- [ ] **Step 1: Write the failing tests** (new class `HoldoutReview(Base)`, holdouts on; helper `scen(id, ok)` builds a scenario whose command exits 0 or 1 and contains the string `SECRET-MARKER`)

```python
def test_undisputed_failure_becomes_an_issue_without_leaking(self):     # Review Focus 5
    script = happy_script(holdout=writes([scen("US-1.1", True), scen("US-2.3", False)]))
    state, ctx = self.run_factory(script, max_review_rounds=1)
    issue = next(p for p, _ in list_issues(self.ws) if "us-2-3" in p.name)
    text = issue.read_text()
    self.assertIn("US-2.3", text)
    self.assertNotIn("SECRET-MARKER", text)
    self.assertNotIn("exit_code", text)
    self.assertIn("SECRET-MARKER", (ctx.holdout_store / "results-review-1.json").read_text() + 
                  (ctx.holdout_store / "scenarios.json").read_text())

def test_dispute_with_evidence_prevents_the_issue(self):
    review = lambda ws, n: {"verdict": "ship", "summary": "s", "findings": [],
                            "holdout_disputes": [{"id": "US-2.3", "reason": "PRD says exit 1", "evidence": "ran X, got 1"}]}
    state, _ = self.run_factory(happy_script(holdout=writes([scen("US-2.3", False)]), review=review))
    self.assertEqual(self.llm.calls.count("review"), 1)
    self.assertEqual(state["holdout"]["disputed"][0]["id"], "US-2.3")

def test_dispute_without_evidence_does_not_count(self):
    review = lambda ws, n: {"verdict": "ship", "summary": "s", "findings": [],
                            "holdout_disputes": [{"id": "US-2.3", "reason": "meh", "evidence": " "}]}
    state, _ = self.run_factory(happy_script(holdout=writes([scen("US-2.3", False)]), review=review), max_review_rounds=2)
    self.assertEqual(self.llm.calls.count("review"), 2)

def test_finding_that_names_the_scenario_covers_it(self):
    f = {"severity": "major", "title": "t", "detail": "d", "evidence": "ran it", "holdout_ids": ["US-2.3"]}
    review = lambda ws, n: {"verdict": "changes", "summary": "s", "findings": [f] if n == 1 else []}
    self.run_factory(happy_script(holdout=writes([scen("US-2.3", False)]), review=review), max_review_rounds=1)
    self.assertEqual(len([p for p, _ in list_issues(self.ws) if "us-2-3" in p.name]), 0)

def test_report_states_pass_rate_failing_and_uncovered(self):
    script = happy_script(holdout=writes([scen("US-1.1", True), scen("US-2.3", False)], uncovered=["US-9.1 needs a browser"]))
    self.run_factory(script, max_review_rounds=1)
    report = (self.ws / "docs/FACTORY-REPORT.md").read_text()
    self.assertIn("Holdout scenarios: 1/2 passing", report)
    self.assertIn("US-2.3", report); self.assertIn("US-9.1 needs a browser", report)
    self.assertNotIn("SECRET-MARKER", report)

def test_all_passing_changes_nothing(self):
    state, _ = self.run_factory(happy_script(holdout=writes([scen("US-1.1", True)])))
    self.assertEqual(self.llm.calls.count("review"), 1)
    self.assertEqual(state["holdout"]["failing"], [])

def test_old_state_without_a_store_still_ships(self):
    state, ctx = self.run_factory(happy_script(), max_implement_runs=1)
    old = json.loads(ctx.state_path.read_text()); old.pop("holdout", None); old["node"] = "review"
    shutil.rmtree(ctx.holdout_store)
    state, _ = self.run_factory(happy_script(), state=old)
    self.assertEqual(state["node"], END)
```

- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement**

- `review`: after the gate and before the agent call, `results = run_holdouts(ctx, state, f"review-{rnd}")`. Pass the prompt a `holdout_report` variable: one line per scenario, `- <id>: PASS|FAIL — <title>`, or `(no holdout scenarios for this run)`.
- After the reviewer returns and evidence downgrades are applied: `covered` = ids listed in `holdout_ids` of any blocker or major finding; `disputed` = disputes with non-blank `evidence` whose id is a failing id. For every failing scenario in neither set, append a synthetic serious finding (severity `major`, title `Holdout scenario <id> fails: <title>`, detail `The orchestrator's hidden acceptance check for this PRD criterion fails. Re-read the criterion in docs/PRD.md and make the behaviour match it exactly. The check itself is not available.`, evidence `orchestrator holdout run, round <n>`). Routing then proceeds exactly as today, so the round cap and issue creation are unchanged. Record disputes in `state["holdout"]["disputed"]` and in `docs/review-N.md` under `## Holdout disputes`.
- `ship`: after the final green commit and before the report, `run_holdouts(ctx, state, "ship")`. Report gains, when holdouts exist: `- Holdout scenarios: <passed>/<total> passing` in the header list, then sections `## Failing holdout scenarios`, `## Disputed holdout scenarios` (id and reason) and `## Acceptance criteria without a holdout` (the `uncovered` list), each only when non-empty.
- `prompts/review.md`: add the `$holdout_report` block after the gate output, with: "These are hidden acceptance checks run by the orchestrator; you cannot see their commands. For each FAIL, reproduce the criterion yourself from the PRD. If the app is wrong, write a finding and put the scenario id in `holdout_ids`. If the app matches the PRD and the check must be wrong, add it to `holdout_disputes` with the command you ran and its output. A failing check you neither cover nor dispute with evidence is sent back as an issue."
- `README.md`: add `holdout` to the graph diagram and node table, and a short "Hidden acceptance scenarios" section covering the store location, the soft-gate rule, the results files a person can read, and the secrecy limit.

- [ ] **Step 4: Run all tests** — Expected: pass.
- [ ] **Step 5: Commit** — `feat: run holdout scenarios at review and ship`.

---

### Task 5: End-to-end tracer

- [ ] **Step 1:** `python3 -m unittest discover -s tests 2>&1 | tail -5` — all pass.
- [ ] **Step 2 (manual, up to $4):** `bin/factory new --profile cheap --slug tracer-holdout "a CLI that converts CSV to JSON"`. Expected: `SHIPPED`; `~/.local/state/software-factory/holdouts/tracer-holdout/scenarios.json` exists with at least 5 scenarios; `runs/tracer-holdout/.factory/holdout` does not exist; `grep -r HOLDOUT_TMP runs/tracer-holdout --include='*' -l` finds nothing outside `.git`; the factory report has a `Holdout scenarios:` line.
- [ ] **Step 3:** Read `results-ship.json` in the store and judge the scenarios by hand: how many failures are real app defects and how many are wrong scenarios. Record both numbers in the commit message of a README note. This ratio decides whether the soft gate can later be tightened.

## Out of scope

- Hard-blocking ship on holdout failures (revisit after Task 5 Step 3 gives a false-failure rate from several runs).
- Scenarios for long-running services (start a server, then probe it) and for GUIs or browsers.
- Preventing a determined agent from finding the store on disk: that is the sandbox plan (`denyRead` on the holdout directory, `~/.ssh` and `~/.aws`).
