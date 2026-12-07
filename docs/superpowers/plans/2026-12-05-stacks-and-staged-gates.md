# Stacks and staged quality gates

Date: 2026-12-05. Status: design, being implemented slice by slice on branch `worktree-factory-quality-gates`.

## Goal

The factory should produce data-intensive applications in Python, Go or Kotlin whose quality is decided by the
orchestrator, not asserted by an agent: formatted, linted, type-checked, layered as designed, covered by tests that were
red before the code existed, and reviewed against a design rubric (SOLID, established patterns).

## What is wrong today (verified in the code at `4ba5fa9`)

- The gate is one command. `.factory/contract.json` holds a single `test_cmd`; static checks exist only when the scaffold
  agent chains them with `&&` (`prompts/scaffold.md` step 4). The orchestrator cannot tell which check failed, the agent
  chooses which checks exist and how strict their configuration is, and an inline suppression comment silences any of them.
- Only Python has ever been built. `go test` and Gradle print no count the gate understands, `SKIP_MARKERS` covers Python
  and JavaScript only, the Bash allowlist has no `java`/`gradle`, and an offline gate with an empty home cannot see a Go
  module cache or a Gradle home.
- Test-first is requested by `prompts/implement.md` and the `factory:tdd` skill, and verified nowhere: the gate runs once,
  on the final tree, and an issue passes with zero new tests.
- No prompt, skill or reviewer agent mentions design, coupling, schemas, migrations or idempotency, and
  `prompts/review.md` tells the reviewer not to report "what a linter would catch".

## Design principles

1. **The factory owns the definition of the gate.** For a supported language the commands, the tool configuration and the
   thresholds come from the factory repository, not from the agent that is judged by them. The agent makes the project
   conform.
2. **One stage, one verdict.** Each check is a named stage with its own exit code and output, so a red gate says
   "stage `lint` failed" and the retry is told exactly that.
3. **What an agent could weaken is pinned or scanned.** Tool configuration files are compared byte for byte with the
   factory's copy; inline suppression comments in added lines are a red gate, like skip markers are today.
4. **Deterministic first, judge second.** Whatever a tool can decide (format, types, complexity, import direction,
   coverage, red-before-green) is a gate stage. What no tool decides (is this abstraction appropriate, is this pattern
   misused) goes to a read-only design reviewer that must show evidence.
5. **Nothing changes for a build without a stack.** A contract with no `stack` key behaves exactly as today.

## Vocabulary

- **Stack**: a directory `stacks/<name>/` in the factory repository describing how one language is built and judged.
  (`profile` already means a cost profile in `config.toml`, so it is not reused.)
- **Stage**: one command of a stack's gate, with a name. Stages run in the order the stack lists them and the first red
  stage ends the gate.
- **Stack file**: a file under `stacks/<name>/files/` that the orchestrator copies into the build and pins.

## A stack on disk

```
stacks/python/
  stack.toml       # the definition below
  guide.md         # text given to the scaffold and implement sessions: layout, commands, what is pinned
  files/           # copied into the build root at the same relative path; pinned byte for byte
    ruff.toml
    ...
```

`stack.toml`:

```toml
name = "python"
setup_cmd = "uv sync --locked --all-groups"          # the contract's setup_cmd must be exactly this
test_paths = '(^|/)tests/'                           # regex: which paths are tests (for the red check)
skip_markers = '@pytest\.mark\.(skip|xfail)|...'     # regex over added lines: red when it matches
suppress_markers = '#\s*noqa|#\s*type:\s*ignore|...' # regex over added lines: red when it matches
bash_allow = ["Bash(uv *)", "Bash(.venv/bin/*)"]     # extra allowlist entries for code sessions of this stack
tools = ["uv", "python3"]                            # binaries that must be on PATH for a build of this stack to start

[[stage]]
name = "format"
cmd = ".venv/bin/ruff format --check ."

[[stage]]
name = "test"                                        # exactly one stage is named "test"
cmd = ".venv/bin/python -m pytest -q --cov --cov-branch --cov-report=term"
count = { pattern = '^(?:=+ )?(?:\d+ \w+, )*(\d+) passed', mode = "sum" }   # "sum": add the capture groups; "lines": count the matches
metrics = [ { name = "coverage", pattern = '^TOTAL.*?(\d+(?:\.\d+)?)%\s*$', min = 80.0 } ]   # any stage may have metrics
```

