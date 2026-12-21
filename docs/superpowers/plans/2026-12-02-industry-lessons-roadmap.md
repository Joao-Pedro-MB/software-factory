# Industry-Lessons Roadmap: Multi-Session Implementation Plan

> **For agentic workers:** this is a roadmap, not a step-level plan. Each session below is sized for one fresh Claude Code session. A session starts by writing its own step-level plan in `docs/superpowers/plans/` in the format of `2026-11-15-holdout-scenarios.md` (failing test first, checkbox steps), then executes it. Follow "Session protocol" and "Global constraints" in every session.

**Goal:** Turn the factory from "enforces integrity, cannot measure itself" into a factory that reports honest outcomes, measures its own success rate and cost, traces every acceptance criterion from PRD to verdict, lets the operator set where a human steps in, proposes its own improvements for review, and (after an explicit scope decision) can change an existing repository as well as build a new one.

**Tickets:** `.scratch/industry-lessons-roadmap/` holds one ticket per vertical slice of sessions S0 to S12 (39 tickets with blocking edges; index in `spec.md`). Sessions S13 to S16 are ticketed after ADR 0002.

**Inputs:**

- `reports/Software factory improvement review.md`: 17 ranked improvements. Row 1 (`AGENTS.md`) is done. Rows 2–17 are not in the code (checked by grep on `main` @ `b0f38ac`).
- The industry study of Factory AI (Droid), Mastra Factory and Warp Factories: `~/Projects/software-factories-from-the-industry/notes/distillation.md`, with per-vendor findings and sources beside it.
- The two kept builds, `runs/tracer-export5` and `runs/tracer-plugin1`. Both are cheap-profile tracers ($0.15 and $0.20).

**Starting point (2026-12-02):**

- `main` @ `b0f38ac`, working tree clean, no git remote.
- Test suite: 654 tests, 2 failures, 3 skipped (two runs, same result). Both failures are `test_an_ignored_file_cannot_change_the_result`, in `GateOnExport` and `GateOnExportSandboxed`. The test passes with `PYTHONDONTWRITEBYTECODE=1` in the environment and fails without it. See S0. After S0: 654 tests, 0 failures, 3 skipped, with and without `PYTHONDONTWRITEBYTECODE` set (the two in-workspace `TEST_CMD` runs in the suite now pass that variable).
- Installed CLI: Claude Code 2.1.334. Per `claude --help`, `--fallback-model` takes a comma-separated list tried in order, and `--permission-prompts none` denies automatically anything that would prompt.
- Session logs already hold `usage`, `modelUsage`, `num_turns`, `duration_ms` and `subagent_stats`; `factory/llm.py` `parse_result` drops them.
- Code read in full for this plan: `factory/nodes.py`, `graph.py`, `llm.py`, `config.toml`, `README.md`, every prompt. Skimmed: `cli.py`, `holdout.py`, `gate.py`. Not read in full: `sandbox.py`, `safefs.py`, `gitops.py`, `export.py`, `treecheck.py`, `tests/test_factory.py`. Step-level plans must re-check interfaces in those files.

---

## 1. What the industry comparison adds to our own review

The November review already concluded that integrity is our strongest part and self-knowledge the weakest. The industry study agrees and adds three things: where the vendors themselves backed off, which of their ideas fit a local single-operator factory, and what the shared product shape is (work item in, reviewed pull request out, on an existing repository).

