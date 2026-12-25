# Contributing

Issues, questions and pull requests are welcome, small ones too. This file says how to set up, what to run before you propose a change, and
what the project's conventions are. Contributions are accepted under the MIT License (see [LICENSE](LICENSE)), and everyone taking part follows the
[code of conduct](CODE_OF_CONDUCT.md).

## Your first contribution

1. **Find something.** [docs/next-steps.md](docs/next-steps.md) marks items that are good to pick up. Trying the [getting-started guide](docs/getting-started.md) on another Linux distribution and
   reporting where it fails is just as useful. For anything large, open an issue first, so that we can agree on the approach before you spend time on it.
2. **Fork, clone and make a branch.** Nothing needs to be installed except [ruff](https://docs.astral.sh/ruff/installation/), the linter.
3. **Make the change, with a test that fails without it.**
4. **Run the lint and the tests of the part you touched:**

   ```bash
   ruff check factory tests
   python3 -B tests/run_parallel.py test_skills_doctor test_harnesses
   ```

   The names pick test files or classes; without names the whole suite runs. No test calls a model or costs money.
5. **Open a pull request** that says what changes for the user and what you did not test. CI runs the lint and part of the suite on Python 3.11 to 3.14.

You may use AI tools. You are responsible for what you send: read it, test it, and say so in the pull request if most of it was generated.

## Setting up

You need Linux, Python 3.11 or later, and git 2.41 or later. The orchestrator uses only the Python standard library, so
there is nothing to `pip install`. Work from a clone and run it as `bin/factory`. To run the checks below that exercise
a stack you also need that stack's tools and toolbox: see [docs/getting-started.md](docs/getting-started.md) and
[docs/development.md](docs/development.md).

## What to run, and what it costs

None of the commands in this table calls a model, so none of them spends money on your Claude account. `ruff` is a
development tool only (`pipx install ruff`): the orchestrator stays standard-library Python and runs without it.

**Real builds cost money.** `bin/factory new`, `change`, `solve`, `watch`, `resume`, `approve`, `reject`, `another-round`, `bench run`, `bench resume` and `stacks prove-session --mode real` start real
Claude sessions on your login and spend what the run's caps allow (see [money, models and files](docs/getting-started.md#7-money-models-and-files)).
Do not run them to check a change that the test suite can check, and do not point one at a change you have not tested.

| command | what it does | time |
|---|---|---|
| `python3 -B tests/run_parallel.py` | the same suite over worker processes (`-j N`, default 4 or fewer when memory is short; names after the options pick test files or classes) | about 19 minutes with 8 workers for 5,570 tests on a 16-core laptop |
| `ruff check factory tests` | the lint preflight (`ruff.toml`: pyflakes and bugbear, no line length, no formatting); `tests/test_lint.py` runs the same and is skipped when `ruff` is not installed | seconds |
| `python3 -m unittest discover -s tests -v` | the whole test suite, serially, with a fake model, real git and a real test gate | much longer |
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
call a model.

## Conventions

- **Every change comes with a test.** The suite is `tests/test*.py` (most of it in `tests/test_factory.py`); the factory's own code also passes the lint preflight above. In this repository's design records, each
  fix is listed with the test that fails before it. A change to a stack comes with a seeded defect under
  `stacks/<name>/defects/` that the gate must catch, or a case that it must keep accepting (`honest/`).
- **Design records.** Larger pieces of work are designed first, in a dated file under `docs/superpowers/plans/`
  (`YYYY-MM-DD-name.md`). When the work is done, the record gets an "As built" section that says what was actually built
  and where it differs from the plan. See [docs/README.md](docs/README.md).
- **Decisions.** Architecture decisions are recorded in `docs/adr/`, one numbered file each.
- **Commit messages** start with a lower-case type and a colon (`feat:`, `fix:`, `docs:`, `test:`) and then say what
  changed and, where it matters, why, in one long descriptive line. `git log --oneline -20` shows the style. Keep the
  version in `pyproject.toml` and `factory/__version__` the same (a test checks it) and add user-visible changes to
  [CHANGELOG.md](CHANGELOG.md).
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

Open an issue for a bug or a question; the forms ask for what is needed. For a security problem, follow [SECURITY.md](SECURITY.md) instead.
