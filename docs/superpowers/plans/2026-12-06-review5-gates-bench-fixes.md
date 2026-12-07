# Fixes after the fifth review: the mutation check, the review brief and the bench

Date: 2026-12-06. An independent review of the last fix pass and of the bench at the integration tip `9fdce32` found
no blocker and four major problems (scripts and outputs: `~/.claude/jobs/1651df6f/tmp/review5b/`:
`slow_budget.py`, `weak0.out`, `weak0f100.out`, `weak40f100.out`, `xfsz.py`, `refuse.py`, `argv.py`). The review of the
services has its own plan (`2026-12-06-review5-services-fixes.md`). Each fix gets a test in `tests/test_factory.py`
that fails before it.

## F1 (major). The time budget of the mutation check is a free green

`gate.py:640-642` (the loop stops on the budget), `:537-540` (`counted < least` with `budget_hit` passes without
looking at what was noticed); `budget_s = 150` (python), `240` (kotlin).

Reproduced on the python fixture under bwrap: with the pure layers' tests deleted and the floor at 100 the check is
red (7 of 11 noticed, 18.6 s); add one test that sleeps 40 s and the same suite is green (`3 counted, budget_hit`,
164.5 s). The baseline run counts against the budget and every changed run costs at least the slow test, so fewer than
four are counted and the check "passes: time budget reached". The pass is kept in `state["mutation_verdicts"]` and
reused by review and ship; `nodes.survivor_block` tells the review nothing when there are no survivors, and "The
mutation check passed (N of M)" when there are. Honest builds will meet it: the briefs invite slow end-to-end tests.

Fix:
- The budget never ends the check before enough changes are counted for the floor to be the floor: a stack's
  `[mutation]` gets `least` (how many must be counted before the budget may stop the drawing; shipped value 5: 3 of 5
  is exactly 60 %), validated against `min` so that `least × min / 100` is a whole number or the rounding is stated in
  the event. The baseline run does not count against the budget.
- There is no pass without a judgement. When the drawing ends (budget, or no more sites) with fewer than `least`
  counted and sites left, that is impossible by the rule above; with no sites left the existing "nothing countable"
  note stands. The `time budget reached ... not judged` path is removed.
- The verdict says what it rests on: the event, the state, the report and the review brief carry `counted`, `max`,
  and `budget_hit`; the review brief says "judged on 5 of 10 changes: the time budget ended the drawing" when so, and
  says that the check was not judged when nothing was countable.
- The cost is said in the README: a suite whose run takes T seconds pays about `(least + 1) × T` at least.
- The slow-test reproduction becomes a seeded defect of the python stack (`mutation/slow-test-weak-suite`, red at the
  mutation check) and a unit test.

## F2 (major). The bench comparison says more than its numbers allow

`benchreport.py:291-304`, `bench/README.md:68-70`, `:169-170`. With `benchreport.wilson`, 0 of 3 against 3 of 3
overlap; the success-rate rule can fire only from 4 trials, and at 5 only for 0 of 5 against 5 of 5. So at the trial
counts the README budgets, every listed regression comes from "median pass fraction fell by 0.1" on one to three
builds. A crashed or ungraded trial counts as a finished trial at 0; regressions are printed without a caveat; ideas
whose fingerprint changed are flagged but still listed; a manifest without fingerprints makes every idea look
unchanged; a sweep on another stack is paired without saying so.

Fix:
- The report says, per pair, how many trials each side has and what the rule can show at that count; a regression at
  fewer than 4 trials a side is labelled `not decisive`; the README says what 1, 3, 5 and 10 trials can and cannot
  show (computed, in a small table) and no longer says "3 or more for a comparison".
- Crashed and ungraded trials are counted apart (`crashed`, `ungraded`) and are not part of the success rate or the
  median; they are listed.
- An idea whose text or scenarios changed between the sweeps, or whose fingerprint is unknown on either side, or
  whose stack differs, is not in the regressions list; it is listed under "not comparable" with the reason.
- `bench.check_ideas` refuses an idea with services on a stack that does not declare that service (a later
  integration step may already do so: confirm with a test either way; the review saw `services` of `None` accepted).

## F3 (major). The python review brief lists a command the review is refused, and calls a refusal a finding

