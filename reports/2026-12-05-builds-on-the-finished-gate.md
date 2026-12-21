# Builds on the finished gate (commit c038542)

The same three ideas as `2026-12-05-first-stack-builds.md`, built again after the third hardening and the mutation
check: the cheap profile (haiku only) with two review rounds and a 6 USD cap, from a copy of `c038542` whose only
changes were `[quality] stacks = ["python", "go", "kotlin"]` and `[profiles.cheap] max_review_rounds = 2`. Builds are
under `~/Projects/software-factory/runs/<slug>`, run records under `~/.local/state/software-factory/sandbox/<slug>/run/`.
The observer read records; it did not run the stages on the final trees again and did not read the sources in full, so
the judgement of the code rests on the gate's events and on the reviews the builds wrote.

## Kotlin: qg2-inventory-kt

- Shipped `v0.1.0-partial`: "the review ended at its round cap with a blocker or major finding". 21:14:40 to 22:42:48,
  88 minutes (first build: 80). 2.13 USD (first: 1.56). 18 sessions, none failed, every issue on its first attempt.
  153 tests, coverage 97.66.
- Five issues: 001 to 003 from the PRD, 004 and 005 from the first review round. The issues node ran once (three
  attempts in the first build). The plan review reached its revision bound with one open problem (a missing criterion
  for a CSV syntax failure, kept in `docs/open-plan-problems.md`).
- Cost per node: research 0.04, decide 0.01, prd 0.054, plan_review 0.025, scaffold 0.031, holdout 0.038, issues 0.034,
  implement 1.51 (001: 0.53, 002: 0.45, 003: 0.50, 004: 0.012, 005: 0.022), review 0.356, ship 0.024.
- Seconds outside sessions: gates 2124 (implement 1600, review 148, ship 334, scaffold 42), red checks 113, hidden
  scenarios 57 + 27. The first build spent 1406 s on hidden scenarios: preparing the program once per tree works.
- Hidden scenarios: 40 of 40 at both review rounds and at ship.
- Gate and red check: no refusal. Red checks: 001 to 003 and 005 `red` of kind `no_count` (the tests-only tree did not
  compile), 004 `tests_only` (a contract test for the fake and the SQLite store, accepted as such).

Mutation check (max 10, floor 60), never red:

| gate | counted | noticed | invalid | score | seconds |
|---|---|---|---|---|---|
| implement 001 | 10 | 9 | 3 | 90 | 179.5 |
| implement 002 | 10 | 10 | 3 | 100 | 243.3 |
| implement 003 | 10 | 9 | 0 | 90 | 238.4 |
| implement 004 | 10 | 9 | 0 | 90 | 234.1 |
| implement 005 | 10 | 9 | 0 | 90 | 240.1 |
| ship | 10 | 10 | 0 | 100 | 233.6 |

The review gates reused the implement gate's verdict (same numbers, same seconds). The ship gate ran the mutants again
and drew another sample (100 where the gate before it said 90). About 23 minutes of the build went to the check. The
survivors of a green verdict are not recorded, so nobody can say whether the one change that survived four gates was a
gap in the tests or an equivalent change.

Review:
- Round 1: 0 blocker, 2 major, 6 minor. The majors (the test fake orders by UTF-16 where SQLite orders by UTF-8 bytes;
  `Quantity.ofStored` skips the sign rules) became issues 004 and 005, were implemented, and held.
- Round 2: 0 blocker, 4 major, 6 minor: invalid UTF-8 is replaced silently (the PRD forbids it); the fake has no
  test of a rollback in the middle of an insert; issue 005's own "both stores reject" test is missing; `UtcInstant.ofStored`
  accepts any string. Not fixed: the round cap.
- Both rounds say they could not run the program; round 2: "gradle is not on PATH in this checkout".
- Denied commands: implement 002 `env JAVA_TOOL_OPTIONS=-Xmx64m sh gradle/gate.sh run load ...` (it wanted to show the
  load under a 64 MB heap); review `printf ...` and `command -v gradle`; ship `git -C <build> ls-files`.

