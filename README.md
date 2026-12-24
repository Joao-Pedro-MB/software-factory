<div align="center">

# software-factory

**Turn an idea or change request into a tested, reviewed, and tagged git repository — completely unattended.**

[![CI](https://github.com/Joao-Pedro-MB/software-factory/actions/workflows/ci.yml/badge.svg)](https://github.com/Joao-Pedro-MB/software-factory/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB.svg)](pyproject.toml)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-stdlib%20only-2ea44f.svg)](pyproject.toml)
[![Harnesses](https://img.shields.io/badge/harnesses-Claude%20Code%20%7C%20OpenCode%20%7C%20Hermes%20%7C%20Pi-7c3aed.svg)](#multi-harness--multi-model-support)

[Quickstart](#quickstart) · [Architecture](#how-it-works) · [Changing an Existing Project](#changing-an-existing-project) · [Multi-Harness](#multi-harness--multi-model-support) · [Documentation](#documentation)

</div>

---

**software-factory** is a zero-dependency, standard-library Python orchestrator that drives a fixed state graph of fresh, headless coding-agent sessions (**Claude Code**, **OpenCode**, **Hermes**, or **Pi**) across **Claude**, **DeepSeek**, **Kimi**, and **GLM** models.

The orchestrator never takes an agent's word that work is done: it stages and exports clean git trees, runs every test and quality gate itself inside an offline `bwrap` sandbox (red-check TDD verification, frozen tests, token-level mutation testing, and hidden acceptance scenarios), enforces cross-family author ≠ judge review, makes every git commit itself, and tags the resulting repository as `complete` or `partial`.

## Quickstart

```bash
git clone https://github.com/Joao-Pedro-MB/software-factory.git
cd software-factory

# 0. Generate a local AFK config and verify harnesses, sandbox, stacks & skills
./bin/factory init --preset claude --stack python
./bin/factory doctor

# 1. Build a new product end-to-end from an idea
./bin/factory new "A CLI that dedupes photos by perceptual hash"

# 2. Add a feature to an existing repo, or fix a bug in it: --bug reproduces it as a failing test first (writes a clean factory/<slug> branch)
./bin/factory change --slug tags "notes can have tags, and list can filter by one" /path/to/repo
./bin/factory change --bug --slug leap-day "the date parser rejects 29 February in leap years" /path/to/repo

# 3. Solve a GitHub/GitLab issue (+ local reference specs) and open a draft PR/MR when the result is complete and merges cleanly
./bin/factory solve /path/to/repo --issue https://github.com/org/repo/issues/123 --ref ./design.md --open-pr

# 4. Leave a directory of specs to it: new projects, features and bugs, one after another, under one spending ceiling
./bin/factory watch ./incoming-specs --max-spend 60
```

| Mode | Command | Output |
|---|---|---|
| **Greenfield Build** | `bin/factory new "<idea>"` | Tested, reviewed git repo with `README.md`, `CHANGELOG.md`, `FACTORY-REPORT.md`, and release tag |
| **Existing Repo Change** | `bin/factory change "<request>" [PATH]` | Clean `factory/<slug>` branch in your repo (working tree & `HEAD` untouched) |
| **Bug Fix** | `bin/factory change --bug "<report>" [PATH]` | The same branch, with a test that failed before the fix and passes after it; stops early when the bug cannot be reproduced |
| **Issue to PR** | `bin/factory solve [PATH] --issue N --open-pr` | The branch, checked against the remote's base, and a draft PR/MR; a run that was resumed still opens it |
| **Unattended Queue** | `bin/factory watch <dir>` | Every spec run as a new project, a feature or a bug, with its outcome and reason kept ([docs/usage.md](docs/usage.md#unattended-the-watch-queue)) |

## Status

This project is experimental. Read this section before you spend money on it.

- It runs on one Linux machine, with your own Claude Code login. It has no hosted service; the repository's CI (GitHub Actions) lints and runs part of the unit tests on Python 3.11 to 3.13, and no real builds.
- Real builds have been run in Python, Go and Kotlin. They are written up in `reports/`.
- On 2026-12-18 and 19, at the cheapest profile (Haiku only), a Python product with retries, a Go product backed by
  Postgres and a Kotlin product each ended **complete** with every one of the brief owner's grading scenarios passing,
  for $0.62 to $1.92 and 44 to 70 minutes each. A medium-size Python product (a brief of about 17,600 characters, 120
  acceptance criteria) ended complete with 60 of 60 at $1.91 in 68 minutes, on its second build: the first passed 59 of
  60, and what it took to close that gap is in `reports/2026-12-19-complete-builds.md`.
- Small changes to an existing repository (a bug fix, a feature, a refactor) ended complete in each of the three stacks.
- Each of those is one build, not a rate: no repeat trials have been run, and nothing has been run on the default
  profile.
- A build is **partial** when it shipped but one of these holds: a hidden scenario fails, the hidden scenarios were
  skipped, an issue is blocked, open or deferred, or the review ended at its round cap with a blocker or major finding
  still open. A partial build is tagged `v0.1.N-partial`, `factory new` exits with status 2, and the build's own
  `docs/FACTORY-REPORT.md` opens with the reasons. The Postgres builds of 2026-12-06 in all three stacks
  (`reports/2026-12-06-builds-with-postgres.md`) passed all 18 owner scenarios and were partial for review findings
  still open at the round cap.

## How it works

```mermaid
flowchart LR
    intake --> research --> decide --> prd
    prd <-->|"≤2 revisions"| plan_review
    plan_review --> scaffold --> holdout["holdout\n(hidden checks)"] --> issues
    issues --> implement["implement\n(TDD · bwrap · red/frozen/mutation)"]
    implement -->|"next issue / retry"| implement
    implement --> review["review\n(cross-family judge)"]
    review -->|"changes (≤4 rounds)"| implement
    review -->|"ship"| ship --> tag(["END · v0.1.N"])
```

Every language-model node is a fresh headless session (`claude`, `opencode`, `hermes`, or `pi`). The git repository on disk is the only memory between nodes. The graph, the loop bounds and the budget caps are in the orchestrator and in `config.toml`, not in any prompt.
A *gate* is the orchestrator's own judgement of a piece of work: a set of commands and thresholds it runs and reads
itself. Why its verdict can be trusted:

- **The orchestrator runs the tests and owns git.** "Green" means the test command exited 0, at least one test ran, the
  passing count did not drop, and no new skip markers appeared (a change to a project without a stack lets a few kinds through and shows each to the code review). Agents cannot commit, reset, tag or push; each green
  issue is one commit made by the orchestrator. See [docs/pipeline.md](docs/pipeline.md).
- **The gate judges a clean export of a git tree, in a sandbox.** After a writing session the orchestrator stages the
  workspace, checks the resulting git tree as data, has git write it into a fresh directory (an *export*), and runs
  the tests there, offline, under bubblewrap. Nothing an agent leaves lying around in its working directory can change
  the result. See [docs/sandbox.md](docs/sandbox.md).
- **Test-first is checked.** After an implement attempt passes the gate, the orchestrator runs only the tests the
  attempt added or changed against the previous commit's code. They must fail there (the *red check*). Tests that
  already pass without the new code are refused. See [docs/stacks.md](docs/stacks.md).
- **Test strength is sampled.** Once every stage is green, the *mutation check* changes the code one token at a time
  (a comparison, an operator, a literal) and reruns the tests. If too few changes are noticed by a failing test, the
  gate is red and names the survivors. See [docs/stacks.md](docs/stacks.md).
- **Accepted tests are frozen.** Tests that earlier issues committed cannot be removed, shrunk or broken by a later
  attempt unless the plan said that issue may revise them. See [docs/stacks.md](docs/stacks.md).
- **Hidden acceptance scenarios.** A separate session writes executable scenarios from the PRD. The orchestrator moves
  them out of the repository before any implementing starts and runs them itself at review and at ship. The
  implementer never sees them; the reviewer is told only each scenario's id, title and pass or fail. See
  [docs/hidden-scenarios.md](docs/hidden-scenarios.md).
- **A different model reviews.** With the default configuration the implementer is Sonnet and the reviewer is Opus,
  and the review must show evidence (a command and its output, or `file:line`) for every blocker or major finding.
  The `cheap` profile is the exception: it uses Haiku for every node. See [docs/pipeline.md](docs/pipeline.md).

The orchestrator also bounds every loop (plan revisions, attempts per issue, implement runs, review rounds, retries),
caps spend per session and per run, saves a checkpoint after every node, and keeps an outage (a dropped connection, a
5xx from the API) apart from a failed attempt, and waits out a usage limit (429) instead of failing on it. Planning nodes may write only their own artifact.

## Changing an existing project

`factory change "<request>" [PATH]` works on a project that already has code and tests. Without `PATH` the project is the
git repository the current directory is in. The factory clones the project at one commit, reads it, changes it in the
clone with the same checked loop as a build (tests run by the orchestrator, hidden checks, a review by another model),
and at the end puts the result into your repository as a new branch, `factory/<slug>`. It needs `[sandbox] mode =
"bwrap"`, because it runs the project's own tests and setup.

```bash
cd ~/code/my-project
/path/to/software-factory/bin/factory change --slug leap-day "the date parser rejects 29 February in leap years"
# when it ends it prints where the change went and the commands to use:
#   delivered: refs/heads/factory/leap-day in ~/code/my-project
#   look:      git -C ~/code/my-project log --oneline <start commit>..factory/leap-day
#   merge:     git -C ~/code/my-project merge factory/leap-day   (from the branch you want it on)
```

- Your checkout is untouched until you merge. The run writes one branch name under `factory/` into your repository and
  nothing else: not your working tree, your index, `HEAD` or any other branch. Uncommitted work is not part of the run.
- The branch holds your project plus the change, without any of the factory's files (`docs/PRD.md`, `issues/`,
  `.factory/`). A change to a project the factory built also adds `docs/changes/<slug>/`, a record of the change.
- The project's own tests must pass at the start. If they fail the run stops before it spends on a plan, and says so.
  `--red-baseline` is for a request to fix failing tests: the run may start red, and its first green gate is the one that
  makes them pass. `--test-cmd "<command>"` names the test command yourself, when the survey cannot find it or the full
  suite is too slow or needs a service.
- A change is `complete` or `partial` as a build is, and `factory change` exits 0 or 2. A partial change is delivered as
  `factory/<slug>-partial`, with the reasons printed.
- A change run is capped at `change_budget_usd` (10.0 by default; `--budget` changes it). In this project's own trial
  runs, small changes on small projects cost cents to tens of cents on the `cheap` profile. That is what was seen, not a
  promise.

Every option, each step, what a run never touches and what to do after a refusal or a kill are in
[docs/usage.md](docs/usage.md#change-runs).

## Stacks

A *stack* is the factory's own definition of how one language is built and judged: the setup command, the named gate
stages, the count rule, minimum metrics, forbidden paths and a guide for the agents. The agent that is judged
cannot change it. Three ship in `stacks/`; a build has one, chosen with `--stack` or by the decide step.

| stack | setup | gate stages (in order) |
|---|---|---|
| `python` | `uv sync --locked --all-groups` | `format` and `lint` (ruff), `types` (mypy), `arch` (import-linter and a factory check), `test` (pytest with coverage) |
| `go` | `GOTOOLCHAIN=local go mod vendor` | `format` (gofmt), `vet` (go vet), `lint` (golangci-lint), `arch` (depguard and a factory check), `test` (go test) |
| `kotlin` | `sh gradle/gate.sh setup` | `format` (ktlint), `lint` (detekt), `compile` (warnings are errors), `arch`, `test` (JUnit with JaCoCo coverage) |

Each stack requires at least 80% coverage and has a mutation check. The judges (linters, type checker, the Gradle
distribution) are installed once by you into a *toolbox* outside any build, pinned by hash, and bound read-only into
the sandbox, so a build cannot replace them. A run never downloads a judge. Each stack also ships a fixture project and
a directory of seeded defects: known-bad changes, each of which must turn the gate red at one particular stage.
`bin/factory stacks check <name>` runs the fixture and every defect through the real gate, so you can see that each
stage still catches what it is meant to catch. Details: [docs/stacks.md](docs/stacks.md).

## Services

A build whose production store is Postgres is judged against a real Postgres, not against SQLite or a fake. When the
build asks for it (`--service postgres`, or the decide step chooses it), the orchestrator starts a Postgres container
with Docker, outside every sandbox, and resets the database before every stage, mutant and scenario. The only way in
from the sandbox is one Unix socket, bound read-only. No session ever sees Docker. The image is pinned by digest in
`config.toml` and is pulled only by `bin/factory services pull postgres`. Postgres is the only service. Details:
[docs/services.md](docs/services.md).

## Requirements

- Linux. The sandbox (bubblewrap) supports x86_64 and aarch64 and fails closed on other machine types, but the Go toolbox
  installs a linux-amd64 build of golangci-lint, so Go builds need x86_64. `[sandbox] mode = "off"` is the unsafe
  fallback, see below. `kernel.yama.ptrace_scope` should be 1 or more; `bin/factory sandbox-check` fails
  when it is 0.
- Python 3.11 or later (the code uses `tomllib`; it is developed and tested with Python 3.14) and git 2.40 or later.
  The orchestrator has no third-party Python dependencies.
- `bwrap` (bubblewrap). With the default `mode = "bwrap"` the run refuses to start when it is missing or not working.
- The Claude Code CLI (`claude`), logged in. Sessions use that login and the full model IDs named in `config.toml`.
  For long unattended runs set `CLAUDE_CODE_OAUTH_TOKEN` (from `claude setup-token`); a stored login that is about to
  expire is refused before a session starts.
- Per stack: `uv` and `python3` for Python; `go` for Go; a JDK 17 or later for Kotlin (installing the Kotlin toolbox
  also needs `curl` and `unzip`). A toolchain that lives under your home directory must be listed in
  `[sandbox] home_readable` (in `config.local.toml`, which then lists every path), because the sandbox hides everything else in `~`.
- Docker, only for Postgres: the `docker` CLI and a daemon that answers on a local Unix socket under `/run`.

## Install and first build

There is nothing to install for the orchestrator itself: run it from a clone.

```bash
git clone <repository-url> software-factory && cd software-factory
bin/factory sandbox-check                  # probes bubblewrap and the isolation policies; every line should say ok
bin/factory stacks install python          # one toolbox per stack you want (network on); also: go, kotlin
bin/factory stacks list                    # each stack: allowed? its tools, is the toolbox installed?
bin/factory services pull postgres         # optional, needs Docker: pulls the pinned image, then checks it
bin/factory services check postgres        # PASS/FAIL lines, and timings of start, reset and removal
bin/factory new --profile cheap --stack python "A CLI that counts words in text files"   # a first, cheap build
bin/factory status <slug>                  # where a run is; <slug> is the build's directory name under builds_dir (or what --slug gave)
bin/factory resume <slug>                  # continue after Ctrl-C or a crash
bin/factory resume <slug> --retry          # continue after a FAILED run, once you have fixed the cause
```

Before the first build, open `config.toml`. The default `builds_dir` is `~/software-factory-builds`; change it to
where you want builds to go. Values that belong to your machine alone (this one, and the path of a toolchain under your home)
go in `config.local.toml` next to it, which git ignores and which replaces the same key of `config.toml` (see
[docs/settings.md](docs/settings.md)). Without `--stack` the decide step chooses among the stacks that can run on your machine,
and a stack whose toolbox is missing is left out with a note that gives the command to run. Without Docker the build
simply has no Postgres. Exit codes of `new` and `resume`: 0 complete, 2 partial, 3 paused at a gate, 4 stopped at a
gate, 1 failed or not finished. Every command and flag is in [docs/usage.md](docs/usage.md) and in
`bin/factory --help`.

## What a run costs and where it goes

Every run has a hard USD cap, and so does every session. These are the defaults in `config.toml`:

- `total_budget_usd = 25.0` for a run. Per-session caps: 3.0 by default, 4.0 for implement and review, 1.0 for ship.
  `--budget N` overrides the run cap, and `resume --retry --budget N` raises it after a run ran out.
- Models: Opus for decide, prd, review and holdout; Sonnet for research, plan review, issues, scaffold and implement;
  Haiku for ship. Reasoning effort is set per node. The full model IDs are pinned in `[models]`.
- `--profile cheap` puts Haiku on every node at low effort, caps the run at $4, allows at most 3 issues, 2 attempts per
  issue and up to 4 review rounds (a round with nothing serious ends the review; the total budget cap still applies). It is meant for checking the plumbing. The builds in `reports/` were all made with it. No
  report there covers a build at the default profile, so this repository documents no measured cost for one.
- `--profile medium-cheap` is the same models and effort with room for a medium-size product: $10, at most 8 issues, 2
  attempts per issue, up to 4 review rounds. It is meant for the bench's medium idea, `tracker` (see `bench/README.md`).
- `bin/factory stats` lists cost, outcomes and friction for every run on this machine.

Where things are written (all of it is configurable; read `config.toml`):

- Builds: `<builds_dir>/<slug>`, each its own git repository. Default `~/software-factory-builds`; `config.local.toml` can name another.
- Run state, event log and session logs, with the sandbox on: `~/.local/state/software-factory/sandbox/<slug>/run/`.
  With the sandbox off they are in `.factory/` of the build.
- Hidden scenarios: `~/.local/state/software-factory/holdouts/<slug>/`, outside the build.
- Toolboxes: `~/.local/state/software-factory/toolbox/`.
- Bench sweeps: `<builds_dir>/bench/<sweep>/`.

## Safety model

Everything a build runs (each `claude -p` session, the tests, the setup command, each hidden scenario, and the
orchestrator's own git calls on the workspace) runs inside bubblewrap. Each build gets a private home directory bound
over your real one, the rest of the filesystem is read-only, only the workspace is writable (its `.git` is not), and
tests and scenarios run with the network off. Agents cannot commit, tag or push, and the environment is scrubbed of
credential-looking variables. The sandbox does not protect against everything. A session holds your Claude token and has
network access, so it could exfiltrate that token. The setup command is agent-chosen code that runs with the network on.
A test the agent wrote can be weak or dishonest, and only the review and the hidden scenarios catch that. With
`[sandbox] mode = "off"` nothing is contained. This tool runs model-written code on your machine and spends money on
your account. Read [docs/sandbox.md](docs/sandbox.md) for the guarantees and the documented limits, and
[SECURITY.md](SECURITY.md) for how to report a vulnerability.

## Measuring the factory itself

`bin/factory bench run` builds a set of the owner's ideas and grades each result with scenarios the factory did not
write. `bench/ideas/` holds six: a small smoke test (`wordcount`) and five data-intensive briefs (`ledger`,
`ingest-retry`, `sessions`, `inventory`, `orders-pg`), each with 14 to 18 grading scenarios written from the brief alone.
`bin/factory bench report <sweep>` prints success rates with 95% confidence intervals, cost, how often the factory's own
hidden-scenario verdict agrees with the owner's, and a comparison of variants (a *variant* is an overlay on the
configuration, such as a different model or a skipped node). A sweep refuses to start above `--max-spend`, and
`bench run` refuses to start with the sandbox off or from a checkout outside your home directory. With few trials the
intervals overlap and the report says so. See [docs/bench.md](docs/bench.md) and [bench/README.md](bench/README.md).

## Known limits

- Builds at the cheapest profile have so far shipped `partial`, not complete.
- Kotlin's mutation check is slow: 22 to 38 seconds per changed line, and about a third of a Kotlin build's time.
- A test that is weakened while the code still passes it is caught only by the review, not mechanically.
- Postgres is the only service. There are no message brokers.
- Linux only. It needs a Claude Code login and it spends real money; the caps bound that spend but do not make it small.
- The mutation check samples the pure domain and application layers. A build that keeps its logic in adapters or in the
  entry point gives it little to change, and only the review sees that.
- Some of the guarantees depend on the sandbox. `docs/sandbox.md` lists what it does not close.

## Multi-Harness & Multi-Model Support

`software-factory` runs its sessions on Claude Code unless you say otherwise. **OpenCode**, **Hermes** and **Pi** can run any node with DeepSeek, Kimi, GLM or OpenRouter models. Each
adapter is tested with the installed program, under the sandbox, against a local stand-in for the provider: no build has been run with a real model of these providers yet, so begin with
a small one and read its report. What differs from Claude Code, and what is refused, is in [docs/settings.md](docs/settings.md#other-coding-clis-and-models).

```bash
./bin/factory init --preset deepseek-kimi --stack python   # DeepSeek writes on OpenCode, Kimi judges on Pi; or: glm-kimi, claude
export DEEPSEEK_API_KEY=... MOONSHOT_API_KEY=...           # a session gets only the key of its own provider
./bin/factory doctor
```

The preset names every node, because a node that is left out keeps the Claude model of `config.toml` and the configuration is then refused. With models of more than one family a judge is
never of the family it judges (`judge_separation`). Two more settings of `config.local.toml`:

```toml
[quality]
require_stack = true
require_pbt = true   # optional: enforce Hypothesis (Python), rapid (Go), or Kotest (Kotlin) property tests

[skills]
dirs = ["~/my-project-skills"]   # operator-trusted skill directories (never loaded from untrusted workspaces)
python = ["python-afk"]          # curated starter skills: python-afk, go-afk, kotlin-afk
review = ["my-security-checklist"]
```

Inspect and verify skills or environment readiness at any time:

```bash
./bin/factory skills list        # list custom, curated, and built-in skills
./bin/factory skills check       # validate [skills] configuration
./bin/factory doctor             # check sandbox, harnesses, auth, stacks, and skills
```

## Documentation

| file | what it covers |
|---|---|
| [docs/README.md](docs/README.md) | A map of everything under `docs/` |
| [docs/pipeline.md](docs/pipeline.md) | The graph node by node, why it can run unattended, issue dependencies, criterion tracing |
| [docs/sandbox.md](docs/sandbox.md) | The sandbox, exports, the guarantees and the limits they leave |
| [docs/hidden-scenarios.md](docs/hidden-scenarios.md) | Hidden acceptance scenarios: who writes them, where they are kept, when they run |
| [docs/usage.md](docs/usage.md) | Commands, change runs, gates, partial or complete, skills and agents |
| [docs/reports-and-lessons.md](docs/reports-and-lessons.md) | The factory report, stats, the event log, the retro and lessons |
| [docs/bench.md](docs/bench.md) | `bench run`, variants, resuming a sweep, `bench report` |
| [docs/stacks.md](docs/stacks.md) | Stacks, staged gates, toolbox, red check, frozen tests, mutation check |
| [docs/services.md](docs/services.md) | The Postgres service and how it is kept away from the build |
| [docs/settings.md](docs/settings.md) | Experiment flags, fallback models, session isolation, plugin, MCP |
| [docs/development.md](docs/development.md) | Working on the factory itself, and how it is tested |
| [docs/next-steps.md](docs/next-steps.md) | What is left to do, in the order it should be taken |
| [bench/README.md](bench/README.md) | The bench ideas, grading scenarios and what a sweep costs |
| [reports/](reports/README.md) | Build reports and research reports |
| [research_notes/](research_notes/README.md) | The source notes behind the research reports |
| [docs/adr/](docs/adr) | Architecture decision records |

## Repository layout

- `factory/`: the orchestrator, standard-library Python only (graph runner, nodes and the small modules of their helpers, gate, sandbox, services, bench; see `docs/development.md`).
- `bin/`: `bin/factory`, the command-line entry point.
- `prompts/`: the prompt of each node, the rules every session reads, and per-stack and per-service blocks.
- `stacks/`: the three stacks: definition, guide, pinned files, fixture project and seeded defects.
- `services/`: the scripts the Postgres container runs (`start.sh`, `setup.sql`, `reset.sql`).
- `bench/`: the owner's ideas and grading scenarios, variants, and reference programs that prove the scenarios.
- `.claude-plugin/`: the manifest that lets you install the `factory` plugin into your own Claude Code from a clone.
- `plugin/`: the Claude Code plugin `factory` loaded into every session: method skills and read-only review subagents.
- `plugin-stack/`: the plugin `factory-stack`, loaded only for builds that have a stack.
- `mcp/`: an example MCP configuration. No MCP server is enabled.
- `tests/`: the test suite.
- `docs/`: the manual, decision records and design records.
- `reports/`: reports of real builds and research reports.
- `research_notes/`: source notes behind the research reports.
- `.scratch/`: working drafts and tickets kept for history in the development checkout; the published repository does not have
  them. Nothing reads them at run time.
- `config.toml`: every setting, with comments. `config.local.toml` (git-ignored, yours) holds the values of your own
  machine.

## Development

```bash
python3 -B tests/run_parallel.py           # the suite over worker processes (about 9 minutes): fake model, real git, real test gate; calls no model and costs nothing
python3 -m unittest discover -s tests -v   # the same suite, serially (about 22 minutes)
ruff check factory tests   # the lint preflight (optional development tool; the orchestrator itself needs nothing installed)
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for how to set up, what else can be run, and
the project's conventions.

## License

software-factory is released under the MIT License. See [LICENSE](LICENSE). Text adapted from third-party projects
under `plugin/` and `plugin-stack/` is listed with its upstream licences in `plugin/PROVENANCE.md` and
`plugin-stack/PROVENANCE.md`, and the Apache-2.0 text is in `plugin/licenses/`.
