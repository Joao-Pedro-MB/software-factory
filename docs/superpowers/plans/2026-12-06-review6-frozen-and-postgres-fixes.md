# Fixes after the sixth review: the frozen tests and the stacks' Postgres

Date: 2026-12-06. The second reviewer of the tree at `b536207` (the frozen tests as an attacker and as an honest
developer; the Postgres guides, fixtures and defects of the three stacks) found one blocker, five major problems and
eleven smaller ones. Its probes are in `~/.claude/jobs/1651df6f/tmp/review6a/` (copies of the stacks with
`defects/{frozen,test}/probe-*`, `run_probe.py`, `pure_probes.py`, `kt_ids_probe.py`, logs `py_*.log`, `go_*.log`,
`kt*.log`); its report is quoted in the agents' briefs. The other review of the same tree has its own plan
(`2026-12-06-review6-seams-fixes.md`). Two parts, two agents: **F** (the frozen tests: `factory/gate.py`,
`factory/nodes.py`, the prompts, `stack.toml` keys, `defects/frozen/`) and **P** (the stacks' Postgres: fixtures,
`guide-postgres.md`, `defects/test/pg-*`). Each fix gets a test that fails before it; what is about real tools gets a
seeded defect or a real test.

What real builds did so far (the Go and Python `orders-pg` proof builds, six issues): the backward run ran three
times, 14 to 31 s each, always `ok`; never `inconclusive`.

## The principle

The frozen check decides mechanically what can be decided mechanically, and nothing it cannot decide is ever
accepted unseen: it goes to the review with the files named and a verdict required. The design's sentence
"expectations then cannot be weakened silently either" is replaced, wherever it stands, by what is true after this
plan.

## F1 (blocker). The backward run uses HEAD's whole test side, in two steps

Today `gate.restore_set` puts back only the changed files that declare a frozen id; a `conftest.py`, a helper, golden
data, the Go contract package and the Kotlin abstract contract keep the attempt's version, and when only such files
changed nothing is run (`backward=none`, `ok`). Shown in all three stacks (`probe-c-conftest-hollow`,
`probe-go-contract-hollow`, `probe-kt-contract-hollow`: each green today, each red with the same code bug alone).

- **The test side.** A stack's `test_paths` names every file that is test code, including shared test code that
  cannot be a test file. Go: the contract package the guide teaches is not a `_test.go` file; the stack gets a
  directory convention for such packages (decide the name: the Go habit is a package named `...test`, as
  `httptest`; the fixture's is `storecontract`), `test_paths` matches it, the guide says it in one sentence (F owns
  that sentence of `stacks/go/guide-postgres.md` and of `guide.md` if it is there), and a rule of the Go stack refuses
  a non-test file that imports `testing` outside the test side (so the assertions cannot move to a place the check
  does not see). Check what else reads `test_paths` (the red check's tests-only tree, the marker scans, coverage, the
  mutation paths) and that each still does what it should with the contract package in it. Python and Kotlin: say
  whether anything outside `tests/` or `src/test/` can hold assertions the tests call (a helper in `src/` that
  imports `pytest`, a `testFixtures` source set) and refuse it if it can.
- **When it runs.** The backward run is needed when the attempt modified or deleted any test-side file HEAD has, or
  added a test-side file in which none of the ids the attempt ran is declared (a support file: a `conftest.py`, a
  helper, data, a resource). An attempt that only adds files that declare tests runs nothing, as today. State in the
  README what is left: a new test file that changes the process for the others (a module-level patch, an `init()`, a
  static initialiser) is seen by the marker scans and the review only.
