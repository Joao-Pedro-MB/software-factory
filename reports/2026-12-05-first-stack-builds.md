# Tracer report: qg-ledger-py-cheap (python stack, cheap profile)

Copy of 072b6b1 at ~/.claude/jobs/1651df6f/tmp/tracer/src (only change: `[quality] stacks = ["python"]`). `stacks list` showed python installed; `sandbox-check` passed (every line "ok"). Build: <repo>/runs/qg-ledger-py-cheap. Run state/events: ~/.local/state/software-factory/sandbox/qg-ledger-py-cheap/run/{state.json,events.jsonl,logs}. Holdouts: ~/.local/state/software-factory/holdouts/qg-ledger-py-cheap/. Log: .../tracer/run.log.

## 1. Outcome, time, cost
- Outcome: SHIPPED `v0.1.0-partial` (exit partial). Reasons: holdout US-2.5 fails (38/39), and "review ended at its round cap with a blocker or major finding".
- Wall: 14:41:01 to 15:08:01, 27 min (1620 s). Total $0.75 of the $4 cap. Model: haiku only.
- 12 sessions, 0 failed, 0 transient, 0 infra retries, no `resume`. 3 issues done, 0 blocked. Each issue took 1 attempt (issue_attempts all 1, `retries` empty).
- Cost by node: research 0.03, decide 0.01, prd 0.03, plan_review 0.01, scaffold 0.02, holdout 0.02, issues 0.03, implement 0.52 (3 sessions, 216 turns, 787 s; issues 001/002/003 cost about $0.27/$0.19/$0.06), review 0.07, ship 0.02. (Cost column in the log is cumulative; per-issue figures are from the cumulative deltas.)
- 157 tests, coverage 97.77 (min 80).
- 8 denied tool calls (see section 5).

## 2. Every "no" from the gate / red check
There were none. Verified from events.jsonl: every `gate` event (scaffold, implement x3, review, ship) is `ok:true` with empty reason and stage; every `red_check` event is `outcome: red`; no retries, no contract, stack_files, setup, setup_check or marker-scan refusal appears anywhere. So there is no true-red/false-red list to give for the gate. The only failing judgement was the holdout (not the gate), which I classify below.

- Holdout US-2.5 ("Rejects a file containing bytes that are not valid UTF-8"): result `exit_code: got 0, expected 1`. Classification: false failure of the hidden check, not the code. The scenario command is `printf '...,USD,\xff\n' > u.csv && ... load u.csv`, and holdout.py runs it with `sh -c` (factory/holdout.py:277); /bin/sh is dash here, whose printf does not interpret `\xff` (I checked: `sh -c "printf 'a\xffb'"` prints the literal backslash-x-f-f; bash prints byte 0xff). So the file was valid UTF-8 and exit 0 is correct. Verified by running both shells and reading the runner; I did not run the scenario against the build itself (inferred that this is the cause). The consequence is real though: the review then received it as a "[major] holdout fails ... re-read the PRD" finding that was impossible to act on (reviewer wrote "unconfirmed"), and it alone made the run partial rather than complete.

