# The mutation check: tests must notice when the code changes

Date: 2026-12-05. Follows the three hardening plans. It answers what they leave open and what the first real builds
showed:

- The red check of a new module is red by a collection error (`no_count`): it proves the module did not exist, not
  that a test asserts anything. Two of the three issues of the first build were red that way.
- "A test that asserts almost nothing passes every layer but the review" is the first accepted item of the second
  hardening.
- Every forgery the reviews found (a hook that swallows assertions, a runner that reports what it did not run) has one
  thing in common: the suite cannot fail. Rules about how that is spelled are endless; asking the suite to fail is one
  rule.

So, for a build with a stack, after every stage is green, the orchestrator changes the code a few times, one small
change at a time, and runs the tests on each change. A change no test notices is a survivor. Too many survivors is a red
gate, and the message lists them, which is the most useful thing a session can be told about its tests (the research
notes: `research_notes/Quality gates for Kotlin Go Python/data_intensive_and_agentic_tdd.md`, recommendation 5 and the
MutGen result that feeding survivors back raises the score).

## M1. Who does what

- The mutator is the orchestrator's (`factory/mutate.py`, standard library): it runs outside the sandbox, on text, and
  never runs the build's code. Only the tests of each mutant run in the sandbox, with the stage policy, offline, in a
  throwaway view, like a stage. The export and the workspace are never changed.
- A stack opts in with a `[mutation]` table in `stack.toml` (validated at load, carried in the snapshot, an older
  snapshot loads without it; a stack without the table has no mutation check):

  ```toml
  [mutation]
  paths = '^src/app/(domain|application)/.*\.py$'   # what may be changed: the pure layers
  language = "python"                                # which lexer: python | go | kotlin
  cmd = '...'                 # the tests for a mutant: the test stage without coverage, stopping at the first failure
  invalid = '...'             # optional regex over the output: the change did not compile; the mutant is not counted
  max = 12                    # mutants per gate run
  min = 60.0                  # percent of counted mutants that must be noticed
  ```

- The gate reports it as a stage named `mutation` (a fixed name like `setup`), with the score as a metric in the event,
  in `factory status`, `factory stats` and the report. `[quality.min] mutation` may raise the floor like any other.

## M2. What a change is

One token replaced, in code (never in a comment or a string: each language has a small lexer that knows its comments,
strings and multi-character operators, so `->`, `<-`, `:=`, `!!`, `?:`, `..<` and friends are tokens of their own and
are left alone):

- a comparison: `==` ↔ `!=`, `<` ↔ `<=`, `>` ↔ `>=`;
- arithmetic, binary only: `+` ↔ `-`, `*` ↔ `/`;
- logic: `and` ↔ `or`, `&&` ↔ `||`;
- a boolean literal: `True` ↔ `False`, `true` ↔ `false`;
- an integer literal: `0` → `1`, `1` → `0`, any other `n` → `n + 1`.

A mutant whose tests' output matches `invalid` (a compile error: `<` of a type parameter became `<=`) is dropped and
another site is drawn, up to three times `max` draws. A mutant is noticed when `cmd` exits non-zero or runs past twice
the time the test stage took (an endless loop is a noticed change).

## M3. Which changes

Deterministic: the sites are drawn with a seed made from the tree's id, so the same tree gives the same mutants and a
rerun gives the same verdict. Sites on lines the attempt added come first (the gate already has them for the marker
scan), spread over the files; the rest of `max` is filled from the other lines of `paths`. A tree with no site at all
(no file under `paths`, or nothing mutable in them) passes with `mutation: nothing to change` in the event, and the
arch stage is what requires the layers to exist.

## M4. The verdict and the message

Red when fewer than `min` percent of the counted mutants were noticed, or when fewer than four could be counted although
sites existed. The reason lists each survivor as `path:line: `<` became `<=`` with the source line, at most ten, and
says what to do: "no test failed when this changed: add a test for the behaviour that depends on it, or remove the code
if nothing depends on it". The stack block tells the implement and review sessions that the check exists, what it
changes, and that a test that pins the source text instead of the behaviour is refused by the review.