- **Step 1, strict.** The hybrid tree is the attempt's tree with every test-side file as HEAD has it (a file the
  attempt added is taken out), except the files in which every declared frozen id is one the issue may revise (those
  keep the attempt's version). Asked: every frozen id the issue may not revise. An asked id that passes here is
  settled.
- **Step 2, for what step 1 could not settle** (an asked id that failed or did not run: the old support code may not
  fit a port that grew a method, an old test may import a name that moved). The hybrid is today's: the attempt's tree
  with HEAD's version of the id-declaring files of those ids (and the files moved tests went to); the attempt's
  support files stay. When the attempt did not change the file of such an id, step 2 for it is the forward gate, which
  passed: nothing is run. Then, per id:
  - it fails: `broken`, red, as today;
  - it passes: it passes only with the attempt's support files: **`support`**;
  - it does not run: the old test itself does not fit the new code: **`inconclusive`**.
- **Python.** One module that cannot be collected must not make the ids of the other modules unrun in a backward run
  (`--continue-on-collection-errors` for that run, or what does the same); an error at a test's setup in step 2 is
  "did not run", not `broken` (the honest fixture rename of `probe-d-fixture-rename`, which is `ok` in step 1 anyway,
  must not come back as a red that blames correct code).
- **Cost.** At most two runs of the test stage per green attempt. Measure on the three fixtures and say it in the
  README with the real builds' numbers above.
- The reviewer's probes become seeded defects of each stack under `defects/frozen/` with the outcome each must have:
  the three hollow-support probes are red; the honest fixture rename is green and `ok`; the rename and the helper
  move (`probe-a-inconclusive-rename`, `probe-go-inconclusive-helper`) have the outcome F2 gives them.

## F2 (major). `support` and `inconclusive` are never free

Today `inconclusive` commits the attempt and leaves one line without file names among up to 100 notes.

- Both outcomes are **unverified**: the attempt is committed, and the state keeps, per case, the issue, the outcome,
  the test-side files the attempt changed (names), up to ten of the ids that could not be settled, and the two
  commits to compare. `frozen_check` events carry the outcome and the counts (never an id).
- **A bound.** A build accepts at most `[quality] frozen_unverified` such attempts (shipped 3; 0 refuses all), and
  one issue at most one. The next one is refused: the reason names the files and the ids, says what would settle it
  (keep the earlier tests and their support code as they are and add beside them; or, when the issue itself requires
  the change, report the conflict: F4), and is charged as any red.
- **A judgement that is required.** The review brief gets a section of its own for these cases (not a line among the
  notes): per case the issue, what could not be re-run and why, the files, and the exact command that shows the
  change, one the review's command list accepts (prove it per stack with `stacks prove-session`'s matching, not a
  reimplementation). The review's result gains `frozen_verdicts`: one per case shown, `sound` or `weakened` with a
  reason, handled as `conflict_verdicts` are: a case without a verdict is asked for again inside the node's retries
  and, if still missing, counts as an open major finding; `weakened` is a blocker finding whose issue carries
  `revises` for the issues that froze the tests, so the fix can put the expectation back. The report lists every
  case with its verdict.
- A committed attempt that **modified** a file declaring frozen ids of another issue without `revises` (it passed
  the backward run: the code was still right) is listed for the review in the same section as `changed` (no verdict
  required, the diff command given): this is the only place a weakening that today's code still satisfies can be
  seen (F3).
- `test_edits` and everything else that tells the review about edited tests use the stack's `test_paths`, not
  `gitops.TEST_PATH`, for a stack build.

## F3 (major, a limit to state and to bound). The reference is the commit before the attempt

A weakening that the current code still satisfies passes the backward run and becomes the reference; a later attempt
that breaks the behaviour is not held to the old expectation. No mechanical check closes this without a parser per
language or a run per earlier issue. What is done: the `changed` listing of F2; the README and the design say the
limit in plain words; and the frozen record keeps, per id, the commit that last changed its file (`at`), so the
review's command can show a test's history. Do not build more for this.

## F4 (major). The backward verdict is judged as the gate judges a test stage, and a refusal can be acted on

