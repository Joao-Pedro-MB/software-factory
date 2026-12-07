# Contributing

Issues and pull requests are welcome. This file says how to set up, what to run before you propose a change, and
what the project's conventions are, as far as they can be read from the repository. Contributions are accepted under the
MIT License (see [LICENSE](LICENSE)).

## Setting up

You need Linux, Python 3.11 or later, and git 2.40 or later. The orchestrator uses only the Python standard library, so
there is nothing to `pip install`. Work from a clone and run it as `bin/factory`. To run the checks below that exercise
a stack you also need that stack's tools and toolbox: see "Requirements" and "Install and first build" in the
[README](README.md), and [docs/development.md](docs/development.md).

Settings are in `config.toml`. Values that belong to your machine alone (where builds go, a toolchain under your home)
go in `config.local.toml`, which is git-ignored and is read only by `bin/factory`: the tests never read it
(see [docs/settings.md](docs/settings.md), "A local file").

## What to run, and what it costs

None of these commands calls a model, so none of them spends money on your Claude account.

| command | what it does | time |
|---|---|---|
| `python3 -m unittest discover -s tests -v` | the whole test suite, with a fake model, real git and a real test gate | about 22 minutes |
| `python3 -B -m unittest tests.test_change tests.test_change_git tests.test_tracker` | `factory change` only: the mode end to end with a fake model, local repositories as the remote and a local HTTP server as the forge | about a minute |
| `bin/factory sandbox-check` | probes bubblewrap under the session, command and setup policies | short |
| `bin/factory stacks check python` | the Python stack's fixture and seeded defects through the real gate | about 20 minutes |
| `bin/factory stacks check go` | the same for Go | roughly 75 to 90 minutes |
| `bin/factory stacks check kotlin` | the same for Kotlin | roughly 75 to 90 minutes |
| `bin/factory services check postgres` | starts the Postgres container, resets it, probes it from inside the sandbox, times five runs | short |

`stacks check <name> --only PREFIX` runs only the defects whose path under `stacks/<name>/defects/` starts with `PREFIX`,
which is much faster when you changed one defect. All three stack checks and the services check need Docker and the
pinned Postgres image (`bin/factory services pull postgres`), because every stack's fixture has Postgres tests. Run
`python3` with `-B` when a script walks `stacks/`: the tree check refuses `__pycache__` and bytecode, so none should be
written into a stack. The tests do not
call a model. Do not point a real build at a change you have not tested.

## Conventions

- **Every change comes with a test.** The suite is `tests/test_factory.py`, with
  `tests/test_change.py`, `tests/test_change_git.py` and `tests/test_tracker.py` for `factory change`. In this repository's design records, each
  fix is listed with the test that fails before it. A change to a stack comes with a seeded defect under
  `stacks/<name>/defects/` that the gate must catch, or a case that it must keep accepting (`honest/`).
- **Design records.** Larger pieces of work are designed first, in a dated file under `docs/superpowers/plans/`
  (`YYYY-MM-DD-name.md`). When the work is done, the record gets an "As built" section that says what was actually built
  and where it differs from the plan. See [docs/README.md](docs/README.md).
- **Decisions.** Architecture decisions are recorded in `docs/adr/`, one numbered file each.
- **Commit messages** start with a lower-case type and a colon (`feat:`, `fix:`, `docs:`, `test:`) and then say what
  changed and, where it matters, why. `git log --oneline -20` shows the style. Subjects are long and specific.
- **No new third-party dependencies in `factory/`.** The orchestrator is standard-library Python on purpose (see
  `docs/adr/0001-plain-python-graph-runner-not-langgraph.md`).
- **Documentation says what is true of the code.** If you change behaviour, change the page in `docs/` that describes it,
  and say what you measured and what you did not.
- Do not commit builds, run state, hidden scenarios or anything from `~/.local/state/software-factory/`.

## Adding a stack

A stack is a directory `stacks/<name>/`; `stacks_dir` in `config.toml` points at the parent. It holds:

- `stack.toml`: the definition. The setup command, the named gate stages (exactly one is `test`, and it has the count
  rule), metrics with minimums, marker patterns, forbidden paths, the binaries a build needs on `PATH`, `[env]`, `[run]`,
  an optional `[mutation]` table and `[toolbox]`, and `services` if the stack can use Postgres. A stack that does not
  validate stops a run before anything is spent.
- `guide.md`: text for the scaffold and implement sessions (layout, commands, what is pinned). `guide-postgres.md` is
  required when the stack lists a service.
- `files/`: files copied into every build and pinned byte for byte.
- `fixture/`: a small project that passes the stack's own gate, with a contract (`.factory/contract.json`), tests and,
  where the stack has services, a real database test.
- `defects/<stage>/<name>/`: seeded defects laid over the fixture, each with an `expect` file naming the stage that must
  turn red. They prove that each stage catches what it is for. `markers.txt` holds example added lines for the marker
  scan.
- `install.sh` and `tools.txt`: how the toolbox is installed and the exact, hash-pinned versions of the judges.

[docs/stacks.md](docs/stacks.md) describes every key and what `stacks check` verifies. Add the stack's name to
`[quality] stacks` in `config.toml`, run `bin/factory stacks install <name>`, then `bin/factory stacks check <name>`
until it ends with `OK: 0 failing check(s)`.

## Adding a bench idea

Ideas live in `bench/ideas/<id>/`: `idea.md` (the brief exactly as a build receives it, pinning commands, flags, exit
codes and output formats) and `scenarios.json` (the grading scenarios, in the hidden-scenario format). `<id>` matches
`[A-Za-z0-9][A-Za-z0-9._-]{0,39}`. Write the scenarios from the brief, not from a build, so that they stay an independent
grader; name the program as `{app}` and every input file through `$HOLDOUT_TMP`. An optional `bench.toml` names the
stack and services the idea needs. Prove the scenarios against a small reference program under `bench/reference/<id>/`
with `python3 -B bench/check_reference.py`. The rules and the checks are in [bench/README.md](bench/README.md) and
[docs/bench.md](docs/bench.md).

## Reporting problems

Open an issue for a bug or a question. For a security problem, follow [SECURITY.md](SECURITY.md) instead.