## M5. The three stacks

- python: `paths` the domain and application packages; `cmd` the test program of the stack without coverage, `-x`.
- go: `internal/domain` and `internal/app`, not `_test.go`; `cmd` `go test ./...` with the stage's flags; `invalid` the
  build-failed line of `go test`.
- kotlin: `app/domain` and `app/application` under `src/main/kotlin`; `cmd` the stage's Gradle test without the coverage
  report; `invalid` the compiler's error lines. `max` is smaller if the measured time asks for it: a gate run should not
  gain more than about three minutes.
- Each fixture must pass with room (the fixtures are the reference for what a build should look like: if one cannot
  reach the floor, its tests are improved, not the floor lowered without saying so).
- Seeded defects per stack, red at `mutation` and green everywhere else: tests that run the code and assert nothing; an
  untested branch added to the domain. And the swallowed-assertion `conftest.py` of the third review is red here even
  with its marker and the guard taken away (a unit test of the gate, not a shipped defect).
- `stacks check` runs the mutation check on the fixture and on the defects that expect `stage: mutation`, not on every
  green tree (the check of a stack must not double in time).

## M6. What it costs, and what it does not prove

- Time: `max` runs of the tests per gate run that got that far. Measured per stack and written in the README.
- A survivor can be an equivalent mutant (the change makes no difference to any behaviour). That is why the floor is 60
  and not 100, and why the message says "or remove the code".
- A test that compares the source text with a stored copy notices every change. The review is told to refuse it; nothing
  mechanical does.
- The adapters are not mutated: their tests need a database or files and are slower; the coverage floor and the review
  stay their layers.

## M7. Two things the Go build asked for (not mutation, built in the same pass)

The first real Go build (`qg-sessions-go-cheap`, report in `reports/2026-12-05-first-stack-builds.md`) shipped partial
for a reason that was the factory's, and lost turns to another:

- **The run command hid the program's exit status.** The contract's `run_cmd` was `go run ./cmd/sessionize`, and `go run`
  reports every non-zero exit of the program as 1, so four hidden scenarios that expect status 2 could not pass, and
  each scenario compiled the program again (two holdout runs took eleven minutes). For every stack, the run command the
  guide and the fixture's contract prescribe must hand the program's own exit status through and must not rebuild per
  scenario where the stack can avoid it; a contract of a go build whose `run_cmd` uses `go run` is refused at the
  contract check with a message that says why and what to write; and `stacks check` proves, for each stack's fixture,
  that a status the program chose (2) is the status the scenario runner sees.