- **Verdict.** `judge_backward` trusts the id line alone; `probe-b-atexit-forge` (a module under `src/` rewrites the
  guard's verdict file at exit) turns the shipped `frozen/weakened-expectation` green. The backward run is `ok` for
  an id only if the id line says passed **and** the runner's own printed failures name it nowhere **and** the stage
  printed its summary and was not killed by a signal or the time limit; when no revisable test is in the hybrid, the
  stage is judged by the same function as the forward gate's test stage (exit status, `refuse` patterns, count).
  The forged probe becomes a seeded defect that is red. In addition the marker scan of each stack refuses, in code
  outside the test side, the names of the factory's own protocol (`FACTORY-TEST-IDS`, `FACTORY_GUARD_REPORT`, and what
  the other stacks' runners use): a build's program has no reason to hold them. Say in the README that this is a
  layer, not a proof: test and program share a process.
- **A red that can be read.** A backward-run red carries the runner's failure text for the broken ids (bounded as a
  gate's `output_tail` is), not an empty tail. The "missing" text no longer says only "moving it to another file is
  fine": it says that a test must keep its name, that a renamed or split test is a removed one, and what to do.
- **A route for an honest change of requirement.** An issue whose criteria change what an earlier test pins, without
  a planner-written `revises`, is refused and told to report a conflict; today a confirmed conflict leaves it blocked
  for good and a refuted one comes back without `revises`. The conflict record of an issue whose last red was the
  frozen check keeps the origins (the `from` of the ids named in that refusal). When the review confirms the
  conflict, the factory files the issue again with `revises` for those origins (as it files an issue from a finding),
  inside the review rounds; a refuted one is as today. Test both ways. The report says which issues were re-filed.

## F5 (minor)

1. `frozen_judge`: a new container or id is the target of at most one move (two frozen tests cannot collapse into
   one: `pure_probes.py` #1, #1b); Kotlin `[dynamic]` leaves pair only inside one class (#2).
2. `first` no longer fails open: with no usable record, the record is rebuilt from HEAD (one run of the test stage on
   HEAD's export) with a provenance no `revises` can name, and the attempt is judged against it. Say when this
   happens (a state from before, the check switched on, an operator's edit of a test, a kill between commit and
   checkpoint) and what it costs.
3. Kotlin `test_ids.declared_classes`: ids are filed by the top-level class of the file that declares the test class,
   with the nesting qualified; a nested class or `object` of the same simple name in another file takes nothing
   (`kt_ids_probe.py`).
4. A review finding's `revises` (`review_revises`): the finding must name the tests or files it means to change, the
   issue made from it may revise only the origins of frozen ids in those files, and the grant is in the report.
5. README: the line that says the backward run's service is not wired (it is); the refactors the check refuses
   (a renamed test function, a split or merged parametrised test, a de-duplicated parameter list) are listed where
   the README explains the check, with the way out.

## P1 (major). Each fixture's program uses its Postgres store

All three composition roots open SQLite from `--db`, while each `guide-postgres.md` says the composition root reads
the environment and that a hidden scenario may start the program with an unreachable database and expects one clear
message and a non-zero exit. Nothing models choosing the store, what becomes of `--db`, migrating at the start, or
turning the driver's error into the port's error that the entry point reports; in Python the obvious way is
lint-red.

- Per stack the fixture's program runs on Postgres when the service is there, by a rule the guide states in one
  sentence (decide it once and use the same rule in the three stacks; the programs keep working for a build without
  the service). The adapter turns "cannot connect" into an error of the port; the entry point prints one line and
  exits non-zero, with no trace; the migration runs where the guide says it runs.
- Tests at the program's level: it stores and reports through Postgres; with `PGHOST` pointing nowhere it exits
  non-zero with one line, within the connect timeout. The stack check's run check runs the program against the
  service. A seeded defect per stack: the program that swallows the connection error or prints a trace is red.
- The guides say what the fixture does, in the fixture's words, including `PGCONNECT_TIMEOUT`.

## P2 (minor)

1. The contract tests of the three stacks check the same things: the first of two events with one id in a batch
   wins; an event already stored is not overwritten by a later one with the same id and other values; a batch that
   fails leaves nothing behind, for the fake as for Postgres. Go gets the `pg-fake-overwrites` defect Python has;
   Kotlin gets both cases. Go's day totals go through the port and the contract as in the other two.
2. Guides: the Go `t.Cleanup` snippet checks its errors as the fixture does; a pool limit is shown where the guide
   says "below 30" (`SetMaxOpenConns` in Go, the equivalent in the other two); the Kotlin `CREATE SCHEMA $schema`
   snippet says why an identifier made by the test is safe there and that a value never is.
3. `stackcheck.parse_expect` refuses a key it does not know (Kotlin `test/pg-per-test-database` has one that works by
   accident; put it where the other two stacks keep theirs).

P does not touch `factory/gate.py`, `factory/nodes.py`, the stacks' `test_paths`, `defects/frozen/`, the sentence of
the Go guide that names where the contract package lives, or the guides' "Limits a build can meet" sections (the
other fix agent owns those). F does not touch the fixtures or the guides beyond that one sentence.

## Found sound (not to be rechecked)

`issues/` is restored from HEAD before the gate and the issue's text is read from HEAD; a second ids line is red; a
renamed test file is a deletion and an addition and is restored; a move's destination is taken out of the hybrid; the
Python and Go concurrency tests are deterministic; the Kotlin time zone in both directions; the guides' environment
tables match what the service sets; drivers are refused in the domain and application layers; a build without
Postgres is told nothing about it.

## As built: P (2026-12-06)

Part P of this plan, plus the two additions the three real builds led to (PB1, PB2, below). Where the plan said "decide", the
decision and its reason are here.

### P1. The rule, and what each program does

**The rule, the same in the three stacks and said in one sentence by each `guide-postgres.md`: when `PGHOST` is set the store is
Postgres and the location on the command line (`--db`, `-db`, the `DB` of `ingest DB CSV`) is ignored; when it is not set the store is
the SQLite file that location names.** Why this rule: the service sets `PGHOST` (and the rest) in every command, stage, mutant and
scenario of a build that has it, and in no other; the guides already promised that a hidden scenario finds its database there and may
set `PGHOST` to something that is not there; and a rule that reads one variable that the factory itself sets needs no new flag, no
configuration key and no change in `factory/services.py`. `--db` is ignored (not an error) because a scenario written for a
build that may or may not have the service passes one either way; a build without the service and without `--db` gets one line
(`no database: set PGHOST for Postgres or give --db for SQLite`) and status 1.

Each fixture has the same shape: the composition root asks the environment and picks the adapter; the adapter's `open` connects
and **migrates at every start** (an advisory lock keeps two starts from racing; the guide says so); the adapter turns the driver's
"cannot connect" (and only that) into the port's `StoreUnavailable` error, declared in the application layer so the CLI imports no
driver; the CLI prints one line, `Error: cannot connect to the database: ...` (`error: ...` in Go and Kotlin), nothing on stdout,
status 1, no trace or panic. `PGCONNECT_TIMEOUT` bounds the connect (libpq and pgx read it; pgjdbc does not, so the Kotlin
fixture passes it as `loginTimeout` and `connectTimeout`).

| stack | composition root | adapter and port error | program-level tests |
|---|---|---|---|
| python | `app/__main__.py` `open_store` | `pg_store.connect` catches `psycopg.OperationalError` (the driver's own: no broad `except`, no marker), raises `StoreUnavailableError` (`application/ports.py`); `click.ClickException` in the CLI | `tests/test_program_postgres.py`: stores and reports through Postgres (what the program wrote is in the test's schema, `--db` file never created); no `PGHOST` and no `--db`; missing socket directory; the entry point `main()` prints no trace; a unix socket that listens and never accepts, given up at `PGCONNECT_TIMEOUT=2` |
| go | `cmd/events/main.go` `openStore` | `pgstore.OpenEnv` (reads the PG* variables, so `cmd/` imports no driver) and `pgstore.Open` return `app.ErrStoreUnavailable` (`app.Unavailable(err)`); `SetMaxOpenConns(10)` | `cmd/events/main_test.go`: the same five cases through `run`, on a database of its own (`CREATE DATABASE`, dropped in `t.Cleanup`) |
| kotlin | `app.adapters.EnvironmentStores` (an `EventStoreFactory` given the environment as a map; `Main.kt` stays wiring, under 40 lines) | `PgEventStore.open(pgUrl(env))`: the URL is built from the PG* variables (`PGHOST/.s.PGSQL.PGPORT`), not from `JDBC_DATABASE_URL`, which embeds the real socket; `SQLException` of the connect becomes `StoreUnavailableException`; `Cli` prints the line | `ProgramTest`, `EnvironmentStoresTest` |

Measured: a `PGHOST` that is not a directory answers at once (Go `0.00 s`; the Python and Kotlin tests assert a bound well under
the timeout); a server that accepts and never answers is given up at `PGCONNECT_TIMEOUT` (2 s in the tests: `2.01 s` in Go; the
Python and Kotlin tests assert more than 1.5 s and less than 6 s). Without the service the programs are what they were: SQLite
from `--db`.

**The stack check runs the program against the service** (`factory/stackcheck.py`, `check_run_with_service`, after the run-status
check): three scenarios through `nodes.run_scenarios` as the hidden scenarios run it: ingest and report through the service (the
database file that is passed must not appear: that is how Postgres is told from SQLite); the same two commands with the database
unreachable (exit 1, stdout empty, `cannot connect to the database` on stderr, none of `Traceback`, `panic:`, `goroutine `,
`Exception in thread`, `Caused by:`). The three fixtures' command lines differ (`ingest CSV --db P`, `ingest -db P FILE`, `ingest
DB CSV`), so `SERVICE_PROGRAMS` in `stackcheck.py` says how each is told to ingest and report; the alternative of a key in
`stack.toml [run]` would have needed `stacks.py` for a table of three lines. A stack that offers a service and has no entry says
so with an info line.

**Seeded defects** (one per stack, `defects/test/pg-unreachable-trace`, red at the `test` stage only, each by the program-level
test that finds it): Python lets `psycopg.OperationalError` leave the adapter (a traceback), Go panics with the store's error in the
composition root, Kotlin does not catch the port's error in `Cli`. Every test that has a database passes with them; only the
tests of the program with an unreachable server find them.

### P2

- **Contract cases**, the same in the three stacks: the first of two events with one id in a batch wins; a stored event is not
  overwritten by a later one with other values; a batch whose source fails half way leaves nothing behind. For the last: Python's
  port takes an iterable, so the contract feeds it a generator that raises and holds the fake and both stores to it (the fake reads
  its source to the end before it stores: `pg-fake-partial-batch` is the defect). Go's port takes a slice and Kotlin's a list, so a
  source cannot fail half way through the port: for them the failing batch is the Postgres adapter's own test (an event id with a NUL
  byte after a good one: both gone; `pgstore_test.go`, `PgBatchTest`), the contract's cancelled context being the case every store
  has. This is not what the plan wrote ("for the fake as for Postgres"); the plan's guarantee cannot hold where the fake cannot be
  handed a failing batch, and the guides say which store each case runs on.
- **New defects:** Go `test/pg-fake-overwrites` (the fake keeps the last write), Kotlin `test/pg-fake-overwrites` (the same),
  Python `test/pg-fake-partial-batch`.
- **Go's day totals** go through the port and the contract: `domain.DayTotal` (in `domain/day.go`, not `event.go`: three frozen
  defects overlay `event.go`), `EventStore.TotalsByDay`, `app.ReportDays`, a contract case for the UTC days; the `pg-utc-day` defect is
  found by the contract and by the day test.
- **Guides:** the Go `t.Cleanup` snippet checks its errors; each guide shows a pool limit where it says "below 30" (Go
  `SetMaxOpenConns(10)`, Python `ConnectionPool(..., max_size=10)`, Kotlin `Executors.newFixedThreadPool(10)`: the Kotlin toolbox has no
  pool library, so a program with writers in several threads opens one connection each and bounds the threads); the Kotlin `CREATE SCHEMA $schema` snippet says why an identifier the test
  made is safe there and that a value never is.
- **`parse_expect`** refuses a key it does not know and a line that is not `key: value` (blank lines and `#` comments are skipped); a bad `expect` is a FAIL line of
  that defect (`check_defect`), not a traceback. Kotlin `test/pg-per-test-database` moved to `defects/honest/pg-per-test-database` and
  its `stage-free: green` line became a comment; eight other Kotlin `expect` files had a line that was never checked (a bare
  `source or script files outside` with no key, `note:` lines on the honest ones) and were fixed: the new refusal found them.

### PB1, PB2. One taught way to run the program with the database unreachable

Three real builds (Go, Python, Kotlin `orders-pg`) wrote `PGHOST=/nonexistent <program>` as the holdout prompt, the Go and Python guides
and README said; the program read `DATABASE_URL` first, connected, and their scenarios failed on a program that was right. The
review could not reproduce it: its sessions were denied `VAR=value <program>`, `env` and `printenv`.

- **`factory-db-unreachable COMMAND ...`**, a POSIX shell program, the same bytes in `stacks/{python,go,kotlin}/bin/`, in each
  stack's toolbox `bin` (first on the PATH of every stage, scenario and session of a build with that stack). It sets `PGHOST`,
  `DATABASE_URL` and `JDBC_DATABASE_URL` to the dead directory `/nonexistent` together, unsets `PGSERVICE`, `PGSERVICEFILE`,
  `PGPASSFILE` and `PGHOSTADDR`, sets leading `NAME=value` words as `env` would (so the Python run command works as written) and
  `exec`s the command. It accepts only a command that runs the program (`factory-go-run`, `bin/...`, `./bin/...`, `.venv/bin/...`,
  `python3`, `python`, `sh gradle/gate.sh ...`): each of these the sessions may run already, so it is not a way around an allowlist
  (`env`, `sh -c`, `rm`, `git` are refused with status 2). Why a program and not three documented overrides: a name is easier for a
  small model to copy than three variables, a prefix assignment is what the sessions' allowlists refuse, and the helper cannot be
  half done.
- **Allowed** by `Bash(factory-db-unreachable *)` in each stack's `bash_allow`: no change to `factory/nodes.py` is needed, because
  `code_bash`, `review_bash` and `ship_bash` already take `stack.bash_allow` (the implement, review and ship sessions), and the review
  and ship briefs list it in "also allowed". The toolbox `check` runs `factory-db-unreachable --check`. The Kotlin install gained a
  fifth argument (`{stack}/bin`), and the three toolboxes have new digests.
- **Taught**: the three guides ("The one way to start the program with the database unreachable is `factory-db-unreachable` in front
  of the run command"), `prompts/services/postgres/holdout.md` (which said to set `PGHOST=/nonexistent` in front of the command: the
  source of the failures) and `review.md` (the table of the variables the service sets, so that the review needs no `env` or
  `printenv`, and the helper); the README. Which variable wins in the fixture's program: **`PGHOST`**, in all three (psycopg and
  pgx read the PG* variables; the Kotlin program builds its URL from them); none of the fixtures reads `DATABASE_URL`, and the guides
  say so. A program a build writes that reads `DATABASE_URL` or `JDBC_DATABASE_URL` first is unreachable too under the helper.
- **Tests**: the stack check's two unreachable scenarios now start the program with the helper (so the taught form is shown to make the
  fixture's program fail with its one line, in all three stacks); the fixtures' in-process tests set the same variables the helper
  sets (`unreachable()`), because a test that runs the program in the same process cannot call a toolbox program (and a project's own
  tests must not need the factory's toolbox); `tests/test_factory.py` `DatabaseUnreachableHelper` (same bytes, executable, allowed
  to the three nodes, named in the briefs, behaviour, refusals, prompts and guides) and `ShippedKotlinStack`.
- **`stacks prove-session`** runs the helper too (`HELPER_STEP`, `sessionproof.tasks(..., helper=True)`): the real session of a stack
  that allows it is asked to run `factory-db-unreachable <run command> no-such-command` and the proof wants status 2. (`factory/sessionproof.py`
  is the one other file changed.)

**Also seen in the built code, now said by all three guides:** the adapter does not set the session's time zone (a store that forces
UTC on every connection makes a "whatever the zone" test unable to fail); only the failure to connect is "unavailable" (a query's own
error is not mapped to it); the schema version is read from the migration table itself, not with `to_regclass`, which follows
`search_path`.