`nodes.stage_lines` prints `stack.bash_allow` as it is, while `review_bash` strips `Bash(uv …)`
(`REVIEW_STACK_REFUSED`). The brief says "also allowed: `uv *`" and "a command that is refused when you run it exactly
as written here is itself a finding". Fix: the "also allowed" line is built from what the session really gets
(`review_bash(stack)`, `ship`'s list for ship); a test per stack and node that every command the brief names is
accepted by that node's allowlist (the matching the sessions use, not a reimplementation). The python "program" line
no longer repeats itself. Check whether the workspace is set up when the ship session starts, and make the ship brief
say what is true.

## F4 (major, a limit to state rather than a bug). The floor accepts a suite without tests of the pure layers

`weak0.out`: the python fixture with `test_domain.py`, `test_use_cases.py` and `test_properties.py` deleted is green
at the default floor (7 of 11 noticed through the adapter and CLI tests; coverage passes too). And code outside
`[mutation] paths` is never changed: a build that keeps its logic in the adapters or the entry point has an empty or
tiny domain and is green with "nothing to change"; no gate sees it.

Fix (no new red; facts for the review, which is the judge of design):
- The mutation event and the state record `sites` (how many places the pure layers hold) beside `counted`.
- The review brief of a stack build states, from the gate's numbers: how many places could be changed in the pure
  layers, how many were tried, which were not noticed; and, when the pure layers hold fewer than 10 places, a line
  for the design reviewer: "the domain and application layers hold N places a change could go: check whether the
  logic of this program lives in adapters or the entry point".
- The README states the limit: the floor is a floor on a sample of the pure layers; it does not require that those
  layers have tests of their own, and it sees nothing outside them.

## F5 (minor)

1. `holdout._why_it_died`: the shell and bwrap report a signal as `128 + n`, never a negative status (`xfsz.py`:
   a C program over the size limit is `exit_code: got 153`). Decode `code > 128` as signal `code - 128`, with the
   file-size note at 153.
2. A stack's `[env]` still accepts variables that load code or change what a tool runs (`refuse.py`:
   `GOFLAGS=-exec=/x`, `GOFLAGS=-mod=mod`, `GOENV`, `GOWORK`, `CC`, `CGO_CFLAGS`, `GCONV_PATH`, `PYTEST_ADDOPTS`,
   `PYTEST_PLUGINS`, `COVERAGE_PROCESS_START`, `GOSUMDB=off`, `SHELLOPTS`, `PS4`; `_JAVA_OPTIONS` is refused only by
   accident of the name pattern). A `stack.toml` is the operator's and nothing a session writes reaches it, so this
   is about an operator's mistake, not an attack: the refused list gains these names and families (`CGO_*`, `PYTEST_*`,
   `COVERAGE_*`, `GO*` except the names the go stack sets, with `GOFLAGS` held to the value the stack ships), and
   `_JAVA_OPTIONS` is refused by name. An operator may still define a stack for another language: the list stays a
   list of refusals, and the README says what it is for.
3. `[run] refuse` also refuses `gradle :app:run` (any project path before `run`).
4. `mutation_key` carries a version of the verdict rules (so a resume on a newer factory does not reuse a verdict made
   under older rules) and `test_timeout_s`.
5. `bench.app_command`: a contract `run_cmd` that ends in `;` or holds an unquoted `#` cannot take arguments after it;
   such a trial fails its `{app}` scenarios with that reason instead of running something else.
6. Briefs and scenarios: `ingest-retry` IR-14 passes an option twice while the brief does not say what a repeated
   option means (pin "the last one wins" in the brief, or stop repeating it in the scenario); `inventory` I-14 loads
   2 × 50,000 rows plus three more calls inside the 30 s scenario limit while the brief names no time: state the time
   the brief expects for that volume, or lower the volume, so that a correct JVM build is not at risk on a loaded
   machine; the README says that OP-5/OP-5b grade a wrong build noisily and a correct one stably.
7. Bench secrecy when the factory's checkout is outside the home the sandbox masks: `ROOT/.git` (which holds the
   committed scenarios and references) and other worktrees' `bench/` are readable through `--ro-bind / /`. Deny
   `ROOT/.git` and `ROOT/.claude/worktrees` in the policies of a bench trial and of grading, or refuse `bench run`
   there; a test with a checkout outside the masked home.
8. `sessionproof.judge`: with `; echo EXIT_STATUS=$?` a `: not found` is reported as `status 127` instead of
   `missing`.

