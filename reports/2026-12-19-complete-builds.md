# Complete builds: three stacks and a medium-size product

Date: 2026-12-19. Each build below was run once with `bin/factory bench run --ideas <idea> --trials 1 --profile <profile>`
on the cheapest model (Haiku only), under the 6 GiB memory ceiling, one build at a time on a 16 GB machine. "Owner
checks" are the bench brief's own grading scenarios, which no session of the build ever sees; "hidden checks" are the
ones the factory writes for itself from the PRD.

| Brief | Stack | Profile | Outcome | Owner checks | Hidden checks | Cost | Time | Coverage | Mutation | Factory commit |
|---|---|---|---|---|---|---|---|---|---|---|
| `ingest-retry` | Python | cheap | complete | 18 of 18 | 39 of 39 | $0.62 | 44 min | 89% | 100% | `b343104` |
| `orders-pg` (Postgres) | Go | cheap | complete | 18 of 18 | 33 of 33 | $1.38 | 70 min | 90% | 86% | `b343104` |
| `inventory` | Kotlin | cheap | complete | 14 of 14 | 30 of 30 | $1.92 | 61 min | 96% | 100% | `86b73b0` |
| `tracker` (medium) | Python | medium-cheap | complete | 59 of 60 | 40 of 40 | $1.71 | 124 min | 87% | 100% | `ca30d12` |
| `tracker` (medium) | Python | medium-cheap | complete | 60 of 60 | 136 of 136 | $1.91 | 68 min | 98% | 100% | `d8d5370` |

Records: the sweeps under `runs/bench/` (`s20261218T100518-bc94`, `s20261218T110748-28d2`, `s20261219T015305-fc48`,
`s20261218T230855-738f`, `s20261219T031555-ede7`), each with `results.jsonl` and the build with its
`docs/FACTORY-REPORT.md`.

## What the two `tracker` builds show

`tracker` is the first medium-size brief in the bench: about 17,600 characters, a PRD of 120 to 131 acceptance
criteria, eight planned issues. The first build ended `complete` and still failed one owner check. The cause was not in
the code review: the brief says a task's dependencies are always printed in id order, the PRD the factory wrote carried
that for one command only, and the tests and hidden checks covered the narrower criterion faithfully. Two things made
that possible: nothing compared the PRD with the brief statement by statement, and the hidden checks were capped at 40
for the whole product, so 91 of 131 criteria had none.

The second build ran with three changes:

- **The brief fidelity check.** The brief was split into 170 statements; on the first PRD 19 were judged weakened and 2
  missing, and all were sent back to the PRD writer. After the revisions one statement was still open and was carried
  to the issue planner, the first review and the report.
- **Hidden checks written in batches.** Four writer sessions wrote 136 checks for 120 criteria; no criterion was left
  without one.
- **A floor under corrections of a hidden check.** A correction may not assert less than the check it replaces, and
  must quote the PRD. Six checks failed in the first review round; one pass over them found a shared cause in the
  checks themselves, five corrections were accepted and one was refused and settled by a single arbitration.

It passed all 60 owner checks, in about half the time of the first build: the first had spent some 50 minutes on fix
attempts for five hidden checks that were themselves wrong.

## What this does not show

- One build per row: no repeat trials, so nothing here says how often a build of each kind ends `complete`.
- Every build used the cheapest model. Nothing was run on the default profile.
- The network outage handling, the attempt refund after an outside stop and the arbiter triage before fix issues are
  covered by tests and were not exercised by these builds (no outage occurred, no run was cut off, and the triage did
  not fire because the shared-cause pass ran in that round).
- `orders-pg` was rebuilt in Go only; the Python and Kotlin builds of it date from 2026-12-06 and ended `partial`.