A stage sees the export as the setup left it and nothing an earlier stage wrote: every stage runs in its own throwaway
view, as the single test command does today. That is why a metric that needs the tests' own data (coverage) is read
from the output of the `test` stage, not from a later stage.

Validation when a stack is loaded (a bad stack is a configuration error that stops the run before anything is spent):
unknown keys refused; `name` equals the directory name; stage names unique and matching `[a-z][a-z0-9_-]*`; exactly one
stage named `test`, and it has a `count`; every regex compiles; `count.pattern` and `metric.pattern` have exactly one
capture group; metric names unique across the stack; `mode` is `sum` or `lines`; every stack file is a regular file and none of them is
`.factory/contract.json`.

## The contract with a stack

```json
{ "stack": "python", "test_cmd": "<the stack's test stage command>", "setup_cmd": "<the stack's setup_cmd>",
  "run_cmd": "...", "install_cmd": "..." }
```

- `stack` must name a stack allowed by `[quality] stacks` in `config.toml`.
- `test_cmd` must equal the command of the stack's `test` stage and `setup_cmd` the stack's `setup_cmd`, so everything that already reads the
  contract (the stop hook, the holdout runner, the prompts) keeps working and cannot drift from the gate. A mismatch is a
  red gate whose reason prints the expected value.
- `test_count_regex` is refused with a stack (the stack's `count` is used).
- The contract is pinned at scaffold as today, so the stack cannot change later.

## The staged gate

`_gate` for a tree whose contract has a stack, after the existing tree check, contract check and setup:

1. **Stack files.** Every stack file must be in the tree with exactly the factory's bytes (compared by git blob id).
   Red: `stack file <path> was changed or removed (it is the factory's: restore it with ...)`.
2. **Stages**, in order, each run as the test command is today (its own throwaway view of the export, offline, empty
   home), with the test timeout applied per stage. The first stage that exits non-zero ends the gate: red, reason `stage <name> failed
   (exit N)`, output tail of that stage.
3. **Count** from the `test` stage's output with the stack's `count` rule; the existing rules apply (a count was found,
   more than zero, not below `committed_test_count`).
4. **Metrics.** A stage with `metrics` must print, for each, a value its pattern finds (the last match counts; none
   found is red); below `min` is red: `coverage 71.4% is
   below the required 80%`. `[quality.min]` in `config.toml` may override a stack's `min` per metric name.
5. **Markers.** Added lines (as today, Markdown exempt) are scanned with the stack's `skip_markers` and
   `suppress_markers`; the built-in `SKIP_MARKERS` still applies. Stack files themselves are exempt (they are pinned).

`GateResult` gains `stage` (the name of the stage that decided a red result, `""` otherwise), `stages` (name, ok,
seconds per stage that ran) and `metrics` (name to value). The `gate` event carries `stage` and the metrics; committed
metrics are stored in `state["quality"]` and printed in `docs/FACTORY-REPORT.md` and `factory stats`.

## Where a stack comes from in a run

- `[quality]` in `config.toml`: `stacks = ["python", "go", "kotlin"]` (the allowed set; an empty list switches the
  feature off and every build is as today), `require_stack = false` (when true a contract without a stack is a red
  scaffold), and `[quality.min]` overrides.
- `factory new --stack go "..."` fixes the stack for a run (`state["stack"]`). Otherwise the `decide` session chooses:
  its prompt lists the allowed stacks and it names one on a line `Stack: <name>` in `docs/decisions.md`; the
  orchestrator reads that line after `decide` and stores `state["stack"]`. A missing or unknown name with
  `require_stack = true` fails the node (retried); with it false the run goes on without a stack.
- At intake the stack's `tools` are probed; a missing one fails the run before any session is paid for, naming it.
- Before the scaffold session the orchestrator copies the stack files into the workspace. The scaffold, implement and
  ship sessions get the stack's `bash_allow` entries; `$stack_guide` in the scaffold and implement prompts is the stack's
  `guide.md` (ship needs the allowlist, not the guide).

## The red check (test-first, verified)

After an implement attempt whose gate is green, and before it is committed, for a build with a stack:

1. `changed` = paths added or modified between HEAD's tree and the attempt's tree that match the stack's `test_paths`.
2. If the issue's frontmatter has `kind: refactor` or `kind: chore` (written by the `issues` session, never by the
   implementer), the check is skipped and recorded as `exempt`.
