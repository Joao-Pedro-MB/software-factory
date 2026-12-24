# Step: survey

This project already exists. A later step will change it as `docs/IDEA.md` asks; this step changes nothing
in it. It finds out how the project is set up, tested and run, and writes that down for the steps that
follow, which start fresh and know only what is in this repository. Read `docs/IDEA.md` to know which part
of the project the request touches, and look at that part more closely than the rest.

Files of the project's owner that sit at a path the factory uses (`docs/PRD.md`, `issues/`, `.factory/` and
the like) are under `.factory/base/`: read them if they help, never edit them. The owner's instruction files
(`CLAUDE.md`, `AGENTS.md`, `.claude/`) were removed from this copy on purpose; do not look for them.
$operator_notes
## What to write

1. `.factory/contract.json`, one JSON object. `test_cmd` is required; `setup_cmd`, `run_cmd` and
   `test_count_regex` are optional; no other key is allowed (not `install_cmd`, not `stack`, not `services`).

   - `test_cmd`: the project's own command for running ALL its tests, from the repository root, taken from
     its documentation, its CI configuration or its build file (say which file and line in `SURVEY.md`).
     Do not pick a subset to make it pass: a suite that cannot run here is for the operator to narrow, and
     the run stops with that said. It must exit non-zero when a test fails, so do not pipe it into anything
     and do not follow it with `; true`, `|| true` or the like (`2>&1` is fine, and `&&` between a build
     and the tests is fine). It must print a count of passing tests that the gate can read (below). The sessions that
     write and review the change may run it only as the exact text you give, and their permission layer refuses a
     command with a command substitution `$(...)`, a backtick, a process substitution, a parenthesis or a `*`: write
     `GOCACHE=$PWD/.gocache go test -v ./... 2>&1`, never `GOCACHE="$(pwd)/.gocache" ...` (the orchestrator sends such a
     contract back to you).
   - `setup_cmd`: what has to be installed or built before the tests can run, if anything. It runs once in
     a copy of the tree, in its root, WITH network. Everything it installs must land inside that copy:
     `.venv` (`uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt` when the
     toolchain section says `python venv: unavailable`), `node_modules` (`npm ci`), `vendor/` (`go mod vendor`,
     then `go test -mod=vendor ./...`), `GRADLE_USER_HOME=.gradle-home` with `--offline` for a build that
     reads a Gradle cache. Never `~`, never a global install. Use the lock file the project already has.
   - `run_cmd`: when the project is a program a person runs (a command-line tool, a script with an entry point),
     the command that runs it from the repository root, to which arguments are appended: `python3 -m notes`,
     `node bin/cli.js`, `./.bin/kv`. Give it whenever there is one: the sessions that build and review the change
     may run the program only through it, and the hidden checks call it and compare the program's own exit status
     with the one they expect (`exit 2` for a usage error). So it must exit with the program's own status: never a
     wrapper that reports every failure as 1 (`go run`, Gradle's `run`, `mvn exec:java`, `make run`, `npm run`: the
     orchestrator refuses those and asks again). A program that is compiled is built in `setup_cmd`, into a path
     inside the copy, and `run_cmd` is that binary: for Go `go mod vendor && go build -mod=vendor -o .bin/kv ./cmd/kv`
     in `setup_cmd` and `./.bin/kv` as `run_cmd` (the set-up runs again in a copy of every tree the checks run on, the
     project as it was, the work and the delivered tree, so the binary always matches its tree; it is not in the
     repository and is never delivered). One plain command with no pipe, `;`, `&&` or redirection. Leave it out only
     for a library with nothing to run.
   - `test_cmd` and `run_cmd` run later in that copy with NO network and an EMPTY home: nothing outside the
     copy exists for them except the toolchain. A test that needs a network, a database or a service fails
     there; only the operator leaves such tests out (`--test-cmd`). In a project with `uv.lock` the commands must
     leave the lock file as it is (`uv sync --frozen`, `uv run --frozen ...`).
   - The count. The gate reads it from the command's output and finds one of these shapes: a line
     `Ran N test` or `Ran N tests`; a line that starts with `N passed` or with `=` signs and then
     `N passed` (optionally with `K failed, ` or similar before it); a line `Tests  N passed`; a line
     `Tests: ... N passed`; a line `test result: ok. N passed`; a line that starts with `# pass N` or
     `ℹ pass N`; Maven's total line of each module, `Tests run: N, Failures: 0, Errors: 0, Skipped: K` (run `mvn -B test`
     without `-q`, which hides it; give no `test_count_regex` for it: the lines of the classes would be counted twice). If the command prints none of these, give `test_count_regex`: a Python regular expression
     with exactly ONE capture group that holds a number; it is applied to the whole output line by line
     (`^` matches at each line start) and the numbers of all its matches are added up. A count of 0 is red.
     A runner that prints no total, only a line for each passing test, needs a `test_count_regex` with NO
     capture group: each matching line then counts one. For `go test` that is `^--- PASS: ` and the command
     needs `-v` (without it a passing test prints nothing); a subtest line is indented and is not counted.

   The Bash you may run here is limited (`python3`, `node`, `npm`, `npx`, `cargo`, `go`, `./gradlew`, `gradle`, `mvn`, `java`, `make`, `ruff`, `uv`,
   `pip`, `git` reading commands and the usual file tools); anything else is denied at once. To list files use `ls`,
   `find . -type f` or `grep -rl`; `git ls-files` and `git -C <dir> ...` are denied (only `git status`,
   `git diff`, `git log` and `git show` run, from the working directory). The orchestrator runs the
   contract's commands itself when you are done and tells you what failed. So you may not be able to run
   `test_cmd` yourself; write it with care from what you read.

2. `docs/SURVEY.md`, for a reader who has not seen this project. Sections: Layout (the directories and what
   lives in each, the entry points); Install, test and run (the commands, and the file and line the test
   command came from); Interface (what the program does, as commands a person can type with example input
   and the exact output or exit code they give; a writer of acceptance scenarios will have only this and
   `docs/PRD.md`); Tests (where they live, how they are named, what they use); Conventions (style, naming,
   error handling, anything a new change has to follow). Facts only, each one you checked in the code.

3. If the project has no tests that `test_cmd` runs: add characterization tests (new files only) for the
   part of the project the request touches. They state what the code does today, and they must pass on the
   code as it is; do not change the code to make them pass. They will be delivered with the change.

Change nothing else. Any other file you write or change is discarded and the step is tried again; so is an
existing test file you edit.

Return `test_paths`: a Python regular expression (at most 300 characters) that matches, by `re.search`, the
path relative to the repository root of every test file of the project, the ones you added too, and no
other file; `has_tests`: true when the project already had tests, false when you added them; and `summary`:
one line.