Found sound by the review (not to be rechecked): `mutation_key` covers the whole tree under `paths`, the stack's
table, the floor and the seed; the marker scan before the mutation check; the decided-green early stop is exact;
`ast.parse` drops unparsable changes; `INTROSPECT_BASH` adds no capability; no hidden-scenario text reaches a session;
the Go cache overlay's mount order and that a mutant's writes go to its own layer; `bench run`/`resume` refuse with the
sandbox off; `{app}` quoting; the expected outputs of `orders-pg` checked on paper for eleven scenarios.

The review's estimate of how often an honest, well-tested build gets a red mutation verdict per gate run, reasoned
from binomial models and the builds' scores, not measured: python 3–8 % (was 5–15 %), go 8–20 % (was 20–35 %),
kotlin 8–20 % (was 10–25 %).


## As built (2026-12-06)

Commits on the branch after the copy of this plan: the fix of the gates and the briefs (F1, F3, F4, F5.2, F5.3, F5.4), the fix of the bench (F2, F5.1, F5.5, F5.6, F5.7, F5.8), the tests, the documents, and this section.
Every fix has its test in `tests/test_factory.py`, in classes named `Review5...` at the end of the file. What follows is per item: what was built and where, the numbers, the departures.

### F1. The time budget of the mutation check is a free green: reproduced, fixed

