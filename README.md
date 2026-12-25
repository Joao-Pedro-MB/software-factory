<div align="center">

# software-factory

**Give it an idea, a feature request or a bug report. It returns tested, reviewed git commits, with nobody at the keyboard.**

[![CI](https://github.com/Joao-Pedro-MB/software-factory/actions/workflows/ci.yml/badge.svg)](https://github.com/Joao-Pedro-MB/software-factory/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB.svg)](docs/getting-started.md)
[![Dependencies: none](https://img.shields.io/badge/dependencies-none-2ea44f.svg)](pyproject.toml)

[Getting started](docs/getting-started.md) · [What it has done so far](#what-it-has-done-so-far) · [How it works](#how-it-works) · [Documentation](#documentation) · [Contributing](CONTRIBUTING.md)

</div>

software-factory is a command-line program that runs coding agents (Claude Code by default) for you, one short session after another: one writes the
spec, one plans, others write code and tests, another reviews. The program itself never takes an agent's word for anything. It runs every test in a
sandbox, checks the work against hidden acceptance checks that the author never saw, makes every commit, and tells you plainly whether the result is
`complete` or only `partial`.

> [!WARNING]
> This is experimental software. It runs code written by a model on your machine, inside a sandbox, and **it spends real money** on your account. Every
> run has a hard limit in dollars, which you can set. Read [Safety](#safety) before your first run.

## Is it for you?

| Good fit today | Not yet |
|---|---|
| Small features and bug fixes in Python, Go or Kotlin projects with tests that run offline | Large or old codebases: not tried |
| New command-line tools and services from a detailed written idea, when a person checks the result | New projects that nobody looks at before they are used |
| Linux, with a Claude Code login | macOS and Windows |

## Quickstart

You need Linux, Python 3.11+, git 2.41+, [bubblewrap](https://github.com/containers/bubblewrap) 0.11+ and [Claude Code](https://code.claude.com/docs/en/setup), logged in.
Python projects also need [uv](https://docs.astral.sh/uv/getting-started/installation/). **Ubuntu 24.04's own bubblewrap is too old**:
[which systems work](docs/getting-started.md#1-what-you-need).

```bash
git clone https://github.com/Joao-Pedro-MB/software-factory.git
cd software-factory
bin/factory init --stack python       # writes config.local.toml, the settings of your machine
bin/factory stacks install python     # the linters and type checker that judge the work
bin/factory doctor                    # checks everything, and says what to do next
```

Do what its last line says until it reads `Next: a small first build`. Then make one:

```bash
bin/factory new --profile cheap --stack python "A CLI that counts lines, words and characters in text files"
```

It stops at $4 whatever happens. Programs this small cost $0.11 to $0.17 and took under 10 minutes in our trials of early December; steps have been added since, so expect somewhat more. It needs nothing from you meanwhile. [Getting started](docs/getting-started.md) explains each step, how to read the result, and what to do
when something does not work.

## What you can ask for

| You have | Command | You get |
|---|---|---|
| An idea | `bin/factory new "<idea>"` or `new @idea.md` | A new git repository: code, tests, README, changelog and a report |
| A feature request | `bin/factory change "<request>" ~/code/project` | A branch `factory/<name>` in your project; your own files and branches are not touched |
| A bug report | `bin/factory change --bug "<report>" ~/code/project` | The same, with a test that failed before the fix and passes after it |
| A GitHub or GitLab issue | `bin/factory solve ~/code/project --issue 123` | The same; with `--open-pr` also a draft pull request |
| A folder of these | `bin/factory watch ./specs --profile cheap --max-spend 20` | Each file done in turn, under one spending limit ([examples](examples/specs)) |

A `complete` result passed every check the factory has. A `partial` one works in part, and its report starts with what is missing. Neither replaces your own look
before you merge.

## What it has done so far

Real runs with the cheapest models (Claude Haiku, with Sonnet for a second attempt: `--profile cheap-escalate` and `medium-escalate`), on 23 and 24 December 2026. "Separate checks" were written beforehand,
are never shown to the factory, and are not its own opinion of its work.

| Work | Runs | Ended `complete` | Passed every separate check | Cost each | Time each |
|---|---|---|---|---|---|
| Bug fixes, small projects | 3 | 3 | 3 | $0.09 to $0.15 | 5 to 33 min |
| Features, small projects | 6 | 6 | 6 | about $0.11 to $0.16 | 6 to 22 min |
| New projects | 6 | 5 | 4 | $0.86 to $6.62 | 44 to 165 min |

One new project was called `complete` and still had a fault, and one lost data and was called `partial`. The Go features passed only on the third
try: the first two exposed faults in the factory, fixed that night. The causes behind the new-project results have since been fixed too, but **not yet proven with another real build**. The details are in
[the report](reports/2026-12-24-bugs-features-and-new-projects.md). These are small samples, not a success rate.

Not tried with real work yet: the larger default models, the unattended queue, opening a pull request on the real GitHub, and any DeepSeek, Kimi or GLM model.

## How it works

```mermaid
flowchart LR
    idea(["idea"]) --> spec["spec"] <--> check["plan review"]
    check --> hidden["hidden checks<br/>written and put away"]
    hidden --> issues["issues"] --> build["write tests and code"]
    build -->|"next issue, or try again"| build
    build --> review["review by<br/>another session"]
    review -->|"problems found"| build
    review --> ship(["commits, report,<br/>complete or partial"])
```

Each box is a fresh agent session with no memory of the others; what they share is the git repository. Between the boxes the factory does the judging:

- **It runs the tests itself**, on a clean copy of the committed files, offline. Agents cannot commit, tag or push.
- **Tests must fail without the new code**, and tests that passed before may not be removed or weakened without permission from the plan.
- **Small faults are put into the code on purpose** to see whether the tests notice.
- **Hidden acceptance checks** are written from the spec before the implementing starts, and the session that writes the code never sees them.
- **Everything has a limit**: money per run and per session, attempts per issue, rounds of review.

[docs/pipeline.md](docs/pipeline.md) describes every step.

## Safety

Agent sessions, tests and set-up commands run in a bubblewrap sandbox: of your home directory they see only
tool folders and your git settings, they can read but not change the rest of the system, and tests have no network. Some risks remain, and you should know them:

- A session has network access and holds the login or key it runs with, so a malicious instruction in something it reads could leak that key.
- The command that installs a project's dependencies is chosen by an agent and runs with network access.
- A session can also reach programs that listen on your own machine (127.0.0.1), such as a local database.
- Your idea, and the code of a project you ask it to change, are sent to the model's provider.

Do not turn the sandbox off, and think twice before pointing the factory at a project you do not trust. [SECURITY.md](SECURITY.md) lists what is and is not guaranteed, and how to report a
vulnerability.

## Models and cost

Out of the box a new project may spend up to $25 and a change up to $10 (`--budget` sets another limit), with Claude Opus and Sonnet. No real build has been made with these larger models, so begin with
`--profile cheap`, which uses Haiku and stops a new project at $4; `--profile medium-cheap` allows $10 for a larger idea.

OpenCode, Hermes and Pi can run the sessions instead of Claude Code, with DeepSeek, Kimi, GLM or OpenRouter models. That path is tested with a stand-in provider only; see
[other coding CLIs and models](docs/settings.md#other-coding-clis-and-models).

## Documentation

| Start here | |
|---|---|
| [Getting started](docs/getting-started.md) | Set-up, first build, first change, reading results, troubleshooting |
| [Usage](docs/usage.md) | Every command and option |
| [Settings](docs/settings.md) | Models, budgets, notifications, other coding CLIs |

| Going deeper | |
|---|---|
| [Pipeline](docs/pipeline.md) · [Hidden checks](docs/hidden-scenarios.md) · [Languages and gates](docs/stacks.md) | How the work is done and judged |
| [Sandbox](docs/sandbox.md) · [Postgres service](docs/services.md) | How a run is contained |
| [Bench](docs/bench.md) · [Reports](reports/README.md) | How the factory itself is measured |
| [Development](docs/development.md) · [Next steps](docs/next-steps.md) · [All documents](docs/README.md) | Working on the factory |

## Contributing

Issues, questions and pull requests are welcome. The test suite uses a stand-in model, so it costs nothing to run. [CONTRIBUTING.md](CONTRIBUTING.md) says how to set up and lists good
places to begin.

## License

[MIT](LICENSE). Text adapted from other projects is listed with its licences in [plugin/PROVENANCE.md](plugin/PROVENANCE.md) and [plugin-stack/PROVENANCE.md](plugin-stack/PROVENANCE.md).