- **A session was denied the commands its own contract names.** `export GOTOOLCHAIN=local GOPROXY=off GOFLAGS=-mod=vendor;
  factory-go-test` (the contract's `test_cmd`), the same variables as a prefix of `go test`, and `env ... go test` were
  refused by the session's allowlist. A stack may name an `env` table: variables the factory sets for the stage
  commands, the red check, the mutation runs and the sessions (not for the setup, which needs the network), so that a
  stage command is the bare command (`go vet ./...`, `factory-go-test`) and what a session types is what the allowlist
  holds. A test holds, for every shipped stack, each stage command and each command of the fixture's contract against
  the allowlist the sessions get.


## As built (2026-12-05)

Where the build departs from the text above, or chose where the text left a choice open, and what was verified by running. M7 was built
first (it changes the stage commands the mutation runs reuse); three findings of the first real Kotlin build
(`qg-inventory-kt-cheap`) were added to it while this pass ran, and are the last three items.

- **M7, the run command.** A stack's `[run]` table (`stacks.Run`): `refuse` (patterns with a message: a contract whose `run_cmd` matches is
  red at `contract`, `gate.stack_contract_problem`), `example` (the `run_cmd` the scaffold block and the contract template show) and `prepare`
  (run once per run of the hidden scenarios, offline, with the stack's `env`, in a copy of the set-up export: `export.built` is `cp -a` of the
  cached export to `<export>-r`, the cached export is never written). This is generic instead of go-specific code: the plan asked for the same
  three properties in all three stacks and the Kotlin guide had the same problem (Gradle's `run` task reports a failed program as a failed
  build). `holdout.py` prepares and runs a scenario in a throwaway overlay of the export, so nothing built inside one scenario survives into the
  next; `nodes.run_scenarios` is the one place scenarios run from (the hidden ones and the status proof of `stacks check`) and calls
  `export.built` when the stack has `prepare`. A preparation that fails is a warning and the scenarios run unprepared. go:
  `bin/factory-go-run <name>` (toolbox) builds every `cmd/*` once into `.factory-run/` (`--build`, the `prepare`), a call runs that binary
  while it is newer than every `.go` file, `go.mod` and `go.sum` and builds into a temporary directory otherwise, and exits with the
  binary's own status (128+N for a signal); `go run` is refused with the message the observer's report asks for. kotlin: `sh gradle/gate.sh
  build` (the `prepare`: `installDist` once, a checksum of the sources written beside the program) and `sh gradle/gate.sh run` (`exec`s the
  installed program, rebuilds only when the checksum differs); Gradle's `run` task is refused. python: nothing to build, the interpreter's
  status is the program's (`[run] example` only). `stacks check` proves it for every stack that has `[run]` (`stackcheck.check_run_status`: the
  fixture's `run_cmd` with an argument the program refuses, through `nodes.run_scenarios`, expecting status 2). Seeded defects
  `contract/go-run` and `contract/gradle-run`. The stackcheck step is conditional on `[run]` because the harness's demo stack has none.
- **M7, the stack `env`.** `[env]` (`stacks.Stack.env`; at most 20 entries; names are capitals, digits and `_`; the shell's, the sandbox's, the
  loader's and the release-age variables are refused at load) is applied to the session and the command sandboxes and to a session with no
  sandbox, and not to the setup or the orchestrator's git (`cli._with_stack_env`). The go stage commands lost their `export ...;` prefix. The
  go `env` is `GOTOOLCHAIN=local` and `GOFLAGS=-mod=vendor`. **Departure:** `GOPROXY=off`, which the old prefix had, is not in it: a session has
  to be able to `go get` a dependency before `go mod vendor`, and `-mod=vendor` makes every build use `vendor/` anyway. A test holds, for the three
  shipped stacks, every command of the fixture's contract and every stage command against the allowlists of the implement, review and ship
  sessions.
- **M1, the table and the switch.** `stacks.Mutation` (`paths`, `language`, `cmd`, `invalid`, `max`, `min`; `MAX_MUTANTS` 40); in the snapshot
  (an older one loads without it); `[quality] mutation = true` beside `red_check`, documented in `config.toml`, on by default for a stack that has
  the table, validated as a bool. `[quality.min] mutation` raises the floor. A build with no stack is unchanged (a test renders every prompt and
  runs a whole build, and `plugin/` is pinned).
- **M2, M3, the mutator.** `factory/mutate.py`: a scanner per language (python, go, kotlin) that knows comments, strings, raw and multi-line
  strings, f-strings, Kotlin `${...}` templates and nested block comments, rune literals and multi-character operators; `Site` (path, line, column,
  kind, old, new) and `sites`/`order`/`seed_of`. Departures and choices: the seed is a digest of the stack's `[mutation]` table and the **blob ids of
  the files under `paths`** (not the tree id): adding a test does not change the changes, so a session that answers a survivor finds the same change
  again and sees it die. Python decorator lines are not sites (`@dataclass(frozen=True, slots=True)` gave equivalent survivors). A Kotlin name in
  backticks is one token. The survivor line carries the column (`(column N)`) because two changes on one line were otherwise indistinguishable.
  Lines added against HEAD come first, files take turns; blank added lines are dropped from that set.
- **M4, the verdict.** `gate.run_mutation`, `mutation_verdict`, `_run_mutant`; stage name `mutation`, metric `mutation` (`g.metrics`, the
  `gate` event's `metric_mutation`, `mutation_counted`, `mutation_noticed`, `mutation_invalid`, `mutation_seconds`, the report's quality table).
  The change runs in the sandbox with the one changed file bound read-only over the export's own (`Policy.bind_over`), so the export and the
  workspace are never written; with no sandbox the file is changed in place and restored (also after the baseline run). A change is noticed on a
  non-zero exit or when it outlives min(test timeout, max(30 s, twice the test stage)). **Additions the plan did not ask for:** (1) a green
  verdict is held against one more run of `cmd` on the code as it is (`mutation baseline run`): a command that fails there (missing tool, a
  variable the mutated runs lacked) "noticed" every change for no reason, and the gate says `fails on the code as it is (exit N)` instead of passing
  (a test: `cmd = "false"` used to give 100%); (2) results are memoized in a process (`ctx.mutation_memo`, up to eight), keyed by the stack's table, the
  floor and every blob of the tree except the README, `docs/`, `issues/` and `.factory/`, so the ship node's gate, which adds only those to a tree that
  was just judged, does not run the changes again; (3) the scaffold's gate does not run the check (`nodes.gate(..., mutation=False)`: a walking
  skeleton has no feature code); (4) a source file over 512 KiB is not read and control characters in a survivor's line are blanked (`_plain`).