Code (from file lists and the reviews): about 1,600 lines of main code; `domain` (Movement, Quantity, UtcInstant,
RowParser, Anomaly), `application` (LoadMovements, ShowLevels, ReportAnomalies, ExportLevels) with
`application/ports` (MovementSource, MovementStore, LevelsSink), adapters `csv`, `sqlite`, `cli`, an 8-line `Main.kt`;
shared contract tests run against the fake and SQLite, a property test, a 500,000-row test through the CLI. A human
would want the UTF-8 rule fixed before shipping.

## Go: qg2-sessions-go

- Shipped `v0.1.0-partial`: "1 holdout scenario(s) fail: US-7.1" and the review's round cap. 22:43:04 to 23:52:53, 70
  minutes (first build: 50). 1.03 USD (first: 1.38). 19 sessions, none failed, six issues each on its first attempt.
  106 tests, coverage 89.4.
- Cost per node: research 0.043, decide 0.009, prd 0.046, plan_review 0.018, scaffold 0.019, holdout 0.034, issues
  0.031, implement 0.61 (001: 0.22, 002: 0.16, 003: 0.057, 004: 0.014, 005: 0.015, 006: 0.14), review 0.197, ship 0.021.
- Seconds outside sessions: gates 1364 (implement) + 149 (review) + 222 (ship), red checks 312, hidden scenarios 32 +
  16 (first build: 329 + 363).
- Gate and red check: no refusal; all six red checks `red` of kind `no_count`. No scenario failed for an exit status:
  the four that `go run` made fail in the first build pass.

Mutation check (max 12, floor 60), never red:

| gate | noticed of 12 | invalid | score | seconds |
|---|---|---|---|---|
| implement 001 | 12 | 1 | 100 | 108.9 |
| implement 002 | 11 | 0 | 91.7 | 101.2 |
| implement 003 | 9 | 0 | 75.0 | 170.4 |
| implement 004 | 12 | 0 | 100 | 127.6 |
| implement 005 | 12 | 0 | 100 | 127.7 |
| implement 006 | 8 | 0 | 66.7 | 213.8 |
| ship | 11 | 0 | 91.7 | 130.5 |

Eight of twelve is the least that passes a floor of 60 with twelve mutants; seven would have been red. About 16
minutes of the build went to the check.

Hidden scenarios: 33 of 34 at both review rounds and at ship. The failure is US-7.1, "a one-million-line file ingests
in one run and stats summarise it": `exit_code: got 1, expected 0`. The scenario generates the events with a script and
its expected numbers agree with the generator. Whether the program failed or the runner's time limit ended it is not
known: the review could not reproduce it (its bug-hunter says `go test` was denied, though the record shows no denial
for the review node), issue 004 was a fix written on a guess (one SELECT and one INSERT per event), and the scenario
still fails after it.

Review:
- Round 1: 1 blocker (US-7.1, not reproduced), 2 major (tabs in URLs break the text report; the property tests and the
  shared store suite the PRD asks for are missing), 6 minor. Issues 004 to 006; 005 and 006 held (`internal/app/storetest`,
  `session_property_test.go`, `order_property_test.go` exist in the final tree).
- Round 2: 0 blocker, 1 major, 8 minor: a shuffle property test that feeds sorted input on both sides; `--gap 1ns`
  exits 1 where the PRD says 2; the format list is duplicated. Not fixed: the round cap.
- Denied commands: implement 006 `ls $(go env GOMODCACHE)/pgregory.net ...; go env GOPROXY GOFLAGS; ...` and
  `ls ~/go/pkg/mod/pgregory.net`.

Code (from file lists and the reviews): 4,354 lines of Go with tests; `internal/domain` (event, reject, session,
percentile), `internal/app` (ingest, report, stats, ports, `storetest`), adapters `cli`, `jsonl`, `output`,
`rejectfile`, `sqlite`; ports inverted, the fake tested through the shared suite. A human would not ship the
million-event claim until US-7.1 is understood.

## What changed against the first builds

- Better: hidden-scenario runs about ten times shorter and no false exit-status failures; a second review round turns
  findings into issues that are implemented (two in Kotlin, three in Go) and most of them hold; the issues node passed
  at once in Kotlin; no gate, red-check or mutation refusal of honest work in thirteen mutation runs.
- Worse: wall time (the mutation check: 23 minutes in Kotlin, 16 in Go); both builds still end partial.
- Not fixed by the third hardening: the review of a stack build still could not run the program or the tests.
- New questions: what a green mutation verdict let through (not recorded); why US-7.1 exits 1.

