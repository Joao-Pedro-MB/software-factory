# Fixes after the sixth review: defaults, seams, the data area, the bench

Date: 2026-12-06. An independent review of what was merged after `9fdce32` (the fixes of the fifth review, the
integration seams, the shipped defaults) at `b536207` found no blocker, five major problems and ten smaller ones. Its
full report, with file and line for each finding: `~/.claude/jobs/1651df6f/tmp/review6b/REPORT.txt`; scripts
and outputs beside it (`s1_env.py`, `s2_pg.py` cases A to F, `s3_pure.py`, `s4_defaults.py`, `s5_bench.py`,
`s6_briefs.py` with `briefs.txt`, `s7_bench_sandbox.py`, `s8_pyc.py`). A second review (the frozen tests and the
stacks' Postgres) has its own plan. Each fix gets a test in `tests/test_factory.py` that fails before it; a fix about
the real engine gets a real test (skipped without Docker or the image).

## M1. A stray ignored file stops every run and every sweep

`stacks.check` loads every allowed stack for every new run, resume and bench sweep; `_files` refuses bytecode; a
`__pycache__` beside `stacks/kotlin/files/gradle/test_ids.py` (written by loading that file from a test without
`PYTHONDONTWRITEBYTECODE`; it happened on this machine during the review) made every run from that checkout
impossible, python ones included, with a message that names the kotlin stack.

- Bytecode caches are not part of a stack: `__pycache__` directories and `*.pyc`/`*.pyo` files below a stack are
  skipped wherever a stack's files are listed (not copied into a build, not in the digest, not in the snapshot), and
  never refused. A test with a planted cache: the stack loads, the digest is the one without it, a build's copy has
  no cache. (What else `_files` refuses stays refused.)
- The suite never writes into `stacks/`: the test helpers that load a program from a stack do not write bytecode
  (`sys.dont_write_bytecode` around the load, or a loader that does not cache), and one test at the end of the suite's
  stack tests asserts that no `__pycache__` exists under `stacks/` (run in a copy if the developer's own tools may
  have made one: decide and say).
- A stack a run does not use cannot stop it: `new`, `resume` and `bench run` of a build whose stack is known (given by
  `--stack`, by the state, by the idea) refuse only for that stack's problems; another allowed stack that cannot be
  loaded is a warning line, once. For a run whose stack the decide session still has to choose, a stack that cannot
  be loaded is not offered (M2) and is a warning.

## M2. Decide is offered what this machine cannot run

`nodes.service_choice` offers Postgres whenever `[services.postgres]` is configured; `decided_services` then stops the
run (`RunStopped`) after paid sessions when there is no docker, no daemon, no image or the sandbox is off, and
`--retry` asks decide again with the same offer. The same holds for a stack whose toolbox is not installed
(`ready_stack`). With the shipped defaults (`stacks` and `[services.postgres]` enabled) this is what a new user on a
machine without Docker or without the toolboxes meets.

- Decide is offered only what can run here: a service only when `services.sandbox_problem`, the daemon and the image
  are fine; a stack only when it loads and its toolbox is installed. What is left out is said to the operator once at
  the start of the run, in one line each with the command that would make it available (`bin/factory services pull
  postgres`, `bin/factory stacks install go`), and recorded as an event. With nothing to offer, the build is a build
  without a stack, as before this work.
- A decide session that still writes a choice it was not offered is told so and asked again (a `NodeError` inside the
  node's retries, as the README already says), not a stopped run.
- The messages give the right remedy: "docker is not on PATH" does not tell the operator to start a daemon; each says
  what to install or run, or that the `[services.postgres]` table can be removed; the bench's copy does not say
  `factory resume <slug> --retry`.
- `cli.start_gc` does not call `docker` and does not warn for a run without a service on a machine without docker.
- Tests for the four cases of the review's `s4_defaults.py` (no docker on PATH, a daemon that does not answer, the
  image missing, the sandbox off) and for a stack without its toolbox: what decide is offered, what the operator is
  told, that the run goes on.

## M3. The review's check for "setup failed" reads a reason text that changed

`nodes.py` `plain = g.reason == "setup failed"`, while a stack gate now says "setup failed twice". The review round
then sets the checkout up again (four setups per round, each up to 600 s), and the brief says "The checkout is set up
... these commands work" when `exported` fell back to the plain export.

- A gate result carries a flag for "the setup step failed" and every reader uses the flag; no reader compares a
  reason text (search for other comparisons of `reason` with a literal and fix those too).
- The review and ship briefs say the truth about the checkout: when it is not set up they say so and say which
  commands will not work.

## M4. The data area fills from churn, not from live data

`services/postgres/start.sh` sets no `max_wal_size`: the default is 1 GB, twice the 512 MB data area. A command that
never holds more than 100 MB but writes and drops 100 MB five times dies with `could not write to file pg_wal/...: No
space left on device` and is told "its data area (512 MB) is full ... keep what a test writes small" (case F, twice).
Forty `CREATE DATABASE` use 478 of 512 MB, 192 of them WAL (case B). Honest work (a migration test per test database,
a volume test that loads and truncates) is refused with a reason that is wrong.

- The server is configured so that the data area bounds live data as closely as Postgres allows: small `max_wal_size`
  and `min_wal_size`, and the other settings a throw-away server on a tmpfs wants if they are not there
  (`wal_level = minimal` with `max_wal_senders = 0`, `fsync`, `synchronous_commit`, `full_page_writes` off,
  checkpoints that keep the WAL short). Measure before and after with the review's cases B and F and with a third
  that holds 300 MB of live data: what a build can really hold, what the WAL adds at its worst, the start, reset and
  settle times (they must not get worse than now: 0.5 to 0.6 s, about 0.1 s, 0.07 to 0.2 s).
- The size of the data area is chosen from that measurement so that what the guides promise is true (say "about N MB
  of live data"); the three `guide-postgres.md` files, the README and the fault text say the same number and the same
  thing, and the fault text names what filled the area when the server's log shows it (WAL or data).
- Real tests: case F is green; a command that really holds more than the area is red with the reason.

## M5. A bench trial that crashed after it saved its state blocks its whole sweep

`bench.outcome_of` gives `running (<node>)`; `read_manifest` and `benchreport.build` refuse such a row ("lists a
trial that is not what the sweep plans") and `resume_sweep` uses the same check, so one such trial makes the sweep
impossible to report or resume.

- A trial that ended without finishing has a valid outcome that says where it stopped (`crashed (<node>)`), is listed
  with the crashed trials, and can be resumed.
- One row or manifest item the reader does not understand never blocks the report or the resume of the others: it is
  listed as unreadable with its text.
- A trial the factory itself stopped (`ServiceFailed`, a `RunStopped` that is about the machine: the login, the
  budget ceiling, a missing image) is counted apart (`stopped`), not as the idea's failure, and is resumable.
- `benchreport`: the label "the success-rate rule cannot fire below 4 a side" is not appended to a regression that
  rule has just fired (0 of 3 against 10 of 10): the label is computed from the two counts, with `smallest_fall`.

## Smaller

1. Mutation: when the draws run out (three times `max` runs) with at least four but fewer than `least` counted, the
   check is judged on what was counted. Keep that (it only happens when most changes do not compile), but say it: the
   event and the review's section say "judged on k: most changes did not compile"; the README's table gets the row;
   the `least` comments in the two `stack.toml` files say what is true.
2. The operator's environment and a stack build's judgement: the variables a stack's `[env]` may not set because they
   load code into a tool or change what it runs (`JAVA_TOOL_OPTIONS`, `JDK_JAVA_OPTIONS`, `_JAVA_OPTIONS`,
   `GRADLE_OPTS`, `NODE_OPTIONS`, `COVERAGE_PROCESS_START`, `PYTEST_ADDOPTS`, `GOFLAGS`, ... : the one list) are
   dropped from the operator's environment for every command of a stack build, with or without a service, and
   `FACTORY_PG_TIMEZONE`, `FACTORY_SERVICES` are dropped when the build has no service. In the kotlin `gate.sh` the
   JVM options that carry the time zone are the same for `test`, a mutant's run, `run` and `run-heap`. `TZ` of the
   operator still reaches a build without a service: the README says so in one sentence (a build's tests that depend
   on the machine's zone are the build's defect; the service fixes the zone on purpose).
3. A `timezone` in `[services.postgres]` that the engine does not know is refused when the configuration is read and
   by `services check` (the names `zoneinfo` knows on this machine, which is what Postgres and the JVM read), not at
   the first start of a run.
4. The setup retry: a setup that ran out of time is not run again (it is a red, with "timed out after N s");
   `stacks check` does not retry a defect whose `expect` says it is red at the setup stage (45 kotlin defects each pay
   a second setup today); `export.exported` (scenarios, the review's checkout, bench grading) behaves as the gate
   does. Say what a full `stacks check kotlin` saves.
5. `nodes.mutation_facts`: a change counts as noticed when a test fails, a run goes over its time limit or the
   database is left unusable: say so; say what ended the check in every ending of the table; the red `unjudged`
   ending names the runs that went over the limit; the kotlin "program" line does not promise a name `gate.sh run`
   does not take.
6. README: the cost of a suite whose baseline takes minutes and whose changes hang (each such change costs the test
   limit and is unjudged); "a loaded machine does not make a change look noticed" is replaced by what is true (the
   limit comes from the baseline of this gate run, so load that arrives after a fast baseline can still push a run
   over it; such a run is unjudged, not noticed — check that this is what the code does, and if a run over the limit
   still counts as noticed anywhere, report it instead of rewording).
7. Tests clean up what they leave outside the home (`/var/tmp/factory-test-*`).
8. The false statements the review lists (README lines 1384, 1886, 2002 to 2005, the table of endings; `bench/README.md`
   lines 58, 139, 151 to 152; the plan's "As built" line 198 and `benchreport.py:34`): each is replaced by the true
   statement; recount the defects of each stack from the tree and give the numbers a test can hold to (a test that
   compares the README's counts with the directories, if the README keeps counts at all).

Found sound by the review (not to be rechecked): what the role `app` can and cannot do and that one settle undoes all
of it; faults are charged to the build and the `commands == 0` branch is unreachable after a replacement; a forged
`[factory]` line can only make a result red; a mutant that kills the server is rightly noticed; a build without a
service gets no hook, environment change or container; no green without a judgement apart from "Smaller 1"; the bench
and the command sandbox hide the main `.git`, every worktree's `bench/` and the holdouts on this machine's layout; the
refusals of `new --stack --service` and of a resume are one clear line in all four cases; SIGHUP.


## As built (2026-12-06)

Done on `b536207` in the worktree branch `worktree-agent-a71dea8c272f0a971`; commits in the order they were made: M1 `b9f2838`, M3 `8ffb111`,
M5 `9f30ac4`, M4 `60bcf14`, M2, Smaller 1 and 5, Smaller 2 and 3, Smaller 4 and 7, the READMEs (Smaller 6 and 8), the daemon's words (M2). Every fix
has its test class at the end of `tests/test_factory.py` (`Review6*`). The reproductions of the review (`s8_pyc.py`, `s4_defaults.py`, `s2_pg.py`
cases B and F, `s5_bench.py`) were run on `b536207` before anything was changed and showed what the report says; they were run again after.

**M1 (`b9f2838`).** `stacks.py` skips a `__pycache__` directory and any `*.pyc` among a stack's files (never copied, never refused: a cache cannot put
code into a build; every other refusal of `_files` stands: a link, a file outside the tree, a device, a name that is not plain). A stack the run does
not use is not loaded by `cli.run`/bench: its fault is one warning line. `Review6Bytecode`, `Review6UnusedStack`; the suite fails when it writes
bytecode into `stacks/` (`tearDownModule`). The writer of the stray `.pyc` of the review was not found: the mechanism the report shows
(`load_program` without `-B`) is guarded.

**M3 (`8ffb111`).** The review reads `setup_failed` of the gate result, not the words of its reason, for the holdouts and for the checkout; the brief
says when the checkout is not set up. `Review6SetupLost`.

**M5 (`9f30ac4`).** `bench.outcome_of` gives `crashed (<node>)` where it gave `running (<node>)` (`bench.CRASHED_RE`), and `stopped` for a trial
that a `graph.MachineStopped` ended (the login, a service, a tool, an image: `ServiceFailed`, `LoginExpiring`, `ready_stack`, `ready_services`,
`decided_services` raise it; `state["failure_machine"]`, cleared by `--retry`); both are resumed (`bench.resumable`, `_drive(redo=True)`). A row or an
item the reader does not understand is listed under `unreadable` and never blocks `report` or `resume` (`read_rows`, `read_manifest`,
`_drop_row`). The not-decisive label is made from the two counts. `Review6Bench`. One existing subtest (an unknown status in a manifest blocks the
sweep) was removed on purpose: that is the defect. **Departure from the plan:** `crashed` is the outcome the sweep counts as crashed together
with `error`, `unknown` and `stopped` (`UNFINISHED_OUTCOMES`).

**M4 (`60bcf14`).** `services/postgres/start.sh`: `wal_level = minimal`, `max_wal_senders = 0`, `max_wal_size = min_wal_size = 32MB`,
`wal_recycle = off`, `wal_init_zero = off` (the log of work that is dropped again is not kept: a 32 MB log, not recycled; the lowest
`max_wal_size` Postgres 18 accepts is two segments, 32 MB, and `wal_level = minimal` needs `max_wal_senders = 0`). Security as before: no network,
read-only root, the tmpfs, the caps, the non-superuser `app` (unchanged lines). `setup.sql` makes an unlogged table `factory_mark` that
`reset.sql` checks: a server that crashed and recovered silently (an unlogged table comes back empty) is `factory-restarted: ...` and a fault, not
a green. `services.py`: `live_mb` (what is live, measured by the settle), `OVERHEAD_MB = 212`, `DATABASE_MB = 8`, `full_cause` (the fault says
what filled the area: live data, or the databases made, with the numbers). The three `guide-postgres.md` and the README say the same: **about
300 MB of live data fit in the data area, and each `CREATE DATABASE` takes about 8 MB of it**. The guides are not in a toolbox digest (the digest
covers the `[toolbox] install` files): no new toolbox digest, nothing to install.

Measured on the python container (512 MB area, the pinned image), before and after:

| (python container, 512 MB data area, `s2_pg.py` and `m4_*.out`) | before | after |
|---|---|---|
| data written in steps of 20 MB and kept (one command) | 220 MB live, then a PANIC on the log (peak log 224 MB) | 420 MB live (21 x 20 MB; then a PANIC on the log at peak used 431 MB) |
| 300 MB held in one table, then a reset | PANIC (peak log 240 MB), the build told "data area full" | exit 0 in 0.5 s, peak log 48 MB; the reset drops it in 0.10 s |
| the review's case F: write and drop 100 MB five times in one command | PANIC, exit 2 (peak log 352 MB) | exit 0 in 0.8 s, peak log 34 MB |
| 300 MB written once and dropped | PANIC (peak log 240 MB) | exit 0, peak log 35 MB |
| `CREATE DATABASE` in a loop until the area is full | 42 of 120 | 60 of 120 |
| 30 `CREATE DATABASE`, then the settle (medians of 6) | 0.66 s, settle 0.30 s | 0.54 s, settle 0.19 s |
| docker run to ready (medians of 3) | 1.20 s | 0.63 s (the machine was busier during the first run: not claimed as a gain) |
| settle of a clean command (medians of 18) / setup and first reset | 0.16 s / 0.23 s | 0.11 s / 0.10 s |
| in `services check` (5 runs) docker run to ready; one reset | 1.27 s; 0.22 s | 0.57 s; 0.09 s |

Nothing is slower (settle, reset and `CREATE DATABASE` are as fast or faster; the differences are the load of the machine at the time, which I did not
control). The promise is 300 MB (the 512 MB area less the 212 MB that the server's own files and log take; 420 MB were measured to fit with nothing else in it). `bin/factory services
check postgres` passes (the lines above: the full command fills the area, is told so, and the next command has a fresh server). `Review6Postgres`
(a fake docker) and `Review6PostgresReal` (the pinned image, skipped without it).

**M4, a second finding of the full suite (`ec54885`).** The first full runs of the suite passed the real M4 tests, the next two failed them (`Review6PostgresReal`, and the
`services check` line "a command that fills the data area is told so": "nothing was found"), and repeated runs showed it was not a fluke: when a command fills the area, the write
that fails is either the write-ahead log's (a PANIC: the server stops, as measured before) or the data's (`could not extend file`: an ERROR, the command's statement fails and **the
server stays up**), and which of the two it is depends on where the last 16 MB log segment began. In the second case the reset succeeded, so nothing told the build that its
command had filled the area. Fixed: `reset.sql` computes what the databases and the log hold (`pg_database_size`, `pg_ls_waldir`) and raises `factory-full`
(`services.FULL`) when it is within 12 MB of the area (`psql -v area_mb=`, passed by `Running._psql`); `_explain` says "the database's data area (512 MB) is full after this
command: <the same cause>" when the server is up and "the database server stopped during this command: ..." when it is not. Over 6 runs of `services check` and 6 of
`Review6PostgresReal` after the change both outcomes occurred and all were green; `one reset` is still 0.10 s (median). A command that keeps 400 MB or more alive may be flagged by this
check as well, as it is close to the area (not measured); the promise stays 300 MB. The real test accepts either outcome (the client dies with the server in one of them), `Review6Postgres` has four tests of
the new path with a fake docker. My earlier M4 measurements (PANIC every time) were taken with one run per case: the table above is true of each run it was taken from and was
not enough to see the other outcome.

**M2 (the commit after M4).** `nodes.offers(ctx, state)` returns what `decide` may be offered (`Offers`: `stacks`, `services`, `left_out`, `unloadable`,
`offered`, `why_not`): an allowed stack that loads and whose toolbox is installed (`toolbox.problem(ctx, stack, resume=True)`; `nodes.tools_problem`);
a service that is configured, offered by a stack, whose sandbox is on, whose `docker` exists and answers on a local socket, and whose pinned image is
here (`services.left_out`; nothing is pulled or started). `nodes.say_left_out` prints each thing left out once, in one line (the cause, the command),
to the log and as a `left_out` event (`cli.EVENT_KINDS`), at intake and again at `decide` only when it is new (`state["left_out"]`, at most 20
lines). `decide` passes the prompt only what is offered (`stacks.decide_text`, `service_choice`); a choice that is not offered is a `NodeError`
the session is told ("which this machine cannot run now (cause): remove the `Services:` line ..."), not a stop after a paid session
(`decided_stack`, `decided_services`); a run whose `require_stack` has no stack that can run stops before any session with `MachineStopped`
(`bench` counts it as `stopped`). `cli.start_gc(cfg, quiet=...)` makes no `docker` call on a machine without `docker` and says nothing for a run
that has no service; `cli.new_services_problem` and `services.image_problem(..., resume=False)` are the refusals of `new --service` and of the
bench (what to run, no "then resume"); the resume says "then factory resume <slug> --retry". `services.docker_installed`, `services.NOT_INSTALLED`.
The daemon's own words are cut at about 150 characters in the notes and the refusals (`f96a4c9`). `Review6Defaults`, `Review6DefaultsReal` (a real
missing image name, `docker image inspect` against the pinned image with a name that is not there), `Review6DaemonWords`.
**Departure:** the existing test `StackedRun.test_a_missing_tool_of_a_stack_decide_chose_fails_before_the_prd` expected a stop after the paid decide
session when decide named a stack with no toolbox: that is the defect, so it now expects the session to be told and asked again (reason in the test).

What a new user sees (the lines printed by `s4_after.py` on this tree, `[time]` removed; the one line is the cause, then the command):

1. No `docker` on PATH.
   `factory new "<idea>" --stack python --service postgres`: `service postgres: docker is not installed (there is no `docker` on PATH): install Docker and run bin/factory services pull postgres, or build without a service (remove the [services.postgres] table of config.toml)`.
   `factory new "<idea>"`: `note: service postgres is left out of this build: docker is not installed (there is no `docker` on PATH). To have it: install Docker, then run `bin/factory services pull postgres``; decide is offered `python`, `go`, `kotlin` and no service; nothing is printed by the start-up collection (there is no docker to ask).
2. `docker` there, the daemon does not answer.
   `new --service`: `service postgres: the docker daemon does not answer (docker version exited 1: failed to connect to the docker API at unix:///run/nonexistent-r6b.sock; check if the p...): start the Docker daemon`.
   `new`: `note: service postgres is left out of this build: the docker daemon does not answer (docker version exited 1: failed to connect to the docker API at unix:///run/nonexistent-r6b.sock; check if the p...). To have it: start the Docker daemon`; the start-up collection prints one `warning: the services' leftovers were not looked for: docker ps exited 1: failed to connect to the docker API at unix:///run/nonexistent-r6b.sock; check if the path is correct and if the daemon is runn...` line (only for a run that has a service).
3. The pinned image is not on the machine.
   `new --service`: `service postgres needs its image docker.io/library/postgres:18.7-trixie@sha256:...; it is not on this machine: run bin/factory services pull postgres (a run never pulls an image)`.
   `new`: `note: service postgres is left out of this build: its image is not on this machine. To have it: run `bin/factory services pull postgres``.
4. The toolboxes are not installed (Docker fine). `factory new "<idea>" --stack python`: the run stops at intake, before any session, with `stack python needs its toolbox (<dir>) and it is not installed: run `bin/factory stacks install python`, then `factory resume <slug> --retry``.
  Without `--stack`:
   `new`: one line per stack: `note: stack python needs its toolbox (<dir>) and it is not installed: run `bin/factory stacks install python` (stack python is left out of this build)` (and the same for `go`, `kotlin`); decide is offered no stack and no service, the build goes on without a stack (as with an empty `[quality]`), and no session is spent on a choice that cannot run; with `require_stack` it stops before the first session with the same lines.
5. `[sandbox] mode = "off"`: `services need [sandbox] mode = "bwrap" in config.toml: ... Turn the sandbox on, or build without a service` (refusal and note).

**Smaller 1 (`a22ea94`).** `gate.MutationResult.draws_out` (kept in `to_json`/`from_json`), set by `run_mutation` when three times `max` runs were made and
at least four (fewer than `least`) were counted; `mutation_verdict(draws_out=)` adds ", the draws ran out: judged on k: most changes did not compile" to
the note; `nodes.mutation_facts` has an ending line for each ending of the table (time budget, draws out, decided, `max` counted, else "ran out of changes
that could be counted"); the `least` comments of python and kotlin `stack.toml`; the README table has the row. `Review6Mutation`.

**Smaller 5 (`a22ea94`).** `mutation_facts` says what counts as noticed (a failing test, a run over its time limit, a database left unusable); the red
`unjudged` reason names up to three of the runs that went over the limit (`app/x.py:2: ...`); the kotlin `program` line of `stage_lines` says "the
program's arguments follow it, and a name takes the place of `<name>` where the line has one" and does not promise a name that `gate.sh run` does not take.

**Smaller 2 (`9ca3529`).** `stacks.ENV_KEPT` and `stacks.env_dropped(name)`: the one list that refuses a name in a stack's `[env]` also says which variables of the
operator's environment are dropped. `sandbox.Policy.stack_run` (False by default) makes `sandbox.env` drop them, with `FACTORY_SERVICES` and
`FACTORY_PG_TIMEZONE` when the policy has no service; `cli.Ctx._with_stack_run` sets it for the session and command sandboxes of a build that has a
stack (never for the setup and git policies). `JAVA_HOME` is kept on purpose (it is what picks the JDK the toolbox is installed for). The kotlin
`gate.sh` unsets `JAVA_TOOL_OPTIONS JDK_JAVA_OPTIONS _JAVA_OPTIONS` before any stage. `Review6StackEnvironment` proves: the environment of a policy that is
not a stack run is byte-for-byte the one it always was (a build without a stack); what each shipped stack's `[env]` sets (`GOFLAGS`, `GOTOOLCHAIN`,
`PYTHONDONTWRITEBYTECODE`, kotlin's) still arrives, over the operator's own value; `TZ` and `LC_ALL` stay.
**Departure:** with `[sandbox] mode = "off"` nothing is dropped (the commands run with the operator's own environment, as they always did).

**Smaller 3 (`9ca3529`).** `services.known_zones()` and a check in `services.check_config`: a `timezone` that `zoneinfo` does not know is refused when the
configuration is read (`Mars/Phobos`: refused with the name; `Asia/Kolkata`, `UTC`, `Etc/GMT+5`: accepted; a machine with no zone database refuses nothing
by name). `bin/factory services check` reads the configuration first and so refuses it too. `Review6Timezone`.

**Smaller 4 (`baa42a8`, `4778244`).** `export.Setup.timed_out` (the line the factory itself writes when `gate.run_cmd` ends a command: `[factory] ... timed out after Ns` at the end of
the output; a look-alike printed by the command does not count, and a forged line could only suppress a retry); `export.prepared_retrying` does not
run again a setup that ran out of its time; the gate's reason says "(it timed out, so it was not run again)". `stackcheck` sets `ctx.setup_retry = False`
for a defect whose `expect` has `setup` or `setup_check` as its first red stage and `nodes._gate` honours it: recounted with `stackcheck.parse_expect`, **45 kotlin defects, 0 python,
0 go** (of 121, 64, 68), each of which paid a second setup before. `nodes.exported` (scenarios, the review's checkout, bench grading) uses `prepared_retrying` for a build
with a stack that has a setup command. `Review6SetupRetry`, `Review6SetupTimeoutShape`. What a full `stacks check kotlin` saves: one failed setup per each of the 45
defects; the log of `stacks check kotlin --only build/function-declaration` does not print the duration of a defect's setup (the fixture's cold setup is 323.7 s, but a
defect's setup is the rejection by `gate.sh` before Gradle runs, which I take to be seconds), so the saving is **not measured**; I give no figure.

**Smaller 6 (README, `6a0bc03`).** The plan asked to check whether a run over the limit is `unjudged` and to report instead of rewording if it still counts as noticed anywhere. It
does: `gate.run_mutation` counts a run that goes over the limit as **noticed** when the limit (three times the baseline plus a second, at least
30 s) is below the test timeout, and as `unjudged` only when the limit reached the timeout. I did not change the code. I replaced the false
sentence "a loaded machine does not make a change look noticed" with what the code does (a load that arrives after a fast baseline can push a run
over the limit and have it counted as noticed, so the verdict can be kinder than the tests deserve on a busy machine) and with the cost of a suite
whose baseline takes minutes. `Review6Docs` holds the README to the line of the code.

**Smaller 7 (`baa42a8`).** `tests/test_factory.py` records every directory `tempfile.mkdtemp` made under `/var/tmp/` in this process and `tearDownModule` removes
the ones that remain and fails; the two older `/var/tmp/factory-test-*` directories of Dec 2 are leftovers of an earlier run, not made by this suite, and
were left alone.

**Smaller 8 (`6a0bc03`).** README: the paragraph of M2, the `left_out` event, the tools probe; the lines on `stacks check go|kotlin` and on a build judged
without a database; the defects of kotlin (the sentence now points at `stacks/kotlin/defects/` with no count; the tree has 64 python, 68 go and 121 kotlin
defect directories with an `expect`, and `Review6Docs` compares any "N seeded defects" of the README with them); `bench/README.md` (lines 58, 139,
151 to 152, and the outcomes `crashed (<node>)` and `stopped`); the old plan's line 198 is marked as corrected; the comment of `benchreport.py`.
`Review6Docs`.

**Verified by running (final state, 2026-12-06 afternoon):** the four reproductions before and after; `bin/factory services check postgres` (6 runs, all green, both
ways of filling the area seen); `stacks check python --only test/pg-` and `--only frozen/`, `go --only test/pg-` and `kotlin --only test/pg-`, each `OK: 0 failing
check(s)`; the `Review6*` classes; the real tests for M4 and M2. The last full suite (`python3 -m unittest tests.test_factory`, alone but for the stack checks that followed it)
ran 2805 tests, 4 skipped, with one failure: `ReviewS1Real.test_a_stage_that_fills_the_data_area...`, an older real test that expected only the "server stopped" wording of
a full area (the race described under M4 above); it now accepts both wordings (`35b92fc`) and passes 3 of 3 runs on its own class, but the suite was not run again as a
whole after that one-line change. No `__pycache__` or `.pyc` under `stacks/`. **Reasoned only:** the kotlin JVM options interplay (`gate.sh`), the saving of Smaller 4,
the 400 MB case of M4.

**Left open.** (a) `Setup.timed_out` is read from the output text of the setup (with the `[factory]` prefix), like M3's `setup_failed` was before it: a forged line can only
suppress a retry, but a flag carried by the export would be better. (b) The real M4 tests depend on how the machine fills a tmpfs; the product handles both outcomes, but a
third outcome (a PANIC during the reset itself) was never seen and is not tested. (c) Smaller 4's saving per defect is not measured (the logs hold no per-defect setup time).

**Added by the coordinator after the first pass (four small items from three real builds of `orders-pg`).**

**PB3 (`73e8d33`).** `config.toml` `[profiles.cheap] max_review_rounds = 2` (was 1: with one round a finding can never become an issue that is fixed, and all three
builds ended `partial` on "the review ended at its round cap"). README line of the profile and `bench/README.md` say it, and that a sweep's `partial` outcomes depend on the
profile's round cap (sweeps made before are not comparable on `partial`). `Review6CheapProfile`.

**PB6 (`f0662d6`).** `nodes.covers_sentences` (called by `check_criteria`): each problem of `covers` is its own sentence per issue file, naming `issues/<file>`, what is wrong
and what to write instead: "issues/001-x.md lists 21 entries in `covers`, and an issue may list at most 20: list only the criteria this issue delivers and move the others
to an issue of their own."; "... has 1 entry in `covers` that is not a criterion id (`US-1`): write each as `US-<story>.<n>`, for example `US-1.2`."; "... lists 1 id in
`covers` that docs/PRD.md does not have (US-7.7): write only criterion ids that are in docs/PRD.md." (singular and plural right; at most 6 files named per kind, the rest
counted). `state["criteria"]["unknown"]` is counted as before. Two existing assertions on the old words were changed to the new sentences (the contract changed on purpose).
`Review6CoversSentences` (the joined case: too many, one not an id and one unknown in the same issue are three sentences).

**PB8 (`70c809a`).** `nodes.denied_text`, `DENIED_CHARS = 300`, `MAX_DENIED_NAMES = 20`: the state keeps 300 characters of a denied call (it was 120, and the review's proof
printed 100), made printable, at most 20 distinct calls per session (it was unbounded); the report's "Denied tool calls" section and `sessionproof` show the same text;
`lessons.denial_shape` is unchanged. README row corrected. `Review6DeniedCalls`.

**PB9 (`079851f`).** `services.check` now ends in `services.leftovers`: the containers it counts are those whose label holds this process's pid and start time
(`services.own`) or whose name it saw, and the volumes are those its containers mounted (`services.volumes_of`); the line says how many containers of other jobs were left
alone. The check had counted every labelled container and every volume on the machine, so another job's gate container made it fail. (With the tmpfs the check's containers
mount no volume, so the volume line is 0 and 0 here: true, and not a strong test of the leak.) The older real tests that counted every container or volume
(`ServicesReal.nothing_is_left`, `ReviewS4Real`) now count their own, for the same reason. `Review6ServicesCheckCounts` (a fake docker with a foreign labelled
container, an own one left, a replacement, own and foreign volumes) and `Review6ServicesCheckBesideAnotherJob` (real: a container of the pinned image started with
another pid in its label is present during `services check`: it passes and the container is untouched, removed by name afterwards).
