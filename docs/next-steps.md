# Next steps

What is still to be done, as of 2026-12-19 (main at `86b73b0`). The list was first written on 2026-12-06 (commit
`2658d07`) and was checked item by item against the code and the 148 commits since. Item numbers are the original ones.
Each open item says whether it was found still open, partly done, or cannot be told without a paid build. The list is
in the order the work should be taken: first close the gaps in what has been verified, then fix what is known to be
weak, then build what was researched and not built. The evidence behind most items is in
[`reports/`](../reports/README.md), mainly `2026-12-06-builds-with-postgres.md`, and in the "As built" sections of the
design records under [`superpowers/plans/`](superpowers/plans).

## Where things stand

- Real builds have been run in Python, Go and Kotlin. On 2026-12-18 and 19, on the cheap profile, a Python product with
  retries, a Go product with a Postgres service and a Kotlin product each ended `complete` with every owner check passing
  (cost $0.62, $1.38 and $1.92), and small change runs (a bug fix, a feature, a refactoring) ended `complete` in each of
  the three stacks. A medium-size Python product (131 acceptance criteria, profile `medium-cheap`) ended `complete` at
  $1.71 but passed 59 of the owner's 60 checks. Two causes were found (the PRD weakened one sentence of the brief; hidden
  checks were capped at 40 for 131 criteria); fixes exist (the brief fidelity check, hidden checks written in batches)
  and a rebuild is in progress. Its result is open.
- The earlier `orders-pg` builds (2026-12-06) were all `partial`; see `reports/2026-12-06-builds-with-postgres.md`.
- The test suite count and the stack checks in the 2026-12-06 version of this page were not repeated here: run
  `python3 -B tests/run_parallel.py` for the current count.

## Done since 2026-12-06

- Item 10 (a blocked issue filed again left its dependents blocked): the issue made from a refuted conflict is the old
  issue filed again and the issues blocked on the old one are opened again for it (`d98f08e`); an issue that waits for
  several issues filed again in one round waits for all replacements (`3677f33`); the outcome and report count a refiled
  blocked issue as its replacement (`85eb18e`, `7792fcc`).
- Part of item 3 (proof builds on a later tip): see item 3.

## 1. Close the verification gaps

Nothing here needs new design. It needs running and, for the first item, investigating.

