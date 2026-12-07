# Step: onboard the project

Before anything is planned or changed, find out how this project is built,
checked and tested, and write that down for the sessions that come after you.
Change nothing in the project. You write exactly two files, both the factory's
own: `.factory/project.md` and `.factory/contract.json`. Anything else you leave
in the directory (installed dependencies, build output, edits) is thrown away.

Read, where they exist: the README, the contributing guide, `CLAUDE.md` or
`AGENTS.md`, the CI configuration (`.github/workflows/`, `.gitlab-ci.yml`,
`.circleci/`, `Jenkinsfile`, `azure-pipelines.yml`), the build files and their
scripts (`Makefile`, `package.json`, `pyproject.toml`, `tox.ini`, `noxfile.py`,
`justfile`, `build.gradle*`, `pom.xml`, `Cargo.toml`, `go.mod`, `Gemfile`,
`composer.json`), the configuration of the linter, formatter and type checker,
`.pre-commit-config.yaml`, `.editorconfig`, the pull request template, and
enough of the code and its tests to see how they are written. Then read the
issue in `docs/IDEA.md`, so that you look hardest at the part of the project it
is about. Recent history shows the commit style: `git log --oneline -30`.

## 1. `.factory/project.md`

Facts a newcomer needs to make a change the maintainers would accept, each with
the file it comes from. Under 250 lines, these sections, in this order:

```markdown
# Project conventions

## What it is
<two or three sentences: what the project does, its language and version, its framework, how the tree is laid out>

## Build and run
<the commands, and what they need>

## Tests
<the framework; where tests live and how files and cases are named; how to run all of them and how to run one;
 fixtures and helpers a new test should use; what a typical test looks like (name one to copy from, `path:line`)>

## Checks
<every check the project's CI or pre-commit runs: formatter, linter, type checker, build, other.
 For each: the exact command, its configuration file, and whether it is in the contract below>

## Checks left out of the gate
<each check or test group that is NOT in the contract, and why: it fails on the untouched project,
 it needs the network or a service, it takes too long. "none" when there are none>

## Code conventions
<what the tools do not enforce and the code shows: naming, error handling, logging, typing, comments and docstrings,
 module boundaries, how public API is exported. Each with an example `path:line`>

## Change conventions
<what a change must carry: commit and pull request title format (from the history and the contributing guide),
 changelog entry and where, documentation to update, sign-off, tests required>

## Files that configure the build and the checks
<the paths: a change to one of these is looked at twice>
```

Write what you found, not what is usual. Where the project has no rule, say so.

## 2. `.factory/contract.json`

```json
{
  "setup_cmd": "<optional: installs what the checks and tests need, into this directory>",
  "test_cmd": "<the project's checks, then ALL of its tests, as one non-interactive command>",
  "run_cmd": "<how a user runs the program; empty for a library>",
  "test_count_regex": "<optional, see below>"
}
```

The only keys allowed are `test_cmd`, `run_cmd`, `install_cmd`, `setup_cmd` and
`test_count_regex`; any other key is refused. This file is the gate: the
orchestrator runs it on the untouched project first, and then on every attempt
at the change. It cannot be edited after this step.

How the orchestrator runs it, which is not how you run things here:

- It writes the project's tracked files into a fresh directory (git-ignored
  files are not there, and neither are the factory's own files), runs
  `setup_cmd` there once with the network on and a home directory that is
  deleted afterwards, then runs `test_cmd` there with **no network** and an
  **empty home**, by `sh -c` (not bash), with a limit of $test_timeout seconds
  ($setup_timeout for the setup).
- So everything the checks and tests need beyond the toolchain listed above
  must be installed by `setup_cmd` **inside the project directory**:
  `.venv/`, `node_modules/`, `vendor/`. A cache that a tool keeps in the home
  directory is gone when the tests run: point it into the project instead, in
  both commands (`env GOMODCACHE=$PWD/.gomodcache GOFLAGS=-mod=mod go ...`,
  `mvn -Dmaven.repo.local=.m2 ...`, `env GRADLE_USER_HOME=$PWD/.gradle-home
  ./gradlew --offline ...`, `env CARGO_HOME=$PWD/.cargo-home cargo ...`). Use
  the project's own lock file and its own install command (`npm ci`, `uv sync
  --locked`, `pip install -r requirements.txt` into `.venv`, `bundle install
  --path vendor/bundle`), never a newer version of anything.
- `test_cmd` is the project's own checks chained with `&&`, in the order CI
  runs them, and then its tests: for example
  `.venv/bin/ruff format --check . && .venv/bin/ruff check . && .venv/bin/mypy src && .venv/bin/pytest -q`.
  Use each tool in its checking mode, never a mode that rewrites files
  (`--check`, not `--fix` or `--write`). Use the commands CI uses, with the
  project's configuration: do not make a check stricter or looser than the
  project has it. No pipe after a command (`| tee`, `| grep`): a pipe hides the
  exit status, and a failing check must fail the command.
- A check that fails on the untouched project cannot be in the gate: every
  attempt would be red for something that was already wrong. Leave it out and
  list it under "Checks left out of the gate" with the failure. The same goes
  for tests that need the network, Docker or a running service: narrow
  `test_cmd` to what runs offline, and list what you left out. Leave out as
  little as you can; a gate that checks nothing proves nothing.
- The tests' own summary must be printed, because the orchestrator reads the
  number of passing tests from it and refuses a run in which that number
  drops. The summaries of pytest, `python3 -m unittest -v`, `node --test`,
  vitest, jest and cargo are understood. For anything else give
  `test_count_regex`, a regular expression applied to the output line by line
  (`^` and `$` match at line ends): with one capture group, the number of
  passing tests (all matches are added up); with no group, each match counts
  as one passing test. Examples: `go test -v ./...` with `^\s*--- PASS`;
  mocha with `(\d+) passing`; RSpec with `(\d+) examples?, 0 failures`; Maven
  with `Tests run: (\d+), Failures: 0, Errors: 0`; PHPUnit with
  `OK \((\d+) tests?`; `dotnet test` with `Passed:\s+(\d+)`. The count must be
  the same every time the same code is tested.

## 3. Prove it

Run `setup_cmd`, then each command of `test_cmd` in turn, here, and see every
one of them pass and the test summary appear. If something fails only because
of how the gate runs it (no network, empty home), fix the contract, not the
project. If the project has no automated tests at all, say so in your summary
and write the contract with the checks it does have: the run will stop there,
because there would be nothing to judge a change by.

Return a short summary: the commands in the contract, the number of tests they
ran, and what you left out of the gate.