**Reproduced first**, with the reviewer's script on this tree before any change (`slow_budget.py 40 weak f100`, python fixture, bwrap): the tests of the pure layers deleted, a test that sleeps
40 s that runs first, the floor at 100: `ok=True`, `counted=3 noticed=3 budget_hit=True`, 165.0 s, note `mutation: time budget reached with 3 of the 4 changes counted that a verdict needs: not judged`;
the same suite without the sleep is red (7 of 11, 18.6 s in the review's output). The pass is kept in `state["mutation_verdicts"]`.

**Built** (`factory/gate.py`, `factory/stacks.py`, `factory/nodes.py`, `stacks/python/stack.toml`, `stacks/kotlin/stack.toml`):

- `[mutation] least` (`stacks.Mutation.least`, 4 to `max`, default 5, shipped 5 for python and kotlin: 3 of 5 is exactly the 60 % floor). `gate.run_mutation`: the budget is measured from the end of the
  baseline run and ends the draws only when at least `min(max(least, 4), cap)` changes are counted. `least` is not in the repr of the table (the seed of the changes is made from the repr: the same
  changes are drawn as before) but is in the snapshot and in the key.
- `gate.mutation_verdict` is the one place that says how a check ends. The `time budget reached ... not judged` path is gone: a budget-hit result is judged on what was counted (`note`: `judged on 5 of the 11
  changes that may be counted (3 had to be noticed)`), and one that has fewer than the least a verdict needs is red whatever ended it.
- **Another route the review did not name, closed** (a departure, needed for "no route"): a change whose run outlived the test timeout itself (when the limit of a change is the timeout) was dropped as
  `invalid`, so a suite slow enough for that ended with nothing counted and a green `nothing could be counted`. It is now the outcome `unjudged` (counted in `invalid` too, and in `unjudged`), never
  an excuse: with too few counted the check is red (`the runs outlived the test timeout`, not kept, `MutationResult.environmental`), and with nothing counted for that reason never green.
- `MutationResult` carries `sites` (the places the pure layers hold), `cap` (how many may be counted), `needed` (how many of the counted had to be noticed), `unjudged`, and the properties `judged`
  (`counted > 0`) and `environmental`. The `gate` event has `mutation_sites`, `mutation_cap`, `mutation_needed`, `mutation_budget_hit` and `mutation_judged`; `state["mutation_last"]` has `sites`, `cap`,
  `budget_hit` and `stopped`; the report line says `of N places in the pure layers` and `judged on 5 of 11 that may be counted, the time budget ended the drawing` or `nothing was counted, the check judged nothing`.
- `nodes.mutation_key` holds `MUTATION_RULES` (2), `least` and the test timeout (F5.4).
- The seeded defect `stacks/python/defects/mutation/slow-test-weak-suite` (the `untested-branch` module and its one-case test, and a test that sleeps 40 s and runs first): red at `mutation` with the
  survivors listed. On the base tree (`9fdce32`, with only this defect copied in) `stacks check python --only mutation/slow-test` fails: every stage including `mutation` is green (174.9 s), which is the free green; on this tree it is red at `mutation` (258.5 s).

**The table of how a check ends** (README, "How a mutation check ends"; `Review5MutationVerdictTable` has one test per row):

| the drawing ends because | verdict | judged on | kept |
|---|---|---|---|
| the baseline run fails | red `fails on the code as it is` | nothing | no |
| no site under `paths` | green `nothing to change` | nothing (`judged` false) | yes |
| every site tried, none compiles | green `nothing could be counted` | nothing (`judged` false) | yes |
| decided green (at least four counted, the noticed already reach the floor of `max`) | green | the counted (exact) | yes |
| decided red | only after every change it was going to run | all | yes |
| `max` counted / every site tried | by the floor | the counted | yes |
| budget spent, at least `least` counted | by the floor, `judged on k of M` | the k counted | yes |
| budget spent, fewer than `least` | does not end: the drawing goes on | | |
| draws (3 x `max` runs) gone with fewer than four counted | red | | yes |
| runs outlived the test timeout and too few counted | red `the runs outlived the test timeout` | | no |

**What a slow suite pays** (python fixture, bwrap, this machine under shared load; `T` is one run of the suite in the changed view). The budget no longer caps the check: it pays the baseline, then the
changed runs until the budget (150 s after the baseline) is spent *and* five are counted: about `T + max(150 + T, 5 T)`.

| | before (`9fdce32`) | after |
|---|---|---|
| no slow test, default floor | mutation 14.0 s (gate 22.9 s), decided green on 7 of 7 | mutation 14.3 s (gate 22.4 s), the same |
| one test that sleeps 40 s (T about 42 s), default floor, full suite | mutation 171.7 s, 5 counted, 5 noticed, green, stopped by the budget | mutation 178.7 s, 7 counted, 7 noticed, green, decided |
| the same, pure-layer tests deleted, floor 100 (the reviewer's) | green, 3 counted, 165.0 s, not judged | red, 5 counted, 3 noticed, 248.3 s |
| the seeded defect `slow-test-weak-suite` | green at `mutation` (the defect is not caught) (174.9 s) | red at `mutation`, 258.5 s |

Reasoned for the other two: **go** has no `budget_s` (the shared build cache makes a run cheap, a red verdict has run every change): at the most `(1 + max) T` plus the runs that do not compile, unchanged by this
pass. **Kotlin** (`budget_s` 240, `least` 5, `max` 10): the baseline, then changed runs until 240 s after the baseline and five counted: about `T + max(240 + T, 5 T)`; with T = 60 s (a real build's suite, a Gradle
run) that is 360 s where the budget alone allowed 240 s, and each change that does not compile (4 of the 10 sites of the fixture) costs a compile and is not counted, so it is drawn again up to `3 x max` runs.
A suite whose run takes nearly the test timeout (600 s) pays about six runs of it, red verdicts among them: that is what judging costs, and the brief's invitation to slow end-to-end tests is paid for by the check
and not by a free pass.

### F2. The bench comparison

(`factory/benchreport.py`, `factory/bench.py`.) **Built.** `benchreport.crashed`/`ungraded` count the trials whose build never ended (`error`, `unknown`, `stopped`) and the ones that shipped and could not be graded
(`graded_from` `none`); they are listed and are in no rate, mean or median (`finished` is the trials that count, `crashed` and `ungraded` the others, `cost` and `wall` are over every row). A regression with fewer than
four trials a side ends in `[not decisive: 3 and 3 trials; ...]`, and the report has a column with the trials that crashed or were not graded and a column `what the rule can show`
(`benchreport.what_the_rule_shows`, from `smallest_fall`, which uses `wilson`). `benchreport.not_comparable` takes a pair out of the regressions and lists it under "Not comparable": the idea's fingerprints differ, either
is missing (a manifest from before them), or the stacks differ (the rows', or the manifests' when the rows have none). The table in `bench/README.md` is `benchreport.rule_table()` and a test holds the file to it:

| trials a side | success-rate rule (a fall with the intervals apart) | smallest fall it can show | median rule (median pass fraction down by 0.1) | a regression is |
|---|---|---|---|---|
| 1 | cannot fire | never | can fire | labelled `not decisive` |
| 3 | cannot fire | never | can fire | labelled `not decisive` |
| 5 | can fire | 0 of 5 against 5 of 5 | can fire | decisive |
| 10 | can fire | 0 of 10 against 6 of 10 | can fire | decisive |

`bench.check_ideas` already refused services on a stack that does not offer them at the integration tip (`stack.services` is `()`, not `None`): confirmed by a test, no change. **Departures:** `crashed` also counts `unknown` and
`stopped` (the row's outcome cannot be `running (...)`: `bench.OUTCOME_RE` refuses it; **corrected by review 6, M5: it could, as `outcome_of` gave `running (<node>)` for a state saved mid-run, and one such row made the sweep impossible to report or resume. It is now `crashed (<node>)`, and `stopped` is a trial the factory itself stopped**); the cost of a crashed trial stays in "$ per trial" and "$ per success" (otherwise a version that
crashes more would look cheaper). The changed briefs of F5.6 give `ingest-retry` and `inventory` new fingerprints: sweeps made before are "not comparable" with later ones for those two ideas (said in `bench/README.md`).

### F3. The briefs name what the node is allowed to run

(`factory/nodes.py`: `stage_lines(stack, node)`, `run_facts`.) "Also allowed" lists the stack's entries that the node's own list holds (`review_bash` takes `uv *` away from the python review; the ship session keeps it).
The program line no longer repeats itself; the review is told that a listed command that is refused is a fact for its summary and **not a finding**; the ship brief no longer says the project is set up. **Checked,
not assumed:** the workspace is not set up when the ship session starts (the setup runs in exports in `nodes.exported`/`export.prepared`, never in the workspace; the stack guides tell the implement sessions to run `uv sync`
themselves, and `prove-session --node ship` runs the contract's `install_cmd` as its first step), so the ship brief says so and sends the session to the contract's `install_cmd` if a tool or a library is missing.
`Review5BriefsNameWhatTheNodeAllows`: for each of the three stacks and for review and ship, the test command, the program example (`<name>` filled), every "also allowed" entry, `command -v`/`which`, the four git commands of
`PLAIN_GIT` and (ship) the fixture's `install_cmd` are accepted by the node's list under the matching the sessions' tests already use (`ReviewAndShipAllowlists.allowed`: `*` anywhere). **That matching is a model of the
Claude CLI's own, which no test here can run: only `bin/factory stacks prove-session` (a real session, a few cents) proves it, and it was not run in this pass (no model sessions).**

### F4. The floor accepts a suite without tests of the pure layers: facts for the review, no new red

(`gate.MutationResult.sites`, `nodes.mutation_facts`.) The event, the state and the report carry `sites` beside `counted`. The review of a stack build gets a section "What the mutation check did": the places in the pure layers,
the changes counted and noticed, how many the check needs, what ended it, and, when the layers hold fewer than ten places (or none), "These files hold only N places a change could go. That is little. Open the adapters
and the entry point and say whether the rules, calculations or decisions of this program are written there and not in these layers; if they are, report it as a design finding with the `path:line` of that code." (one
question the reviewer can answer by reading; no instruction it cannot carry out). A change counts as noticed "when any test fails, wherever that test is", which is the one fact that explains the reviewer's `weak0` result. The README
states the limit (a floor on a sample; it does not require the pure layers to have tests of their own; it sees nothing outside them).

### F5

1. `holdout._why_it_died`: `128 < code <= 192` is signal `code - 128` (153 is the file-size note); negative statuses as before. Reproduced with the review's `xfsz.py`'s first case on this tree (`exit_code: got 153`).
2. `stacks._env`: refused names added (`_JAVA_OPTIONS` by name, `CC`, `CXX`, `CPP`, `LD`, `AR`, `AS`, `GCONV_PATH`, `LOCPATH`, `NLSPATH`, `HOSTALIASES`, `SHELLOPTS`, `BASHOPTS`, `PS4`, `PROMPT_COMMAND`, `CGO_*`, `PYTEST_*`, `COVERAGE_*`, every
   `GO*` in `[env]` but the names in `ENV_ALLOWED`: `GOTOOLCHAIN=local` and `GOFLAGS=-mod=vendor`, each with its one value). `[mutation] cache_env` may still be `GOCACHE` (the orchestrator fills it): the `GO*` family is refused for `[env]`
   only. The README says the list is of refusals and what it is for.
3. `stacks/kotlin/stack.toml` `[run] refuse`: `(?:[\w.-]*:)*run\b` in place of `:?run\b` (`:app:run`, `app:run`, `:a:b:run`; `runTests` and `gate.sh run` still pass).
4. `nodes.mutation_key`: `MUTATION_RULES`, `least` and `test_timeout_s` (F1).
5. `bench.app_problem(run_cmd)`: a trailing `;`, `&` or `|` or an unquoted `#` fails the `{app}` scenarios of that trial with the reason (`grade` returns it as `why`; `_run_trial_once` says it once through `out`), and nothing else is run in their place.
6. `bench/ideas/ingest-retry/scenarios.json` IR-14 no longer repeats `--backoff-ms` (`--backoff-ms -1` alone: the brief says nothing about a repeated option); `bench/ideas/inventory/idea.md` says that on 50,000 movements each command takes a few seconds at most, the start
   of the program included (the scenario's shape is not in the brief). `check_reference.py --ideas ingest-retry,inventory --breaks`: 18 of 18 and 14 of 14 pass and every break is caught. The README says OP-5/OP-5b grade a wrong build noisily and a correct one stably.
7. **Departure.** Not a deny in the sandbox policy: `ROOT/.git` of a worktree is a file that points elsewhere, `ROOT/.claude/worktrees` does not exist under a worktree, and a change in `sandbox.policies` would alter the sandbox of every build. `bench.refuse_unsafe` (reached by `run` and `resume`)
   refuses a checkout outside the home directory the sandbox hides. Limit: a checkout inside the home whose git directory lives outside it (a worktree of a repository elsewhere) is not detected.
8. `sessionproof.judge`: an echoed status of 126 or 127 with a `not found` text is `missing`.

### What was verified by running, and what only reasoned

**Run:**
- `slow_budget.py` (the reviewer's reproduction, adapted to this tree and a scratch state directory) before and after: the numbers above. The seeded defect on the base tree and on this one.
- `bin/factory stacks check python --only mutation/`: `OK: 0 failing check(s)` (the fast fixture's mutation stage 14.8 s, `asserts-nothing` red in 51.1 s, `slow-test-weak-suite` red in 258.5 s, `untested-branch` red in 50.3 s).
- `bin/factory stacks check python` (full): `OK: 0 failing check(s)`. A first full run ended in a traceback in `stackcheck.judge_defect` (`git cat-file --batch-check ... failed` with an empty message) at the defect `honest/test-empties-the-environment`, two minutes in, while other agents' jobs were running; the same defect passes alone (`--only honest/`) and the second full run was green end to end. Not a result of this change (no file of it is touched), not reproduced, and said here rather than dropped.
- `bin/factory stacks check go --only mutation/`: `OK: 0 failing check(s)` (the fixture's mutation stage 16.9 s, 6 of 6; `asserts-nothing` red in 27.0 s, `untested-branch` red in 20.8 s; about 6.5 minutes in all).
- `bin/factory stacks check kotlin --only mutation/`: `OK: 0 failing check(s)` (the fixture's mutation stage 277 s, 6 counted, 6 noticed, 4 invalid, decided green, the budget not hit; `asserts-nothing` red in 288.9 s, `untested-branch` red in 276.1 s; 19.5 minutes in all). The README's figure for kotlin is 141 s: this run was made with other agents running Gradle on the same machine, and the budget did not end it, so the difference is load and not the change (the baseline is not charged to the budget, but the check ended by its decision on 6 counted, not by the budget).
- `python3 bench/check_reference.py --ideas ingest-retry,inventory --breaks`: ingest-retry 18 of 18 and every break caught; inventory 14 of 14 and every break caught, I-14 among those that catch `dup`.
- the suite: `python3 -m unittest tests.test_factory` ran once at the end, in the background: `Ran 2475 tests in 1553.315s`, `OK (skipped=4)` (the base's 2,406 and the 69 new tests; the flaky Round7Bytecode test did not fail).

**Only reasoned, not run:** that the Claude CLI accepts every command the briefs name under the node's `Bash(...)` patterns (`stacks prove-session` is the proof and starts a paid model session); the worst-case cost of the kotlin check with a slow suite (the formula, with the fixture's numbers); that `bench` refuses a checkout outside the home on a machine where the checkout really is outside it (the test builds the path; the refusal itself is `bench.refuse_unsafe`); the wording of the review's new section for a small model (read, not tried on one).

**Look hardest at:** `gate.mutation_verdict` and `gate.run_mutation` (the drawing loop and every way it ends: this is the whole of F1), `nodes.mutation_key` (what a kept verdict depends on), `benchreport.regressions`/`not_comparable`/`smallest_fall` (what the comparison may say), `nodes.stage_lines`/`mutation_facts` (what the review is told), and `stacks._env` (a new refusal must not refuse what a shipped stack sets).