### Departures and open points

- The Kotlin failing-batch case and the Go one are Postgres-only (above).
- The test of the program with Postgres in Go and Kotlin makes a database of its own (`CREATE DATABASE`) because the program
  connects from the environment and cannot be handed a schema; Python hands it a schema through `PGOPTIONS`.
- A defect that overlays a whole file must be laid over the new file again whenever the fixture's file changes: the Go and Kotlin
  `pg-*` defects, the Python `pg-*` defects and Go's honest `cmd-uses-the-system` were regenerated by applying their old difference to
  the new file.
- `stacks/kotlin/install.sh` changed its arguments: a toolbox installed before has another digest, and `bin/factory stacks install
  kotlin` is needed once (it resolves the seed again: network and minutes).

### Checks that ran, and the toolbox digests

New toolbox digests (the helper changed the three): python `0ff8b75afd4487fb` (was `cc56cffe06d2c439`), go `8608fa6d16ed8377` (was
`cdc3ee9d9ef2596d`), kotlin `a40f460ab3f92b96`.

- `bin/factory stacks check go` (full): the run of 118 min 8 s ended `FAILED: 1 failing check(s)`: the `test/pg-utc-day` defect's second
  `contains` line named a message the day test no longer prints. The line was dropped and `--only test/pg-utc` then ended `OK: 0 failing
  check(s)` (4 min 43 s). Every other check of the full run passed, among them the fixture's whole gate (mutation included), the run check
  with the service and the seven `pg-*` defects.