- **M5, the stacks.** python: paths `^src/app/(?:domain|application)/.*\.py$`, `cmd = factory-py-test --mutant` (a mode of the toolbox's test
  program: pytest `-x`, no coverage, **no guard**, so a guard refusal is not mistaken for a noticed change and a swallowed-assertion suite makes every
  change survive), `max = 20` (the plan's 12 gave a fixture of 11 sites all counted in 9 s; the cheap runs afford more draws). go: paths the domain
  and `app` layers minus `_test.go`, `go test -failfast -count=1 ./...`, `invalid = \[(?:build|setup) failed\]`, `max = 12`. kotlin: paths the domain and
  application layers, `sh gradle/gate.sh mutant` (`gw --offline test --fail-fast`), `invalid = ^e: |Execution failed for task ':compile(?:Test)?Kotlin'`,
  `max = 10` (first measured with 12: a red verdict with every change run took 196 s, over the three minutes the plan allows, so it is 10: 148 to 165 s). All three: `min = 60`. Seeded defects `mutation/asserts-nothing` (tests that run the code and assert nothing) and
  `mutation/untested-branch` (a pricing rule nobody tests), red at `mutation` and green in every stage before it; the swallowed-assertion case is a unit
  test (`MutationOfASwallowedAssertion`). `stacks check` mutates the fixture's cold run and the defects that expect `stage: mutation`
  (`stackcheck.mutating`), nothing else.
- **M6, the numbers.** Measured on the fixtures in `stacks check` (sandbox on, 16 GB notebook, nothing else heavy running):

  | stack | sites | max | counted / noticed / invalid | the check | the test stage | a red verdict (defect) |
  |---|---|---|---|---|---|---|
  | python | 11 | 20 | 11 / 11 / 0 | 9 s | 2.5 s | 26 s |
  | go | 16 | 12 | 12 / 12 / 0 | 110 s | 9 s | 110 s |
  | kotlin | 10 | 10 | 6 / 6 / 4 | 128 s | 14 s | 148-165 s |

  The first measurements had survivors, all of one kind: python's `10**12` and go's `MaxAmountCents` were written in the tests as the constant
  of the code (`MAX_AMOUNT_CENTS`, `domain.MaxAmountCents + 1`), which checks that the code equals itself. The fixtures' tests now state the boundary as a
  literal. There is no equivalent mutant in the fixtures. Kotlin's four invalid changes are `id == null` and its three neighbours in a `when` that
  become `!= null` and lose the smart cast the next branch needs: a compile error, dropped by `invalid`, as designed.
- **Verified by running.** `bin/factory stacks check python`: 132 PASS, `OK: 0 failing check(s)`, 275 s. `go`: 148 PASS, `OK: 0 failing check(s)`, 2829 s.
  `kotlin` (the full check): 249 PASS, `OK: 0 failing check(s)`, 2890 s (with `max = 12`; after `max` became 10, `--only mutation/` was run again: the fixture and both defects PASS, `OK: 0 failing check(s)`). The suite: `2120 passed, 4 skipped, 748 subtests passed in 1016.95s` (baseline 1981 passed, 3 skipped; the fourth skip is the non-sandboxed twin of `RunScenariosPreparedSandboxed.test_a_scenario_does_not_see_what_another_wrote`, which runs in the sandboxed class). Toolboxes installed beside the old ones
  (nothing deleted or modified): `go-cf2c547194329242`; python and kotlin did not change (python's `factory-py-test` was installed earlier in the pass).
  Reasoned, not run: a real session reading the red message (no model was called), and the Claude CLI's matching of the allowlist (the tests
  check the entries against a reimplementation of the prefix rule).
- **Kotlin build finding 1: a Gradle start per scenario.** The record: `sh gradle/gate.sh run` at the time ended in `exec` (the status was right) but ran
  `installDist` at every scenario: 17 s each, 703 s for 40 scenarios, twice per build. The `[run] prepare` above is the fix (the build is done once per
  run of the scenarios in a copy of the set-up export; `run` finds the checksum matching and executes). Measured: the status proof of `stacks check` runs
  two scenarios, the preparation included, in 11 s (kotlin) and 8 s (go); a scenario costs the program's own start.
- **Kotlin build finding 2: `git -C <the build's directory>`.** Three real builds lost turns to it (python: review; go and kotlin: implement). The
  sessions already work in the build, so the stack block (scaffold and implement) now has a `Git` line: run `git log`, `git status`, `git diff` and
  `git show` plainly; `git -C <directory>` is denied. The allowlist was **not** widened (an arbitrary `-C` path could read another repository, and the
  review session, which may read a checkout from a view, has its own `git -C` entries since the third hardening). A test pins the text and that the coding allowlist
  holds the plain commands and no `git -C`.
- **Kotlin build finding 3: the issues node's refusal did not name the entry.** `check_criteria` now names each `covers` entry that is not a criterion id with its issue
  file: `` `US-1` (001-thing.md) `` when the entry is short and plain (letters, digits, `._-`, at most 24 characters), and `entry 3 of 001-thing.md (not quoted: ...)`
  otherwise. Quoting only the plain ones is a departure from the finding as worded: an existing test holds that hostile text in `covers` never reaches a prompt, and a
  long or odd entry is exactly that text. This applies to every build, with or without a stack (the README's section on criteria says so).
- **Existing tests changed, each for a stated reason:** the shipped defaults of `[quality]` hold `mutation = true`; the shipped-stack test of defect stages knows
  `mutation`; the go test stage is now the bare `factory-go-test` (its export prefix moved to `env`).
- **Residuals.** A scanner is not a parser: a change that does not compile on a language construct the scanner misjudges costs a draw (the `invalid`
  pattern drops it; three times `max` draws at most), and an unparsable gap in the pattern for a toolchain's message shows as survivors. Python's
  fixture gives 11 sites, so its `max` of 20 is never reached there; a real build with more code pays up to 20 runs of a 3-second suite. The adapters are
  not mutated. A Go or Kotlin gate run that reaches the check pays about `max` times the compiler's start; nothing caches a build between changes
  (each runs in a throwaway view). The Go check's survivors on a larger real build are unmeasured: only the fixtures were.
