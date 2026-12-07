# Documentation map

The front page is the [README](../README.md). The manual is split by topic into the files below.

## The manual

| file | what it covers |
|---|---|
| [pipeline.md](pipeline.md) | The graph node by node, the loop bounds, outages, budgets, why a run can go unattended, issue dependencies, criterion coverage and the traceability table |
| [sandbox.md](sandbox.md) | The bubblewrap sandbox, exports of git trees, the guarantees G1 to G6 and what they do not close |
| [hidden-scenarios.md](hidden-scenarios.md) | Hidden acceptance scenarios: who writes them, where they are kept and when they run |
| [usage.md](usage.md) | Every command, the plan and ship gates, notifications, complete or partial, the plugin skills |
| [existing-projects.md](existing-projects.md) | `factory change`: implementing a tracker issue (GitHub, GitLab, Jira) in an existing repository, the project's own checks as the gate, the delivery branch and the draft request, tokens and trust, limits |
| [reports-and-lessons.md](reports-and-lessons.md) | The factory report, run metrics, the event log, `factory stats`, the retro and lessons |
| [bench.md](bench.md) | `factory bench run`, variants, resuming a sweep and `factory bench report` |
| [stacks.md](stacks.md) | Stacks, staged gates, the toolbox, the red check, frozen tests and the mutation check |
| [services.md](services.md) | The Postgres service: lifecycle, isolation, limits, cost, and what each stack adds |
| [settings.md](settings.md) | Experiment flags, fallback models, models and effort, session isolation, plugin, MCP |
| [development.md](development.md) | Working on the factory itself and running its tests |

## What is left to do

- [next-steps.md](next-steps.md): the open work in the order it should be taken: verification gaps, known weak
  points, research not yet built, open decisions.

## Decisions

- [adr/](adr): architecture decision records. `0001-plain-python-graph-runner-not-langgraph.md` explains why the
  graph runner is about 100 lines of plain Python and when to revisit that.

## Design records

[superpowers/plans/](superpowers/plans) holds dated design records. Each one was written before a piece of work, and most
have an "As built" section that says what was actually built and where it differs from the plan. They are history, not
the manual: when a record and the manual disagree, the manual and the code are right.

| file | summary |
|---|---|
| `2026-11-14-clean-export-verification.md` | Judge git objects and fresh exports of them, never the live workspace |
| `2026-11-14-gate-hardening.md` | Tamper-resistant gates: changed-file checks, a pinned contract, pinned models, failure signatures |
| `2026-11-14-sandboxing.md` | Wrap every process a build starts in bubblewrap, with a private home per build |
| `2026-11-15-holdout-scenarios.md` | Acceptance scenarios the implementer cannot see, stored outside the repository |
| `2026-12-02-industry-lessons-roadmap.md` | Multi-session roadmap: honest outcomes, bench, traceability, gates, lessons, experiment flags |
| `2026-12-05-stacks-and-staged-gates.md` | Stacks (Python, Go, Kotlin) and staged quality gates defined by the factory |
| `2026-12-05-stacks-hardening.md` | Fixes after the first review of the stacks: four ways a build was judged green wrongly |
| `2026-12-05-stacks-hardening-2.md` | Second hardening: nine such ways and six lesser problems |
| `2026-12-05-stacks-hardening-3.md` | Third hardening, after the review of the toolbox |
| `2026-12-05-mutation-check.md` | The mutation check: tests must notice when the code changes |
| `2026-12-05-last-fixes.md` | Fixes after the review of the mutation check and the first builds on the finished gate |
| `2026-12-06-services-frozen-tests-bench.md` | Design of real engines for the gates (Postgres), frozen tests, and the regression bench |
| `2026-12-06-review5-gates-bench-fixes.md` | Fixes after the fifth review: the mutation check, the review brief, the bench |
| `2026-12-06-review5-services-fixes.md` | Fixes after the fifth review of the services |
| `2026-12-06-review6-frozen-and-postgres-fixes.md` | Fixes after the sixth review: frozen tests and the stacks' Postgres |
| `2026-12-06-review6-seams-fixes.md` | Fixes after the sixth review: defaults, seams, the data area, the bench |
| `2026-12-06-issues-in-existing-projects.md` | `factory change`: a run on a clone of an existing project, from a tracker issue to a draft request |

[superpowers/notes/](superpowers/notes) holds working notes. `2026-12-05-stack-prompts-notes.md` is a hand-off note about
wiring `prompts/stack/`, the design reviewer and the data skill into the orchestrator. No run reads it.

## Lessons log

[lessons-log.md](lessons-log.md) is the append-only record of decisions about candidate lessons (accepted, rejected or
deferred), written by `factory lessons record`. See [reports-and-lessons.md](reports-and-lessons.md).

## Elsewhere

- [../bench/README.md](../bench/README.md): the bench ideas and what a sweep costs.
- [../reports/](../reports/README.md): build reports and research reports.
- [../research_notes/](../research_notes/README.md): the source notes behind the research reports.