- `bin/factory stacks check python` (full, 34 min 39 s) ended `FAILED: 5 failing check(s)` before the last changes: two `pg-*`
  defects were laid over the old adapter file; they were laid again and `--only test/pg-` ended `OK: 0 failing check(s)`. The full check
  was then run again after the helper was added: see the report of the run for its last line.
- `bin/factory stacks check kotlin` was **not** run in full (over an hour). Run: `--only test/` (19 min 49 s; 1 FAIL, `test/pg-lost-update`:
  the defect's copy of `PgEventStore.kt` was not formatted as ktlint wants), after the fix `--only test/pg-lost` `OK: 0 failing
  check(s)` (6 min 40 s); `--only honest/` `OK: 0 failing check(s)` (17 min 50 s); `--only arch/` `OK: 0 failing check(s)` (6 min 44 s);
  `--only test/pg-unreachable` `OK: 0 failing check(s)` (9 min 9 s). Each of them starts with the fixture's own cold gate, which was green:
  format, lint (ktlint, detekt), compile, arch, test (72 tests, coverage 96.01), mutation, the run check, and the run check with the
  service (3 scenarios, 20.5 s). Not run: the other defect families of Kotlin (`build/`, `contract/`, `format/`, `lint/`, `vet/` ...) and their
  `--only` parts; none of them lays a file over one that this work changed except `test/no-test-at-all-is-red` (under `test/`, run).
- `bin/factory stacks prove-session` (one real session each, smallest model, `--mode exact`): python review and ship, go review and ship, kotlin
  review and ship all ended `OK: 0 failing check(s)`: the session ran `factory-db-unreachable <run command> no-such-command` and the program's status 2
  came back (review cost $0.0066 for python); no denial.
- `python3 -B -m pytest tests/test_factory.py -k "stack or Postgres or expect or Unreachable or sessionproof or Toolbox or toolbox"`:
  584 passed.

### Left open

- Kotlin: the full check, and the other defect families, were not run (above). The Kotlin fixture's program has been run only through
  the stack check's scenarios and `ProgramTest`; there is no unit test that `Main.kt` stays under 40 lines other than the gate's own rule.
- The failing-batch case for the fake is Python's only (the port of the other two cannot be handed a source that fails).
- `factory-db-unreachable` is on the PATH of a build of a stack, with or without the service, and is listed in "Commands you may run"
  of every build of those stacks (a build without the service has no use for it, and a call of it there still works: the variables it
  sets are unused). Naming it only for builds that have the service would need a change in `factory/stacks.py` (`prompt_block`) and
  `factory/nodes.py`; the smallest change that does what PB2 asks was the `bash_allow` entry.
- The helper's list of commands it accepts is the run commands of the three fixtures and their usual spellings; a build whose
  `run_cmd` begins with another word (`node`, `uv run`) is refused with a line that says so.
- The holdout session is told the helper by `prompts/services/postgres/holdout.md`; it does not run commands, so no allowlist
  applies to it. Whether the next real builds' holdout scenarios use the helper is for the next real build to show.

---

## As built: F (the frozen tests)

The seven review findings that are the frozen tests' (blocker 1, majors 2 to 5, minors 1 to 5 and 10 to 11 of the review) are fixed as below. The code is in `factory/gate.py`
(the pure part: `backward_plan`, `step_two_paths`, `read_run`, `settle`, `frozen_judge`), `factory/nodes.py` (`frozen_check`, `frozen_backward`, `hybrid_run`,
`frozen_checked`, the unverified cases, the verdicts, the conflict route, `frozen_rebuild`, `frozen_at`), `factory/stacks.py` (the `ids` keys, the bound's
configuration and the prompt texts), `factory/gitops.py` (`modified_test_files_between`) and the three stacks. The commits: the stacks' side (test paths, guard, marker scans, seeded defects), the factory's side (F1 to F5 and the tests), the way out of `not_red` (PB4), and the documents.

### F1. The backward run uses HEAD's whole test side

- **The test side per stack.** `test_paths` is the line. Go: `_test\.go$`, `testdata/` and a directory whose name ends in `test` or `contract` (`internal/adapters/storecontract/` is one; the fixture and the Postgres guide already
  call it that, so no fixture changed); `factory-go-arch` refuses a package outside such a directory whose non-test files import `testing` (the compiler's own reading of the imports, `go list -json`), and a package outside them
  that imports one of them. Mutation `paths` exclude those directories. Python: assertions live in `tests/`; `factory-py-arch` refuses `pytest`, `unittest`, `hypothesis` and `doctest` in `src/app`. Kotlin: `src/test`; `gate.sh arch` refuses the
  JUnit, `kotlin.test`, AssertJ, Hamcrest, Kotest, Mockito, MockK and TestNG packages in `src/main`. The three guides say so, and the Go Postgres guide says the contract package's name makes it test code (the one sentence the brief allowed).
- **The trigger** (`backward_plan`): any modified or deleted test-side file triggers a run, and so does an added one that declares no test (a helper, a fake, data); an added file that declares tests only does not (its tests are new, and
  the old ones still run in the forward gate). Every added test-side file is taken out of the hybrid, a new test file too (HEAD's side has none, and it may need a helper that HEAD's side does not have).
- **Two steps.** Step 1 is strict: the attempt's tree with the whole test side as HEAD had it. Step 2 is for what step 1 could not settle, with only the files that declare those tests put back; where the attempt did not change those files
  its forward gate is the second step, and where the second tree equals the first nothing is run twice. Outcomes: `ok`, `red` (`broken`), `support` (passes only with the attempt's support files) and `inconclusive` (does not run in either).
- **Python collection errors.** `[ids] backward = "factory-py-test --backward"` runs the same stage with `--continue-on-collection-errors`, so a module that cannot be imported hides nothing else; the id line's
  `errored` and `raised` lists (new, optional) tell a fixture error and a test that no longer fits its code from a failed expectation.
- **Decided: what an unsettled id is.** The plan's rule ("not settled in step 1, put back only the declaring files in step 2") would have made the reviewer's hollow-support probes `support`, not red: with HEAD's support put back an
  assertion fails, but the plan counted only a failure in step 2. Decision: in step 1, where *everything* of the test side is HEAD's, a failed assertion is the old expectation not holding on the new code (`broken`, red at once). What goes
  on to step 2 is only what did not run, or failed in a way that says test and code no longer fit (Python: an error in a fixture, an `ImportError`, `AttributeError`, `NameError` or `TypeError` in the call; an exception the code raised
  where the test expected a value is a broken expectation, because `revised-without-permission` and `weakened-expectation` are exactly that). Go and Kotlin need nothing: a compile error is a test that did not run.
- **Seeded defects.** `python/hollow-conftest` (the reviewer's `probe-c`: red, with the runner's failure text), `go/hollow-contract` and `kotlin/hollow-contract` (red), `go/weakened-limit-helper-moved` (the reviewer's
  `probe-go-inconclusive-helper`: red, where it used to hide the weakening), and the honest ones that must stay green: `python/honest-fixture-rename` (`probe-d`: `ok`), `go/honest-helper-moved`. The unverified ones:
  `python/unverified-renamed-exception` (`probe-a`) and `python/unverified-two-steps` (the same plus a changed `conftest.py`, so the second step is a different tree and runs) are `inconclusive`: `expect` has a new key,
  `outcome: <name>`, for a defect that is committed with that outcome.
- **Cost.** One more setup and one more run of the `test` stage per step. Measured with `stacks check <name> --only frozen/` on a busy notebook: python 11 to 19 s for one step and 39 s for two (`unverified-two-steps`); go 57 to 83 s for one step; kotlin 52 to 66 s for one step. The second step of go and kotlin was not measured. An attempt that changes no earlier test file costs nothing.

### F4. The verdict is judged as the gate judges a test stage

- `read_run` reads each step against the runner: the id line must agree with the failure lines the runner printed (`[ids] failed`, python), the stage must not have been killed (exit 124, 137, 143), and, in strict mode, a stage that
  exited non-zero with every asked id passed and none failed is refused. The forged probe (`probe-b-atexit-forge`) is `python/weakened-through-atexit-forge`: red. Its program joins the name of the guard's report file from two strings,
  because written whole the name is refused by the new marker scan (`FACTORY-TEST-IDS`, `FACTORY_GUARD_REPORT`, `FACTORY-TESTS`, `FACTORY-GUARD`, `FACTORY-COVERAGE` and `factory_pytest_guard`, in every file of the three stacks;
  `markers.txt` shows both). It is a layer, not a proof, and the README says so.
- **A red that can be read.** `FrozenCheck.tail` carries the runner's own failure text (3,000 characters, the id line out) into the gate result's `output_tail`; the "missing" text says a test keeps its name and a renamed, split or
  merged one is removed.
- **The conflict route.** `state["frozen_refusals"]` keeps, for an issue's last frozen red, the issues that froze the tests it named; the conflict record keeps them as `origins` when the last red was that one. The review confirming such a
  conflict makes `frozen_refiles` list it (from the state, so a round that failed before its commit makes the same list), and the factory writes a new issue after the findings' issues (`refiled_issue_text`: the same frontmatter and
  text, `revises` for the origins that are done issues or `scaffold`, a section saying why), marks the original `filed again as` in the report and leaves it out of the partial reasons. A refuted conflict is as before.
  **Decided: a new issue, not the same issue reopened.** Reopening would be simpler for blocked dependents, but `issue_revises` keeps only an earlier issue's number, and an issue made later than the origin it must revise (a blocked
  issue 005 against a done 007) would lose the grant. A dependent of the blocked original stays blocked on it (a limit, below).

### F2. `support` and `inconclusive` are never free

`state["frozen_unverified"]` (the case: outcome, files, up to ten ids and their count, the origins, the two commits), the bound `[quality] frozen_unverified` (default 3; 0 refuses; one per issue) checked in `frozen_checked` (the refusal is a
red of the stage `frozen_tests` with a message that names the files and ids and says what settles it), the section `$frozen_cases` of the review prompt (with a `git diff <before> <after> -- <files>` command that `REVIEW_BASH` accepts, tested
by matching the patterns), the schema's `frozen_verdicts` (`sound` or `weakened`, a reason), the retry inside `max_node_retries` for a case without a usable verdict and the major finding after it, the `weakened` blocker with `revises` for the origins
(`grant: verdict`: the factory made the finding from the verdict, so the narrowing of F5.4 does not apply), the report's lines per case with its verdict, the partial reason for a case no review judged, and `test_edits` on the stack's
`test_paths` (`gitops.modified_test_files_between(..., is_test)`). The *changed* listing (`state["frozen_changed"]`) is in the same section.
**Decided**: the unit of the bound is the case, keyed by issue (a later unverified attempt of an issue that has one is refused, not counted twice); a refused attempt is `red` in `frozen_checks` and its event has `refused: true`.

### F3. The reference is the commit before the attempt

The `changed` listing of F2, `at` in the record (`frozen_at`: the commit that last changed the file that declares the id; an untouched id keeps its `at`), and the README says the limit in plain words (and so does the design's B.1, whose
"cannot be weakened silently either" is corrected). Nothing more is built, as the plan says.

### F5

1. `frozen_judge`: a new id or container is the target of at most one move (the collapse of `pure_probes.py` #1 and #1b gives two missing tests); the `[dynamic]` leaf is no name and follows its class to the one class the rest of it went to.
2. `first` no longer fails open: `frozen_rebuild` makes the record from HEAD (one more setup and one more run of the plain `test` stage, once) with the provenance `unknown`, and the attempt is judged against it. **Decided**: the price is that
   such tests can be changed only by an operator, not by any `revises`; if HEAD is not green there is no record and the attempt is `first` as before.
3. Kotlin `test_ids.declared_classes` files only top-level declarations (brace depth 0 in the stripped source); the reviewer's `kt_ids_probe.py` now files the id under `KindParsingTest.kt`.
4. `review_revises` takes the finding's `tests` (ids or files) and the record: only the issues that froze a test in them survive; the grant is in the report (`state["revises_granted"]`).
5. README: the stale line is gone with the rewrite of the backward-run section; the refactors the check refuses are listed with the way out.

### Departures and limits

- The review prompt gained a section for every build (`$frozen_cases`, "(none)" without frozen tests); its checksum in the tests is updated with the reason.
- The full Go check had one failure that was the network (`go mod download` timed out twice in the setup of `skip/testmain-exit-zero`); that defect alone passed on a rerun.

- The discriminator of step 1 (a failed expectation is `broken` at once, only what did not run or did not fit goes on) is mine; the plan's rule, read literally, would have made the hollow probes `support`, not red.
- A blocked issue that was filed again keeps its dependents blocked.
- The command of the review's section is checked against `REVIEW_BASH`'s patterns by a unit test; it was not run through a real review session (`stacks prove-session` starts a paid session).
- The Python `MISMATCH` list is a heuristic: a `TypeError` that the code raises for a changed behaviour reads as "does not fit" and makes a case `inconclusive` (a case for the review) instead of red.
- `parse_expect` gained the key `outcome`; the other agent's P2.3 (a key it does not know is refused) edits the same function, and the integrator must merge them (`outcome` is a key).

### PB4. The way out of `not_red` (from the coordinator's real Kotlin build)

An issue whose behaviour an earlier issue had already built could not be done: the tests passed without the session's small code change, the red check refused it (`not_red`, correctly), and nothing told the session that an attempt that
changes tests only is accepted. `gate.NOT_RED_WAY_OUT` now ends the `not_red` reason ("if the behaviour was already built by an earlier issue, keep the tests, take your code change out"), the stack rules' test-first
paragraph (the implement prompt of a build with the red check) says the same, and so does `RETRY_NOTE_RED_CHECK`. **Departure:** `prompts/implement.md` itself is not changed: a build without a stack has no red check and renders it as it did
before stacks (a test holds that), so the sentence lives where only a build with the check sees it. The check is not weakened (code with tests that pass without it stays refused).
**Checked end to end** by `FrozenWholeRun.test_a_feature_issue_whose_behaviour_exists_ends_done_with_tests_only_through_the_red_and_the_frozen_checks`: a `kind: feature` issue whose attempt adds a passing test and no code is `tests_only` in the red
check, `ok` in the frozen check (the added file declares tests, so no backward run), the issue is done and the build complete; and by a red-check test that refuses the vacuous attempt and accepts the tests-only one. **Not run with a real stack:**
the mutation check. Reading the code: it mutates the whole of the stack's source (the lines an attempt added only come first), and its kept verdict is keyed by every blob of the tree, so a tests-only attempt gets its own run, with the new tests
among those that must notice a change; it adds no reason to refuse that a code change would not have had, but a project whose source is poorly tested is refused by it for any attempt.