1. **The review does not run the program in a real session.** *Cannot be told without a paid session:* the proof
   (`prove-session ... --mode real`) calls a model, and none of the later complete builds says whether the bug-hunter
   ran the program. Original finding:
   `bin/factory stacks prove-session python --node review --mode real` failed twice with
   `review session: factory:bug-hunter: the run command: no such call was made`. The review's bug-hunter subagent
   never ran the built program, so the review judges code it has not executed. The `--mode exact` proofs pass for all
   three stacks. It is not known whether the failure predates the last merge: run the same proof on `b536207` to find
   out, then fix the cause (the subagent's brief, its allowed commands, or its path).
2. **Re-run the full Kotlin stack check.** *Open:* no record of a repeated full run. `bin/factory stacks check kotlin` takes about 75 minutes. Its last full
   run had one failing line (the seeded defect `frozen/hollow-contract`); the defect was rewritten and passes when run
   alone with `--only frozen/hollow-contract`, but the full check was not repeated.
3. **Run proof builds on the current tip** *(partly done)*. Done: on 2026-12-18 and 19 a Python product, a Go product with
   Postgres and a Kotlin product each ended `complete` on the cheap profile, and change runs ended `complete` in all three
   stacks. Left: the `orders-pg` brief per stack, which is what the question below was asked on, and the medium-size
   rebuild (131 criteria), whose result is open. Original text:, one per stack on `orders-pg`:
   `bin/factory bench run --ideas orders-pg --trials 1 --profile cheap --stack <name>`. These would be the first real
   sessions on the two-step frozen-tests check, on `factory-db-unreachable` (do the hidden-scenario writers use it?)
   and on two review rounds at the cheap profile. They answer the main open question: do builds now ship complete
   instead of `partial`?
4. **Independent review of the last fix pass.** *Cannot be told from the repository:* no commit records one. It is the only pass that had none. Its three parts are described in
   `superpowers/plans/2026-12-06-review6-seams-fixes.md` and
   `superpowers/plans/2026-12-06-review6-frozen-and-postgres-fixes.md`.
5. **One build at the default profile.** *Open:* the builds named above all used the cheap or medium-cheap profile. Every real build so far used `--profile cheap` (Haiku on every node). There
   is no measured cost or outcome for the default models.

## 2. Fix what is known to be weak

### Cost

6. **Kotlin's mutation check is slow**: 22 to 38 seconds per changed line (155 to 270 seconds per gate run), about a
   third of a Kotlin build. Each change pays a Gradle test run. Options to measure: a warm Gradle daemon inside the
   gate's sandbox, running only the test classes that cover the changed file, a smaller sample for Kotlin.
7. **Unmeasured costs**: the second backward step of the frozen-tests check for Go and Kotlin, and the mutation check
   for an attempt that changes tests only (argued from the code, never run).

### Structure the gate cannot see

8. **Nothing mechanical enforces the composition root or the presence of a contract test** between the in-memory fake
   and the real store. Both are left to the review. All three Postgres builds had a finding of this kind (a fake that
   disagrees with the store, a composition root in the wrong file, a missing contract test). An `arch` rule per stack
   could require that the driver is imported only in the adapter and the entry point, and that a test file runs one
   contract against every implementation of the store's port.

### Frozen tests

9. A test that is weakened while the current code still passes it is visible only to the review, because the
   reference for the backward run is the previous commit.
10. ~~A blocked issue that is filed again leaves the issues that depended on it blocked.~~ Done, see "Done since
    2026-12-06".
11. A record rebuilt with provenance `unknown` can be changed only by an operator.
12. Python's list of mismatch kinds is a heuristic: a `TypeError` caused by changed behaviour reads as `inconclusive`.
13. A test file added by an attempt that changes the process for other tests is seen only by the marker scans and
    the review.

### Postgres and services

14. `factory-db-unreachable` accepts only the three fixtures' spellings of the run command.
15. The helper is named in the command lists of builds that have no service.
16. A setup step that timed out is recognised from the text of its output (`export.Setup.timed_out`); it should be a
    flag set where the timeout happens.
17. A database PANIC during the reset itself has never been seen or tested.
18. What the retry of a failed setup step saves has not been measured.

## 3. Build what was researched and not built

The research behind these is in [`research_notes/`](../research_notes/README.md), mainly
`Quality gates for Kotlin Go Python/`.

19. **A referee session per issue**: judge whether a frozen test was weakened when the issue lands, not at the end of
    the build.
20. **A red check that requires an assertion failure.** Today most red results are a failure of any kind (a missing
    symbol, an import error), which proves less than a failed assertion.
21. **Data gates beyond the Postgres fixtures**: a schema diff between migrations, and compatibility checks for
    stored data and for exported files.
22. **A review panel across model families**, so that the reviewer does not share the implementer's blind spots.
23. **The test-first A/B experiment** through the bench: the same briefs with and without the red check, to measure
    what it buys.
24. **A second service**: a message broker such as Kafka, on the pattern of the Postgres service.

## 4. Open decisions

25. *Partly done:* a session's network failure is now told apart from a failed build (`41b9843`, `8853347`: a dead network is
    waited out and stops the run for the environment). A repeated network error in the setup step is still the build's
    red. Original question: should a network error that repeats during a build's setup step count as the factory's failure (the attempt is
    not charged to the build) instead of the build's red, as it does today?
26. *Partly done:* a login or credit failure now stops the run with the remedy and does not charge the attempt (`c081896`).
    The decision is still open. For long unattended runs the stored Claude login can come close to expiry and a run is then refused before it
    starts. Setting `CLAUDE_CODE_OAUTH_TOKEN` (from `claude setup-token`) avoids that; decide whether the factory
    should require it for runs above a given length.

## 5. Before the repository is published

These are the items that were settled before the first push. All five are done; the repository was published on
2026-12-07 at https://github.com/Joao-Pedro-MB/software-factory.

27. Done. The `LICENSE` holder is `Joao-Pedro-MB`, confirmed by the owner.
28. Done, as decided. The public repository starts from one fresh commit and receives each later version as one commit, so
    the development commits, which contain absolute paths of the development machine, are not published.
29. Done. `.scratch/` (134 working drafts and tickets from the earlier roadmap work) stays in the development checkout and is
    left out of what is published.
30. Done. The two values specific to the development machine, the entry for this machine's Go
    toolchain in `[sandbox] home_readable` and the default `builds_dir`, moved to `config.local.toml`, which is untracked
    ([settings.md](settings.md)). `config.toml` now has `builds_dir = "~/software-factory-builds"`.
31. Done. `SECURITY.md` points to the hosting platform's private vulnerability reporting, which is switched on in the
    repository settings.

## Items 6 to 9, 11 to 24

Checked and found still open: no commit since 2026-12-06 touches them (the Kotlin mutation check's time, the unmeasured
costs, the structure the gate cannot see, the frozen-tests limits, the helper's spellings and command lists, the setup
timeout test, the PANIC case, the retry measurement and the researched-but-not-built list).

## Suggested order

Take items 1 and 3 first: the review proof, then the proof builds that are left. Item 2 can run alongside them, since it
calls no model.
