# Builds with Postgres: one brief, three stacks

Date: 2026-12-06. Factory commit `b536207` (the stacks, the staged gate, the red check, the mutation check, the
frozen tests and the Postgres service, all on by default). The bench brief `orders-pg` (import orders from CSV into
Postgres, report totals per UTC day, migrations, overlapping imports) was built once per stack with
`bin/factory bench run --ideas orders-pg --trials 1 --profile cheap --max-spend 5 [--stack <name>]`: Haiku only, three
issues at most, two attempts per issue, one review round. Go and Python ran side by side; Kotlin ran after them. These
are the first real sessions on the Postgres service, the frozen tests and the rule that charges a database fault to
the build that caused it.

Where the records are: the sweeps under `~/Projects/software-factory/runs/bench/` (`s20261206T102217-8d47` Go,
`s20261206T102217-a81b` Python, `s20261206T110822-75a6` Kotlin; each has `results.jsonl` and the build with its
`docs/FACTORY-REPORT.md`); events and state under
`~/.local/state/software-factory/sandbox/bench.<sweep>.orders-pg.base.t1/run/`. The numbers below are the ones the
factory recorded; the reading of the built code was done by the agent that ran the builds.

## Results

| | Go | Python | Kotlin |
|---|---|---|---|
| Outcome | partial | partial | partial |
| Minutes | 45.5 | 37.6 | 78.1 |
| Cost (USD) | 1.38 | 1.11 | 1.18 |
| Issues done (attempts) | 3 (1, 1, 1) | 3 (1, 1, 1) | 2 of 3 (1, 1, 2: the third blocked) |
| Tests at the end | 122 | 164 | 88 |
| Coverage (%) | 89.0 | 98.42 | 98.02 |
| The brief owner's scenarios | 18 of 18 | 18 of 18 | 18 of 18 |
| The build's own hidden scenarios | 37 of 40 | 33 of 34 | 40 of 40 |
| Mutation at ship (noticed of counted) | 6 of 7 | 12 of 12 | 6 of 7 |
| Gate time (s), share of the build | 342, 12 % | 219, 10 % | 1528, 33 % |
| Service container starts, faults | 19, 0 | 20, 0 | 21, 0 |
| Commands denied to sessions | 14 | 14 | 12 |

Every build passes all eighteen of the brief owner's scenarios, including the two that run overlapping imports and
the one that makes the database unreachable.

## What worked

- **The service.** Sixty container starts, 0.5 to 1.65 s each; a reset about 0.08 s; no fault, no stopped run. The
  Unix-socket route worked for psycopg, pgx and the JDBC driver.
- **The staged gate refused no attempt.** Every gate run of the three builds was green (six each in Go and Python);
  eight red checks were `red` as they should be; eight frozen checks were `ok`, with the backward run needed three
  times in Go and Python (14 to 31 s). The only refusal in the three builds is the Kotlin red check described below.
- **The structure the guides teach was built** in Go and Python: the store's port in the application layer, an
  in-memory fake, one contract run against the fake and Postgres, a concurrency test that holds a row and waits on
  `pg_stat_activity` (no sleep decides it), the UTC day cut in SQL, the driver imported only in the adapter and the
  composition root. Go's upsert is one statement in one transaction with a retry on deadlock; each migration step is
  one transaction under an advisory lock.

## What the builds got wrong, and what caught it

- **Go.** A database recorded at a newer schema version is not refused (`ErrSchemaTooNew` is declared and never
  returned): the plan review had flagged it and the review confirmed it, with no round left to fix it. The adapter
  forces UTC on every session, so its "whatever the session zone" tests cannot fail. The in-memory fake sums in
  `int64` and wraps where Postgres is exact. Year 0000 is accepted and 0001-01-01 refused. The review found the first,
  second and fourth.
- **Python.** `SET TIME ZONE` and `SET search_path` run outside the error mapping, so a failure there is a traceback
  and not the program's one line; every `psycopg.Error` is reported as "the database cannot be reached"; the contract
  has no case for one id twice in a batch.
- **Kotlin.** The composition root is in `Cli.kt`, not `Main.kt`, so the CLI tests are bound to Postgres; there is no
  contract test between the fake and `PgStore`, no test of a migration with rows, no concurrency, volume or zone
  test; the schema version is read with `to_regclass`. The review's two major findings name the missing tests.

## What the factory got wrong (each is in the fix pass that followed)

1. **"Database unreachable" was taught wrongly.** The service sets `DATABASE_URL` as well as the `PG*` variables, the
   guides tell a program to read `DATABASE_URL` first, and the same guides tell a scenario writer to "start it with
   `PGHOST=/nonexistent`". The hidden scenarios written that way found the database and failed: 3 in Go and 1 in
   Python, which were all of those builds' hidden failures and one of the two reasons each is `partial`. The
   programs were right; the scenarios were wrong.
2. **The review could not reproduce them.** Its sessions were denied `DATABASE_URL=... <program>`, `env` and
   `printenv` (8 to 11 denials per review) and wrote "could not be reproduced" as a finding.
3. **One review round ships what the review found.** The cheap profile allowed one round; all three builds are
   `partial` for "the review ended at its round cap with a blocker or major finding".
4. **The red check's refusal named no way out.** Kotlin's third issue asked for behaviour the first two had built.
   Its tests passed without its code change, the check refused it (rightly: `not_red`), the second attempt gave up,
   and the build lost its concurrency, volume and zone tests. An attempt that changes tests only would have been
   accepted; the refusal did not say so.
5. **The Kotlin mutation check costs 22 to 38 s per changed line** (155 to 270 s per gate run) against 2 to 3 s in
   Go and Python; the gate was a third of the Kotlin build. Not changed by the fix pass: it is the price of a
   Gradle test run per change, bounded by the stack's time budget.
6. **Two refusal texts cost a paid attempt each:** the `issues` step's joined `covers` message (Go and Python) and a
   duplicate scenario id in the holdout step (Python).
7. **Nothing mechanical enforces the composition root or the presence of the contract test.** Both are the review's
   to find, and it found them in the Kotlin build; with one round nothing could be done about it.

## What this says about the goal

On a real data-intensive brief the factory now produces, in each of the three languages, a program that passes an
independent owner's scenarios (including concurrency and failure of the database), with a port-and-adapter layout,
tests written before the code and proven to fail first, and a gate that refused no honest attempt. The builds are not
yet reliably complete at the cheapest profile: every one ended `partial`, twice for the factory's own wrong
teaching and each time for the single review round. The quality of the Kotlin build's tests depended on one issue
that the red check refused without saying how to pass.
