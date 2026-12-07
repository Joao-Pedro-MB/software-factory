# Next steps

What is still to be done, as of 2026-12-07. The list is in the order the work should be taken:
first close the gaps in what has been verified, then fix what is known to be weak, then build what was researched and
not built. The evidence behind most items is in [`reports/`](../reports/README.md), mainly
`2026-12-06-builds-with-postgres.md`, and in the "As built" sections of the design records under
[`superpowers/plans/`](superpowers/plans).

## Where things stand

- The test suite passes (3123 tests, 4 skipped). The full stack checks pass for Python and Go, and
  `bin/factory services check postgres` passes all 15 lines.
- Real builds have been run in Python, Go and Kotlin. On the Postgres-backed brief `orders-pg` each stack's build
  passed all 18 of the brief owner's grading scenarios at the cheapest profile, and all three shipped as `partial`.
- `factory change` (an issue of an existing project, to a draft request) is built, has had two independent reviews
  and two real runs on a toy project with local stand-ins (`reports/2026-12-07-first-change-runs.md`). See section 6
  for what has not been verified.
- `factory change` has had one real run on a real project, at the default models: complete, $6.23, the project's
  slow real-model tests pass on the result (`reports/2026-12-07-change-run-local-simple-rag.md`).
- Those builds ran before the last fix pass (the two-step frozen-tests check, the `factory-db-unreachable` helper, two
  review rounds at the cheap profile). No build has run since.

## 1. Close the verification gaps

Nothing here needs new design. It needs running and, for the first item, investigating.

1. **The review does not run the program in a real session.**
   `bin/factory stacks prove-session python --node review --mode real` failed twice with
   `review session: factory:bug-hunter: the run command: no such call was made`. The review's bug-hunter subagent
   never ran the built program, so the review judges code it has not executed. The `--mode exact` proofs pass for all
   three stacks. It is not known whether the failure predates the last merge: run the same proof on `b536207` to find
   out, then fix the cause (the subagent's brief, its allowed commands, or its path).
2. **Re-run the full Kotlin stack check.** `bin/factory stacks check kotlin` takes about 75 minutes. Its last full
   run had one failing line (the seeded defect `frozen/hollow-contract`); the defect was rewritten and passes when run
   alone with `--only frozen/hollow-contract`, but the full check was not repeated.
3. **Run proof builds on the current tip**, one per stack on `orders-pg`:
   `bin/factory bench run --ideas orders-pg --trials 1 --profile cheap --stack <name>`. These would be the first real
   sessions on the two-step frozen-tests check, on `factory-db-unreachable` (do the hidden-scenario writers use it?)
   and on two review rounds at the cheap profile. They answer the main open question: do builds now ship complete
   instead of `partial`?
4. **Independent review of the last fix pass.** It is the only pass that had none. Its three parts are described in
   `superpowers/plans/2026-12-06-review6-seams-fixes.md` and
   `superpowers/plans/2026-12-06-review6-frozen-and-postgres-fixes.md`.
5. **One build at the default profile.** Every real build so far used `--profile cheap` (Haiku on every node). There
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
10. A blocked issue that is filed again leaves the issues that depended on it blocked; they are not rewired to the
    new issue.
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

25. Should a network error that repeats during a build's setup step count as the factory's failure (the attempt is
    not charged to the build) instead of the build's red, as it does today?
26. For long unattended runs the stored Claude login can come close to expiry and a run is then refused before it
    starts. Setting `CLAUDE_CODE_OAUTH_TOKEN` (from `claude setup-token`) avoids that; decide whether the factory
    should require it for runs above a given length.

## 5. Before the repository is published

These are the items that were settled before the first push. All five are done; the repository was published on
2026-12-07 at https://github.com/Joao-Pedro-MB/software-factory.

27. Done. The `LICENSE` holder is `Joao-Pedro-MB`, confirmed by the owner.
28. Done, as decided. The public repository starts from one fresh commit, so the earlier commits, which contain absolute
    paths of the development machine, are not published.
29. Done. `.scratch/` (134 working drafts and tickets from the earlier roadmap work) is git-ignored and is not published.
30. Done. The two values specific to the development machine, the entry for this machine's Go
    toolchain in `[sandbox] home_readable` and the default `builds_dir`, moved to `config.local.toml`, which is untracked
    ([settings.md](settings.md)). `config.toml` now has `builds_dir = "~/software-factory-builds"`.
31. Done. `SECURITY.md` points to the hosting platform's private vulnerability reporting, which is switched on in the
    repository settings.

## 6. Issues in existing projects (`factory change`)

The mode is described in [existing-projects.md](existing-projects.md). It is tested with a fake model, local
repositories as the remote and a local HTTP server as the forge; the items below are what that cannot show.

32. **A run against a real forge.** No request has been opened on GitHub or GitLab, and no issue has been read from
    a real Jira. The request shapes were checked against the forges' documentation, not against the forges. First
    run: a repository of your own, one small issue, `[gates] before_ship = "pause"`, and read the change before it is pushed.
33. **The text of a session in the request.** It is made inert by rules written from the forges' documentation
    (mentions, references, closing keywords, GitLab quick actions, HTML). Check on a real GitLab project that a
    description holding `/ready` and `/merge` leaves the request a draft.
34. **Jira search.** `--jql` and `--board` use `/rest/api/2/search/jql` and fall back to the older endpoint. Neither
    was run against Jira Cloud or Data Center.
35. **Larger projects.** Every gate is a full export and a cold setup, and a failed attempt reinstalls in the
    workspace. Nothing was measured on a project with a slow install or a long test suite.
36. **Projects whose tests need a service.** A change run has no stack, so the Postgres service is not offered to
    it. A project whose tests need a database, Docker or the network cannot pass `onboard`.
37. **A fork workflow.** The branch is pushed to the repository the clone came from. Contributing to a project you
    cannot push to needs a second remote and a request across repositories.
38. **Writing back to the tracker.** Nothing is posted on the issue (a link to the draft, a status change in Jira).
39. **The checks a stack gives a new build.** The red check, frozen tests and the mutation check do not run on a
    change. Test-first is asked for by the prompt and judged by the review only.
40. **GitLab comments.** One page of 100 notes is read, newest first. On an issue with many system notes few real
    comments are left.

## Suggested order

Take items 1 and 3 first: fix the review proof, then run the three proof builds. Their outcome decides how much of
section 2 matters. Item 2 can run alongside them, since it calls no model.
