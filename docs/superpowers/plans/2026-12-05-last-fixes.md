# Last fixes: after the review of the third hardening and the mutation check, and the builds on the finished gate

Date: 2026-12-05. Follows `2026-12-05-mutation-check.md`. An independent review of `908e1a3..d1ef0f4` and
`d0941d3..71054ce` at `c038542` found no blocker, five major problems and a list of smaller ones; its scripts are in
the job's scratch directory (`review4/scripts/`, samples in `review4/samples/`, `pyproj/`, `goproj/`, `flat/`,
`guardenv/`, `pyarch/`). Three real builds ran on the same commit (report: `reports/2026-12-05-builds-on-the-finished-gate.md`).
Each fix gets a test in `tests/test_factory.py` that fails before it; each stack change a seeded defect or an example.

## L1. The mutation check gives one verdict per code, whoever asks and whenever

The sample depends on the lines an attempt added (they are tried first); the memo that lets the review and ship gates
reuse the implement gate's verdict lives in the process. After a resume the memo is empty, the ship gate of the same
code draws another sample, and may be red where the implement gate was green: "ship broke the build", on every retry,
for a README (`nodes.py:721`, `:744-752`, `:2535`; `review4/scripts/resume_sample_differs.py`: 26 of 300 seeds).

- The verdict of a mutation key is kept in the run's state, not only in the process: a gate that meets a key it has a
  verdict for reuses it, after a resume too. A state without the field loads.
- The marker scan runs before the mutation check (a tree that is red on a marker does not pay for the mutants).

## L2. The verdict counts what could be counted

- "Fewer than four counted" is held against the sites that can compile: once every site has been drawn, the least
  count is `min(4, sites - invalid)` (`gate.py:439`; a small Kotlin `when` with two smart-cast sites is red today with
  every compilable change noticed: `review4/scripts/verdict_counts_invalid.py`).
- Python has no compiler to say a change is invalid, and the scanner can make text that does not parse (`except*`, a
  starred assignment at the start of a statement). The orchestrator parses the changed text (`ast.parse`) and drops what
  fails, before any test runs.
- `max` and `min` are chosen so that the floor is the floor: with `max = 12`, 60 % means 8 of 12 (66.7 %). Go's `max`
  becomes 10 (`review4/scripts/go_floor_granularity.py`).
- A timeout counts as noticed only against a limit taken from the baseline run of this gate run (the unchanged code is
  run first), with room for a loaded machine.
- Drawing stops when the verdict is decided green. A red verdict still runs every change, so that the message lists
  every survivor.
- A stack may give the check a time budget; when it is spent the check judges what it counted (at least four) and says
  so in the event, or passes with `mutation: time budget reached` when fewer were counted. The kotlin stack sets it;
  the README says what a build ten times the fixture's size would otherwise pay.
- Go's mutant runs share one build cache for the gate run (a directory of the gate run, not of the build), so each
  change compiles what it changed and not the standard library.

## L3. What is drawn

- A python build may write a layer as a module: `paths` matches `src/app/domain.py` and `src/app/application.py` as
  well as the packages (`review4/flat/`). The same question is asked of go and kotlin, with a test per stack that a
  layout the arch stage accepts has its pure layers under `paths`.
- Python sites that cannot matter are not drawn: every line of a decorator, however many lines it has; the integers of
  a `Literal[...]`; `strict=True` of `zip`.
- An f-string with a quote in its format spec (`f"{x:'>10}"`) no longer ends the scan of the file.
- The README's sentence that a rerun gives the same verdict says what is true: the same changes are drawn; a suite with
  random inputs (Hypothesis, rapid) may notice differently.

## L4. Around the check

