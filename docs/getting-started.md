# Getting started

From an empty machine to a first result, then to your own project. Set-up takes about ten minutes and costs nothing; the first build spends a little real money.

1. [What you need](#1-what-you-need)
2. [Set up](#2-set-up)
3. [Your first build](#3-your-first-build)
4. [Read the result](#4-read-the-result)
5. [Change a project you have](#5-change-a-project-you-have)
6. [Leave it alone with a list](#6-leave-it-alone-with-a-list)
7. [Money, models and files](#7-money-models-and-files)
8. [When something goes wrong](#8-when-something-goes-wrong)

## 1. What you need

| | Version | Check | Why |
|---|---|---|---|
| Linux | x86_64 (arm64 works for the sandbox, not for Go builds) | `uname -m` | The sandbox is a Linux feature |
| Python | 3.11 or later | `python3 --version` | The factory itself; it needs no Python packages |
| git | 2.41 or later | `git --version` | Older versions lack an option that every git call uses |
| bubblewrap | 0.11 or later | `bwrap --version` | The sandbox; older versions cannot make the throwaway file layers it needs |
| [Claude Code](https://code.claude.com/docs/en/setup) | current | `claude --version` | It runs the agent sessions, with your login |

And for the language you want to build in:

| Language | You also need |
|---|---|
| Python | [uv](https://docs.astral.sh/uv/getting-started/installation/) |
| Go | `go` |
| Kotlin | a JDK, 17 or later; `curl` and `unzip` for the installation |

What the distributions' own packages give you, read from their package lists on 24 December 2026. The factory is developed on Ubuntu; the others have not been tried:

| System | Its packages are |
|---|---|
| Ubuntu 26.04 and later, Debian 13, Fedora 43 and later, Arch | recent enough |
| **Ubuntu 24.04** | **bubblewrap 0.9: too old** |
| **Debian 12** | **git 2.39: too old** |

On Ubuntu and Debian:

```bash
sudo apt install git python3 bubblewrap
```

On Fedora:

```bash
sudo dnf install git python3 bubblewrap
```

## 2. Set up

There is nothing to install for the factory itself; you run it from a clone.

```bash
git clone https://github.com/Joao-Pedro-MB/software-factory.git
cd software-factory
```

Write the settings of your machine. This creates `config.local.toml`, which git ignores and which you may edit:

```bash
bin/factory init --stack python
```

Install the tools that judge the work in your language (linters, type checker). They go into a folder of their own, outside your projects. For another language use `go` or `kotlin`:

```bash
bin/factory stacks install python
```

If you have not used Claude Code on this machine, run `claude` once and log in. Then let the factory look at everything:

```bash
bin/factory doctor
```

Each line says `OK`, `WARN` or `FAIL`, and the last line says what to do next. A `WARN` about a language you do not use, or about a coding CLI marked `(optional)`, can stay. No line may say `FAIL`. Go on when
the last line reads `Next: a small first build`.

To see that the sandbox really holds on your machine, run the full probe. It takes a few seconds, and every line should begin with `ok`:

```bash
bin/factory sandbox-check
```

## 3. Your first build

```bash
bin/factory new --profile cheap --stack python "A CLI that counts lines, words and characters in text files"
```

`--profile cheap` uses the smallest Claude model and stops at $4. Programs this small cost $0.11 to $0.17 and took under 10 minutes in our trials of early December; steps have been added since, so
expect somewhat more. It needs nothing from you while it runs, and prints a line for each step:

```text
[00:26:57] ▶ intake
[00:26:58] ✓ intake → research  (total $0.00)
[00:27:30] ✓ research → decide  (total $0.04)
...
[01:10:54]   holdout ship: 56/56 passing
[01:10:54]   🚀 shipped v0.1.0 at /home/you/software-factory-builds/...
```

(These lines are from a larger build, which took 44 minutes and cost $0.86.)

You can stop it with Ctrl-C at any time. `bin/factory resume <name>` goes on from the last finished step; `<name>` is the project's folder name, printed at the start.

## 4. Read the result

The last lines say how it ended and where the project is. By default that is `~/software-factory-builds/<name>`, an ordinary git repository.

| It says | Exit code | It means |
|---|---|---|
| `SHIPPED v0.1.0` | 0 | `complete`: all the factory's checks passed |
| `SHIPPED v0.1.0-partial (partial)` | 2 | It is there, but something is missing or unproven. The report says what |
| `FAILED` | 1 | It stopped. The line after says why, and the command that goes on |

A change to a project you have (section 5) says `CHANGE READY <branch>` instead of `SHIPPED`, also with `(partial)` when something is missing.

Look at these first, in this order:

1. `docs/FACTORY-REPORT.md`: the outcome, and for a partial result the reasons, worst first.
2. `docs/PRD.md`: the spec the factory wrote from your idea. **Read it once.** The code and the checks all follow this file, so a misunderstanding here is a misunderstanding everywhere.
3. `README.md`: how to run what was built. Then run it.

`complete` is the factory's opinion, not a guarantee. In our own trials one `complete` project of five still had a fault ([report](../reports/2026-12-24-bugs-features-and-new-projects.md)).

## 5. Change a project you have

The project must be a git repository, and its tests must pass before you begin.

```bash
bin/factory change --profile cheap --budget 4 --slug json-output "add a --json option to the list command" ~/code/my-project
```

For a bug, say what you did, what happened and what should have happened. The factory first writes a test that shows the bug, and accepts a fix only when that test passes:

```bash
bin/factory change --profile cheap --budget 4 --bug --slug leap-day "the date parser rejects 29 February in leap years" ~/code/my-project
```

Your project is not touched while it works. The result arrives as a new branch, `factory/json-output`, and the last lines give you the commands to look at it and to merge it. Changes you had not
committed are not part of the run.

To begin from an issue, you need GitHub's `gh` or GitLab's `glab`, logged in. First see what the factory would refuse; `--dry-run` starts no sessions:

```bash
bin/factory solve ~/code/my-project --issue 123 --dry-run
```

Without either tool, save the issue's text in a file and pass `--request @issue.md` instead of `--issue`.

Without `--open-pr` nothing is published: you get a local branch. Before you send generated code to somebody else's project, read it, and read that project's rules on AI-written contributions.

[Usage](usage.md#change-runs) has every option.

## 6. Leave it alone with a list

Put one Markdown file per wish in a folder ([examples and advice on writing them](../examples/specs/README.md)) and give the folder a spending limit:

```bash
bin/factory watch ~/my-specs --once --profile cheap --max-spend 20
```

A file is started only when all it may cost still fits under the limit: $4 for a new project with this profile, $10 for a change, or what its own `budget:` line says. When one does not fit, the queue stops there.

For runs of several hours, keep the computer plugged in and awake, and use a long-lived login, because the normal one ends after some hours. `claude setup-token` gives you one; put it in the environment as
`CLAUDE_CODE_OAUTH_TOKEN`.

The queue has been tested with a stand-in model only, so watch your first one.

## 7. Money, models and files

**Limits.** A `new` run stops at $25 and a `change` run at $10 unless `--budget N` says otherwise. `cheap` lowers the limit of `new` to $4, but not that of `change`. No single step may spend the whole budget. A run that
reaches its limit and says `FAILED` can go on with `bin/factory resume <name> --retry --budget N`. One that says `(partial)` is finished: ask for what is missing with `bin/factory change`.

**Models.** `cheap` uses Claude Haiku for everything. `medium-cheap` does too, with room for a larger idea ($10). Without a profile, Opus writes the spec and reviews and Sonnet writes the code; no real build has been made that
way yet, so we cannot tell you what it costs. [Settings](settings.md) has the rest, and `bin/factory stats` lists what your runs cost.

**What leaves your machine.** Your idea, and the code a session reads, go to the provider of the model. The factory itself reports nothing to anyone. The coding CLI may send its own usage data; to allow named hosts
only, set `[sandbox] egress` ([sandbox](sandbox.md)).

**Where things are:**

| | |
|---|---|
| Your settings | `config.local.toml`, in the clone |
| New projects | `~/software-factory-builds/` (`builds_dir`) |
| Logs and the state of each run | `~/.local/state/software-factory/sandbox/<name>/run/` |
| Hidden checks | `~/.local/state/software-factory/holdouts/` |
| Installed tools | `~/.local/state/software-factory/toolbox/` |

To remove the factory, delete the clone and `~/.local/state/software-factory/`. Your projects in `builds_dir` stay.

## 8. When something goes wrong

Run `bin/factory doctor` first. These are the usual causes.

### The sandbox does not start

- **`bwrap not found on PATH`**: install bubblewrap (see [What you need](#1-what-you-need)).
- **`Unknown option --overlay-src`**: your bubblewrap is older than 0.11. Ubuntu 24.04 has 0.9. A newer release of the system is the simplest way out. You can also build a current
  [bubblewrap](https://github.com/containers/bubblewrap) yourself, which we have not tried on 24.04.
- **`setting up uid map: Permission denied`**, or **`No permissions to create new namespace`**: the system does not let ordinary programs make user namespaces. Ubuntu does this through AppArmor, and allows
  `/usr/bin/bwrap` by a profile, `/etc/apparmor.d/bwrap-userns-restrict`, which newer releases install with the `apparmor` package. A `bwrap` in another place is not covered by it. In a container, the container's own
  restrictions are usually the cause; run the factory on the host.

Do not answer this with `mode = "off"`: then nothing holds back the code that the models write.

### The login

- **`no Claude login found`**: run `claude` once and log in.
- **`the stored Claude login expired`**: run `claude` once; it renews the login. For long runs use `claude setup-token`.

### A language cannot be used

- **`needs its toolbox`**: run `bin/factory stacks install <language>`, then the `resume` command that was printed.
- **A tool is installed but not found inside a run**: the sandbox hides your home directory. If your Go or Java lives there (say `~/sdk/go`), copy the list `home_readable` from `config.toml` to the
  `[sandbox]` table of `config.local.toml` and add the path.

### A run stopped

- **After a crash, a power cut or Ctrl-C**: `bin/factory resume <name>`.
- **After `FAILED`**: put the cause right, then `bin/factory resume <name> --retry`.
- **Out of budget**: `bin/factory resume <name> --retry --budget N`, with a higher limit.
- **A change is refused because the project's tests fail**: the factory needs a green start. Name a faster or smaller test command with `--test-cmd "<command>"`, or, when making them pass is the request,
  use `--red-baseline`.
- **It waits for a long time**: it may be waiting for a usage limit of your account to reset, up to six hours. The last line of output says so.

### Still stuck

Open an [issue](https://github.com/Joao-Pedro-MB/software-factory/issues/new/choose) with the output of `bin/factory doctor` and the last lines of the run. Take out anything private first: logs may hold parts of your code.
For a security problem use the [private form](../SECURITY.md) instead.
