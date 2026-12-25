# Development

Working on the factory itself.

```bash
python3 -B tests/run_parallel.py           # the suite over worker processes; fake LLM, real git + real test gate, no cost
python3 -m unittest discover -s tests -v   # the same suite, serially (still works)
ruff check factory tests   # the lint preflight (`ruff.toml`); `tests/test_lint.py` runs it and skips without ruff
```

`ruff` is a development tool only: the orchestrator needs nothing installed. The rules are pyflakes and bugbear with no line
length and no formatting, because the code uses long lines on purpose.

`tests/run_parallel.py [-j N] [--timeout S] [-v] [names...]` finds the test classes with unittest's own discovery and gives them,
one at a time, to worker processes, the longest first by the seconds kept in `~/.cache/software-factory/test-timings.json` (a
missing or broken file only makes the first run slower). Each worker has a temporary directory of its own. The classes that use
the real Docker daemon or a fixed path or port (found by an explicit `parallel_unsafe = "why"`, a list, or by their source text,
base classes included) run first, one after another and alone, then the rest over all the workers. Failures are printed in full;
the last line gives totals and time; the exit status is non-zero for a failure, an error, an unexpected success, a worker that
died or hung (`--timeout`, 1800 s a class) or a count of tests that differs from what discovery listed. Ctrl-C kills the workers.

Measured on 24 December 2026 on a laptop with 16 cores and 14 GB: 5,570 tests, none failing (5 skipped), in 1,115 s with 8 workers. A worker needed under 600 MB beside its test processes, so the default is 4 workers, fewer when the free memory
less 2 GB would not give each 700 MB. The classes that use the real Docker daemon take about two minutes together (the pinned
Postgres image must be on the machine, else they skip).

## Where the nodes' code is

`factory/nodes.py` holds the graph, the session wrapper (`call`), the commit guard and every node that starts a session or commits. What
only turns text, state or settings into text, numbers or lists lives in small modules that import nothing from `nodes`; `nodes.py` imports
every moved name, so `nodes.<name>` still works for every caller and a test may patch it there. A name a test patches through `nodes`
(for example `commit`, `emit`, `call`, `put`, `gate`, `partial_reasons`, `work_estimate`, `session_estimate`, `budget_short`) stays in
`nodes.py`, with the functions that call it by that name: a patch only reaches a caller that looks the name up in the module at call time.

| Module | Holds |
|---|---|
| `sessiontools.py` | the tool sets and Bash allow-lists of a session, the review result schema |
| `sessionrecords.py` | session failure types, spend, denied-tool and probe records |
| `escalation.py` | the model an attempt uses, session price estimates, the review budget lines |
| `staging.py` | path bounds, regular-file reads, staging and change lists in the workspace |
| `gatehelpers.py` | gate limits, mutation settings, marker checks |
| `stackfiles.py` | a stack's files in the build, the setup command, the default `.gitignore` |
| `issuefiles.py` | issue files and PRD criteria: front matter, kinds, blockers, criterion ids |
| `release.py` | release-age rules and their notes |
| `decisions.py` | offers, services and criteria limits of the decide and PRD stages |
| `planlines.py` | the plan review's and the fidelity pass's rows as lines of text |
| `promptparts.py` | the text pieces a prompt appendix is built from |
| `holdoutfiles.py` | small helpers of the hidden-scenario stage |
| `claims.py` | conflicts, claims, lineages and their reports |
| `issuecap.py` | the issue cap: plan-one, pruning, over-cap messages |
| `retries.py` | what an implement retry is told, the attempt report, leftover-session helpers |
| `frozen.py` | frozen-test and revise bookkeeping |
| `arbitration.py` | hidden-check arbitration and triage helpers |
| `followups.py` | review follow-ups and scope |
| `refiles.py` | refiled issues and stragglers |
| `amendment.py` | the PRD amendment's rules |
| `report.py` | the lines of the ship write-up |

## Repository layout

| Directory | Holds |
|---|---|
| `factory/`, `bin/` | the orchestrator (standard-library Python only) and its entry point `bin/factory` |
| `prompts/` | the prompt of each step, the rules every session reads, and blocks per language and service |
| `stacks/` | the three languages: definition, guide, pinned files, a fixture project and seeded defects |
| `services/` | the scripts the Postgres container runs; the other directories are not connected yet |
| `skills/`, `plugin/`, `plugin-stack/`, `plugin-ops/`, `.claude-plugin/` | skills and Claude Code plugins: those that sessions load, and `plugin-ops`, with which you drive the factory from your own Claude Code |
| `mcp/` | an example MCP configuration; none is enabled |
| `examples/` | example specs for `factory new`, `change` and `watch` |
| `bench/` | ideas with grading scenarios, variants, and reference programs that prove the scenarios |
| `tests/` | the test suite |
| `docs/`, `reports/`, `research_notes/` | the manual and design records, reports of real builds, and the notes behind the research |
| `config.toml` | every setting, with comments; your own values go in `config.local.toml`, which git ignores |