3. If `changed` is empty and the attempt changed any non-test, non-Markdown path: the attempt fails with `no test was
   added or changed: write the failing test first`.
4. Otherwise build the **tests-only tree**: HEAD's tree with the `changed` paths taken from the attempt's tree. Run the
   stack's setup and its `test` stage alone on an export of it. If that stage is green (exit 0) with a count not below
   the attempt's own count, the attempt fails with `the new tests pass without the implementation: they do not test
   this issue`. Any other outcome (non-zero exit, or a lower count) is the red we want.
5. The outcome (`red`, `exempt`, `no_tests`, `not_red`) is one `red_check` event, is kept per issue in
   `state["red_checks"]`, and appears in the report. A failed red check is a failed attempt: the work stays in the
   workspace and the reason is the next attempt's `previous_failure`.

Switch: `[quality] red_check = true`.

A red that comes from a compile error (Go and Kotlin tests that name a symbol that does not exist yet) counts. What the
red check cannot see, a test that asserts too little, is what the coverage floor, the review's test-quality checks and
(later) a mutation report are for.

As built (2026-12-05, slice 2). The check is in `nodes.red_check` and `nodes.red_checked`, which run in `implement` right after the
gate and turn a failed check into a red result (`stage` `red_check`), so every existing branch of `implement` handles it. Differences
from the text above:

- There are six outcomes, not four: `tests_only` (tests changed, no implementation did: nothing is run, the attempt passes) and
  `no_change` (neither changed) are added; `red` is split by `red_kind` (`ran` or `no_count`).
- "Non-test, non-Markdown path" is defined as: every other added, modified or deleted path except Markdown files, paths under
  `issues/`, `docs/` and `.factory/`, and the stack's own files. `changed` also leaves out Markdown files and a stack's own files, and a
  mode-only change of a test file is a changed path.
- A tests-only run that prints no count, or whose setup fails, or that times out, is `red` (`red_kind` `no_count`); a count is compared
  with the attempt's own with the stack's count rule.
- The stack definition is pinned in `state["stack_def"]` (definition, guide, files with bytes and modes), so nothing about a running
  build reads `stacks/` after the stack is chosen (see the README, "The run keeps its own copy").
- A build that has a stack validates `kind` in the `issues` node; one without a stack does not read it. The prompt text explaining
  `kind` is given only with the red check on.

As built (2026-12-05, hardening H1 to H4 and H6; the spec is `2026-12-05-stacks-hardening.md`). Where the build departs from it:

- H1: the added-lines scan diffs blob pairs in Python (a multiset of lines, so a moved line is not an added one) instead of parsing a tree
  diff; paths come from `diff-tree -z`. A line is LF-terminated, a CR before the LF dropped, a lone CR splits further, invalid UTF-8 decodes
  with replacement. A blob over 32 MB is an `Unscanned` pseudo-line and a red gate. The python stack adds the non-UTF-8 coding cookie to its
  `suppress_markers`.
- H2: the check after the setup is `export.verify_setup(dest, entries, outputs)` (blob ids, sizes, executable bits and link texts of the
  tree's own listing; nothing is followed). The outcome is the second word of the marker beside the export, not a file the setup could write.
  `setup_outputs` and `forbidden_paths` are keys of `stack.toml` (python: `.venv/`; go: `vendor/`). A stack with a `setup_cmd` and no
  `setup_outputs` has none: any added path is a red gate.
- H3: `count.mode = "one"` and a metric printed exactly once. The python stack counts in `one`. The go stack runs `go test -json` and counts raw
  pass events; the `\x16` framing byte of `test2json` is a forgery the stack cannot close, and the README says so.
- H4: `contract_of` takes whether stacks are allowed; the probe of a stack's tools runs `command -v` inside the command sandbox (a view of an
  empty directory, the PATH the stages get) and again at every resume (`nodes.tools_problem`). `stack_none` is an event and a flag in the state.
- H6: `neutral_paths`, an issue with `covers:` cannot be `refactor` or `chore` (only with the red check on), and the one extra attempt of
  `per_issue_holdout` is exempt (`why: hidden_hint`).
- Not built here: H5 (the toolbox, `factory stacks install/check`).

## Design quality

- Every stack fixes one layout: `domain` (pure: entities, invariants, no I/O), `application` (use cases and the ports
  they need; depends on `domain` only) and `adapters` (stores, files, HTTP, CLI; implements the ports), wired by a
  composition root. Dependencies point inward. Because the layout is fixed, the architecture rules (import-linter
  contracts, golangci `depguard`, Konsist tests) are stack files like any other: owned by the factory, pinned, and
  enforced by the stack's `arch` stage. `prompts/prd.md` is given the stack's layout so its Architecture section assigns
  each module to a layer, and an implementer who believes a rule is wrong uses the existing spec-conflict exit.
- A fourth read-only reviewer agent, `plugin/agents/design-reviewer.md`, judges what tools cannot: responsibilities per
  module, substitutability, interface size, dependency direction at the seams, pattern fit, data-model integrity. Each
  finding must cite `file:line`, name the principle, state the concrete consequence and propose the refactoring;
  `prompts/review.md` gets a "Design" item and its severity rules admit a design finding as `major` only with that
  evidence. Design findings become issues with `kind: refactor`.
- `prompts/plan_review.md` checks the PRD's architecture and data sections against the same rubric before any code
  exists.

## Data-intensive applications

- `prompts/decide.md` and `prompts/prd.md` ask for the data model and its invariants, input and output contracts, failure
  modes (malformed, duplicate, late, re-run), a volume and performance budget, and a test strategy by layer.
- A skill `plugin/skills/data-intensive/SKILL.md`: property-based tests for transformations, idempotency tests (run
  twice, same state), migration tests, boundary values, contract tests, and a real store instead of mocks.
- Services: `[services.postgres]` in `config.toml` pins an image by digest. A contract lists `"services": ["postgres"]`;
  the orchestrator starts the container outside the sandbox with no network and its Unix-socket directory bound into
  the gate sandbox, fresh per gate run. The docker socket never enters a sandbox.

## Proving the gates bite

Each stack ships a fixture project (`stacks/<name>/fixture/`) that is green under the stack, and seeded defects
(`stacks/<name>/defects/<stage>/`: an overlay of files) each of which must turn exactly its stage red. `factory stacks
check <name>` runs them with the real tools; the factory's own test suite runs the same check for every stack whose
tools are installed. A stack whose seeded defect passes is broken, whatever its configuration looks like.

## Slices

| slice | what | depends on |
|---|---|---|
| 1 | Stack loading and validation, contract `stack`, staged gate, stack files pinned, markers, count modes, metrics, `[quality]`, `--stack`, decide's `Stack:` line, tool probe, allowlist and guide plumbing; tested with a synthetic stack | none |
| 2 | The red check and issue `kind` | 1 |
| 3 | The three stacks (files, guide, fixture, seeded defects) and `factory stacks check` | 1 |
| 4 | Stack layout given to the PRD, design reviewer, review and plan-review rubric | 1, 3 |
| 5 | Data-intensive prompts and skill; Postgres service | 1 |
| 6 | Real builds: one data-intensive idea per stack, results recorded | 2 to 5 |