## Python: qg2-ledger-py

Started at 23:54, alone, after the other two. Scaffold, the hidden scenarios and the issues were done (0.18 USD) when
the factory refused to start the first implement session at 00:05: "the stored Claude login expires in 25 minutes, and
a session can run up to 35 minutes". The login was renewed at 00:25 and `factory resume qg2-ledger-py --retry` went on
from the implement node; nothing was lost. The figures below are read from the run's state and events and from the two
review files; the sources were not read and the stages were not run again.

- Shipped `v0.1.0-partial`: "the review ended at its round cap with a blocker or major finding". 23:54 to 00:05 and
  00:25 to 00:57, 43 minutes of work (first build: 27). 0.98 USD (first: 0.75). 14 sessions, four issues each on its
  first attempt (three from the PRD, one from the first review round). 149 tests, coverage 94.43.
- Cost per node: research 0.042, decide 0.011, prd 0.040, plan_review 0.013, scaffold 0.013, holdout 0.032, issues
  0.031, implement 0.564, review 0.206, ship 0.028.
- Seconds outside sessions: gates 356 (implement) + 36 (review) + 155 (ship), red checks 13.5, hidden scenarios 42 + 22.
- Hidden scenarios: 40 of 40 at both review rounds and at ship.
- Gate and red check: no refusal. Red checks: 001 and 003 `red` of kind `no_count`; 002 `red` of kind `ran` (87 tests
  ran and the new ones failed: the strong red, the only one in the three builds); 004 `exempt`.
- The pytest guard (its first real run) refused nothing.

Mutation check (max 20, floor 60), never red, and never far from it:

| gate | noticed of 20 | score | seconds |
|---|---|---|---|
| implement 001 | 13 | 65 | 15.4 |
| implement 002 | 15 | 75 | 41.4 |
| implement 003 | 14 | 70 | 102.8 |
| implement 004 | 13 | 65 | 112.2 |
| ship | 13 | 65 | 122.7 |

Twelve of twenty is the least that passes; eleven would have been red. Seven changes to the domain and application
code of the shipped build are noticed by no test, with 94 % line coverage, and the record does not say which. The time
per changed run grew from under a second to about six as the suite grew (a scale test runs in every one).

Review:
- Round 1: 1 major (the in-memory fake does not honour the store's contract; the shared contract test the PRD asks for
  is missing), minors (output written before a store error, a port wider than its user, a missing subprocess smoke test,
  a missing SQLite version check). Issue 004 was filed and implemented.
- Round 2: 1 major, the same subject (the fake returns an empty tuple where SQLite raises for a missing database, and
  keeps rows after a rollback), and minors (`csv.Error` not caught at the CLI). Not fixed: the round cap.
- Round 2 says: "The bug-hunter reproduced no failures because its Bash calls were denied". The run's record holds no
  denial for the review node. The third build of three in which the review could not run the program.
- Denied commands: scaffold `printenv UV_EXCLUDE_NEWER`; implement, twice, `find src tests -name __pycache__ -type d
  -prune -exec rm -rf {} +` (the session wanted to remove the bytecode its own run of the program left under `src/`),
  one `PYTHONPATH=<absolute path>/src ...` and one `find` with absolute paths; ship `git -C <build> status --short`.

## What the three builds say together

- No refusal of honest work: 3 builds, 15 issues, 18 mutation runs, 15 red checks (13 `red`, one `tests_only`, one
  `exempt`).
- 113 of 114 hidden scenarios pass; the one failure is unexplained.
- All three end partial at the review's round cap, and in all three the last major is of one family: **the test fake
  and the real store disagree** (ordering, rollback, a missing database), or the shared contract test is incomplete.
  The gate proves that the tests pass, that they were red first, and that a sample of changes to the pure layers is
  noticed; it proves nothing about whether a fake behaves like the adapter it stands for. A real engine in the gate and
  a contract test the stack requires for every port with two implementations are the answer the design of 2026-12-06
  gives (`docs/superpowers/plans/2026-12-06-services-frozen-tests-bench.md`).
- Twelve of the thirteen `red` verdicts are the weak kind (the tests-only tree does not compile or import).
- The review ran nothing in any of the three.
- Every session that used `git -C` or absolute paths was denied; each recovered.
