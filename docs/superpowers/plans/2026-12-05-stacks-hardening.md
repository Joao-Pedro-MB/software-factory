# Stacks: hardening after the review of slice 1

Date: 2026-12-05. Follows `2026-12-05-stacks-and-staged-gates.md`. An independent review of commits `4ba5fa9..0e04c2d`
reproduced four ways a build could be judged green when it should be red. This document says what changes. The
reviewer's reproductions are throwaway scripts; each fix below gets a test in `tests/test_factory.py` that fails before
the fix.

## H1. The added-lines scan can be blinded (pre-existing, affects skip markers too)

`gitops.added_between` reads a unified diff and treats any line that starts with `+++ b/` as a file header.

- An added content line `++ b/notes.md` becomes `+++ b/notes.md` in the diff, so every later added line is attributed to
  a Markdown file, which the marker scan exempts.
- A path git must quote (it contains `"`, `\`, a tab or a newline; `core.quotepath=off` only stops the quoting of
  non-ASCII bytes) appears as `+++ "b/..."`, matches nothing, and none of its lines is scanned. pytest collects such a
  file.

Change: list the changed paths with `git diff-tree -r -z --raw --no-renames <a> <b>` (NUL-separated, never quoted),
and for each added or modified regular blob produce its added lines from the two blobs directly, consuming each hunk by
the line counts of its `@@ -a,b +c,d @@` header (or by diffing the two blobs' lines in Python with `difflib`), so a
content line can never be read as a header. Binary blobs and blobs above the existing size limits are reported as one
pseudo-line the scan treats as a hit when the path is not exempt (`<binary or oversized file added>`), not skipped.
The function's contract stays `[(path, line), ...]`; every caller is re-checked.

## H2. The setup step can change what the stages judge

The pinned stack files are compared in the git tree; then `setup_cmd` runs in the export with write access and network,
executing code the agent controls (a build backend, a path dependency, a Gradle script). It can rewrite a pinned file,
create a file that shadows one, or change a source file, and every stage then runs on that export.

Change, for a build with a stack: after the setup and before the first stage, the export is verified against the tree.

- Every path of the tree is present in the export as the same kind of entry with the same bytes and the same executable
  bit. Red otherwise: `setup changed <path>` (at most 10 paths listed).
- Every other path in the export lies under one of the stack's `setup_outputs` (a new `stack.toml` key: a list of
  directory prefixes relative to the build root, such as `[".venv/"]`, `["vendor/"]`, `[".gradle-home/", "build/"]`).
  Red otherwise: `setup created <path> outside the stack's setup outputs`.
- The verification result is cached with the export's marker, so an export that is reused is not walked twice; an export
  that fails verification is disposed like one whose setup failed.

A stack may also name `forbidden_paths` (one regex): no path of the tree may match it, the stack's own files excepted.
It is for configuration files that tools discover on their own and that would override a pinned one (a nested
`ruff.toml`, `.ruff.toml`, `setup.cfg`, `tox.ini`, `.golangci.yaml`, `detekt.yml` elsewhere). Red: `<path> is not
allowed in a <stack> build (it would override the factory's configuration)`.

What this does not close, and what closes it: a binary that a stage runs from a directory the setup filled (for example
`.venv/bin/ruff`) is installed from a manifest the agent wrote. The linters of a stack therefore move to a tool
directory the factory owns (H5); only the test runner, which needs the project's dependencies, stays in the project's
environment.

## H3. Counts and metrics can be forged by what the build prints

`count` in `sum` mode adds every match and a metric takes the last match, so test code that prints one more summary
line (an `atexit` handler, a `pytest_terminal_summary` hook) raises the count or the coverage.

Change:

- A metric whose pattern matches more than once is red: `metric coverage was printed 2 times: the stage must print it
  exactly once`. Zero matches stays red as today.
- `count.mode` gains `"one"`: exactly one match, whose capture group is the count; zero or several matches are red with
  the same kind of message. Stacks use `one` wherever the runner prints a single summary line (pytest, Gradle through
  the factory's init script), and `lines` only with output a test cannot print into (`go test -json`, where test output
  is wrapped in `Output` events).
- The README says plainly that a number read from the output of a process that runs the build's code can be defeated
  by that code, and that the count floor, the coverage floor and the review are layers, none of them proof.

## H4. Smaller findings

- With `[quality] stacks = []`, an unknown contract key gets exactly the message it had before stacks existed (`stack`
  is listed among the allowed keys only when stacks are allowed), and a contract with a `stack` key is refused with the
  old unknown-key message.
- `check_config` refuses `require_stack = true` with an empty `stacks`. A resume whose run has a stack that is no longer
  in `stacks` is refused at start with a message naming both.
- When stacks are allowed and the `decide` session chose none (and `require_stack` is false), the run goes on without a
  stack as designed, and now says so: a `stack_none` event and a line in the report ("No stack: the quality gates of
  the staged gate did not apply").
- The tool probe runs inside the command sandbox (`command -v <tool>` through `gate.run_cmd` with the command policy,
  or on the host only when the sandbox is off), so a tool the host has and the sandbox hides is reported before any
  session is paid for. A resume probes again.
- `nodes.py` keeps only what needs the run context (fetching git data, state, events). `contract_stack`'s judgement,
  the comparison in `stack_file_problems` and `marker_problem` move to `gate.py` or `stacks.py` as pure functions; the
  "not one of the allowed stacks" message exists once; `run_stack_gate` uses `stacks.floor_of`.
- A stack gate that is red before any stage ran (bad contract, changed stack file, setup failed, setup verification)
  still emits `stage` in its event, with a fixed name for each (`contract`, `stack_files`, `setup`, `setup_check`).
- `gate.py`'s module docstring describes the staged gate.
- The design document's sentence that the ship session gets `$stack_guide` is dropped: ship needs the allowlist, not the
  guide.

## H5. A tool directory the factory owns

`stack.toml` gains an optional `[toolbox]`:

```toml
[toolbox]
install = "uv venv {dir} --python 3.13 && uv pip install --python {dir}/bin/python -r {stack}/tools.txt"
check = "{dir}/bin/ruff --version && {dir}/bin/mypy --version"   # exits 0 when the toolbox is usable
bin = "bin"                                                      # directory inside {dir} put on PATH for the stages
```

- `factory stacks install <name>` runs `install` on the host (network on), into `<state_dir>/toolbox/<name>-<digest>`,
  where the digest covers the `[toolbox]` table and the files it names; a changed toolbox definition is a new
  directory. `factory stacks check <name>` runs the fixture and the seeded defects through the real gate code.
- A run whose stack has a toolbox requires it to be installed (`check` exits 0) before any session is paid for, binds
  it read-only into the command sandbox and the session sandbox, and puts its `bin` first on `PATH` for stage commands
  and for sessions. Stage commands call the tools by bare name.
- The linters, the type checker and the architecture checker of a stack come from the toolbox. The test runner comes
  from the project's own environment.

As built (2026-12-05, H5). Where the build departs from the text above:

- The toolbox is installed into `<toolbox_dir>/<name>-<first 16 hex digits of the digest>`, and `toolbox_dir` is a configuration key
  (default `~/.local/state/software-factory/toolbox`, protected from bench variants like `stacks_dir`), not `<state_dir>/toolbox`: `[sandbox]
  state_dir` is the parent of the builds' own directories, one per slug, wiped per run, and a build named `toolbox` would have shared the
  directory. The digest covers the table and every file the `install` command names as `{stack}/<path>`, a directory recursively (path,
  executable bit, bytes); `{stack}` may only be the prefix of such a path and may not appear in `check`, which also runs in the sandbox.
- `install` builds in a temporary sibling directory and renames it into place only after `check` passed there, and runs `check` once more at
  the final path (a toolbox that remembers its install path is refused); an existing directory whose `check` passes is left alone, `--force`
  moves it aside and puts it back when the new one fails. The directory must be private to the user (no group or other write); a run and the
  install both refuse it otherwise. `factory stacks list` is the third command.
- The run's check of the toolbox is the first thing that runs where the tools probe does: `check` must exit 0 inside the command sandbox, in a
  throwaway view, with the stage environment, so a toolbox the sandbox cannot use (an interpreter under the home that `home_readable` does not
  list) stops the run before a session is paid for. The setup and the orchestrator's git get no toolbox; every stage, the red check's test
  stage and every session do. With the sandbox off the PATH prefix is still put on them (`path_first` of `gate.run_cmd`, `claude_runner`).
- `factory stacks check` replaces `stacks/check_stack.py` and differs from it in what a defect is judged by: each defect tree has its own
  export and setup (the script set up once on the fixture and copied the overlay into each stage's view, so a defect could not change a
  manifest), the marker scan reads the lines the defect adds to the fixture commit (git's blobs, not `difflib`), and a defect with `forbidden:`
  has its stages run on a tree the real gate would stop at `stack_files`. It does not report the peak memory of a stage's process tree.
- The python toolbox's interpreter is a managed CPython 3.13 (`~/.local/share/uv/python`, listed in `home_readable`), a virtual environment built
  with `uv venv --relocatable` from hashed requirements (`tools.txt`); mypy is given the project's `.venv/bin/python` with `--python-executable`
  and reads the installed dependencies from it. The judges are the versions the fixture's lock resolved, so what they say did not move
  (verified by `factory stacks check python`). The fixture no longer lists ruff, mypy or import-linter as development dependencies. The go
  toolbox is the golangci-lint release tarball pinned by sha256; `go` stays a host tool.

## H6. The red check: cases found while building it

- A stack may name `neutral_paths` (one regex): dependency manifests and lock files (`pyproject.toml`, `uv.lock`,
  `go.mod`, `go.sum`, Gradle build and settings scripts, version catalogs). A neutral path is neither a test nor
  implementation: an attempt that changes tests and neutral paths only is `tests_only`, and an attempt that changes
  neutral paths only is `no_change`. When the check does run, the tests-only tree takes the neutral paths from the
  attempt's tree as well, so a test that needs a dependency the attempt added can start.
- The Go stack's `test_paths` includes `testdata/` directories, so fixtures travel with the tests that read them.
- An issue whose frontmatter lists `covers:` (it claims acceptance criteria) must be `feature` or `fix`: the issues
  node refuses `refactor` or `chore` on it, like any other frontmatter error. Otherwise the session that writes the
  issues could exempt behaviour from the check.
- The one extra attempt that `per_issue_holdout` grants is told only which hidden scenario ids fail; it is exempt from
  the red check (outcome `exempt`, with `"why": "hidden_hint"` in the event), because a code-only fix is the honest
  answer to a hint that names no behaviour.
- Known and accepted, stated in the README: a test that asserts almost nothing passes the red check (the coverage
  floor and the review's test-quality checks are the layers for that); a tests-only tree whose setup fails counts as
  red and is recorded as `no_count`, so `factory stats` and the report show how often that happened.
