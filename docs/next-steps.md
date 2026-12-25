# Next steps

What is still to be done, as of 24 December 2026, in the order that makes sense. What has been measured so far is in [`reports/`](../reports/README.md), most recently
[bugs, features and new projects](../reports/2026-12-24-bugs-features-and-new-projects.md). If you want to help, the items marked **good to pick up** cost nothing to work on: the test suite calls no model.

## 1. Prove what is there

These need real runs, which cost money.

1. **Repeat the fifteen runs of 23 and 24 December** on the present code, to see whether the causes that were fixed stay away, and add the two ideas that were held back (`orders-pg`, `ingest-retry`).
2. **Run the unattended queue** (`factory watch`) with real models: new projects, features and bugs in one queue, with a forced interruption.
3. **Try real tickets** of projects written by other people, first without opening a pull request, then with one in a test repository.
4. **Build with the default models.** Every real build so far used the cheapest ones, so the cost and the quality of the default are not known.
5. **Try DeepSeek, Kimi and GLM** with real keys. The adapters for OpenCode, Hermes and Pi have been tested with the installed programs against a stand-in provider only.
6. **Let the review run the program.** `bin/factory stacks prove-session python --node review --mode real` failed twice in December because the reviewer's helper never ran the built program. It has not been tried since.

## 2. Known weak points

7. **A new project may have no other check on its spec than a model.** If the spec misreads the idea and the review does not notice, everything after it agrees with the mistake. Reading `docs/PRD.md` is the best protection.
8. **The rule that a contradiction with the request must be settled** before a run can end `complete` applies to new projects only, not yet to changes of existing ones.
9. **Kotlin is slow**: 22 to 38 seconds for each deliberate fault, because each pays for a Gradle test run. A warm Gradle daemon inside the sandbox, or a smaller sample, are worth measuring. **Good to pick up.**
10. **A test that is weakened while the code still passes it** is seen only by the review.
11. **Nothing mechanical checks that an in-memory stand-in behaves like the real database.** A shared contract test could be required. **Good to pick up.**
12. **Kotlin projects that the factory did not build** get no Gradle inside the sandbox.
13. **The skip check is slow in large projects without a stack**: 4.5 seconds for 800 changed files. **Good to pick up.**
14. **On systems with an older sandbox** (bubblewrap before 0.11) the factory cannot run at all; Ubuntu 24.04 is one. Whether a fallback without overlays is possible and safe has not been looked at.
15. **Sessions on other coding CLIs have no dollar limit of their own**, so one session can pass its budget before the factory notices.

## 3. Written but not connected

The code exists with tests of its own, and nothing uses it yet:

16. running issues in parallel (`factory/parallel_issues.py`; `max_parallel_issues` above 1 is refused);
17. Redis, S3 and HTTP stand-ins next to the Postgres service (`services/`, `factory/http_twin.py`);
18. the typed run state (`factory/runstate.py`).

`factory/nodes.py` is about 6,000 lines and should be split further; [development.md](development.md) shows which parts have already moved out.

## 4. Researched, not built

The notes are in [`research_notes/`](../research_notes/README.md).

19. A referee session per issue that judges at once whether an earlier test was weakened.
20. A test-first check that asks for a failed assertion, not for any failure.
21. A comparison of database schemas between migrations, and compatibility checks for stored data.
22. An experiment through the bench: the same ideas with and without the test-first check.
23. A second real service, such as a message broker.

## Open questions

- Should a network error that repeats while a project is being set up count against the project, as it does today?
- Should long runs require a token from `claude setup-token` instead of the stored login?
