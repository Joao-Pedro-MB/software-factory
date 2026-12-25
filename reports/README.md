# Reports

Reports of real builds made with the factory, and research reports written to decide what to build. The build reports
are dated and refer to a factory commit. They are records of what happened then, not a description of the current tip.

## Build reports

| file | what it holds |
|---|---|
| `2026-12-05-first-stack-builds.md` | The first real builds with stacks at the cheap profile: a Python ledger, a Go sessionizer and a Kotlin inventory, with cost, time, denied calls and what each build got wrong |
| `2026-12-05-builds-on-the-finished-gate.md` | The same three ideas rebuilt after the third hardening and the mutation check, with two review rounds: cost per node, mutation-check numbers, review findings |
| `2026-12-06-builds-with-postgres.md` | One brief (`orders-pg`) built once per stack against the Postgres service: all three passed the owner's 18 scenarios and shipped `partial`; what the builds and the factory got wrong |
| `2026-12-19-complete-builds.md` | Builds that ended `complete` with every owner scenario passing: Python, Go with Postgres, Kotlin, and a medium-size product on its second build; what closed the gap between the two medium builds, and what these builds do not show |
| `2026-12-24-bugs-features-and-new-projects.md` | Fifteen runs with the cheapest models: three bug fixes, six features and six new projects, each judged by separate checks; what went wrong and what was changed because of it |

## Research reports

| file | what it holds |
|---|---|
| `Claude autonomous development state of art.md` | The state of autonomous development with Claude as of 14 November 2026: skills, multi-agent orchestration, graph engineering, verification |
| `Skills and plugins for coding agents.md` | What skills and plugins do and do not add for coding agents, and what to change in the factory's own plugin |
| `Software factory improvement review.md` | A comparison of the factory with published systems and a list of improvements |

The notes these reports were written from are in [../research_notes/](../research_notes/README.md).