- With `[sandbox] mode = "off"`, the hidden scenarios get the toolbox's `bin` first on PATH and the stack's `env`, as
  the stages do (`holdout.py:333`; today a go build's `factory-go-run` is not found there).
- `factory-py-arch` skips `__pycache__` directories (a session that ran the program as the contract says finds its own
  `.pyc` files refused; the gate never sees them: `review4/pyarch/`).
- The pytest guard reads the path of its report once, when it is imported (a passing test that empties `os.environ`
  makes the run red for a wrong reason: `review4/scripts/guard_env_cleared.py`).
- `[run] refuse` also refuses `gradle :run`, a `run` task after any number of flags, `"go" run` and `sh -c "go run ..."`.
- `[env]` refuses the variables that load code into a tool (`JAVA_TOOL_OPTIONS`, `JDK_JAVA_OPTIONS`, `GRADLE_OPTS`,
  `NODE_OPTIONS`, and their kin the implementer finds).
- Three tests assert what their names say (`RunScenariosPrepared.test_a_stack_without_the_table_prepares_nothing`,
  the sandboxed `test_the_preparation_runs_once...`, `test_the_same_seed_gives_the_same_survivors_and_another_seed_may_not`).

## L5. From the builds on the finished gate

Kotlin (`qg2-inventory-kt`: 88 minutes, 2.13 USD, 153 tests, 40 of 40 hidden scenarios, partial at the review's round
cap) and Go (`qg2-sessions-go`: 70 minutes, 1.03 USD, 106 tests, 33 of 34, partial). No gate, red-check or mutation
refusal in either; the mutation check ran thirteen times, scores 66.7 to 100. The hidden-scenario runs fell from 1406 s
to 84 s (Kotlin) and from about 690 s to 48 s (Go), and no scenario failed for an exit status any more. In both builds
the second review round turned findings into issues that were implemented. What they showed:

- **A green mutation verdict says nothing about what slipped through.** The survivors are recorded only when the
  verdict is red. The event, the state and the report list the survivors of a green verdict too (path, line, the
  change), and the review block of a stack build hands them to the review: "no test failed when these changed; say for
  each whether a behaviour is untested".
- **The mutation check is most of the time the gates take**: about 240 s per gate run for Kotlin (23 minutes of the
  build), 100 to 210 s for Go (16 minutes). L1 (the kept verdict: the ship gate ran the mutants again and drew another
  sample, 100 % where the implement gate said 90 %) and L2 (stop when decided, a time budget, a shared Go build cache)
  are the answer; the as-built section gives the new numbers on the fixtures.
- **The review of a stack build still could not run the program.** Kotlin, round 2: "gradle is not on PATH in this
  checkout" (and `command -v gradle` denied); Go: the review's bug-hunter says its `go test` was denied, while the
  record shows no denial for the review node. Find out from the session records what the review session and its
  subagents had on PATH and in their allowlist, and why a subagent's denial is not in the record; make the stage
  commands and the run command work for the review session and for the subagents it dispatches; and prove it this time
  with one real, small session under the review's policy (a few cents), not with a reimplementation of the matching
  rule. The same proof for the ship session's entry-point run.
- **Commands a session needed and was denied.** `env JAVA_TOOL_OPTIONS=-Xmx64m sh gradle/gate.sh run ...` (implement,
  Kotlin: it wanted to show bounded memory under a heap cap, which the idea asks for): the kotlin stack gives a
  documented, allowed way to run the program under a heap limit, and the guide's data section names it. `git -C <build>
  ls-files` (ship): the plain-git sentence the scaffold and implement blocks got is in the review and ship blocks too.
- **A hidden scenario failed and nobody could say why.** Go, US-7.1 (a million-line ingest, then stats): `exit_code:
  got 1, expected 0`; the review could not reproduce it and an issue was spent on a guess. Run that scenario by hand
  against the build (`<repo>/runs/qg2-sessions-go`, read-only: work on a copy) and find out
  whether the program failed or the runner's time limit ended it. If a scenario that runs out of time is reported as an
  exit status, the reason says so instead (`timed out after N s`), for every build; and the session that writes the
  scenarios is told the limit.
- **Go's floor**: one gate run passed with 8 of 12 (66.7 %); 7 of 12 would have been red at "60 %" (L2).

The python build on the finished gate (`qg2-ledger-py`) is the first real run of the pytest guard and of the python
mutation check; what it shows is added here.

## As built (2026-12-06)

Where the build departs from the text above, and what was verified by running. L5's investigation came first (it decided what to build); L1 and L2
share the gate code and went together.

- **L1, one verdict per code.** The verdict of a mutation key is kept in the run's state (`state["mutation_verdicts"]`, at most eight, the oldest dropped;
  `nodes.mutation_checked`, `gate.MutationResult.to_json/from_json`); `Ctx.mutation_memo` is gone. A state without the field loads and the verdict is made
  again; a damaged field is replaced. A result whose note says the command fails on the code as it is (`MutationResult.environmental`) is not kept: that is the
  environment's, and the next gate may find it mended. The marker scan runs before the mutation check (`_gate`), for a stack; a tree without a stack keeps the
  scan where it was. The gate-level test the review's `resume_sample_differs.py` suggests is
  `StackedMutation.test_the_same_code_gets_the_same_verdict_from_the_implement_gate_the_review_gate_the_ship_gate_and_after_a_resume`: a stand-in
  `run_mutation` whose answer depends on whether the call has added lines (as the real draw does) is called once, and the implement gate (added lines), the
  review's gate of HEAD (none), the ship gate (a README added) and a gate of a new `Ctx` with the state read back from its JSON all report that answer.
- **L2, what could be counted.** `gate.mutation_verdict`: the least count is `min(4, sites - invalid)` once every site has been tried (`nothing could be
  counted` is green when none compiles). Python: the changed text is parsed with `ast.parse` and a change that does not parse is dropped without running the
  command. The command is run on the code as it is **first** (before, only ahead of a green verdict): it gives the limit of a change's run,
  `min(test timeout, max(30 s, 3 x baseline + 1 s))`; a timeout is *noticed* only when that limit is below the cap, and *invalid* (nothing is learnt) when it is the
  cap itself. The draws stop when the verdict is decided green (at least four counted and the changes noticed already are `min` percent of the `max` that may be
  counted: `stopped`); a red verdict has run every change. `[mutation] budget_s` (0 = none): when the whole check has taken that long the draws end and what was
  counted is judged (four or more), else the gate passes with `mutation: time budget reached` (`budget_hit`). Set for kotlin (240 s) and, after the Python build
  on the finished gate showed 123 s for a suite of 6 s a run, for python (150 s). Go's `max` is 10 (60 % of 10 is a whole 6; of 12 it was 7.2, so 8 of 12 passed).
  `[mutation] cache_env = "GOCACHE"` (go only): see the next item. **Departure:** `test_seconds` of `run_mutation` is gone (the limit comes from the baseline run of the
  same gate run, which is what the plan asks for); the existing tests that took the old rules were rewritten with the reason in each (a floor of 100 where a test
  needs every change run; the baseline is the first run, not the last).
- **The shared Go cache, and why it cannot decide a verdict.** `run_mutation` makes a directory under the export root (a disk: a Go cache is hundreds of
  megabytes, /tmp is memory) and names it to the command in `cache_env`. The baseline runs with it writable; each change then runs with it as the lower layer of
  `bwrap --overlay-src D --tmp-overlay D` (`Policy.overlays`): it reads what the baseline built (the standard library, the packages that did not change), and
  everything it writes goes to a tmpfs layer that is gone when it exits. So no run can read another run's output (it is not there), and what the baseline wrote is
  the unchanged code's, which a change cannot alter. Go's own cache keys (hashes of the sources and flags) are a second guard if a layer ever leaked. Without a
  sandbox nothing is contained and the directory is shared as it is. Tested under bwrap (`test_with_a_sandbox_a_change_sees_what_the_baseline_cached_and_never_what_another_change_wrote`:
  a command that writes `leak` into the cache fails the next change if the layer is shared).
- **Measured on the fixtures** (one gate run of the fixture, the 16 GB machine, sandbox on; seconds of the mutation stage; `scripts` in the scratch directory
  `measure.py`, the old code from `git archive a6c98b5`):

  | stack | before: counted / noticed / invalid, seconds | after, floor 60: counted / noticed / invalid, seconds | after, floor 100 (every change run) |
  |---|---|---|---|
  | python | 11 / 11 / 0, 10 s | 7 / 7 / 0, 8.5 s (stopped when decided) | 11 / 11 / 0, 12 s |
  | go | 12 / 12 / 0, 110 s | 6 / 6 / 0, 11 s (stopped; `max` 10) | 10 / 10 / 0, 13 s |
  | kotlin | 6 / 6 / 4, 125 s | 6 / 6 / 4, 141 s | 6 / 6 / 4, 144 s |

  Go's 110 s was the compiler building the standard library and the packages at every change; with the shared layer it is 11 s with the same changes noticed.
  Kotlin gains nothing: its fixture has six compilable sites and Gradle's compile is the cost; the 125 against 141 s is not a cost of this change that I could
  find (the two runs after are 141 and 144 s, the two before 125 and 126 s; the same Gradle on the same machine), and is left as measured.
  **What python pays on a suite with a slow test:** the build on the finished gate had about 6 s a run, 20 changes, 123 s in all. Now the draws stop when decided
  (at a 65 % suite, after about 12 noticed changes: roughly 80 s) and `budget_s = 150` ends the check regardless, so the mutation stage costs at most 150 s and
  passes with `time budget reached` when fewer than four changes were counted by then.
- **L3, what is drawn.** python `paths` also match `src/app/domain.py` and `src/app/application.py` (`^src/app/(?:domain|application)(?:/.*)?\.py$`);
  `StackPathsFollowTheArchStage` has a test per stack that the layouts its arch stage accepts have their pure layers under `paths` (python and go run their real arch
  programs on the layout; kotlin's arch is a shell script, so its test reads the layers it names and checks the regex against them). The scanner: every line of a
  multi-line decorator, the integers of `Literal[...]` and the flag of `zip(..., strict=True)` are not sites; `except* E` and a statement-start `*head, tail = parts`
  are not a product; an f-string whose format spec holds a quote (`f"{p:'>10}"`) no longer swallows the code after it. The README sentence that a rerun gives the same
  verdict says now what is true: the same changes are drawn, a suite with random inputs may notice differently, which is why the verdict is kept.
- **L4, around the check.** With `[sandbox] mode = "off"` the hidden scenarios get the toolbox's `bin` first on PATH and the stack's `env`
  (`holdout.run_scenarios(path_first=, stack_env=)`, from `nodes.run_scenarios`, the issue hint and the bench). `factory-py-arch` skips `__pycache__` directories at
  every depth. **Departure:** an older test required `app/__pycache__/x.cpython-313.pyc` to be refused by the arch stage; it is removed from that list with this
  reason: the tree check (`treecheck.problems`) refuses `__pycache__` and `.pyc` in any committed tree before any stage runs and the gate's export is made from the
  tree, so the arch stage never meets them in a gate (it met them only in a checkout a session had run in); a `.pyc` outside a `__pycache__` (a sourceless module) is still
  refused. The pytest guard reads `$FACTORY_GUARD_REPORT` once, when it is imported (`PyTestProgram.test_a_test_that_empties_the_environment_...` and the example
  `honest/test-empties-the-environment`). `[run] refuse` refuses `gradle :run`, a `run` task after any number of flags, `"go" run` and `sh -c "go run ..."` (seeded
  defects `contract/go-run-in-a-shell` and `contract/gradle-run-colon-after-flags`; the tests list what must still be accepted: `gate.sh run-heap`, `gradle runTests`,
  `--tests app.RunnerTest`). `[env]` refuses `JAVA_*`, `JDK_*`, `GRADLE_*`, `MAVEN_*`, `ANT_*`, `KOTLIN_*`, `NODE_*`, `RUBY*`, `PERL*`, `CARGO_*`, `RUSTC*`, `RUSTFLAGS`, `CLASSPATH`,
  `GOROOT`, `GOPATH`, `GOEXPERIMENT` and a `GOFLAGS` with `-toolexec`, `-overlay` or `-modfile`. **Added from the Python build:** `PYTHONDONTWRITEBYTECODE=1` is the one
  `PYTHON*` name an `[env]` may set (and only with that value), and the python stack sets it, so a session that runs the program leaves no `__pycache__` (the build's implement
  session had wanted to delete them with a `find -exec rm`, which was denied); the python guide already says `UV_EXCLUDE_NEWER` is set. The three weak tests assert what their
  names say (the first expects status 0 and no preparation; the second counts the preparations, one for three scenarios, and loses its dead code; the third compares the survivors
  and requires that six seeds draw more than one set).
- **L5, the review that could not run the program.** What the session records showed: both builds ran CLI 2.1.337, the same policy, the toolbox first on PATH (a
  Kotlin review ran `sh gradle/gate.sh test` itself); the Go review's record holds no denial and the Kotlin review's one. The records cannot show a subagent's denial
  (`permission_denials` is the main session's), so the builds' own denials stay unproven. Real sessions under the review's own policy (`stacks prove-session`,
  `--output-format stream-json`, which shows every Bash call of the session and of its subagents) showed the mechanism that does reproduce: the plugin's bug-hunter checks
  what the checkout has before it runs a tool (`command -v gradle`), the allowlist held no `command -v`, `which` or `type`, the denial reads as "not installed", and the model
  writes "gradle is not on PATH in this checkout"; the same bug-hunter, told the exact command, ran it. Built: `command -v`, `which` and `type` in the allowlists of the
  review, the ship session and the writing sessions of a stack build (`nodes.INTROSPECT_BASH`); `nodes.review_appendix` (in front of the stack block, which stays the end
  of the prompt: the stack's test command, the run command's shape, the other allowed commands; that the checkout is set up; what to put in a subagent's task, since a subagent
  does not see the prompt; that a command refused or not found *when run as written* is itself a finding; the plain-git sentence) and `nodes.ship_appendix` (the same list for
  the entry point). **Departure:** no `prompts/stack/ship.md`: a block file for ship would be a new member of `stacks.BLOCK_NODES`, needed in every variant's prompts directory
  and under the test that pins each block as the end of its prompt; the text is built from the stack in code and appended to the ship call. `nodes.review_call` and
  `nodes.ship_call` are the one place each session's tools, allowlist and policy are given, and the proof goes through them. **Survivors:** the `gate` event has
  `mutation_survivors`, the state `mutation_last`, the report a "Mutation check" line with them, and the review's brief a section "Changes no test noticed"
  (`nodes.survivor_block`); python is covered by `MutationRun.test_a_green_verdict_keeps_the_changes_no_test_noticed` (a Python source) and the gate-level tests.
  **Kotlin heap:** `sh gradle/gate.sh run-heap 64m ARGS` (`JAVA_OPTS=-Xmx64m`, then `run`), named in the guide's data section and in the stack's `[run] example`
  comment; tested with a stand-in program (that a real Gradle start script reads `JAVA_OPTS` is Gradle's documented behaviour, not run here).
- **The proofs** (`bin/factory stacks prove-session <stack> --node review|ship --mode natural|real`, haiku, $0.002 to $0.05 each; the proof of the review in `real`
  mode runs the review's own prompt, schema and appendix against the fixture committed with a short PRD). Results, all after the change (the session's own Bash calls, the subagents' included, read from the stream):
  `natural` (the task text asks the session to run the stage command itself and have a bug-hunter subagent run the run command with an argument the program refuses):
  go review: the test stage ran in the main session, the bug-hunter ran `factory-go-run events no-such-command` (status 2), $0.006; kotlin review: `sh gradle/gate.sh test`
  in the main session, the bug-hunter `sh gradle/gate.sh run no-such-command` (status 2), $0.006; python review: `factory-py-test` (43 passed) and the bug-hunter
  `PYTHONPATH=src .venv/bin/python -m app no-such-command` (status 2), $0.005. `real` (the review's own prompt, schema and appendix): the bug-hunter of the kotlin
  review ran `sh gradle/gate.sh run; echo "EXIT=$?"` (usage line, status 2), the spec-checker and the bug-hunter ran `sh gradle/gate.sh test` and `run ingest ...`, $0.046; the
  go review ran `which factory-go-run && factory-go-run ...`, $0.019; the python review ran the program with `PYTHONPATH=src .venv/bin/python -m app ingest ...`
  (a traceback it reported as a finding), $0.036. Ship, `natural`: go `go mod vendor` and `bin/proof-run no-such-command` (status 2), kotlin `sh gradle/gate.sh setup` and
  the entry point (status 2), python `uv sync --locked --all-groups` and the entry point (status 2), $0.002 to $0.003 each. In the `real` runs the subagents' denials
  (a `$(...)` substitution, a `cd` into a path, `mkdir -p /tmp/...`) are visible in the stream and are not in the main session's `permission_denials`, which is the
  record the builds had; the commands that matter ran. **Findings of the proofs themselves:** the first python ship proof failed because the proof's own entry-point
  script began with `exec PYTHONPATH=src ...` (fixed in `sessionproof`: no `exec`); the first kotlin natural proof failed because the judge did not accept a status echoed
  by the session (`; echo EXIT_STATUS=$?`), and the dash message `gradle: not found` was not read as a missing program (both fixed, with tests). Before the change (the old
  code, same fixtures) a bug-hunter told only "check what is installed" received `command not allowed` for `command -v`, which is the mechanism above.
- **US-7.1, the cause.** Reproduced by hand on a copy of the build: the scenario's own generator (`gen.py`, a million lines of about 90 bytes) is killed by the
  runner's `RLIMIT_FSIZE` of 64 MiB (`OSError: [Errno 27] File too large`, exit 1; the same with `ulimit -f 65536`), and the program's database for that input is 85 MB,
  also over the limit. It was not a time limit (unlimited, the program ingests and reports in about 18 s) and not the program: in the runner the scenario could never
  pass. **Departure:** the plan guessed a timeout; the time reason already reads `timed out after N s` for every build (tested), so the fix is: an unexpected exit
  status now says what ended the program (`a file it wrote was over the N MiB limit`, a signal, and the end of stderr), and the writer of the scenarios is told both
  limits (`prompts/holdout.md`, the time and the size taken from the configuration). The limit itself stays (it protects the disk). The prompt's digest in the pinning test
  changed, with the reason in the test.
- **Residuals.** The builds' own denials are not proven (above). A proof is one session of a few cents: it shows the policy lets the commands through, not that every
  review runs them. Kotlin's mutation check is as slow as before. A review reads the survivors as text from the orchestrator, which is not a risk (the survivors are the
  orchestrator's own words about the build's source lines, shown the way a failing reason is).
- **Verified by running:** `stacks check python|go|kotlin` and the suite (`stacks check python` OK: 0 failing, 133 PASS, 5 m 49 s; `stacks check go` 149 PASS and 1 FAIL in 48 m 48 s: `skip/closed-stdout` was red at *setup* (`go mod vendor` could not fetch `modernc.org/sqlite` from the module proxy: a network error of that moment, the defect's own stages were not reached), and `stacks check go --only skip/closed-stdout` then passed (3 PASS, 2 m 47 s, test=RED as expected), so Go has no failure that is a defect's, but the full run did not end `OK` in one piece; `stacks check kotlin` OK: 0 failing, 252 PASS, 65 min (the machine was shared with other builds); the full suite 2183 passed, 4 skipped in 31 min at the commit that fixes the session proof's judge), the proofs, the measurements, the US-7.1 reproduction and the bwrap overlay. Only
  reasoned about: the Gradle start script's use of `JAVA_OPTS`.
- **Tests that fail before the fix.** A script ran the test file of this pass against an extract of the commit before it: 36 of the 56 test methods added or changed were
  collected and run there, and all 36 failed on the old code (none passed). For the other 20 the script's name matching did not collect them, so whether they fail
  on the old code was not measured (they were written test-first against the new behaviour, and the suite is green on the new code).