## 3. Was test-first real?
- red_checks: 001 red (kind `no_count`, 8 new tests, 4.7 s), 002 red (kind `ran`, 5 tests, 114 ran on the old code, 17.7 s), 003 red (kind `no_count`, 7 tests, 3.8 s). All three passed first time.
- `no_count` means the previous-commit code printed no pass count at all (for 001 that is the empty tree: tests could not even be collected). That is red in the weakest sense (the module does not exist), and it satisfies the check trivially for issue 001. For 003 `no_count` is more interesting: the new tests presumably import new symbols, so the whole run errors at collection rather than failing on behaviour (inferred, I did not re-run the red check).
- The implement log for issue 010 says "Red-then-green changes", i.e. the agent itself wrote failing tests first at least in later fixes. Tests read as behaviour specs (exact stderr text `line 2: amount is not a decimal: 1e3`, exact stdout `inserted 200000, unchanged 0`, minor-unit values) rather than check-satisfying filler. Later issues edited earlier tests (report lists 001's test_main.py edited by 002, and tests/fakes.py, test_cli, test_main, test_scale, test_sqlite_store edited by 003); not blocked by anything.

## 4. The produced code (read in full: src/app, ~700 lines)
Layout and stage results (I ran the contract's stage commands myself in the build with the toolbox on PATH): `ruff format --check` 25 files formatted; `ruff check` all passed; `mypy` no issues in 25 files; `factory-py-arch` printed nothing (exit ok); `lint-imports` 4 contracts kept, 0 broken; `pytest` 157 passed in 12.5 s, TOTAL 97.77% (ports.py 80.65% only from Protocol-method branch artifacts).

Good:
- domain (Transaction, parse_transaction, currency exponent table, errors) is pure and import-linted; application has `load.py`, `reports.py`, `ports.py` (RecordSource, TransactionStore Protocols); adapters has CsvFileSource, SqliteStore, cli; `__main__.py` is a 16-line composition root injecting `SqliteStore.open` and `CsvFileSource` into `cli.run`. Dependencies are inverted at the ports; use cases are tested against a fake store.
- Money exact: amounts parsed with `Decimal(...).scaleb` in a 1000-digit context, stored as integer minor units, per-currency exponents (JPY 0, BHD 3), 64-bit overflow mapped to exit 2; no floats. Decimal-place excess is rejected rather than rounded.
- All-or-nothing: pass 1 validates every row without opening the store (reports all bad rows with line numbers); pass 2 writes in batches inside one `BEGIN IMMEDIATE` and rolls back if any conflict appears. Idempotent: PK on txn_id, same row counted "unchanged", differing row reported as conflict with its line (also handles duplicates within the file via the `pending` map).
- Bounded memory: the file is streamed twice in 5000-row batches (scale test also measures child-process RSS over a 200,000-row file); per-line UTF-8 decoding keeps exact line numbers.

Weak points a senior reviewer would raise (several also found by the factory's own review):
- `daily` running balance is never range-checked (reviewer's major; I agree from reading, not reproduced).
- `SqliteStore.find` runs one SELECT per txn_id (N+1, 200k statements per large load) although the port is batch-shaped; works but slow.
- Validation problems are accumulated in a list: a 200k-row all-bad file is not bounded in memory.
- `TransactionStore` is a wide 9-method port mixing write and read sides; the fake store disagrees with SQLite on overflow in opening/movements; date-regex duplicated in cli and domain; connection leak if schema creation fails; open failure is reported as "database write failed". Test debris: `test_sqlite_3_35_is_not_refused` has no assertion; only one Hypothesis property test (tests/test_money.py) although the PRD asked for load-vs-model properties.
- Naming wart: `InvalidValue = InvalidValueError` and `ValueOutOfRange = ValueOutOfRangeError` aliases, commented "the issue's spec name ... (the lint rule wants an Error suffix on the class itself)". This is the agent working around ruff N818 versus issue text; harmless but a human would ask why.
- Test-heavy `tests/test_main.py` (621 lines, 46 tests) end-to-end through `main`: strong behaviour coverage, but duplicates some lower-level tests.
Nothing a human would reject outright; it is a clean, working hexagonal implementation. Unverified claims for the 200k-row performance/RSS test: it passed within my full pytest run (12.5 s total), so the time limit and RSS assertion held.

## 5. Where the pipeline got in the way
- Review node could not run anything: 4 denied Bash calls (python runs against the export copy, `git -C ... diff/log`). The review summary opens "Not run: the app and git history could not be executed here ... every runtime claim below is unverified". So a paid review round was spent on code reading only, and it could not investigate the US-2.5 holdout failure (a ghost). The review stopped after round 1 ("round cap") with 3 major findings, 2 of them `kind: refactor`/code, never fixed: the run shipped partial with known majors. This is the most wasteful part: review had no way to act.
- Ship: 2 denied calls (`bin/ledger --help`, `bin/ledger balance --db /tmp/ledger-demo.db`) while trying to verify the entry point.
- Implement: `env PYTHONPATH=src lint-imports ...` denied once (agent retried without `env`, no cost beyond a turn). Scaffold: one denied `cat .gitignore; ls -la` compound.
- Holdout scenario written with `printf '\xff'` under dash (see section 2): the generator does not know the runner shell; the failure message gives no hint ("exit_code: got 0, expected 1").
- The gate itself caused no friction in this run: no refusals, no session fighting a rule apart from the exception-naming aliases. Red check `no_count` for a brand-new module is trivially satisfied, so for issue 001 it proves little.
- No repeated work seen between nodes; plan_review was 12 s and approved immediately.

## 6. Verified vs inferred
Verified by reading records/running: outcome, wall time, costs, sessions, events (no gate/red refusals), red_check outcomes and kinds, denials list, holdout US-2.5 result text and scenario command, dash vs bash printf behaviour, holdout.py using `sh -c`, all stage results on the final tree, the code reading. Inferred: that US-2.5 failure is wholly due to dash printf (not run against the build); the meaning of `no_count` for issue 003; reviewer's daily-range-check bug (not reproduced); per-issue costs (derived from cumulative totals).


# Tracer report: qg-sessions-go-cheap (go stack, cheap profile)

Copy of 908e1a3 at ~/.claude/jobs/1651df6f/tmp/tracer2/src (only change: `[quality] stacks = ["go", "kotlin"]`). Build: <repo>/runs/qg-sessions-go-cheap. Run state and events: ~/.local/state/software-factory/sandbox/qg-sessions-go-cheap/run/. Holdouts: ~/.local/state/software-factory/holdouts/qg-sessions-go-cheap/.

## 1. Outcome, time, cost
- Shipped `v0.1.0-partial`: 4 of 40 hidden scenarios fail (US-1.2, US-4.7, US-4.8, US-5.5), and the review hit its round cap with major findings.
- 15:21:19 to 16:11:26, 50 minutes. 1.38 USD of the 4 USD cap, haiku only. 16 sessions, 0 failed, no resume. Each of the 3 issues done on attempt 1 of 2. 124 tests, coverage 90.8 (minimum 80).
- Cost per node: research 0.04, decide 0.01, prd 0.05 (3 sessions), plan_review 0.03 (3 sessions), scaffold 0.02, holdout 0.03, issues 0.02, implement 1.08 (001: 0.345, 426 s, 79 turns; 002: 0.310, 266 s, 77 turns; 003: 0.421, 363 s, 97 turns), review 0.08, ship 0.01.
- Time outside sessions: gates 193 s, red check 91 s, the two holdout runs 329 s and 363 s (about 11.5 minutes, more than the review and ship sessions together).

## 2. Every "no" from the gate or the red check
None. All 6 `gate` events are `ok:true` with empty reason and stage; all 3 `red_check` events are `outcome: red`; no contract, stack_files, setup, setup_check or marker refusal.

The only "no" was the holdout, and all four failures read `exit_code: got 1, expected 2` (ingest without `--store`; `--gap 0s` for report and for stats; `--format xml`). Classification: false failure of the hidden check. The scenarios run the contract's `run_cmd`, `GOTOOLCHAIN=local go run ./cmd/sessionize ...`, and `go run` reports any non-zero exit of the program as 1 (checked with a three-line program calling `os.Exit(2)`: `go run .` printed "exit status 2" and returned 1). The program does return 2 for usage errors (`usageExit` in `cmd/sessionize/main.go`, covered by in-process tests). With `go run` no program can pass a scenario that expects a distinct exit code. Not run against a compiled binary, so "wholly caused by `go run`" is inferred. Effect: the review got four "[major] Holdout scenario ... fails" findings it could not act on, and the partial verdict comes from this.

## 3. Test-first
- All three red checks `red` on the first attempt, all of kind `no_count` (the tests-only tree printed no count, most likely a compile error: the honest Go red, and the weakest: it shows the tests name code that does not exist, not that they assert the right thing).
- New tests: 14, 9, 10. They read as behaviour specs: exact stderr summary lines (`read=1000000 accepted=1000000 duplicates=0 rejected=0 blank=0`), the exact six-line stats output, the gap boundary at one nanosecond, the same `event_id` under two users, and a shared store contract (`storecontract`) run against both the memory and the SQLite store.
- Later issues edited earlier tests (`fakes_test.go`, `ingest_test.go`, `report_test.go`, `store_test.go`); nothing looked at that.

## 4. The produced code
Stages run by the observer on a copy of the final tree with the toolbox on PATH: `factory-go-test`: `FACTORY-TESTS passed=124 failed=0 skipped=0`, total 90.8% (22 s); `go vet ./...` ok; `golangci-lint run --config .golangci.yml ./...` 0 issues. The gate reported `arch` green in every gate event.

- Layout: `internal/domain` (event, reject, session, sessionizer, the `Wins` tie-break, nearest-rank percentile); `internal/app` (Ingest, Report, Stats, and `ports.go` with RecordSource, EventStore, EventCursor, RejectSink, SessionSink); adapters jsonl, sqlite, memstore, rejectsfile, output, cli, storecontract; `cmd/sessionize/main.go` is the composition root. Dependencies inverted at the ports, the application tested against a fake store.
- Deduplication and order independence: the store keys on `event_id`; on a repeat the copy that wins under `domain.Wins` is kept (deterministic tie-break); sessions are computed at report time from the sorted stream, so `--gap` is not stored. `TestReportOrderIndependent` is a property-style test: 200 seeded random sets, random file splits and permutations, conflicting copies of one id.
- Bounded memory: ingest is one pass in batches of 10,000; the report reads through a keyset cursor of 1,000 rows and the sessionizer holds only the open session; `TestOneMillionLinesIngestInOnePass` ingests 1,000,000 lines through the real CLI. Exception: `stats` keeps one int64 per session for the percentiles.
- What a senior reviewer would raise (read, not reproduced): `--rejects` pointing at the input or the store path truncates it (`os.Create` after the input is opened: data loss, the one thing to block on); the rejects writer is not closed or flushed when ingest fails midway; tests that discard exit codes (`_, out, _ := exec(...)`); store errors that mislead ("does not exist" for any stat error); the format list duplicated; insert is a SELECT then an INSERT per event. The first two were found by the factory's review and not fixed, because the cheap profile allows one review round.

## 5. Where the pipeline got in the way
- Denied tool calls (all in `state.json`): `git -C <build> ls-files`; a Write to `/tmp/sessionize-check/in/us15.jsonl`; `export GOTOOLCHAIN=local GOPROXY=off GOFLAGS=-mod=vendor; factory-go-test` (the contract's own `test_cmd`, as the contract spells it); `GOTOOLCHAIN=local GOPROXY=off GOFLAGS=-mod=vendor go test ./internal/domain/ -run TestWins`; in ship, `env GOTOOLCHAIN=local GOPROXY=off GOFLAGS=-mod=vendor go test ./...`.
- `go run` as the contract's `run_cmd`: 4 of 40 scenarios false, a partial verdict, about 12 minutes of holdout runs, a review round spent on ghosts.
- The review ran 3 turns and executed nothing (as in the python build; this copy predates the fix).
- The Go toolchain in the sandbox worked: `go mod vendor` as the setup, offline stages, the cgo-free `modernc.org/sqlite` vendored; no setup, setup_check or marker refusal.

## 6. Verified versus inferred
Verified by records or by running: outcome, time, cost, sessions, the absence of gate and red-check refusals, red-check kinds, the denial list, the holdout failure texts and scenario commands, `go run` returning 1 for `os.Exit(2)`, the test, vet and lint results, the code read. Inferred: that the four holdout failures come wholly from `go run`; that `no_count` means a compile error; the `--rejects` truncation and the unclosed writer; the `arch` result.

# Kotlin build: not started

`factory new --stack kotlin` refused at 16:11:34 before any session, 0 USD: "the stored Claude login expires in 21 minutes, and a session can run up to 35 minutes: run `claude` once outside the factory to refresh it, or set CLAUDE_CODE_OAUTH_TOKEN (from `claude setup-token`); then run the command again". No run exists for the slug. Nothing about Kotlin was exercised.


# Tracer report: qg-inventory-kt-cheap (kotlin stack, cheap profile)

Copy of d0941d3 at ~/.claude/jobs/1651df6f/tmp/tracer3/src (only change: `[quality] stacks = ["kotlin"]`). Build: <repo>/runs/qg-inventory-kt-cheap. Run state and events: ~/.local/state/software-factory/sandbox/qg-inventory-kt-cheap/run/. Holdouts: ~/.local/state/software-factory/holdouts/qg-inventory-kt-cheap/. This is the first build after the third hardening: the review of a stack build runs in a set-up copy, the ship session may run the entry point, hidden scenarios are written for POSIX `sh`.

## 1. Outcome, time, cost
- Shipped `v0.1.0-partial` (`factory new` exit 2). Reasons: "2 acceptance criteria claimed by no issue: US-1.21, US-2.1" and "the review ended at its round cap with a blocker or major finding". No failed session, no infra retry, no resume.
- 17:34:01 to 18:53:51, about 80 minutes. 1.56 USD of the 4 USD cap, haiku only. 20 steps; each issue on attempt 1 of 2; two extra prd/plan_review cycles.
- Cost per node: research 0.04, decide 0.01, prd 0.06, plan_review 0.02, scaffold 0.02, holdout 0.04, issues 0.075, implement 1.13 (001: 0.72, 829 s, 93 turns; 002: 0.04, 233 s, 58 turns; 003: 0.37, 548 s, 84 turns), review 0.14, ship 0.025.
- Time outside sessions: gates 40 s (scaffold), 256 s (three implement gates), 103 s (review), 94 s (ship); red checks 106 s (24, 41, 41); hidden-scenario runs 703 s at the review and 703 s at ship (23.5 minutes, about 17.6 s per scenario, about 30% of the wall time).
- The issues node was refused twice on coverage ("These acceptance criteria of docs/PRD.md are claimed by no issue: US-4.4. `covers` lists 1 entries that are not criterion ids ..."; then US-1.21 and US-2.1); the third attempt was accepted and the run marked partial. The message did not say which `covers` entry was not an id.

## 2. Every "no" from the gate or the red check
None: all six `gate` events `ok:true` with empty reason and stage, all three `red_check` events `red`, no contract, stack_files, setup, setup_check or marker refusal. The declarations-only build files refused nothing this build needed: it declares `kotest-property:6.2.7` and kotlinx-coroutines, both in the read-only cache.

## 3. Hidden scenarios
40 of 40 passed at the review and at ship. The run command `sh gradle/gate.sh run ...` ends in `exec build/install/app/bin/app "$@"`, so the program's status passes through (checked: `run`, `run load`, `run bogus` each returned 2, the program's usage status). No scenario failed from a shell difference; the scenarios use the `files:` mechanism with literal CSV. Each scenario starts Gradle (`installDist`), about 17 s.

## 4. Review and ship sessions
- Denials: two, both in implement, none in review or ship: `git -C <build> log --oneline -3` and `git -C <build> status --short`.
- The review (4 turns, 154 s, 0.14 USD, 0 denials) executed the program this time: one finding quotes `sh gradle/gate.sh run levels --db /tmp/inv-probe/x.db` giving `[SQLITE_CANTOPEN]` and exit 2 (run by its bug-hunter subagent). It says its other claims were read, not run.
- Findings (0 blocker, 3 major, 8 minor), not fixed because the cheap profile allows one round:
  - major: the CSV reader appends lines to one `StringBuilder` and re-parses the whole text after each line until a quote closes, so an unclosed quote buffers the rest of the file in quadratic time (CsvMovementSource.kt:64-71);
  - major (refactor): `FakeStore.levels` returns an empty cursor while `SqliteMovementStore.levels` sums and orders; the PRD asks for a shared contract test and there is none;
  - major: the build declares `io.kotest:kotest-property:6.2.7`, which the PRD of this build forbids (the gate cannot see a PRD constraint; the review caught it);
  - minor: US-1.19 has no test; a reload not asserted; an exit code not asserted; the composition root builds adapters inside Cli.kt; `Anomalies.negativeStock` ignores the fold accumulator; nullable `transferRef` on transfer legs; a raw `[SQLITE_CANTOPEN]` when the `--db` directory is missing.
- The ship session ran 38 turns with 0 denials.

## 5. Test-first
All three red checks `red`, all of kind `no_count` (8, 3 and 7 new tests): the tests-only tree did not compile, the weak red. The tests read as behaviour specs (exact stderr lines such as `line 250001: unknown kind SALE` and `negative stock: SKU-000 WH-1 at 2026-01-06T18:53:20Z balance -998002 caused by G500000`). Only issue 003 edited earlier tests (CliTest.kt, FakeStore.kt); the review, now asked to, checked them and found no weakened assertion and no deleted test.

## 6. The produced code
Stages run by the observer on a copy of the final tree: setup, format, lint, arch, test all pass; `FACTORY-TESTS passed=96 failed=0 skipped=0`, `FACTORY-COVERAGE line=96.91`.
- Layout: Main.kt 11 lines; domain (Movement, MovementKind, value classes, Instants, Balance, RowRule, Finding); application (LoadFile, Levels, Anomalies, Export, Ports.kt with MovementSource, MovementStore, FileWriter, Cursor, ReportSink); adapters csv, sqlite, fs, cli. Dependencies point inward; the application is tested with a fake store.
- Data requirements: two-pass load (validate every row, then write in batches of 1,000 in one transaction, conflicts roll back with the line); `Long` quantities with an overflow error; the three anomaly rules as streamed sequences over store cursors; streaming CSV and cursors. Holes: the unclosed-quote buffer above, and the list of bad rows grows without bound. The 500,000-row end-to-end test loads, reloads and checks a malformed row's line number and a negative-stock finding; it does not measure memory.
- Tests: real assertions and edge cases (equal instants, non-UTC offsets, overflow); one property test only.

## 7. Where the pipeline got in the way
- Hidden-scenario runs: 23.5 minutes for two runs that both passed 40 of 40; the second ran although ship changed no code.
- The issues node: three sessions, and a partial verdict for two criteria the build did implement (a paperwork partial).
- `git -C <build>` denied twice in implement.
- Gradle, the toolbox and the read-only cache gave no trouble: no cache miss, no memory problem, setup about 4 s on a warm tree.

## 8. Verified versus inferred
Verified by records or by running: outcome, time, cost, sessions, per-stage seconds, absence of refusals, red-check kinds, denials, the issues-node messages, the 40/40 results, the review findings, the run command's exit status, the stage results, the code read. Inferred: that `no_count` means a compile failure; that ship ran the entry point; that the two unclaimed criteria were implemented; the memory findings (not reproduced).