| Industry idea | Who | Where we stand | Session |
|---|---|---|---|
| Define "done" before the work; features claim the assertions they cover | Factory AI validation contract | Holdouts are written before issues (ahead). No criterion-to-issue trace, no negative assertions | S6 |
| "Green tests, no behavior"; a mission that did nothing reported success (Factory-AI/factory#2) | user reports | `tracer-plugin1` got a clean `v0.1.N` tag with 30/31 holdouts and the review-round cap hit | S1 |
| A deterministic engine owns every transition; every side effect is a recorded decision | Mastra | The orchestrator owns state and git (parity). No event log | S2 |
| Per-phase autonomy dials; risk-tiered approval; shadow mode. All three vendors retreated from full auto | Mastra, Factory AI, Warp | No human checkpoint at all, by design | S9 |
| Measure cost per PR and human interactions per PR, not share of PRs | Warp | Cost by node only. No tokens, no cross-run view, no intervention count | S2 |
| Route models by replaying your own tasks | Warp | Models pinned per node by judgement | S4, S11 |
| Self-improvement ends in a human-approved change to the factory's own definition | Warp observer, Factory AI Signals | Nothing kept between runs | S10 |
| Score and fix the repo before granting autonomy | Factory AI Agent Readiness | Greenfield only, so not needed yet | S7, S13 |
| Independent reviewer, separate session and model, distrusting repo instructions | all three | Already stricter than all three | none |
| Factory definition as reviewable files | Warp | `config.toml`, `prompts/`, `plugin/` already are. Not swappable per run | S4 |
| Issue to reviewed PR on an existing repo | all three | Absent by design | S12–S16 |
| Parallel agents | Factory AI Workstreams, Warp | Absent, correctly for now (ADR 0001) | after S8, only if measured |

Not borrowed, and why: see section 7.

## 2. Sequencing logic

1. **Honest outcomes before the benchmark.** A benchmark that counts a `-partial` build as shipped, or loses trials to API noise, measures nothing. S1 comes first.
2. **Metrics before the benchmark.** The benchmark report is mostly S2's numbers aggregated.
3. **The benchmark before anything marked "measure first".** This is the owner's rule from the review: adopt a change only when its cost is worth a measured benefit. S4 and S5 produce the instrument. Gate G1 closes when a baseline exists.
4. **Cheap, evidence-backed fixes do not wait for the benchmark.** S3, S6, S7 and S8 answer documented failures and cost hours to two days each. They can run while S5's content is being written.
5. **A scope decision before change mode.** Change mode is two to three weeks and changes what the factory is. Gate G2 is the owner's call, informed by G1.

## 3. Session map

Effort figures are the review's estimates where one exists (one developer working with subagents, tests included). "Spend" is real model spend the session needs beyond development.

| # | Session | Phase | Depends on | Effort | Spend | Status |
|---|---|---|---|---|---|---|
| S0 | Green baseline | A. Honest outcomes | none | under 1 hour | none | done |
| S1 | Failure classes and an honest verdict | A | S0 | 1 day | tracer ≤ $4 | todo |
| S2 | Run metrics, event log, `factory stats` | A | S1 | 1 day | tracer ≤ $4 | todo |
| S3 | Session and install hygiene | A | S2 | 1–1.5 days | about $1 | todo |
| S4 | `factory bench` runner | B. Instrument | S1, S2 | 2 days | tracer sweep ≤ $16 | todo |
| S5 | Bench content and baseline sweeps | B | S4 | 3–5 days, mostly content | owner sets ceiling | todo |
| **G1** | **Baseline known** | | S5 | | | |
| S6 | Criterion traceability and negative assertions | C. Contract | S1 | 1 day | tracer ≤ $4 | todo |
| S7 | Spec-conflict exit and static checks | C | S1 | 0.5–1 day | tracer ≤ $4 | todo |
| S8 | Issue dependency edges and interface blocks | C | S6 | 1–2 days | tracer ≤ $4 | todo |
| S9 | Gates: human pauses and autonomy dials | D. Autonomy | S1, S2 | 1–1.5 days | tracer ≤ $4 | todo |
| S10 | Retro and lessons loop | E. Learning | G1, S2 | 1–1.5 days | small | todo |
| S11 | Experiment batch (repeatable) | E | G1 | 0.5–3 days each | per experiment | todo |
| **G2** | **Scope decision: change mode or not** | | G1 | | | |
| S12 | Change-mode design spike and ADR 0002 | F. Change mode | G2 | 1 day | none | todo |
| S13 | `factory ready`: readiness report | F | S12 | 1–2 days | none | todo |
| S14 | Change pipeline skeleton | F | S13, S8 | 3–4 days | none (fake LLM) | todo |
| S15 | Change-mode prompts, delivery, tracer | F | S14 | 3–4 days | tracers ≤ $12 | todo |
| S16 | Change-mode bench and issue intake | F | S15, S4 | 2–3 days | owner sets ceiling | todo |

Order of work: S0 → S1 → S2 → S3 → S4 → S5 (content can be written in parallel with S6–S8) → S6 → S7 → S8 → S9 → G1 → S10, S11 → G2 → S12–S16.

## 4. Global constraints (every session)

Carried over from the existing plans:

- Standard library only; no new dependencies in the orchestrator.
- Tests use `unittest` and the existing `FakeLLM`; no test invokes the real `claude` binary. Run all: `python3 -m unittest discover -s tests 2>&1 | tail -20`.
- One branch per session, `feat/<session-slug>`, from `main`. Stage files by name; never stage `reports/` or `research_notes/` unless the session's deliverable is a report.
- Conventional commits ending with a `Co-Authored-By:` line for the model doing the work.
- A `state.json` written before the session's change must still resume. Every new state key is read with a default.
- Nothing derived from a holdout scenario's `cmd`, `stdin`, `files` or `expect` may reach the workspace, `state.json`, a prompt, an event, a metric or a report. Only `id`, `title` and pass/fail may.
- Guarantees G1–G6 in `README.md` are not weakened. A session that touches the gate, commits, exports, the sandbox or budgets names in its plan which guarantee it touches and adds a test for it.
- Every node stays a function `(ctx, state) -> next node name` (ADR 0001).

New for this roadmap:

- Text a session controls (result JSON fields, issue frontmatter, review text) is data. Before it enters state, events, stats or another prompt it is bounded in size, made single-line where a line is expected, and never used to decide a budget or a route unless the session's plan says why that is safe.
- `README.md` is updated in the same session that changes behaviour.
- Anything that spends more than $4 of model budget is run by the owner, or with the owner's stated ceiling.

## 5. Session protocol

**Start of a session**

1. Read this file's sections 4 and 5 and the session's own section. Read the files it names.
2. Run the test suite and note the count.
3. Branch `feat/<session-slug>` from `main`.
4. Write the step-level plan `docs/superpowers/plans/<today>-<session-slug>.md` in the format of `2026-11-15-holdout-scenarios.md`: Goal, Architecture, Design decisions, Global Constraints, Review Focus, File Structure, then tasks with failing-test-first checkbox steps. Line numbers in this roadmap are as of `b0f38ac`; re-locate them.
5. Stop for the owner's review of the step-level plan if the session touches the gate, commits, the sandbox or budgets. Otherwise proceed.

**End of a session**

1. All tests pass. New behaviour has tests named in the step-level plan.
2. Where runtime behaviour changed: one cheap-profile tracer run (`bin/factory new --profile cheap --slug tracer-<session> "<idea>"`), outcome recorded in the plan file.
3. `README.md` updated.
4. This file's status column updated, plus a one-line note under the session if anything changes a later session.
5. Commit on the branch. Merging to `main` is the owner's step.

**Kickoff prompt (paste into a fresh session in this repository)**

```
Read docs/superpowers/plans/2026-12-02-industry-lessons-roadmap.md: sections 4 and 5 and "Session S<N>".
Follow the session protocol. Write the step-level plan first, in the format of
docs/superpowers/plans/2026-11-15-holdout-scenarios.md, then <stop for my review | execute it>.
```

---

## 6. Sessions

### Phase A. Honest outcomes and self-knowledge

#### S0. Green baseline

**Why.** Every session's first step is "run the suite and note the count". On `main` @ `b0f38ac` two tests fail unless the caller's environment sets `PYTHONDONTWRITEBYTECODE=1`.

**Diagnosis (reproduced 2026-12-02, Python 3.14.4).** `test_an_ignored_file_cannot_change_the_result` first runs `TEST_CMD` directly in the workspace to show that the ignored helper makes it green there. That run writes `__pycache__/` into the workspace. The test's own `.gitignore` does not ignore it, so the gate's staging picks it up and the tree check answers `not committable: bytecode` before the test command runs. The test expects `test command exited 1`. The factory behaves as designed; the test depends on the environment.

**Tasks**

1. Make the test's in-workspace run independent of the caller: pass an environment with `PYTHONDONTWRITEBYTECODE=1` to that one `subprocess.run`, as the factory's own command runs do.
2. Search the suite for other host-side `subprocess.run` calls that execute Python inside a workspace and give them the same environment.
3. Run the full suite twice, once with and once without `PYTHONDONTWRITEBYTECODE` set in the shell. Both must pass. Record the count here.

**Review focus.** Do not fix this by adding `__pycache__/` to the test's `.gitignore` or by loosening the tree check: the refusal of bytecode is guarantee G2 working.

#### S1. Failure classes and an honest verdict

**Why.** Review rows 3 and 8. Today `implement` counts a run and an attempt before it asks for a session (`factory/nodes.py:865-870`), and the graph retries every exception the same way with no pause (`factory/graph.py:68-86`). An overloaded API can therefore use up an issue's three attempts or fail the run. At the other end, `ship` always tags `v0.1.N` and exits 0 (`nodes.py:1082`, `cli.py` `run`). `tracer-plugin1` shows it: one hidden scenario failing, the review cap hit, a clean tag. Industry parallel: a Factory AI mission that did nothing reported success, and a milestone passed 38 of 38 checks over stub code.

**Design**

- *Failure class.* `LLMResult` gains `infra: bool`. It is true when no trustworthy result came back (`ran` is false) or when the result document carries an API error status (the result JSON has an `api_error_status` field; confirm its values in the headless docs and decide which count, at least 429 and 5xx). `AgentFailed` carries it as `transient`.
- *Graph.* A transient failure does not use `state["retries"][node]`. It uses `state["infra_retries"][node]`, capped by a new `max_infra_retries` (default 4), with a pause of `infra_backoff_s` (default 30) doubling per attempt up to 600 s. The pause goes through `ctx.sleep` so tests do not wait. When the cap is reached the run fails as today, resumable with `--retry`.
- *Implement.* When the session failed as transient, `implement_runs` and `issue_attempts[issue]` are put back before the error propagates.
- *Fallback models.* New `[fallback_models]` table (node name to a list, plus `default`). `build_cmd` passes `--fallback-model` with the list comma-separated. No fallback for `plan_review`, `holdout` or `review` by default: a judge that silently falls back to the author's model breaks the "different model" rule.
- *Verdict.* Before tagging, `ship` computes `partial_reasons`. A build is partial when any of these holds: a holdout scenario fails (disputed or not; disputed ones are listed apart); holdouts were skipped although `use_holdouts` is on; an issue is `blocked`, `open` or `deferred`; the review ended at the round cap with a blocker or major finding. `state["outcome"]` is `complete` or `partial`.
- *Tag and exit.* `gitops.tag` takes a suffix: a partial build is tagged `v0.1.N-partial`, with `N` counted across both forms. `cli.run` returns 0 for complete, 2 for partial, 1 for failed. `print_status` and the first lines of `docs/FACTORY-REPORT.md` say which and why.

**Files.** `factory/llm.py`, `factory/graph.py`, `factory/nodes.py`, `factory/gitops.py`, `factory/cli.py`, `config.toml`, `tests/test_factory.py`, `README.md`.

**Tasks**

1. `LLMResult.infra` and its parsing. Tests: a never-started session, a timeout, an API-error document, an ordinary agent error.
2. Graph: separate counter, backoff through `ctx.sleep`, cap. Tests: transient failures do not use node retries; the cap fails the run; an old state without `infra_retries` resumes.
3. Implement: counters put back. Test: three transient failures then a green session leave `issue_attempts` at 1.
4. `[fallback_models]` in `build_cmd` and `load_config`. Test: command line per node; judge nodes get none by default.
5. Verdict, tag suffix, exit code, report header, status line. Tests (class `Verdict(Base)`): each partial reason alone; complete; tag numbering after an earlier partial tag; an old shipped state still reads as shipped.
6. Tracer run; README.

**Review focus**

1. A session that ends untrusted on purpose to get free attempts. It must stay bounded: `max_infra_retries`, the step limit, and the whole-budget charge for untrusted endings (guarantee G6).
2. The backoff must be interruptible (Ctrl-C checkpoints as today) and must not hold the run lock longer than the run.
3. A fallback that changes which model judged must be visible. S2 records `modelUsage` keys; until then, log it.
4. `factory resume` on a partial build says "already shipped (partial)" and exits 2.

**Out of scope.** Changing review routing or making the holdout gate hard. The verdict reports; it does not block.

#### S2. Run metrics, event log, `factory stats`

**Why.** Review row 10. Warp steers by cost per PR and human interactions per PR. Factory AI published per-mission figures (validation share of time, share of features that were fixes). Mastra records every effect as a decision a person can inspect. We keep cumulative cost and seconds per step and nothing across runs.

**Design**

- *Session record.* `parse_result` keeps a whitelisted, sanitised `meta`: turns, wall and API milliseconds, tokens in, out, cache read and cache write, and the model names in `modelUsage`. `call` appends one entry per session to `state["sessions"]`: step, node, issue name if any, model asked for, models used, ok, ran, infra, cost charged, turns, seconds, tokens, number of denials. These numbers are informational. Nothing routes or budgets on them.
- *Event log.* `ctx.event(kind, **fields)` appends one JSON line to `<run_dir>/events.jsonl`. Kinds: `node_start`, `node_end`, `gate` (ok, count, first line of the reason), `commit` (sha, subject), `issue_status`, `review` (counts by severity), `holdout_run` (stage, passed, total), `bound_hit`, `verdict`, `intervention`. Fields are bounded single lines. The file lives in the run directory, which no sandboxed process can see.
- *Interventions.* Every `resume`, `resume --retry` and budget change appends to `state["interventions"]` with a kind and a time. This is our "human interactions per build".
- *Time split.* Each node records seconds spent in sessions, in gates and in holdout runs, so validation share can be reported.
- *`factory stats [slug ...] [--csv]`.* Reads every `state.json` under `<state_dir>/*/run/` (and `<builds_dir>/*/.factory/` for sandbox-off builds). One row per run and a totals block: outcome, cost, wall time, cost per done issue, issues done and blocked, attempts per issue, share of attempts that ended red, share of issues that came from review, review rounds, own holdout pass rate, denials per session, interventions, tokens by model, validation share. Unreadable or old states are skipped with a one-line warning. `--backfill` derives session records from `logs/*.json` for runs made before this session.
- *Report.* `docs/FACTORY-REPORT.md` gains a "Run metrics" section.

**Files.** `factory/llm.py`, `factory/nodes.py`, `factory/cli.py`, new `factory/stats.py`, `tests/test_factory.py`, `README.md`.

**Tasks**

1. `meta` sanitising. Tests: NaN, negative, huge and nested values; unknown keys dropped.
2. `state["sessions"]` in `call`. Test: happy path has one entry per session with the right node and issue.
3. `ctx.event` and the call sites. Tests: kinds emitted on the happy path; a title with a newline stays one line; nothing from a scenario body appears (reuse the `SECRET-MARKER` pattern from `HoldoutReview`).
4. Interventions in `cli.main`.
5. `factory/stats.py` and the subcommand. Tests: two fake runs aggregate correctly; a corrupt state is skipped; `--csv` is parseable.
6. Report section; tracer; README.

**Review focus**

1. The result JSON is written by the session. A hostile `modelUsage` must not grow `state.json` without bound or break `json.dumps`.
2. `events.jsonl` growth: one line per event, hard cap per line.
3. With the sandbox off the run directory is `.factory/` inside the workspace. `events.jsonl` must be in `DEFAULT_GITIGNORE` and in `run_dir_keep`.

#### S3. Session and install hygiene

**Why.** Review rows 9 and 4, the `--permission-prompts` half of row 3, and friction in our own runs. Both kept reports list denied Bash calls that were ordinary work written as compound commands (`mkdir -p ... && cat > file <<'EOF'`, `cd <path>; ...`). Each denial is a wasted turn. Separately, a plugin that fails to load degrades every run silently, and `setup_cmd` installs whatever resolves, including a package registered yesterday.

**Design**

- *Denied calls.* Pass `--permission-prompts none`, so a call that would prompt is denied at once. Add a short "Bash you may run" paragraph to `prompts/_rules.md`: one command per call, no `&&`, `;` or heredocs, create files with the Write tool, no `cd`. The allowlist itself is not loosened here; that is experiment E6.
- *Session self-check.* `bin/factory sandbox-check --session` (opt-in, because it spends about a cent) runs one Haiku session with `--output-format stream-json` under the real isolation flags and plugin. It fails if the init event reports plugin errors, if any `factory:*` skill or agent is missing, or if a scratch repository's `AGENTS.md` marker instruction is echoed back. That last probe settles the review's open question about `--setting-sources project`.
- *CLI version.* `intake` records `claude --version` in `state["cli_version"]`. `resume` warns when it differs. `factory stats` shows it.
- *Release-age cool-down.* New `[supply_chain] min_release_age_days = 7` (0 turns it off). `intake` fixes `state["release_cutoff"]` once per run, so a run's installs are reproducible and cached exports stay valid. `sandbox.env` sets, for session and setup policies, the cut-off variables of each package manager whose probed version supports them (uv `exclude-newer`, pip `uploaded-prior-to`, npm `min-release-age`, and the pnpm and Bun equivalents). The toolchain text tells agents the rule.

**Files.** `factory/llm.py`, `factory/sandbox.py`, `factory/cli.py`, `factory/nodes.py`, `prompts/_rules.md`, `config.toml`, `tests/test_factory.py`, `README.md`.

**Tasks**

1. `--permission-prompts` in `build_cmd`; `_rules.md` paragraph. Test: command line.
2. `sandbox-check --session`: a pure parser for the init event (tested with fixture JSON lines) and the probe wiring.
3. CLI version at intake and the resume warning.
4. Cool-down: version probes, env construction, fixed cut-off. Tests: variables set only for supported versions; the same cut-off on resume; 0 disables.
5. Run `sandbox-check --session` for real once and record the result, including the `AGENTS.md` answer, in the README.

**Review focus**

1. An old package manager that rejects an unknown setting must not turn every gate red. Set a variable only when the probed version supports it.
2. A dependency that is legitimately newer than the cut-off gives a red gate. The reason must say so in words the agent can act on.
3. The self-check must never run as part of the unit tests.

### Phase B. The instrument

#### S4. `factory bench` runner

**Why.** Review row 2: "every measure-first row depends on it". Warp chooses models by replaying its own past tasks; Anthropic removes harness stages as models improve. Both need a fixed task set, repeated trials and an independent grader.

**Design**

- *Layout.* `bench/ideas/<id>/idea.md` pins the command-line interface exactly. `bench/ideas/<id>/scenarios.json` is written by the owner in the holdout format. `bench/variants/<name>.toml` is a config overlay.
- *Variants.* An overlay may set any config key, plus two new ones: `prompts_dir` and `plugin_dir`. That makes the factory's definition (prompts and skills) something a sweep can A/B, which S10 and S11 rely on.
- *Secrecy.* Owner scenarios are graders. For every bench trial the `bench/` directory is added to the paths denied to all sandboxed processes, the way the holdout store is. `bench run` refuses to start with the sandbox off.
- *Run.* `factory bench run [--ideas a,b] [--trials N] [--profile P] [--variant NAME ...] [--max-spend USD]`. It prints the spend ceiling (ideas × trials × variants × `total_budget_usd`) and refuses above `--max-spend`. Trials run one after another as ordinary builds under `<builds_dir>/bench/<sweep>/<idea>--<variant>--t<k>`. A manifest makes the sweep resumable: finished trials are skipped, interrupted ones resumed.
- *Grading.* For each trial the orchestrator exports the tagged tree (or HEAD, when the run failed after scaffold), runs the contract's `setup_cmd`, then `holdout.run_scenarios` with the owner's scenarios under the command sandbox. A run that failed before scaffold scores zero. No trial is dropped.
- *Report.* `factory bench report <sweep>` writes CSV and Markdown: per idea and variant, successes over trials with a 95% Wilson interval (success means every owner scenario passes), mean scenario pass fraction, outcome counts, cost and wall time per success, S2's metrics, and agreement between the factory's own holdout verdict and the owner's grading. A variant comparison table states the difference and whether the intervals overlap.

**Files.** New `factory/bench.py`, `factory/cli.py`, `factory/sandbox.py` (deny path), new `bench/README.md` and one example idea, `tests/test_factory.py`, `README.md`.

**Tasks**

1. Idea and variant loading and validation. Tests: bad scenarios file refused with the holdout validator's message; unknown overlay key refused.
2. Sweep manifest, ceiling check, sequential trials with `FakeLLM`. Tests: 2 ideas × 2 trials; resume after an interruption; refusal above the ceiling.
3. Grading from an export. Tests: complete, partial, failed-after-scaffold and failed-before-scaffold trials all produce a row.
4. Wilson interval and the report. Tests: known values (for example 8 of 10); zero trials.
5. Deny path. Test in the sandbox enforcement class: a sandboxed process cannot read `bench/`.
6. `prompts_dir` and `plugin_dir` overlay keys. Test: a variant's prompt text reaches the fake LLM.
7. Cheap-profile sweep of the example idea plus the two tracer ideas, one trial each.

**Review focus**

1. Survivorship: a failed trial must count as a failure, never vanish.
2. Grading runs in an export, never in a build's workspace, with the network off.
3. Small-sample honesty: the report prints the interval, not just the rate, and says when two variants cannot be told apart.
4. Trial slugs must not collide across sweeps or with ordinary builds.

#### S5. Bench content and baseline sweeps

**Why.** The instrument is worthless without tasks the owner graded. The review's two validity rules apply: the grading scenarios are written by the owner and fixed, and spend is planned as a ceiling.

**Work**

1. Write 12 ideas in three tiers of four: simple (the size of the tracers), medium (state on disk, several subcommands, error paths), hard (parsing, larger input, several interacting features). Each `idea.md` fixes commands, flags, exit codes and output formats.
2. Write at least 12 scenarios per idea, including error paths and, once S6 has landed, negative assertions. Seed them from failures we have seen: invalid UTF-8 input (`tracer-plugin1`, US-1.7), "no file is created" and "old text is absent" (`tracer-export5`). A drafting session may propose scenarios; the owner reads and accepts each one. The factory's own holdout writer must not write them.
3. Sweep 1, plumbing: cheap profile, one trial. Ceiling 12 × $4 = $48; the tracers suggest a few dollars in practice.
4. Adjudicate by hand every scenario that fails in sweep 1: wrong scenario, ambiguous idea, or real defect. Fix ideas and scenarios, then freeze `bench/VERSION`. Results compare only within a version.
5. Sweep 2, baseline: real profile, one trial. Ceiling 12 × $25 = $300.
6. Sweep 3: real profile, three trials, when sweep 2 looks sane. Ceiling $900.
7. Write `reports/bench-baseline-<date>.md`: success rate with intervals, cost and time per success, where runs fail (node and reason), share of issues that came from review, validation share, agreement between own holdouts and owner grading, most common denials.

**Gate G1 closes when** the baseline report exists. From then on every "measure first" item is priced against it, and the sweep is repeated on each model release.

**Owner decisions.** The spend ceilings for sweeps 2 and 3. Whether three trials are enough for the differences the owner cares about.

### Phase C. The validation contract, traced end to end

#### S6. Criterion traceability and negative assertions

**Why.** Review rows 5 and 6. `prompts/issues.md` says every criterion must be covered by some issue, and nothing checks it (`nodes.py` `issues`). Factory AI's contract has each feature declare the assertion ids it covers. Our own `tracer-export5` report lists two criteria that could not be asserted because the scenario format cannot say "absent".

**Design**

- *Claims.* Issue frontmatter gains `covers: [US-1.1, US-1.2]`. The `issues` node reads criterion ids (`US-<n>.<m>`) from HEAD's `docs/PRD.md` and requires each to appear in the `covers` of at least one issue that is not deferred. Missing or unknown ids fail the node with the list, which reaches the retry through `last_error`. When retries run out the run continues, records `bounds_hit: criteria_uncovered` and lists the ids in the report. Issues created by `review` from a failing holdout carry that id in `covers`.
- *Holdout accounting.* After validation, the `holdout` node computes the PRD ids that have neither a scenario nor a mention in `uncovered`, and stores the ids in `state["holdout"]["unaccounted"]`.
- *Negative assertions.* `EXPECT_KEYS` gains `stdout_not_contains`, `stderr_not_contains` and `files_absent` (paths under `$HOLDOUT_TMP`, same path rules as `files`). Validator, runner and `prompts/holdout.md` are updated. Older scenario files stay valid.
- *Matrix.* `docs/FACTORY-REPORT.md` gains a table: criterion, covering issues, their status, holdout result (PASS, FAIL, none, uncovered). It is built at ship, from ids and pass/fail only.
- *Verdict.* `criteria_uncovered` becomes a partial reason (S1).

**Files.** `factory/nodes.py`, `factory/holdout.py`, `prompts/issues.md`, `prompts/holdout.md`, `tests/test_factory.py`, `README.md`.

**Tasks**

1. Negative assertion keys: validator and runner. Tests in `HoldoutSchema` and `HoldoutRunner`, including a path with `..`.
2. PRD id extraction and the `covers` check. Tests: full coverage; one missing id retried then recorded; an unknown id; a deferred issue does not count.
3. Holdout accounting.
4. Report matrix and the partial reason.
5. Tracer; README.

**Review focus**

1. The id pattern must not pick up ids quoted in the PRD's "Out of scope" section as required criteria. Decide the rule (for example, only ids that start a criterion line) and test it.
2. `covers` is a claim written by an agent. The matrix is where a false claim shows: issue done, holdout failing.
3. The matrix exposes per-criterion pass or fail. That is already given to the reviewer by id; it must still appear only in the final report, never in an implement prompt.

#### S7. Spec-conflict exit and static checks

**Why.** Review rows 7 and 12. A conflicted implementer can only say `done: false` and burn its remaining attempts. Linters and type checkers chained into the pinned `test_cmd` are the cheap part of what Factory AI calls agent readiness: the repository's own checks are the factory's tooling.

**Design**

- *Conflict.* The `IMPLEMENT` schema gains an optional `conflict` object: `criterion`, `explanation`, `evidence`. When present, the issue is blocked at once with reason `spec_conflict`, its changes are discarded, and the three fields (bounded) go into the issue's factory note, the review prompt and the report. The reviewer is asked to confirm or refute each claimed conflict; a refuted one becomes a finding and so a new issue. `spec_conflict` is a partial reason.
- *Static checks.* `prompts/scaffold.md` asks for the toolchain's linter and type checker, installed by `setup_cmd` and chained before the tests in `test_cmd`. The contract hash then pins them. No new contract key; a separate `check_cmd` is built only if the benchmark shows the prompt version helps.

**Tasks**

1. Schema, routing, note, report section, review prompt variable. Tests: a conflict blocks without using further attempts; the text is bounded and single-block; an old state without the reason reports as before.
2. Scaffold prompt. Test: the pass-count parser still finds the count when linter output precedes test output (add fixtures for ruff plus pytest and for eslint plus `node --test`).
3. Tracer; README.

**Review focus.** An implementer could declare a conflict to dodge a hard issue. The defence is the reviewer's confirm-or-refute step and the partial verdict. Measure conflict frequency in `factory stats`.

#### S8. Issue dependency edges and interface blocks

**Why.** Review row 11, and the stated prerequisite for any parallelism in ADR 0001. Today the first open issue in file order is taken (`nodes.py:867`). When a foundational slice is blocked, later slices are attempted on a HEAD that lacks it, each costing up to three attempts.

**Design**

- *Edges.* Frontmatter gains `blocked_by: [001, 002]`. The `issues` node checks that references exist and that there is no cycle.
- *Selection.* The next issue is the first open one whose blockers are all `done`, read from HEAD.
- *Propagation.* When no open issue is ready, every open issue whose blocker is `blocked` is marked `blocked` with reason `dependency`, transitively, without attempts, in one commit.
- *Interface blocks.* `prompts/issues.md` asks for an "Interfaces" section (what the slice consumes and produces, with exact signatures) and a "Constraints" section (copied word for word from the PRD). `prompts/implement.md` points at them.
- Issues created by `review` have no blockers. A build without `blocked_by` behaves exactly as today.

**Files.** `factory/nodes.py`, `prompts/issues.md`, `prompts/implement.md`, `tests/test_factory.py`, `README.md`.

**Tasks**

1. Frontmatter parsing of `blocked_by` from HEAD's issue blobs, and validation in the `issues` node. Tests: unknown reference; self-reference; a cycle; a workspace copy that disagrees with HEAD is ignored.
2. Ready-issue selection. Tests: a blocker still open defers its dependent; a build with no edges selects as today.
3. Propagation in one commit, with reason `dependency`. Tests: transitive chain; a crash between marking and committing leaves issues open on resume (reuse `reopened_on_failure`).
4. Interface and Constraints sections in the prompts; report section; partial reason.
5. Tracer; README; a dated note in ADR 0001 that the prerequisite for parallelism exists.

**Review focus**

1. This is the most hardened code in the repository (issue restore, HEAD truth, status commits). Frontmatter is parsed from HEAD's blobs, never from the workspace copy.
2. Interplay with the implement-run cap, with `wip` commits, and with a resume that lands between propagation and its commit.
3. `dependency` becomes a blocked reason in the report and a partial reason.

**Out of scope.** Running ready issues in parallel. ADR 0001 stands until the benchmark shows builds with several independent slices.

### Phase D. Autonomy as a dial

#### S9. Gates: human pauses and autonomy dials

**Why.** Review row 13. The industry point is stronger than one pause: all three vendors started more automatic and pulled back. Mastra parks proposed runs for a person and lets each phase be automatic under conditions. Factory AI approves only low-risk changes automatically and has a shadow mode to calibrate first. A wrong specification is the one failure holdouts cannot catch, because the holdouts are written from it.

**Design**

- *Config.*
  ```toml
  [gates]                      # "auto" (default) | "pause" | "shadow"
  after_plan_review = "auto"
  before_ship = "auto"         # also "pause_if_partial"
  notify_cmd = []              # argv run on the host when a run pauses, ships or fails
  ```
  `factory new --pause-after plan_review` sets a gate for one run.
- *Paused state.* A new graph outcome `PAUSED` records `paused_at` and the node that comes next, checkpoints, releases the lock and exits 3. `factory status` says what is waiting and which files to read.
- *Decisions.* `factory approve <slug>` continues. `factory reject <slug> --feedback "..."` at the plan gate routes back to `prd` with the feedback. Both are recorded as interventions and events.
- *Editing at the plan gate.* The operator may edit `docs/PRD.md` in the workspace. On approve, the orchestrator checks that nothing else changed, commits it as the operator's edit, and runs `plan_review` once more (not counted against `max_plan_revisions`).
- *Ship gate.* `pause_if_partial` evaluates S1's partial reasons before the ship session. The operator then approves a partial release, grants one more review round, or stops.
- *Shadow.* A gate set to `shadow` evaluates, writes a `gate_shadow` event saying whether it would have paused and why, and continues. A few shadow runs show how often a gate would fire before it is switched on.
- *Notify.* `notify_cmd` is run by the orchestrator on the host with `FACTORY_SLUG` and `FACTORY_EVENT` in the environment. No agent-written text is passed.
- *ADR.* Trigger 2 of ADR 0001 (a human pause inside the graph) is now met, on the existing checkpoint. Add a dated note to the ADR. One trigger is not enough to revisit LangGraph; S12 may bring the second.

**Tasks**

1. `PAUSED` in the graph and the CLI. Tests: pause, status, approve, resume of a state from before gates.
2. Plan gate with operator edit and reject. Tests: an edit outside `docs/PRD.md` is refused; a protected name is refused by the tree check.
3. Ship gate conditions. Tests: complete build passes straight through; partial build pauses; each operator choice.
4. Shadow mode and events.
5. `notify_cmd`. Test: called with the environment, never with agent text.
6. Tracer with `--pause-after plan_review`; README; ADR note.

**Review focus**

1. Nothing a sandboxed process can write may cause or clear a pause. The paused state lives in the run directory.
2. A paused run holds no lock, and a second `approve` while a run is active is refused by the lock.
3. `factory status` on a paused run must not print anything from the holdout store.

### Phase E. Learning from runs

#### S10. Retro and lessons loop

**Why.** Review row 14. Warp's observer watches scored runs and, after a failure recurs across some twenty runs, opens a pull request against the factory's own definition. Factory AI's Signals files tickets from session friction. In both, a person approves the change. The research the review cites says the same: curated lessons help, self-generated ones hurt. After G1 the benchmark supplies both the runs and the test for a proposed lesson.

**Design**

- *Signals, no model.* `factory lessons signals [--min-runs 5]` clusters across runs, from S2's state and events: normalised failure signatures by node, denial patterns, blocked reasons, criteria categories that fail holdouts, recurring review finding titles.
- *Retro session.* Off by default (`[retro] enabled`, own budget cap). After a run ends, a private read-only session gets a sanitised summary (events, metrics, review documents, blocked-issue notes; never holdout content) and writes at most five candidate lessons to `<state_dir>/lessons/<slug>.md`. Each has an observation, the evidence, a target (`prompts/<file>`, a plugin skill, a gate check, a config value) and says whether a deterministic check could replace it.
- *Proposal.* `factory lessons propose <id>` writes a patch against `prompts/` or `plugin/` to `<state_dir>/lessons/patches/`. Nothing is applied or loaded automatically. Patches may not touch `factory/*.py` or sandbox configuration.
- *Acceptance.* A lesson is merged by the owner only after a bench comparison (a variant whose `prompts_dir` or `plugin_dir` holds the patched files) is not worse. `docs/lessons-log.md` records date, lesson, evidence, bench result and decision.

**Files.** New `factory/lessons.py`, `factory/cli.py`, new `prompts/retro.md`, `config.toml`, `tests/test_factory.py`, `README.md`, new `docs/lessons-log.md`.

**Tasks**

1. Signal clustering over fake run states. Tests: a signature seen in five runs is reported, one seen in four is not; runs without events are skipped.
2. The sanitised summary a retro session is given. Test: no scenario content, bounded size, agent text fenced as data.
3. The retro session (private, read-only, own budget) and the lessons file. Tests with `FakeLLM`: at most five lessons kept; a failed retro never changes a run's outcome or exit code.
4. `factory lessons propose`: patch scope check. Test: a patch touching `factory/` or `config.toml` is refused.
5. Run the signals command over the bench runs from S5 and write the first entries of `docs/lessons-log.md`.

**Review focus**

1. The retro's input is agent-written text and its output targets the factory's own prompts. That is an instruction path from a build into every later build. The defences are the patch scope, the human review and the bench comparison; state them in the README.
2. Prefer turning a lesson into a deterministic check over adding prompt text.

#### S11. Experiment batch (repeatable)

**Why.** Review rows 15 and 16 plus the industry ideas whose value for us is unmeasured. Each experiment is a variant, sometimes with a small flag behind it, run for three trials on the bench and decided by the owner's rule. One experiment per sitting.

| # | Experiment | Needs | Source |
|---|---|---|---|
| E1 | No web tools in `scaffold`, `implement`, `ship` | flag, 1 hour | review row 15 |
| E2 | Model routing: Fable 5.2 against Opus 5.5 for `review`, `holdout`, `decide`; Haiku for `issues` | variants only | Warp replay routing; Factory AI per-role models |
| E3 | `max_review_rounds = 3` | variant only | Factory AI's 2–4 validation rounds |
| E4 | Stop hook that runs `test_cmd` inside the implement session | plugin hook, half a day | review row 16 |
| E5 | Ablation: no `research`; no `plan_review` | flags, 2 hours | Anthropic: stages disappear as models improve |
| E6 | Bash allowlist replaced by the deny-list alone when the sandbox is on | flag, half a day | denials in our runs; S3 measures the baseline |
| E7 | Per-issue holdout signal: after a green issue, run the scenarios in its `covers` and feed back only id and FAIL | S6, 1 day | Factory AI milestone validation |
| E8 | Mutation report for the reviewer | 2–3 days | review row 16; only if the baseline shows builds that pass own holdouts and fail owner scenarios |
| E9 | Static checks on and off (S7's prompt) | variant only | review row 12 |

E7 needs care: it gives the implementer an oracle. Watch the agreement between own holdouts and owner grading; if own holdouts start passing where owner scenarios fail, drop it.

**Deliverable.** `reports/experiments-<date>.md`, one decision per experiment with its interval.

### Gate G2. Scope decision

After G1 the owner decides whether the factory stays greenfield-only or gains a change mode for existing repositories. Inputs: the baseline success rate, cost per success, and how the owner wants to use the factory. If the answer is no, Phase F is dropped and the roadmap ends with S11 repeating on each model release.

Two warnings to weigh:

- **Egress.** Sessions have network access and hold the Claude token (README, "Limits this does not close"). On a private codebase that matters more than on a throwaway build. Review row 17's domain-allowlist proxy (3–5 days) should come before change mode is used on code that must not leak.
- **Size.** The review estimated two to three weeks. S12–S16 below add up to about the same.

### Phase F. Change mode (after G2)

#### S12. Design spike and ADR 0002

No production code. One day, ending in `docs/adr/0002-change-mode.md` and a revised S13–S16. Questions the ADR must answer:

1. **Workspace.** A fresh clone under `builds_dir` on a branch `factory/<slug>`. The owner's checkout is never touched. Delivery is a branch the owner fetches.
2. **Instruction files that already exist.** The tree check refuses any tree holding `CLAUDE.md`, `AGENTS.md` or `.claude/`. Existing repositories often track them. Proposed rule: a protected path is allowed when its blob is identical to the baseline's, and refused when added or changed. Separately, sessions and judges must not load them: mask them in the sandbox view and confirm with S3's probe.
3. **Where the factory writes.** Today it writes `docs/`, `issues/` and `.factory/` at the top level, which an existing repository may already use. Choose one namespaced root for change artefacts and say whether it is committed to the delivered branch.
4. **Contract.** Supplied by the owner or derived, then pinned as today. The baseline must be green before any work; the passing count at baseline is the floor.
5. **Trust.** The request text and any issue text are untrusted data. The repository's content is untrusted for judges.
6. **Second pipeline shape.** ADR 0001's trigger 3 is now met, and with S9 that makes two. Re-decide LangGraph explicitly. The expected answer is a second `build_graph` function that reuses the node functions; write down why, or why not.
7. **Delivery.** Branch and report by default. A draft pull request through `gh` only behind an explicit per-run flag, because it publishes.

#### S13. `factory ready <repo>`: readiness report

Read-only, and useful on its own. It clones, exports, finds or is given a contract, runs setup and the tests offline in the sandbox twice, and reports a level:

- `blocked`: the tests cannot be run or counted in the sandbox.
- `gated`: green offline twice with a stable, parseable count.
- `ready`: also a lock file, a linter and a type checker in the test command, and a test run within the timeout.

It also lists what to fix for the next level, tracked instruction files, oversized files and anything the tree check would refuse. The report goes to the run directory, not into the repository. `factory change` requires `gated`. Source: Factory AI's Agent Readiness, reduced to what our gate needs.

#### S14. Change pipeline skeleton

With the fake LLM only. `factory change <repo> "<request>" | @request.md`; clone and baseline pin; the tree-check exemption and masking from ADR 0002; the artefact root; a graph `change_intake → delta_prd ⇄ plan_review → holdout → issues → implement ⟲ → review → deliver` that reuses `implement`, `review`, the gate and the verdict. Depends on S8 for dependency edges and on S6 for criterion ids.

Review focus: every guarantee G1–G6 restated for a tree the factory did not create; a baseline that is red; a request that asks to change the contract.

#### S15. Change-mode prompts, delivery, tracer

Prompts for `delta_prd` (new and changed criteria with ids, plus what must not change), for change-aware `issues` and for a `review` that reads the diff against the baseline and looks for regressions. Hidden scenarios cover the new criteria; existing behaviour is protected by the existing tests and the count floor. `deliver` writes the report and leaves the branch for `git fetch <workspace> factory/<slug>`; `--draft-pr` is opt-in. Tracers: three small changes to `runs/tracer-export5` on the cheap profile.

#### S16. Change-mode bench and issue intake

`bench/changes/<id>/`: a repository snapshot, a request and owner scenarios, graded as in S4. `factory change --issue <owner/repo#N>` reads the issue through `gh` as size-capped untrusted text. Risk-tiered delivery in Factory AI's sense: a draft pull request is opened automatically only for a complete verdict under diff-size thresholds; anything else pauses at S9's gate.

---

## 7. Deliberately not borrowed

| Idea | Who | Why not here |
|---|---|---|
| Kanban board, web control room, Slack as the front door | Mastra, Warp | One operator on one machine. `factory status`, `factory stats` and `notify_cmd` cover it |
| A foreman agent that routes by reading prose | Warp | Our routing is deterministic and tested; Warp's own docs call theirs "not Boolean expressions evaluated by a rules engine" |
| Several agent harnesses (Codex, Pi) | Warp | The sandbox, login handling and result trust are built around `claude -p`. Revisit only if E2 shows a ceiling |
| Standing parallel orchestrator | Factory AI Workstreams | ADR 0001; Factory's own Missions post says serial worked better than broad parallelism |
| LLM goal judge deciding "done" | Mastra | Our gate is a test run the agent cannot edit, plus hidden scenarios |
| An `AGENTS.md` written into builds | vendor guidance | Reopens the instruction route the tree check closes (review, row 1) |
| Automatic self-modification | "self-evolving" marketing | Even Warp and Factory AI keep a human approving each change. S10 does the same |

## 8. Decisions for the owner

1. **Bench spend.** Ceilings for S5 sweeps 2 and 3 ($300 and $900 by the formula; actual cost unknown until sweep 2 runs).
2. **Gates default.** S9 ships with every gate on `auto`. Whether `before_ship = "pause_if_partial"` should become the default after a few shadow runs.
3. **Disputed holdouts.** S1 counts a failing scenario the reviewer disputed as a partial reason. The alternative is to count it as complete and only list it.
4. **G2.** Change mode or not, and whether the egress proxy comes first.
5. **Merging.** Each session leaves a branch. This plan assumes the owner merges to `main`.
