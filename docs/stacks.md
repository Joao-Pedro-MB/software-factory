# Stacks and staged gates

How a stack is described on disk and what the gate does with it.

By default the gate is one command, the contract's `test_cmd`, and whatever static checks it runs are the ones the scaffold
agent chained in with `&&`. A **stack** moves the definition of the gate into this repository: for a language the factory
supports, the commands, their configuration and their thresholds are the factory's, and the agent that is judged makes the
project conform. `[quality] stacks = []` switches all of this off: every build, contract, prompt and
tool list is exactly what it was. The shipped `config.toml` lists the three stacks (`stacks = ["python", "go", "kotlin"]`; a build has one, chosen by `--stack` or by the decide session), so a build **without a stack** is a build whose operator (or a test) set `stacks = []`, and `require_stack` is still false. The design is `docs/superpowers/plans/2026-12-05-stacks-and-staged-gates.md`; this describes its first two
slices (loading, the staged gate, the plumbing; the red check and issue `kind`), and the hardening after their review (`docs/superpowers/plans/2026-12-05-stacks-hardening.md`: the added-lines scan, the check after the setup, forged counts, the red check's corner cases), and the second hardening (`docs/superpowers/plans/2026-12-05-stacks-hardening-2.md`: a stage's `refuse`, the factory's own
checker programs in the toolbox, links in the tree, the red check when its tree cannot be set up, the positional scan of added lines). `stacks/python`, `stacks/go` and `stacks/kotlin` ship; the tests also make synthetic ones.

## A stack on disk

`stacks/<name>/` (the directory is `stacks_dir` in `config.toml`, relative to this repository, like `bench_dir`; a bench variant may
not set it):

    stack.toml   the definition
    guide.md     text for the scaffold and implement sessions: layout, commands, what is pinned (optional)
    files/       copied into the build at the same relative path and pinned byte for byte (optional)

```toml
name = "python"                                      # the directory's name
setup_cmd = "uv sync --locked --all-groups"          # optional: the contract's setup_cmd must be exactly this
setup_outputs = [".venv/"]                           # optional: what the setup may add besides the tree (directory prefixes: relative, end with "/")
gitignore = ["/.coverage", "/.mypy_cache/"]          # optional: ignore lines for what the stack's tools write in the workspace; added to the build's .gitignore
forbidden_paths = '(^|/)(setup\.cfg|tox\.ini)$'       # optional regex over the tree's paths: a path it matches is a red gate (the stack's own files excepted)
test_paths = '(^|/)tests/'                           # optional regex: which paths are tests (for the red check: see below)
neutral_paths = '^(pyproject\.toml|uv\.lock)$'       # optional regex: manifests and lock files, neither a test nor implementation for the red check
skip_markers = '@pytest\.mark\.(skip|xfail)'         # optional regex over added lines: red when it matches
test_markers = '\bpytest_|\bsys\.exit\b'             # optional regex over the added lines of test files only (`test_paths`; without it the paths of a test, `gitops.TEST_PATH`): reported as skip markers
suppress_markers = '#\s*noqa|#\s*type:\s*ignore'     # optional regex over added lines: red when it matches
bash_allow = ["Bash(uv *)", "Bash(.venv/bin/*)"]     # optional: extra allowlist entries for the scaffold, implement and ship sessions
tools = ["uv", "python3"]                            # optional: binaries that must be on PATH for a build of this stack to start

[env]                                                # optional: variables the factory sets for the stage commands, the test-first check, the mutation runs, the hidden scenarios and the sessions (never the setup)
GOFLAGS = "-mod=vendor"

[run]                                                # optional: how the program is run (the contract's run_cmd), see "The run command"
prepare = "factory-go-run --build"                   # run once before the hidden scenarios, in a copy of the set-up export (the scenarios each start from that copy)
example = "factory-go-run <name>"                    # the run_cmd the scaffold block shows
refuse = [ { pattern = '\bgo\s+run\b', message = "go run hides the program's status; write factory-go-run <name>" } ]   # a run_cmd that matches is a red contract

[mutation]                                           # optional: the stack has the mutation check, see "The mutation check"
paths = '^internal/(?:domain|app)/.*(?<!_test)\.go$'  # regex over the tree's paths: the files that may be changed
language = "go"                                      # python | go | kotlin: which scanner finds the places to change
cmd = "go test -failfast -count=1 ./..."             # the tests, run on each change
invalid = '\[(?:build|setup) failed\]'               # optional regex over the output: the change did not compile, it is not counted
max = 12                                             # changes counted per gate run (1 to 40)
min = 60.0                                           # percent of the counted changes the tests must notice
budget_s = 240                                       # optional: seconds the changed runs may take (the run on the code as it is does not count); 0 or absent: no limit
least = 5                                            # optional (4 to max; default 5): changes counted before the budget may end the check, so that it never passes unjudged
tool = "...{files}..."                              # optional: the stack's own mutation tool, see "The mutation check" (with tool_pattern, tool_survivor, tool_timeout_s)
cache_env = "GOCACHE"                                # optional: a build cache the check shares between the runs of the changes (Go): see "The mutation check"

[toolbox]                                            # optional: the judges the factory installs itself (see "The toolbox"); all three keys are required
install = "sh {stack}/install.sh {dir} {stack}/tools.txt {stack}/bin"   # run on the host with the network on, by `factory stacks install`; a directory it names (`{stack}/bin`: the stack's own checker programs) is part of the digest
check = "{dir}/bin/ruff --version"                   # must exit 0 for the toolbox to be used, on the host after the install and in the sandbox before a run
bin = "bin"                                          # the directory of the toolbox that goes first on PATH

[[stage]]
name = "format"                                      # [a-z][a-z0-9_-]*, unique
cmd = ".venv/bin/ruff format --check ."

[[stage]]
name = "test"                                        # exactly one stage is named "test", and only it has a count
cmd = ".venv/bin/python -m pytest -q --cov --cov-branch --cov-report=term"
count = { pattern = '^(?:=+ )?(?:\d+ \w+, )*(\d+) passed', mode = "one" }   # one capture group; "sum" adds the groups, "lines" counts the matches, "one" wants exactly one match
metrics = [ { name = "coverage", pattern = '^TOTAL.*?(\d+(?:\.\d+)?)%\s*$', min = 80.0, unit = "%" } ]   # any stage may have metrics
refuse = [ { pattern = '^(?:=+ )?(?:\d+ \w+, )*\d+ (?:skipped|xfailed)\b', message = "a skipped or xfailed test" } ]   # any stage may refuse output, see below
```

`refuse` is for an outcome the runner may report as a success and the stack does not accept, whatever source produced it (a skip, an expected failure, a
deselection, a warning): after a stage exits 0, every pattern is searched in its output one line at a time, and a match makes the stage red, `stage <name>
printed an outcome the stack refuses: <message>`, with the first three matching lines (cleaned with `safefs.text`). A pattern may have any number of groups;
a stage has at most 20. The snapshot in a run's state carries it, and a snapshot from before it loads without.

A stack that does not validate stops the run before anything is spent (`factory new`, `resume` and `approve` load every stack
`[quality] stacks` allows): unknown keys, a name that is not the directory's, duplicate or malformed stage or metric names, no
`test` stage or one without a count, a count on another stage, a regex that does not compile or does not have exactly one capture
group, a `mode` that is not `sum`, `lines` or `one`, a `setup_outputs` entry that is empty, absolute, has a `..` or does not end with `/` or is a prefix of a stack file's path, a `bash_allow` entry that is not a `Bash(...)` pattern, a stack file that is not a regular
file, is `.factory/contract.json`, lies below `.git`, or is a path a build may not commit (`.claude/`, `CLAUDE.md`, bytecode ...), and a
`[toolbox]` that lacks one of `install`, `check`, `bin` or has another key, a `bin` that is absolute, has a `..` or a `:`, a `{stack}` in `check` or
not followed by a path (`{stack}/install.sh`), or a path after `{stack}` that does not exist in the stack's directory.
A `refuse` that is not a list of tables with a `pattern` (a regular expression) and a one-line `message`, or that has more than 20 entries, is refused at load as well.
`unit` is one small extension of the design: text printed after a metric's value and minimum (`coverage 71.4% is below the
required 80%`).

## What the gate does with one

The contract names the stack and repeats the stack's commands, so that everything that reads the contract (the stop hook, the
holdout runner, the prompts) keeps working and cannot drift from the gate:

```json
{ "stack": "python", "test_cmd": "<the command of the stack's test stage>", "setup_cmd": "<the stack's setup_cmd>", "run_cmd": "...", "install_cmd": "..." }
```

`stack` must be in `[quality] stacks` and be the stack the run has; `test_cmd` and `setup_cmd` must be exactly the stack's
(`setup_cmd` absent when the stack has none), and `test_count_regex` is refused. Any of these is a red gate, `bad contract: ...`,
whose reason prints the expected value. `contract_of` itself only checks that `stack` is a name; the rest is
`gate.stack_contract_problem` and `nodes.contract_stack`, which are given the stack. A red gate of a stack's build that stopped before any stage
ran still says where: the `gate` event's `stage` is `contract`, `stack_files`, `setup` or `setup_check` (and `red_check`, `frozen_tests` and `mutation`, below). A contract whose `run_cmd` matches a pattern of the stack's `[run] refuse`
is one of the `contract` reds (see "The run command"). After the tree check, the
contract check and the stack check, the gate, in order:

1. **Stack files.** Each file must be in the tree with the git blob id the run was pinned to (`state["stack_files"]`, path to id) and the
   mode (regular, executable or not) of its pinned copy (in `state["stack_def"]`, below), so editing the factory's repository in the
   middle of a run does not turn a running build red. Red: `stack file <path> was changed or removed (it is the
   factory's: restore it with `git show HEAD:<path>`)`. The tree must also hold no path the stack's `forbidden_paths` matches (`<path> is not allowed in a
   <stack> build (it would override the factory's configuration)`, at most 10 named; the stack's own files, which sit where the stack puts them, are
   exempt, and a test (`test_the_forbidden_paths_leave_the_stacks_own_files_alone`) requires the pattern not to match them anyway: the shipped stacks name their own files only below a directory, or except the exact root file in a negative look-ahead (kotlin)):
   a tool finds a nested `ruff.toml` or a `.pth` file by itself. For a build with a stack the tree also holds no symbolic link, no gitlink (a link is how a Markdown
   file, which no scan reads, or a path the setup writes becomes code a stage runs: `<path>: a <stack> build may not contain links`) and no tracked path under one of the
   stack's `setup_outputs` (`<path> is under <prefix>, which the setup fills`: the setup would rewrite it; `gate.stack_tree_problem`, over the tree's entries). A build without a
   stack is unchanged, and its marker scan does not follow a link. This runs before the setup: nothing is installed for a tree that is red anyway.
2. **Setup**, as before, except that a stack's `setup_cmd` that fails is **run once more** before it is judged (it is the one step of a gate that has the network, and a dropped connection would charge an attempt to a session that did nothing wrong; nothing reads the text of an error): a failure that repeats is the build's red, charged as before, with the reason `setup failed twice`; the `gate` event of a retried setup has `setup_retried: true` and `setup_first_seconds`; the red check's and the frozen check's setups and `stacks check` do the same (it prints `setup retried`), and a build without a stack is unchanged. Then, for a stack with a `setup_cmd`, **the check after the setup** (`export.verify_setup`): the export must hold the tree
   and nothing but what is under the stack's `setup_outputs` (`.venv/`, `vendor/`). Each file of the tree must have the blob id git gave it, its size and
   its executable bit; a link has the same text; a directory is still a directory; nothing else was created. Paths under an output are not looked into
   and nothing is followed (a link is read as a link). Red, with the stage `setup_check`: `setup changed <path>` or `setup created <path> outside the
   stack's setup outputs`, at most 10 named. A setup that rewrites a pinned file or edits a source file would otherwise change what the stages judge
   without the contract, the stack files or the tree showing it. With the sandbox on the outcome is recorded in the marker beside the cached export
   (outside what a setup can write), so a reused export is not walked again; with it off every gate builds and verifies its own export. A stack with
   no `setup_cmd` is not verified (nothing ran). Then **stages**, in the stack's order. Each one runs as the test command does (`gate.run_cmd`, labelled
   `stage <name>`): offline, an empty home, the test timeout, in its own throwaway view of the export, so nothing a stage writes is
   there for the next (that last part needs the sandbox: see below). The first stage that exits non-zero ends the gate:
   `stage <name> failed (exit N)` with the last 3000 characters of its output.
3. **Count**, from the test stage's output by the stack's rule: a count was found, more than zero, not below the last committed count. The rule's
   `mode` is `sum` (add the capture groups of every match), `lines` (count the matches) or `one` (the pattern must match exactly once, and its group is
   the count: a second match, which something the tests print could be, is red with `the test count was printed N times: the stage must print it exactly once`).
4. **Metrics.** Each metric must be printed by its stage exactly once and not be below its minimum (printed twice: red, `metric <name> was printed N times: ...`). `[quality.min]` in
   `config.toml` replaces a stack's minimum by metric name (`coverage = 70`); a name no stack metric has is ignored.
5. **Markers.** Added lines are scanned (Markdown files exempt, and the stack's own files too: they are pinned) with the built-in
   skip/xfail pattern and the stack's `skip_markers` (`new skip/xfail markers added:`), and with its `suppress_markers`
   (`new suppression markers added ...`), each listing up to 10 `file: line` hits (every added skip line is one: none is excused). `skip_markers` apply to every added line; `test_markers` (reported under the
   same heading) only to the added lines of a file that is a test by the stack's `test_paths` (without it `gitops.TEST_PATH`): words that are honest in the
   composition root or an adapter (`sys.exit(main())`, `atexit`, `os.exec*`, `syscall.Kill`, `os.NewFile`, `exitProcess(0)`) are refused in a test only, where they change what the runner reports. For a build with a stack each added line is first NFKC-normalised (Python
   folds identifiers that way, so `@pytest.mark.ｓkip` with a fullwidth letter is a skip); `factory new` without a stack reads them as written.
   Where a stage's output holds a line its `refuse` patterns name, that stage is red before the count is read.

**What an added line is.** `gitops.added_between` reads each changed file as git's two blobs, the baseline's and the new tree's (raw `diff-tree -r -z`
records: a path is never quoted, a name with a newline or a quote is its own bytes), and takes the added lines from git's own diff of the two blob ids
(`git diff -U0` with textconv, external diff, color and rename detection off, a fixed algorithm and a fixed context), consuming each hunk by the counts of its
header, so a line that looks like a header or a file name has no meaning. An added line is a line a hunk adds, **by position**: a marker moved from one test to
another is an added line again, and a second copy of one is too. Each line is decoded with replacement (invalid UTF-8 never hides an ASCII marker), split once more at a
lone CR (a file with CR line endings is read line by line, as Python reads it), and a CRLF file keeps the CR out of the line; a form feed, a NUL or U+2028 does not end a
line, so none can split a marker away. An added file has all its lines added, a deleted file, a mode change and a submodule none. For a build **with a stack** a binary
file is read as text like any other, and a blob over 32 MB is not skipped silently: it comes back as one unscanned pseudo-line, and the gate is red naming the file. A build
**without a stack** reads what it read at `a086af8`, which is not what the stack builds read: the lines of git's own text of the diff, cut by `str.splitlines()` (a form feed,
U+0085 and U+2028 end a line there, as before, and a line keeps the lone CR the old reader kept), a blob up to the tree check's 100 MiB (which no committed tree exceeds) scanned
rather than skipped, so a marker in an added text file of 40 MB is refused as it was, and a reason text that is printed as the line was written (not cleaned by `safefs.text`).
`tests/test_factory.py` runs the old algorithm, copied from `a086af8`, against the new one over generated repositories for every input the old parser read correctly. The
scan's diff is pinned with `diff.interHunkContext=0` as well as `-U0`, so a repository that sets it in its own configuration does not join two hunks into one. A source file that declares a coding cookie
other than UTF-8 on its first two lines is a suppression marker in the python stack (`# -*- coding: utf-7 -*-` can hide a `# noqa` from a scan that reads bytes as UTF-8).
Reason text that is built from a scanned line goes through `safefs.text`.

**What the count and metric rules do not stop.** The count is read from what the build prints, and the build is the thing being judged: a
`count` that anything the tests print can match is forgeable, so the stacks match what only the runner prints, and the rule `one` makes
a second line that looks like it red. The test stage runs the build's own code, and that code can change what the runner reports, so no single check closes it; the stacks
layer three cheap ones: the **sources** may not contain the mechanisms (`skip_markers`: skips, hooks, exits, the framing byte of `go test -json`, ...), the **report** may not contain an
outcome but a pass (`refuse`: the python stack refuses a summary that says `skipped`, `xfailed`, `xpassed`, `deselected` or `warnings`), and a **program of the factory's** judges what the
runner printed as data. The python stack's test stage is the toolbox program `factory-py-test`: it runs the project's own `.venv/bin/python -P -m pytest` (`-P`: the project root is not on `sys.path`, so a file there cannot shadow a module pytest imports) with no `PYTEST_ADDOPTS`, `PYTEST_PLUGINS` or `PYTHONPATH`, no plugin loading itself (`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`), pytest-cov and **the factory's guard** (`factory_pytest_guard.py`, beside it) named with `-p`. The guard, at the end of collection and again at the end of the session, asks pluggy which plugins implement which hooks: a plugin whose hook function does not come from pytest, pytest-cov, pluggy or the guard (a `def`, an assignment, `from x import f as pytest_pyfunc_call`, a name built at run time), and a module of the runner's (`_pytest`, `pytest_cov`, `coverage`, `pluggy`, `iniconfig`...) loaded from outside `site-packages`, fail the session; the program also refuses a run that left no verdict from the guard (a conftest that prints a summary and ends the process with `getattr(os, "_" + "exit")(0)`), and the stage's `refuse` list refuses a `failed` or `error` summary that came with exit 0 and any `FACTORY-GUARD:` line. `pytest.ini` makes a warning an error, and
`ruff.toml` turns off ruff's own skipping (`.gitignore`, `.ignore`, the default `exclude`), so a tracked ignore file or a package named `dist` hides nothing. The go stack's test stage is
the toolbox program `factory-go-test`: it runs `go test -json -coverpkg=./...`, reads the events as JSON, and is red unless `go test` exited 0, no event is a `fail`, none is a `skip`, every test
that started finished, every package with test files passed, every `func Test...` and `func Fuzz...` its `_test.go` files declare passed and **no event names a test no file declares**; its count,
`FACTORY-TESTS passed=<n> failed=0 skipped=0` (`mode = "one"`), is the number of declared top-level tests that passed. What stays possible, and is accepted: for Python code that forges the runner's inputs from inside the test process in a way no rule names (a hook registered after the guard looked, results or coverage data written through an
import under a computed name, a forged verdict file: the file lies outside the project, but the test process runs as the same user); for Go a test that builds the framing byte from computed values (`string(rune(22))`), forges pass events
for tests that ARE declared and ends the test binary with status 0 by a route none of the refused ones covers (`os.Exit` outside `cmd/`, `syscall`, `unsafe`, `x/sys` and cgo are refused by the pinned linter and its depguard rules; `//go:linkname`, `TestMain`
(every spelling: the marker `\bTestMain\b`, and the test stage, which reads the code of every `.go` file with comments and literals removed and refuses a declaration; **the linter does not refuse it**), `runtime/coverage`, `GOCOVERDIR` and the coverage profile by the marker scan). A commented-out mention of a marker (`# pytest.skip was removed`) is refused: rewrite the comment. The count is a floor against dropped tests, not a proof
that tests ran. The review and the red check are the other layers.

**Accepted, and said here.** (1) A test that asserts almost nothing passes every layer but the review. (2) The one extra attempt that `per_issue_holdout` grants after a hidden-scenario hint is
exempt from the red check. (3) A reviewer can file a behaviour change as a refactoring: nothing mechanical checks "behaviour unchanged" beyond the existing tests staying green and the count not
dropping. (4) With the sandbox off, a process the setup leaves running outlives the check that follows the setup (the sandbox's private process space is what ends it).

`GateResult` gains `stage` (the stage that decided a red result), `stages` (`(name, ok, seconds)` of each stage that ran) and `metrics`
(name to value). A failure signature includes the stage, so "lint red" then "test red" are different failures to the stall and
oscillation checks. The `gate` event carries `stage` and one `metric_<name>` per metric when a stack's stages ran (and, when the mutation check ran, `mutation_counted`, `mutation_noticed`, `mutation_invalid`, `mutation_seconds`, `mutation_sites`, `mutation_cap`, `mutation_needed`, `mutation_budget_hit` and `mutation_judged`). A green commit stores
the metrics in `state["quality"]` (name to value), and `docs/FACTORY-REPORT.md` gets a "Quality gates" section (the stack, its stages,
each committed metric with the minimum in force) for a build with a stack, and none for any other. `factory stats` is unchanged: its
columns are a documented, fixed set, and a stack's metrics are not the same across stacks.

**Stage isolation needs the sandbox.** With `[sandbox] mode = "bwrap"` every stage has its own overlay of the export. With the
sandbox off a stage runs in the export itself, and a file an earlier stage wrote is there for the next (the export is deleted after
the gate). A stack should not rely on either.

## The toolbox: judges the build cannot replace

A stage that runs `.venv/bin/ruff` runs a program that was installed from a manifest the agent wrote: the agent can replace the judge
(a development dependency named `ruff` that is a path dependency on a script of the project is enough). A stack can therefore have a
`[toolbox]`: the factory installs the judges itself, once, outside any build, and every stage and session finds them first on PATH,
read-only. The table has three keys, all required when it is there. `install` and `check` are shell commands; `{dir}` is the toolbox
directory and `{stack}` the stack's directory (`stacks/<name>`), each replaced by a shell-quoted absolute path; any other brace stays
as written, and the loader never rewrites a stage command (stages call the tools by bare name). `check` has no `{stack}`: it also runs in
the sandbox, where the stack's directory is not. `bin` is the directory of the toolbox that goes first on PATH.

The toolbox's **digest** is the SHA-256 of the table and of every file the `install` command names as `{stack}/<path>` (the command is
parsed; a file's path, executable bit and bytes are hashed, a directory is every file under it, a name that does not exist, a link or a
file that is not regular is a load error; at most 100 files, each at most 256 KB). The stack's snapshot in a run's state carries the table and the digest; a
snapshot from before this existed loads with no toolbox. The toolbox lives in `<toolbox_dir>/<stack>-<first 16 hex digits of the digest>`: a
changed definition is a new directory and the old one stays where it is. `toolbox_dir` in `config.toml` (default
`~/.local/state/software-factory/toolbox`) is the factory's own directory, shared by every run of this checkout, outside `[sandbox] state_dir`
(whose subdirectories are the builds', one per slug, and are wiped per run); a bench variant may not set it, as it may not set `stacks_dir`.
It must be a private directory of this user (not a link, not another user's, not writable by group or others): the install and every run
look at it that way, and refuse it otherwise.

    bin/factory stacks install <name> [--force]   install the toolbox of a stack, with the network on
    bin/factory stacks list                       every stack of stacks_dir: allowed by [quality] stacks?, its tools, toolbox installed?
    bin/factory stacks check <name> [--only PREFIX] [--workdir DIR]   the stack's fixture and seeded defects through the real gate (below)
    bin/factory stacks prove-session <name> [--node review|ship] [--mode natural|exact|real] [--keep FILE]   one real, small session (the smallest model, a few cents) under the policy of that node
                                                  against a set-up copy of the fixture: it runs the stack's test command and its run command (the review through the subagent it dispatches) and says what happened to each

`install` runs the stack's `install` command on the host (the operator's environment, with secrets scrubbed, a 30 minute limit,
`toolbox_install_timeout_s`), in a temporary directory beside the final one, then runs `check` there, renames it into place and runs `check`
again at the final path: a half-installed toolbox never has the final name, and one that does not survive the rename (it remembers where it was
installed) is refused with that reason. An existing directory whose `check` passes is left alone (`already installed: ...`); `--force` installs again,
moving the old directory aside and putting it back if the new one does not pass. Nothing installs a toolbox implicitly: **a run never downloads a
judge.** To remove one, delete its directory. Two installs of the same stack at once end with one directory: the one that loses the rename finds the other's, checks it as an installed toolbox is
checked, and reports `already installed: ... (another install finished first)`; a directory that does not pass is a failure with the `--force` hint, never a traceback. A
toolbox directory without its `bin/` (an install that died, a directory made by hand) is reported by the same probe as the other problems of a toolbox, with the install command, and no
longer as an exception out of the sandbox wrapper.

In a run: where the tools probe runs (`--stack` at intake, at every resume, and for each allowed stack when `decide` is about to offer them: `nodes.offers`), before any session is paid for, the toolbox
must exist and its `check` must exit 0 **inside the command sandbox**, in a throwaway view, with the stage environment. Otherwise the run stops
(`FAILED`, no retry spent) with a message that gives the command: `bin/factory stacks install <name>` (or `... --force` when the toolbox is there
and its check fails), and for a check that fails in the sandbox a pointer to `[sandbox] home_readable` (the interpreter of the python toolbox is a
managed one under `~/.local/share/uv/python`). The directory is bound read-only into the command, the session and the setup sandboxes (it is added to the policy's
`home_readable`, which also keeps its `bin` on PATH under the home), and its `bin` is the first entry of PATH for every stage command, the red check's
test stage, the setup and every session, so the agent can run the same linters by bare name and a setup can call a build tool the toolbox holds; the orchestrator's own git does not get it.
The setup still runs code the agent controls, with the network on: what it can reach is the toolbox read-only, as a stage can, and what it writes outside
the export is gone with its home. A bare name is looked up in PATH order and the sandbox drops the entries of PATH that are relative or under
the home, so nothing in the project (`./ruff`, `bin/ruff`, `.venv/bin/ruff`) can come before it; no stage command of `stacks/python` or `stacks/go` calls a
judge through a path of the project. With `mode = "off"` the same PATH prefix is put on the stage commands, the red check and the session environment, and
nothing is contained, as with everything else then.

**What the toolbox closes, and what it does not.** It closes the replacement of the linters, the type checker and the architecture checker by a
program the build installs or ships; the python stack's `lint/fake-ruff` defect is that attack, and the go stack's `lint/fake-golangci-lint` keeps
the toolbox ahead of every project path. It does not move the test runner: pytest, pytest-cov and `go test` must import or build the project, so
they run from the project's own environment and toolchain, and the count and the coverage stay numbers printed by a process the build controls (a build
can print them; see "What the count and metric rules do not stop"). mypy still asks the project's `.venv/bin/python` where the installed dependencies are
(`--python-executable`), which runs that interpreter once, with the project's own site-packages (`.pth` files and `sitecustomize` are forbidden paths, but a
dependency's code is the project's). The toolbox's packages are pinned by hash and fetched by an operator command, not by a build, which also means the
judges do not move under a running build.

**The stack's own programs.** A judge of the factory's own is a stack directory, not a download: `stacks/python/bin/factory-py-arch` and `stacks/go/bin/factory-go-test` are `#!/usr/bin/env python3` scripts, standard
library only, that `install.sh` copies into the toolbox's `bin` (the install command names `{stack}/bin`, so the digest covers the directory and a changed program is a new toolbox directory), and the sandbox runs with the
`python3` it shows (`tools` lists it). `factory-py-arch` is the first command of the python `arch` stage: no `*.py` outside `src/app/` and `tests/`, nothing but `app` under `src/`, no file of a kind no judge reads anywhere in the tree (a compiled module `*.so`/`*.pyd`/`*.pyc`
or one named for any interpreter's tag, a stub `*.pyi` that mypy would read in the place of the module beside it, `*.pth`, `*.egg`, `*.whl`), no `[build-system]` in `pyproject.toml`
(the project is `virtual`), and every package of `uv.lock` from `https://pypi.org/simple` except the project itself, so a path, git or other-index dependency, whatever it is called, is refused before the setup could
have run its build backend in a later build; names are compared as PEP 503 normalises them (`events_app` in `pyproject.toml` is `events-app` in `uv.lock`). `factory-py-test` is the python `test` stage (above). `factory-go-test` is the go `test` stage (above);
`factory-go-arch` is the first command of the go `arch` stage: the layers and where Go may be, no nested module or workspace, **no Go file under `testdata/` or a directory whose name starts with `_` or `.`** (`./...` does not enter them, so vet, lint, depguard and the coverage never saw what they
held, and a package could still import it by its path), and every package of the module that `go list -deps -test ./...` says is compiled into the build must be one `go list ./...` names. All of them are judges, and `tests/test_factory.py` tests them like `gate.py` (`PyArchProgram`, `PyTestProgram`, `GoTestProgram`, `GoArchProgram`).

**The Kotlin stack.** Everything a Kotlin build is judged by is the toolbox's or a pinned stack file; the project holds declarations and sources. `bin/factory stacks install kotlin` puts into the toolbox
(`stacks/kotlin/install.sh`; needs `java` 17 or later, `curl` and `unzip` on the host, and the network) the Gradle 9.9.3 distribution (`bin/gradle`), `ktlint` 1.8.0 and `detekt-cli` 2.0.0-alpha.7, each pinned by sha256 in `tools.txt` and
checked before it is used, and Gradle's **read-only dependency cache** (`gradle-ro-cache/modules-2`, handed to every Gradle command as `GRADLE_RO_DEP_CACHE`): the install resolves, compiles and tests two small seed projects
(`seed/full`, which holds every library the stack lists, and `seed/minimal`, the fixture's own dependencies) with the factory's init script and keeps what that downloaded: the Kotlin plugins and compiler, JUnit 5, Kotest's property
module, JaCoCo, SQLite and PostgreSQL drivers, coroutines, serialization, datetime, HikariCP, commons-csv, slf4j and logback (`guide.md` lists the versions). The seed and the init script are named on the `install` command, so the
digest of the toolbox covers them; there is **no Gradle wrapper** (`gradlew`, `gradle/wrapper/` are forbidden paths: an unpinned judge someone might run). Every stage is `sh gradle/gate.sh <stage>`, a pinned stack file, which puts the
Gradle user home inside the project (`.gradle-home/`), runs offline (the setup excepted) and passes `gradle/factory.init.gradle` to every Gradle command. The init script replaces the repositories (Maven Central, and the plugin portal for
plugins; a `repositories {}` block, `includeBuild` and a second module are refused), makes every Kotlin warning an error (`-Wextra`; `-nowarn` and warning-level arguments are refused), and hardens every `Test` task (enabled, JUnit Platform, no tag
filter or include/exclude, failures not ignored, no test output on the console, never up to date, a run that discovers nothing fails) with JaCoCo over the main classes (the composition root's class aside).

**Build files are declarations only, and are checked before Gradle starts.** A Gradle Kotlin script is code that runs in the judge's JVM, so the stack does not try to recognise bad code: `gradle/check_build.py` (a pinned stack file, run with
`python3 -I`, hence `python3` in the stack's `tools`) accepts a short list of line forms and nothing else, and runs first in `setup` and in every stage that starts Gradle. `build.gradle.kts` may hold `plugins { }` with the pinned `kotlin("jvm")` (and
`plugin.serialization`) and `application`, `dependencies { }` with `implementation`/`api`/`runtimeOnly`/`testImplementation`/`testRuntimeOnly` of a literal `"group:artifact:version"`, `platform(...)`, `kotlin("test")` or a version-catalog entry,
`kotlin { jvmToolchain(N) }`, `application { mainClass.set("app.MainKt") }`, `tasks.test { useJUnitPlatform() }` and `group`/`version`; `settings.gradle.kts` is `rootProject.name = "app"`; `gradle.properties` holds `kotlin.code.style=official` only;
`gradle/libs.versions.toml` holds plain `[versions]`, `[libraries]` and `[bundles]`; `gradle/` holds nothing else. A line is one of those forms exactly: printable ASCII only, no `$`, backtick, backslash, `;` or `/* */` (a comment included), no
range, `+` or `latest.release` as a version; any other line is a red stage that names the file and the line (`build.gradle.kts may only declare plugins, dependencies, the toolchain and the main class`). `forbidden_paths` also refuses
other `.editorconfig`, `detekt*.yml` and `ktlint*` files, `*baseline*.xml`, `*.gradle` scripts (Groovy takes precedence over `build.gradle.kts`), `init.gradle.kts`, `init.d/`, `buildSrc/`, `build-logic/`, `.mvn/` and `local.properties`.
`format` is ktlint (the factory's `.editorconfig`, `ktlint_official`), `lint` is detekt with type resolution (the compile classpath comes from Gradle) and the factory's `detekt.yml`, `compile` is `compileKotlin compileTestKotlin` with warnings as
errors, `arch` checks the layout (`app/domain`, `app/application`, `app/adapters`, the composition root `Main.kt` of at most 40 lines, no other source set or Gradle module), each file's package, and the imports of each layer with detekt's
`ForbiddenImport` (plus a scan of fully qualified names), and `test` reads the counts after Gradle has exited, from the JUnit XML files and the JaCoCo CSV Gradle wrote, and prints `FACTORY-TESTS passed=<n> failed=0 skipped=0` and
`FACTORY-COVERAGE line=<pct>` once each (a build or a test that prints a line starting with `FACTORY-` is red; the count is `one` and the stage `refuse`s a count line that says a test failed or was skipped, as the go stack's does).

**The Kotlin stack with Postgres.** `stack.toml` says `services = ["postgres"]` and `guide-postgres.md` is the section a build whose contract names `"services": ["postgres"]` is given after `guide.md` (see [Services](services.md)). The JVM reaches the server through
**pgjdbc with junixsocket as its socket factory**: `JDBC_DATABASE_URL` (set by the orchestrator, never by the stack) names the factory class and the socket, so no code imports junixsocket. A build declares `implementation("org.postgresql:postgresql:42.7.15")`,
`runtimeOnly("com.kohlschutter.junixsocket:junixsocket-common:2.11.1")` and `runtimeOnly("com.kohlschutter.junixsocket:junixsocket-native-common:2.11.1")` (both junixsocket jars are needed; `runtimeOnly` reaches the test classpath too); `check_build.py` accepts those
lines as they are, and the toolbox's read-only cache holds them (they are in `seed/full` and `seed/minimal`, so the toolbox's digest changed: run `bin/factory stacks install kotlin`; the old directory stays), so `setup` downloads nothing. The native library
extracts into the sandbox's private `/tmp`, which is not `noexec`, and works in Gradle's test worker with no JVM switch (measured: the fixture's Postgres tests pass under the real gate). **`TZ` only with the service:** pgjdbc sends the JVM's default zone as the session's `TimeZone`, which beats the server's own deliberately awkward setting, so a build that has the service must run its JVM in the server's zone. `sh gradle/gate.sh` does it, near the top and before any Gradle call: `case ",${FACTORY_SERVICES:-}," in *,postgres,*) TZ=${FACTORY_PG_TIMEZONE:-Asia/Kolkata}; export TZ ;; esac` (the variable is the one the orchestrator sets from `[services.postgres] timezone`), so every stage and `run` of such a build has it. A Kotlin build **without** Postgres has no `TZ` of the factory's, no `[env]` entry and no `Environment` bullet in its prompts: it is what it was (a test holds all three). The fixture is a hexagonal events app that now also has `app/adapters/pg/`: `PgEventStore` (one transaction per `addNew`; a per kind totals table that
`INSERT ... ON CONFLICT DO UPDATE` adds to; day totals bucketed on `(ts AT TIME ZONE 'UTC')::date`) and `PgMigrations` (numbered steps in a `schema_version` table; v2 adds a `NOT NULL` column with a default, a backfill and `DROP DEFAULT`). Its tests: **one contract test of the
`EventStore` port** (`EventStoreContract`, run against the in-memory `MapStore`, SQLite and Postgres, including that a second handle sees what the first stored), a migration test from an empty database and from version 1 with rows, a deterministic concurrency test (a third connection
holds a row lock, two writers in threads wait on it as `pg_stat_activity` says, the lock is released, no sleep decides anything), and a UTC day test under the session's time zone. **The program uses the store too** (review 6, P1):
`app.adapters.EnvironmentStores` is Postgres when `PGHOST` is set (the location argument is then ignored) and the SQLite file otherwise, `pgUrl(env)` builds the URL from the PG* variables (so `PGHOST` alone decides; `PGCONNECT_TIMEOUT` becomes `loginTimeout` and `connectTimeout`),
`StoreUnavailableException` is the port's error and `Cli` prints `error: cannot connect to the database: ...` and returns 1; `ProgramTest` runs the program against the service, against a `PGHOST` that is not there and against a socket that never answers. The seeded defects under `defects/test/` are `pg-lost-update`, `pg-transaction-left-open`,
`pg-migration-from-previous`, `pg-utc-day`, `pg-fake-diverges` (the fake does not order the totals as the real stores do: found by the contract test only), `pg-fake-overwrites` (the fake keeps the last write) and `pg-unreachable-trace` (the CLI does not catch the port's error), each red at `test` and nowhere earlier, and the honest `defects/honest/pg-per-test-database` (a test that creates and drops its
own database), which stays green. The older defects that carry a copy of `build.gradle.kts`, the contract or the fixture's tests were brought up to the grown fixture (the three Postgres lines, `"services"`, an empty class for each new test class), each keeping its own change.
`bin/factory stacks check kotlin --only test/pg-` runs the Postgres defects (`--only honest/pg-` the non-defect).

**Times and sizes (a 16 GB notebook, sandbox on).** The install takes about 4 minutes and the toolbox is about 458 MB on disk (most of it the cache and the Gradle distribution). The setup is `sh gradle/gate.sh setup`: it checks the build files, then resolves what the
cache lacks (nothing, for the fixture; a library or version the cache does not hold is downloaded there) in about 14 to 17 s (0.1 s when the export is reused), and compiles nothing. It leaves `.gradle-home/` (Gradle's own caches and the instrumented
plugin jars and compiled build-script helpers it makes per tree: **about 106 MB per tree**, every tree and every defect has its own), `.gradle/`, `.kotlin/` and `build/`, which are the stack's `setup_outputs` and are git-ignored (a tracked path under them is red, as for every
stack). The fixture's stages take about 1 s (`format`), 9 to 12 s (`lint`), 12 to 13 s (`compile`), 2 s (`arch`) and 15 to 35 s (`test`, 54 tests with the Postgres ones, 94.5% coverage); `factory stacks check kotlin` runs the fixture twice, the fixture without its implementation and the seeded
defects of `stacks/kotlin/defects/` (each with a setup of its own), in about 40 minutes on an idle machine (81 minutes on a busy one, 260 checks, all passing, with the Postgres service; 40 min 19 s before it, 239 checks), with a peak of about 1.6 GB of memory as measured outside the check (it does not report memory). A defect may expect `stage: setup` (the build-file check or Gradle refused the tree: 45 of them do) or `stage: setup_check`.

**What the Kotlin stack leaves open, and says so.** (1) A test is the build's own code: it can still write the JUnit result files or the JaCoCo data the gate reads after Gradle exits, or add a `junit-platform.properties` (a test resource, not a build file) that changes the engine's
configuration; the init script and the pinned `Test` settings narrow this, `gate.sh` is red for a `FACTORY-` line printed by the build and for a Gradle `Class > test() FAILED` line the result files do not show, and the review and the red check are the other layers. (2) The libraries in the toolbox's
read-only cache are not hash-pinned: Gradle's own cache is read as it was downloaded at install time (no `verification-metadata.xml`, and a build may not carry one), so the install's network is trusted for the cache, and a library the cache lacks is trusted at
setup time. (3) The release-age cut-off (`[supply_chain]`) does not apply to Gradle: it is passed to `uv`, `pip` and `npm` only, so a dependency published yesterday resolves from Maven Central at setup (and a failed Kotlin setup carries no cut-off note, since the stack's `tools` name no such manager). A Kotlin build
may add a dependency of a version the cache does not hold, which `setup` downloads into the build's `.gradle-home/`; it is then offline for every stage.

**`factory stacks check <name>`** runs the stack's `fixture/` and each seeded defect through the code a run uses: the fixture and the stack's files are made into a
git repository in a temporary directory (beside `[sandbox] state_dir`, under the real home, with the sandbox on; `--workdir` says where), and the staged gate
(`nodes.gate`) judges the tree with the sandbox configuration of `config.toml`: the tree check, the contract, the stack's files and forbidden paths, the setup with
the network on in an export of that tree and its verification, each stage offline in a throwaway view (an export is reused for one tree, so the "warm" run of the
fixture finds it), the count and the metrics, and the marker scan over the lines the tree adds to the fixture commit. Each `defects/<stage>/<name>/` is laid over the
fixture, staged as a tree of its own and judged the same way, so a defect that changes a manifest or a lock file is set up for real (a stack with `d` defects costs
`d + 1` setups: minutes; **a line of an `expect` file that is a comment (`#`) or blank is skipped and any other must be `key: value` with one of the four keys: a line the check would never look at is refused, as a FAIL line of that defect**; **a setup that fails is run once more**, as the gate of a run does it, and the line `setup retried (the first attempt failed after Ns)` says so). `expect` has the keys `stage: NAME` (the first red stage, or `setup` when the setup command fails, or `setup_check` when it changes what it may not; without it every stage must be green), `contains: TEXT` (in that stage's
output tail or reason), `marker: skip|suppress` (the added lines match the stack's pattern and the real scan refuses them) and `forbidden: PATH`
(`forbidden_paths` rejects PATH, the real gate stops at `stack_files`, and the stages are then run on the same tree without that rule, to see whether they catch
the defect too). A defect under `frozen/` (a seeded change that the check of the frozen tests judges after a green gate) says `stage: frozen_tests` for a refusal, with `contains` looked for in the message and the runner's failure text under it, or `outcome: ok|support|inconclusive` for an attempt that is committed with that outcome, or nothing for one that must pass as `ok`. Besides: `markers.txt` (`skip+`, `skip-`, `suppress+`, `suppress-` examples of one added line each, optionally scoped `@test` or `@src` and judged in the file `# test-path:` or `# source-path:` names; each goes through the real scan, so an example proves where a marker applies; a stack with `test_markers` needs a `skip+@test` and a `skip-@src` example), the fixture's contract against the real contract check, the stack's
tools and toolbox (a missing toolbox is one failing check that names the install command), that the fixture is green with its count and metrics, and
`forbidden_paths` not matching the fixture, that the fixture holds no link and no tracked path under a `setup_outputs` prefix, and **the fixture without its implementation files** (the paths
the red check would call implementation, by the stack's own `test_paths` and `neutral_paths`, are removed; the rest must set up and its test stage must be red: a setup that needs the implementation, or tests that
pass without it, fail the check; not run with `--only`). One line per check, `PASS` or `FAIL`; the last line is `OK: 0 failing check(s)` or `FAILED: n failing check(s)`
(preceded by the list of the failures), and the exit code is 0 or 1. `--only PREFIX` runs the defects whose path under `defects/` starts with it, and no warm run.

## The run keeps its own copy

When a run's stack is chosen (`--stack` at intake, or the `Stack:` line after `decide`: `nodes.pin_stack`) the factory reads it from
`stacks/` once and keeps what it read in the run's state: `state["stack_def"]` holds what `stack.toml` says, the guide, and each stack
file with its mode and its bytes (base64; a stack file may be at most 256 KB and all of them 1 MB, or the stack does not load), and
`state["stack_files"]` the git blob id of each file. From then on `nodes.run_stack` is the one way a node gets the run's stack, and it
is turned back into a `Stack` from the state through the same validation `stacks.load` applies: the stages, the contract check, the
markers, the metrics and their minimums, the `bash_allow` entries, the guide, the files written before each scaffold attempt, and the
report all come from that copy. Editing or deleting the factory's `stacks/<name>/` in the middle of a run changes nothing about it.
What stays live is the operator's own configuration: `[quality.min]` replaces a stack's minimums, and `[quality] stacks` says which
stacks a contract may name. A definition that is damaged (it does not validate, a file's bytes are not the pinned id) stops the run
(`FAILED` at that node, no retry is spent) with a message that says so; a run that has a stack and no pinned ids is stopped too, and is
never pinned again from the factory's files as they are now. A state from before the definition was kept (a `stack` and no `stack_def`)
loads the stack from `stacks/` once, keeps it, and keeps the ids it already had.

## Where a stack comes from in a run

- `[quality]` in `config.toml`: `stacks = [...]` is the allowed set (empty: the feature is off), `require_stack = false` (when true a
  decisions file with no valid `Stack:` line fails `decide`, and a contract that does not name the run's stack is red), `red_check = true` (see below), `mutation = true` (see "The mutation check"; a stack that has a `[mutation]` table), `frozen_tests = true` (see "Frozen tests"; a stack whose test stage has `ids`), `frozen_unverified = 3` (how many attempts a build may commit whose earlier tests could not all be run again), `[quality.min]`.
  A bench variant may not set `quality` or `stacks_dir` (named in the refusal, like `sandbox` and `supply_chain`).
- `factory new --stack go "..."` fixes the stack for the run (`state["stack"]`); it must be allowed and load, or the command exits before
  a workspace exists. Otherwise, with a non-empty `stacks`, the `decide` prompt lists the allowed stacks and asks for a line
  `Stack: <name>` in `docs/decisions.md`; the first such line (`^Stack:[ \t]*([a-z][a-z0-9_-]*)[ \t]*$`) is read after the session,
  from the file as it is in the workspace. A missing or unknown name goes on without a stack unless `require_stack` is true.
- The stack's `tools` are probed: first with `which` on the host, then, with the sandbox on, with `command -v` inside the command sandbox, run as a
  stage is (the same policy, so the same `PATH`). It happens for `--stack` at intake, before any session is paid for, for a stack `decide` chose,
  right after that session, before its commit, and again at every resume. A tool the host lacks stops the run (`FAILED` at that node, no retry is
  spent) and is named (`not installed`); one the host has and the sandbox does not find is named with `the sandbox cannot see it` and a pointer to
  `[sandbox] home_readable` (a tool under `~` is visible only through it: for example `~/.local/bin/go`, a link into `~/.local/share/...`, needs both
  directories listed). Fix it and `factory resume <slug> --retry`. A stack with a `[toolbox]` is probed the same way right after its tools: see "The toolbox".
- `[quality] require_stack = true` with an empty `stacks` is a configuration error. A resume whose run has a stack that is no longer in `stacks` is
  refused at the start, naming the stack and what is allowed. When `stacks` is not empty and `decide` named none (and `require_stack` is false) the run
  goes on without a stack and says so: a `stack_none` event (the allowed stacks, the name found), `state["stack_none"]`, and a line in the report's
  "Quality gates" section (`No stack: the quality gates of the staged gate did not apply`).
- Before every scaffold attempt the stack's files are written into the workspace (a retry gets them back if the last attempt changed
  them); the scaffold commit is what commits them. The scaffold, implement and ship sessions get the stack's `bash_allow` entries added to
  their allowlist, and `$stack_guide` in the scaffold and implement prompts becomes a block that states the contract the stack
  requires, the pinned files, the stages, the metrics and the markers, followed by `guide.md`. Without a stack `$stack_guide`, and the
  decide prompt's `$stack_choice`, are empty and every prompt is byte for byte what it was. The text a build with a stack adds to the
  prompts of the other nodes is under "Prompt blocks" below.

**The review and ship sessions of a build with a stack.** The first real build (`qg-ledger-py-cheap`) lost four Bash calls of its review session and two of its ship session to the allowlist, and the review's summary opened with
"every runtime claim below is unverified". The run's records (`permission_denials` of each session) said why: the review's cwd was the plain export, which has no `.venv`, so it ran the host's python with `PYTHONPATH=<export>/src`,
and wrote a command that began `R=<path>; ...`, `cd /tmp && PYTHONPATH=... python3 ...`, `env PYTHONPATH=... python3 -I -m app` and `git -C <export> diff ...` (none of them starts with an allowed prefix: the allowlist matches the start of
each command), and the ship session ran the entry point the build wrote (`bin/ledger`), which no entry allowed. Now, with a stack: the review session runs in the export the gate's setup made (cached: no second setup, and a plain one when
the setup failed), and its allowlist is `REVIEW_BASH`, `REVIEW_STACK_BASH` (`cd`, `mkdir`, `touch`, read-only `git -C <dir> diff|log|show|status`, a `PYTHONPATH=... python3|.venv/bin/*` command with or without `env`, `bin/*`) and the stack's own `bash_allow`
without its installers (`uv`); the ship session gets `bin/*` and `./bin/*` besides what the writing sessions have. Without a stack nothing changes (the plain export, `REVIEW_BASH`, `CODE_BASH`). The review block of a stack (`prompts/stack/review.md`) tells the reviewer how its checkout
differs from the plain one and asks for every test that existed before an issue and was changed or deleted by it, and whether that issue justified it. The python guide says exception classes end in `Error` (ruff's N818), which the PRD and
the issues sessions read, so that an issue's wording never meets the rule.

**What the review, its subagents and the ship session can run (the last fixes).** Two builds on the finished gate (Kotlin and Go) and a third (Python) had a review that said it could not run the
program: "gradle is not on PATH in this checkout", "the bug-hunter's Bash calls were denied", and the run's record held no denial for the review node. The previous pass had tested a
reimplementation of the allowlist rule, not a session. What real sessions run under the review's own policy showed (`bin/factory stacks prove-session`, below; the Go build's own denial is in no record and could not be reproduced, so this is the cause that reproduces, not a proof of that one build): the policy and the PATH
were right (the toolbox's `bin` is first, the stack's commands are allowed, a subagent has the session's Bash), but the plugin's bug-hunter starts by asking the shell what the checkout has
(`command -v gradle`), the allowlist did not hold `command -v`, `which` or `type`, the denial read as "not installed", and a subagent's denial is not in the run's record (`permission_denials` is the
main session's only). Now: the review, the ship session and the writing sessions of a build with a stack may `command -v`, `which` and `type`; the review's prompt (before the stack block, which
stays the end of the prompt) names the exact test command, the run command's shape and the other allowed commands, says that the checkout is set up, tells it to put those lines in a subagent's task
(a subagent does not see the review's prompt) and that a command refused or not found *when run exactly as written* is itself a finding; the ship session gets the same list for the entry point; both
are told that `git -C <dir>` is refused in some sessions and plain `git log|status|diff|show` from the root works. The survivors of a green mutation verdict are in the review's brief.
A Kotlin program can be run under a heap limit with `sh gradle/gate.sh run-heap 64m ARGS` (the allowlist takes no `VAR=...` prefix and `[env]` refuses `JAVA_TOOL_OPTIONS`).

**Scenario commands run under POSIX `sh`.** The scenarios run with `sh -c`, which is dash on Debian and Ubuntu, where `printf '\xff'` does not write a byte (the first real build's scenario failed for that, and for no fault of the build). The prompt
of the session that writes the scenarios (`prompts/holdout.md`) now says so and gives the octal form (`printf '\377'`), and `holdout.shell_problems` refuses, when the file is validated, a command with a `\x` escape in a `printf`, a `[[ ]]`, a here-string, a `$'...'`,
a process substitution or `echo -e` outside quotes; the message names the scenario's id and what to write instead and never the command, and the node writes the scenarios again as it does for any invalid file. **This applies to builds without a stack too**
(the prompt and the check are the holdout writer's, not a stack's): it is a bug fix to what a scenario may say, not a gate.

## Prompt blocks, the design reviewer, review finding kinds and the data skill

**Blocks.** `prompts/stack/<node>.md` is text the orchestrator appends to the rendered prompt of one node (`stacks.BLOCK_NODES`):
prd, plan_review, issues, implement and review for a run that has a stack, and decide whenever `[quality] stacks` lists a stack (the
stack is chosen inside decide, so `state["stack"]` is empty while it runs, and the block is there as well when `--stack` fixed it). Scaffold,
holdout and ship have none. A block is read by its exact name from the prompts directory the node's own prompt comes from (never by a
pattern), appended after the substitution of the prompt's placeholders (so nothing in it is a template: a `$` in a block or a guide stays), and
a missing or oversized block stops the run (`RunStopped`: no retry could make it appear, and none is spent). prd and issues are also given the
stack's block of the scaffold prompt (`stacks.prompt_block`: the stages, the pinned files, the setup, the forbidden paths, the metrics, the
markers, `guide.md`; for the scaffold and implement sessions also a `Git` line: the working directory is the build, so history is read with the plain
`git log`, `git status`, `git diff` and `git show`, and `git -C <directory>` is denied, which three real builds learnt one denied turn at a time) before their block, so that the PRD's Architecture section can assign modules to the stack's directories and an issue's
`Interfaces` can name files; the contract, the test-first check and the allowed commands, which are for the sessions that run commands, are
left out of it, and the prd prompt, which runs before the scaffold step, is told that the pinned files will be put in the workspace. A build without a stack renders every prompt byte for byte as
before, and a build whose `stacks` is not empty but chose none differs from it in the decide prompt only.

**A variant's prompts.** A bench variant's `prompts_dir` replaces the blocks with the rest of the prompts: there is no fallback to the
factory's own (as for every prompt). `variants.load` refuses a `prompts_dir` that lacks any of the six `stack/<node>.md` files while `[quality]
stacks` lists a stack (a variant of a build that may not have a stack needs no `stack/` directory), naming what is missing; a run whose directory
lacks one anyway stops before the session.

**What they ask.** decide: an optional data section, the exact line `Q: Is this a data-intensive application? → A: yes|no (why)` and, for yes,
the records, the store (embedded by default), atomicity, re-runs, what happens to a bad record and a performance or memory budget, which is
`none` unless the idea asks for one. prd: layers (`domain`, `application`, `adapters` and one composition root), ports with their contracts,
variation points, and for a data application the data model with checkable invariants, the input and output contracts, the failure-mode
criteria and a testing strategy per layer. plan_review: six closed yes/no/not-applicable questions, a no being a required revision. issues:
slices through the layers, the first one end to end through the real store. implement: the data skill, the layer a file belongs in, and
"change the design, never the rule" when the architecture stage is red. review: the design reviewer, and how a design finding is written.
The later items depend on the decide answer by its exact words, so the question is quoted the same in decide, prd and plan_review.

**The design reviewer** (`plugin-stack/agents/design-reviewer.md`, `factory-stack:design-reviewer`) is a read-only subagent (Read, Grep, Glob) the review dispatches with the other
three. It answers eight closed questions with a finding, `no finding` or `not applicable`, at most five findings, each with `path:line` (the path as `git ls-files` prints it), the
quoted code and the consequence; `major` only with one of three kinds of `evidence` (a change the PRD requires that needs edits in several places,
two implementations of one port that disagree, an invariant the public API can violate), else `minor`. The review block tells the reviewer to
open each cited place and drop a finding it cannot confirm. What the gate already decides (formatting, size, import direction, coverage) is not
its to report.

**Finding kinds.** In a build with a stack the review schema's finding has an optional `kind`: `fix` (the default) or `refactor`
(`nodes.review_schema`; a build without a stack is asked for exactly what it was). The design reviewer gives each finding the same `kind` and `evidence` words as the schema: `refactor` (the
fix keeps behaviour) or `fix` (the change alters what the app does: an invariant the API can violate); the review block turns the first into `kind: refactor` and reports
the second as a plain correctness finding, whose fix starts with a failing test. An issue made from a `refactor` finding has `kind: refactor` and no `covers:` line, and its
acceptance criteria say that the problem is gone, behaviour is unchanged and the full gate is green with the existing tests, none removed or
weakened, after the finding's `done_when` line when it gave one (a `fix` still says "covered by a test that would have caught it"), so the red check exempts it and the existing tests are what
judge it. A refactor finding that names `holdout_ids`, or a PRD criterion id in its title or detail, delivers criteria, so it is filed as a `fix` and
the review document says so on a `Note:` line when an issue is filed from it (a `minor` finding is not filed, so it has none); any other value of `kind`, and any `kind` in a build without a stack, is ignored.

**The evidence check.** A `blocker` or `major` finding of kind `refactor` is turned into an issue only if its `evidence` names at least one
`path:line` (`factory/evidence.py`: a repository-relative path, `:` and a line number; an absolute path or one with `..` is not one, and the
directory of the export the review session worked in, which it sees as a prefix, is taken off first) whose path is a regular source file of the
reviewed tree (not a link, a directory or a submodule, and not a Markdown file, a neutral path of the stack or a path under `.factory/`) and whose line
is between 1 and the file's number of lines (newlines of the blob's bytes: `gitops.line_counts` reads the blobs of HEAD's tree one at a time, none
over `gitops.MAX_SCAN_BYTES`, after one lookup of the paths of all the findings of a round). The pattern that finds paths is linear in the text. A finding that fails is
downgraded to `minor` as a finding with no evidence is, its title says why (`downgraded: a refactoring finding must cite a path:line that exists in
the repository`), and it stays in `docs/review-N.md` without an issue. The check decides that the finding points at code, not that the quoted code
is there or the consequence follows: the review block asks the reviewer to confirm both, and nothing mechanical does yet.

**The data skill** (`plugin-stack/skills/data-intensive/SKILL.md`, `factory-stack:data-intensive`) is the method for an issue that touches data: ten rules, each with the test that
proves it (parse at the boundary, idempotent writes, the real store, property tests, boundary values, migrations, one transaction owner,
bounded memory, deterministic output, bad records counted). Where the PRD decides a policy (what happens to a bad record, what "large" is) the
PRD wins. `stacks/python/guide.md` and `stacks/go/guide.md` keep only what is specific to the language and its tools (in-memory SQLite and its
connections, Hypothesis and rapid, the gosec gap) and point to the skill.

**Lessons.** `factory lessons check-patch` (and so a patch a person makes for a bench variant) accepts the six `prompts/stack/<node>.md` blocks (`stacks.BLOCK_NODES`) as well as
`prompts/<name>.md`, so a block can be tuned against a sweep like any prompt: `lessons propose` copies the whole `prompts/` directory for the
variant, `stack/` included. A retro lesson cannot name a block as its target yet (its target names are plain names of top-level prompts and
skills, and the retro's vocabulary lists only those), so `lessons propose` does not reach them; that is left for a change of the retro.

## The red check and issue `kind`

`[quality] red_check = true` (the default; it applies to a build that has a stack and, with the survey's facts instead of a stack's, to a change run: see `docs/usage.md`, "Test-first check"). After an implement attempt whose gate is green and
before anything is committed (the `done: true` commit, the `wip` commit of a green attempt that says it is not done, and the paths of
`per_issue_holdout` alike), the orchestrator checks that the tests the attempt added or changed fail without the attempt's code.

**Paths.** `changed` is the paths added, modified (content or mode) or changed in type between HEAD's tree and the attempt's tree that
match the stack's `test_paths` (a stack without it uses `gitops.TEST_PATH`: a `test/` or `tests/` directory, `test_*`, `*_test.*`,
`*.test.*`, `*.spec.*`); a deleted test is not in it, and a renamed one is its new path. Markdown files are never tests. *Implementation* is
every other added, modified or deleted path, except Markdown files, paths under `issues/`, `docs/` and `.factory/`, the stack's own files, and the
stack's `neutral_paths` (dependency manifests and lock files: `pyproject.toml`, `uv.lock`, `go.mod`, `go.sum`): a neutral path is neither a test nor
implementation, so tests plus a manifest are `tests_only` and a manifest alone is `no_change`; when the check does run, the tests-only tree takes the
added or modified neutral paths from the attempt's tree as well, so that a test that needs a dependency the attempt added can start. The go stack's
`test_paths` include `testdata/` directories, so a fixture travels with the tests that read it.

**Outcomes**, one per checked attempt:

| outcome | when | the attempt |
|---|---|---|
| `exempt` | the issue's `kind` is `refactor` or `chore`, or this is the one extra attempt `per_issue_holdout` grants (the event says `"why": "hidden_hint"`: it is told only which hidden scenario ids fail, and a code-only fix is the honest answer), or this is the extra session told about leftovers (`"why": "leftover_tidy"`); nothing is run | passes |
| `tests_only` | tests changed and no implementation did (a review finding "this case is not tested"); nothing is run | passes; when it is committed as progress the test is kept (`state["tests_kept"]`), and a later attempt of the issue that adds nothing or only code closes the issue on it instead of failing as `no_change` or `no_tests` |
| `no_change` | neither did (documentation only, or a deleted test); nothing is run | passes |
| `no_tests` | implementation changed, `changed` is empty | **fails**: `no test was added or changed for this issue: write the failing test first, then the code` |
| `red` | the tests-only run exits non-zero, prints a count below the attempt's own, or prints none after a setup that worked | passes |
| `setup_red` | the tests-only tree cannot be set up (or its verification fails), even with HEAD's neutral paths | **fails**: `the tests cannot be set up without the implementation; the setup must not depend on it (a failed setup is not proof that a test fails)`, then the tail of the setup |
| `skipped` | a change run without a stack whose survey facts do not allow the run (the project's own tests were red at the base, `test_paths` matches none of the project's test files, the test command counted no new test, every file the attempt changed is a manifest, CI or docs file, or the contract cannot be read); nothing is run, the reason is `state["red_skipped"]`, the `red_check` event's `skipped` and the report | passes |
| `not_red` | the tests-only run exits 0 with a count at or above the attempt's | **fails**: `the new or changed tests pass without your implementation ...`, then the `changed` paths (at most 10) |

`not_red` also ends with the way out, because the usual cause is not a hollow test but a behaviour that an earlier issue already built: *keep the tests, take your code change out, and the attempt is accepted* (it is `tests_only`). The stack rules' test-first paragraph and the retry note say the same (not `prompts/implement.md`, which a build without a stack renders as it did before stacks). Tests that pass together with a code change stay refused.

For the last two rows the **tests-only tree** is built: HEAD's tree with each `changed` path's blob and mode taken from the attempt's tree,
made with git plumbing through a temporary index (`gitops.tree_taking`; the workspace, its index and HEAD are never touched). It is exported
with the stack's `setup_cmd` as the gate's tree is (`export.prepared`) and ONLY the stack's `test` stage runs there, as the gate runs a stage
(same sandbox view, same timeout). If that tree cannot be set up or verified, the check builds it once more, with the neutral paths (manifests and locks) of HEAD instead of the attempt's, and tries again: a setup
that fails only because the attempt's manifest names what the implementation adds is then not held against the tests. A tree that sets up on the second try is judged by its test stage as
before; one that does not is `setup_red`, which fails the attempt, because a failed setup proves nothing about a test. A `red` records `red_kind`: `ran` when the run printed a count (tests that ran
and failed or were fewer), `no_count` when it did not after a setup that worked (tests that could not start or compile, a timeout): a collection or compile error is the honest way for a test of something that does not exist to fail.

A failed check is a failed attempt like any red gate: the result becomes red with `stage` `red_check`, so its reason is the next attempt's
`previous_failure` (with a retry note that says what the check wants), the attempt counts, the stall and oscillation signatures work, and the
work stays in the workspace, uncommitted. The extra attempt `per_issue_holdout` grants is exempt from the check; one whose gate is red ends as any other failed extra
attempt does: the issue is done on the earlier green work. Every checked attempt is one `red_check` event, an entry in
`state["red_checks"][<issue file>]` (the last 10) and, when something was run, time under `node_seconds` as `red_check`; the report's "Quality
gates" section gets a "Test-first checks" block (a count per outcome, and the issues that ever got `not_red` or `no_tests`). `$stack_guide`
of the implement prompt tells the session what is checked when the check is on.

**What it cannot see.** A test that asserts too little (it passes the check: the coverage floor and the review's test-quality checks are the layers for
that), a test that fails for a reason other than the missing behaviour (it only imports
a module that does not exist yet), tests that cannot start in the tests-only tree for another reason (they need a fixture file outside
`test_paths`), and the choice of `kind` itself. Where `test_paths` is too narrow or too wide it rejects honest work or lets a test through;
the stack's `test_paths` is the place to fix that.

**Issue `kind`.** An issue's frontmatter may carry `kind: feature | fix | refactor | chore` (`feature` when it has none). `feature` and `fix`
change behaviour and need a test that fails first; `refactor` changes structure with behaviour and tests unchanged; `chore` is build or
documentation work with nothing to test. The `issues` session writes it (its prompt explains it only for a run with a stack and the red check
on), the review writes `kind: fix` on the issues it makes from findings (`kind: refactor` for a refactoring finding, see "Prompt blocks"; a run with a stack only), and the implementer cannot change it: the
issue text it is judged by is HEAD's. A value that is not one of the four fails the `issues` node (named file, allowed values), retried like
the other issue-format errors; if it is still wrong after the retries it counts as `feature` and the report's "Bounds reached" lists
`kind_invalid`. An issue that lists `covers:` (it claims acceptance criteria) must be a `feature` or a `fix`: `refactor` or `chore` on it fails the node the same way, so
that the session that writes the issues cannot exempt behavior from the check (with the check off the kinds exempt nothing and the rule is not applied). A build without a stack does not read `kind`.

## Frozen tests

`[quality] frozen_tests = true` (the default; it applies only to a build whose stack's test stage has `ids`: the three shipped stacks do). The tests that earlier issues
committed are the specification the later issues were written against, and the orchestrator used to look at them only through `test_edits` and the review, which in nine builds
never ran anything. Now the factory itself keeps a record of every test that passed in a green commit and refuses an attempt that loses one.

**What is frozen.** Not the text of a test: its *identity and its outcome*. The test stage's program, one the factory owns (`factory-py-test` with its guard,
`factory-go-test`, `gradle/gate.sh` with `gradle/test_ids.py`), prints one line, `FACTORY-TEST-IDS v1 <base64 of zlib(JSON)>`, exactly once, with the JSON
`{"passed": {id: cases}, "failed": [id]}` (and, for the Python guard, the optional lists `errored` and `raised`, which tell a fixture error and a test that no longer fits its code from a failed expectation). The stage declares it (`ids = { pattern = '^FACTORY-TEST-IDS v1 (\S+)$' }`, one capture group, only the test stage may; optionally `failed`, a pattern with one capture group for the failure lines the runner itself prints, and `backward`, the command the backward run uses in place of the stage's own: Python's goes on past a module that cannot be collected); the gate reads
it, takes it out of the output a session reads, and a line that is not there once (a test that prints a second one, a stage that printed none), that is not base64 of zlib of JSON of that shape or
that breaks a limit (4 MB decoded, 20,000 ids, 300 printable characters an id) is a red attempt, not a crash.

| stack | an id | its cases |
|---|---|---|
| python | `tests/test_cli.py::TestLoad::test_rejects_bad_utf8` (the parent's node id and the function's own name: no `[...]` of a parametrisation, whatever the text of the values) | the instances that passed (a Hypothesis `@given` is 1) |
| go | `internal/domain/event_test.go::TestNewEventRejectsInvalidValues` (the file that declares a top-level `Test*` or `Fuzz*`) | the subtests that passed directly below it, at least 1 |
| kotlin | `src/test/kotlin/app/domain/EventTest.kt::EventTest.a valid row` (the file that declares the class, the class, the method; no `(Path)` and no `[n]`) | the invocations of a parameterised test |

A test whose setup, body or teardown failed is failed; one that was skipped is in neither list (a skip is refused elsewhere). Every committed green attempt records the ids it ran in
`state["frozen_tests"]` with, for each, the **provenance**: the issue whose commit first made it pass (`scaffold` for the first commit, and the issue itself for a `wip` commit, so that issue's
next attempt may still change them), its cases, and `at`, the commit that last changed the file that declares it (so the review can show one test's history).

**What an issue may change, and who allows it.** An attempt (green gate, red check passed) is refused at the stage `frozen_tests` when a recorded test is missing (no longer run, or failing), has fewer
cases than before, or fails; the retry reads the message below, the attempt counts like any red one and the work stays in the workspace. It may *add* tests and cases, *extend* files, and *move* a test: an id
that is gone and appears under another file with the same test name (exactly one old and one new id with that name, or several that the file names pair one to one) is a move, keeps its provenance and may not lose
cases. An issue may retire a test or lower its cases only when the test's provenance is the issue itself, the scaffold (its tests are placeholders that no issue owns: the count rule and the review's sight of every test edit still apply to them) or an issue the planner listed in
**`revises`**: `revises: [001, scaffold]` in the issue's frontmatter, one line, written by the `issues` session before any code exists, or by the review on the issue it files from a finding (an optional `revises` list
of the finding: only done issues and `scaffold` survive). A finding that names none but whose evidence cites, as `path:line`, a file that declares frozen tests gets the same grant for the origins of that file's tests (for the whole file), recorded in `revises_granted` with `by: evidence`. The implementer declares nothing and cannot change the issue text it is judged by (HEAD's copy); a `revises` that names an issue that does not exist, that is not
earlier than the issue, or is the issue itself, or has more than 10 entries, fails the `issues` node like a wrong `kind` (retried; after the retries it counts as no `revises` and the report's "Bounds reached" lists `revises_invalid`). Ids of tests are not
in `revises`: the planner cannot know the names of tests that do not exist yet. The author of the permission is never its beneficiary.

```
frozen tests: this attempt removes or weakens tests that earlier issues committed, and this issue may not change them.
  no longer run or no longer passing:
    - tests/test_cli.py::test_rejects_bad_utf8   (from issue 001-load-and-balance)
  fewer cases than before:
    - tests/test_money.py::test_parse   (5 before, 3 now)
A test an earlier issue committed is part of the specification, and its name is how the factory knows it: a test
that is renamed, split or merged is a test that was removed, and a new test beside it does not stand in for it.
Keep each earlier test under its name (moving it to another file is fine) and make the code pass it as it was
written, with the earlier support code (fakes, fixtures, helpers) as it was. You may add tests and cases, and
change a test's body only to make it stricter. If this issue really changes what such a test expects, this issue
has no `revises:` entry for the issue that committed it: report a spec conflict (the `conflict` field) instead
of changing the test.
```

At most 10 per list, then `... and N more`. A build whose state has no record (a state from before this, a build that has just switched the check on) has nothing to be held to: the first attempt is `first`, records, and later ones
are judged. The record is tied to the tree it describes: when an operator edited a test file since (HEAD's test files are not the ones the record is of), the record is stale, the next attempt is `first` again and makes a new one.
Every judged attempt is one `frozen_check` event (counts only, never an id or an output), an entry in `state["frozen_checks"][<issue file>]` (the last 10) and, when something was judged, time under `node_seconds` as `frozen_check`.
A committed attempt that retired or moved a test adds a line to `state["frozen_notes"]` (an unverified one is a case, below); the review prompt's `$test_edits` carries them (`- 003: retired tests/test_x.py::test_y (from 001; revises: 001)`, `- 004: moved ...`) and the report has a "Frozen tests:" line (how many tests are frozen,
how many attempts were `ok`, `first`, `red`, `support`, `inconclusive`, those lines, and every unverified case with its verdict). The implement prompt tells the session what is frozen, the issues prompt what `revises` is for, and the review's brief the lines it should look at.
`test_edits` is still recorded as before.

**The backward run.** The ids see a test that is gone or smaller; they do not see a test that was *rewritten to agree with new code*, or the support code of a test that was changed to
agree with it: both keep the id and the case count and pass. So when an attempt changes anything on the **test side**, the factory puts the last commit's whole test side back, runs it on the attempt's code, and asks whether the
old assertions still hold. The test side is what the stack's `test_paths` says: the tests, and the code that only tests use (a fake, a `conftest.py`, a helper, test data, a contract package that every
store implementation is run through). Each stack's guide and architecture check keep that line sharp (see "What a stack must say", below): in Go a directory whose name ends in `test` or `contract` and `testdata/` are
test side, and `factory-go-arch` refuses a package outside them that imports `testing`, or that is imported from outside them; the Python and Kotlin architecture checks refuse the test libraries (`pytest`, `unittest`,
`hypothesis`; JUnit, `kotlin.test` and the like) in a file of the program.

*When it runs.* Nothing is run (`backward=none`) when the attempt changed no file of the test side that matters: it only added files that declare tests, or changed only what its issue may change (`revises`, or the issue's own
tests). A changed support file, a deleted or modified file that declares a frozen test the issue may not revise, a changed file that declares nothing (a new fake, a helper, a data file) all trigger a run.

*Step 1, strict.* The **hybrid tree** is the attempt's tree with every test-side file the attempt modified or deleted set as HEAD had it, every test-side file the attempt added taken out (HEAD had none; a test
file that declares tests is not needed: its tests are new, and it may use a helper that is gone), and the files the issue may change left as the attempt has them. It is built with git plumbing from the reverse diff
(a path HEAD has not is a mode-0 entry, which takes it out); the workspace, its index and HEAD are not touched. It is exported with the stack's setup, run through the stack's own `test` stage and, for a build with
services, inside a container of its own with a fresh database (the "frozen" purpose), as the red check runs its tests-only tree. Every frozen test the issue may not revise is *asked*. One that passes is settled. One that
fails an assertion (or any failure that is not the test and the code no longer fitting together) is `broken`: the old expectation does not hold on the new code, and the attempt is refused. One that did not run at all
(a module that cannot be imported, a compile error) or failed in a way that says the old support code does not fit the new code (Python: an `ImportError`, `AttributeError`, `NameError` or `TypeError`, or an error in a
fixture) goes on to step 2.

*Step 2, only for those.* The attempt's tree with HEAD's version of only the files that declare the unsettled tests (and the files moved tests went to); the attempt's support files stay. One that fails there is `broken`.
One that passes there passes only with the attempt's own support code: `support`. One that does not run there either is `inconclusive`. Where the attempt did not change the file of such a test, its forward gate (which
passed) is the second step and nothing is run; where the second tree is the first one, its answer stands and nothing is run twice. Python's backward run asks pytest to go on after a module that cannot be collected
(`factory-py-test --backward`), so one module that cannot be imported does not hide the others.

| the old tests, on the new code | outcome | the attempt |
|---|---|---|
| all asked pass in step 1 | `ok` (`backward=ran`) | committed |
| one fails an assertion (step 1) or fails in step 2 | `red`, `broken`, named in the message under "fail on your code as the commit before this attempt had them" with the issue that froze it, **and the runner's own failure text under it** | refused at `frozen_tests` |
| the id line is printed twice, or is not readable, or contradicts what the runner printed (below) | `red` | refused |
| passes only with the attempt's support files | `support` | committed as an **unverified case** |
| does not run in either step | `inconclusive` (`backward=ran`, or `no_ids` when none ran) | committed as an **unverified case** |
| the setup of the hybrid tree failed | `inconclusive` (`backward=no_ids`) | committed as an unverified case |

**Unverified is never free.** `support` and `inconclusive` mean that nobody has seen whether the old assertions still hold. The attempt is committed (a run that cannot say must not refuse honest work: a helper moved on
purpose, a port that changed shape), and then:

- **It is a case.** `state["frozen_unverified"][<issue file>]` keeps the outcome, the test-side files the attempt changed, up to ten of the ids that could not be settled and their count, the issues that froze them, and the
  two commits to compare. The `frozen_check` event carries the outcome and the counts, never an id or a file name.
- **It is bounded.** `[quality] frozen_unverified` (3 by default; 0 refuses every such attempt) is how many a build may commit, one issue at most one. The next one is refused at `frozen_tests` and charged as any red: the
  message names the files and the ids, and says what settles it (keep the earlier tests and their support code as they are and add beside them; or, when the issue itself needs the change, report a spec conflict).
- **It is judged.** The review's brief has a section of its own for the cases not yet judged: per case the issue, what could not be re-run and why, the files, and the `git diff` that shows the change. The review's
  result has `frozen_verdicts`, one per case shown: `sound` or `weakened`, with a reason. A case without a usable verdict is asked for again inside the node's retries (`max_node_retries`; the review is run again) and,
  when still missing, becomes a major finding of its own and stays pending for the next round. `weakened` is a blocker finding whose issue carries `revises` for the issues that froze the tests, so the fix can put
  the expectation back. The report lists every case with its verdict; a build with a case no review judged is `partial`.
- **What it does not see is listed too.** A committed attempt that *modified* a file declaring frozen tests of another issue it may not revise (it passed the backward run: the code was still right) is listed in the same
  section as *changed*, with the diff command and no verdict required: it is the only place a weakening that today's code still satisfies can be seen (below).

`test_edits` (what the review is told about edited test files) follows the stack's `test_paths`, not a general idea of what a test file looks like, so a Go contract package or `testdata/` file is listed too.

**A verdict is judged as the gate judges a test stage.** The backward run does not trust the id line alone. A step is `ok` for an id only if the id line says it passed, *and* the runner's own printed failure lines name it
nowhere (the stack's `ids.failed` pattern: pytest's `FAILED <id>` and `ERROR <id>`), *and* the stage was not ended by a signal or the time limit (exit 124, 137, 143), *and*, when no revisable test is in the hybrid, the stage
passed as the forward gate judges it (exit status and its count). An id line that calls passed what the runner printed as failing is a forgery, and the attempt is refused with the lines that contradict. The protocol names (`FACTORY-TEST-IDS`,
`FACTORY_GUARD_REPORT`, `FACTORY-TESTS`, `FACTORY-GUARD`, `FACTORY-COVERAGE`, `factory_pytest_guard`) are skip markers in every file of every stack: a program has no reason to hold them. **This is a layer, not a proof:** test and program share a process, and
a program can build a name from two strings or write to the id line from a place no scan reads. `defects/frozen/weakened-through-atexit-forge` is that program (it rewrites the guard's verdict file at exit and joins the name of the file from two parts): it
is refused by the comparison with what the runner printed, and not by the scan.

The cost is paid once per attempt that changes the test side: **one more setup and one more run of the `test` stage per step**. Measured on the fixtures (`stacks check <name> --only frozen/`, on a notebook that was busy with other work, so the figures are an upper bound of the order): python 11 to 19 s for one step and 39 s for two (the one defect that needs two); go 57 to 83 s for one step (nearly all of it the stack's `go mod vendor` and the compile, which a tree that differs from the gate's pays again); kotlin 52 to 66 s for one step (Gradle compiles and tests a tree it has not seen). The second step of go and kotlin was not measured: it runs only for a test that did not run in the first, and costs about as much as the first. An attempt that changes no old test file pays only the id judgement (a dictionary comparison). The time is counted under `node_seconds` as `frozen_check` and in the
`frozen_check` event's `seconds`, and its `runs` says how many steps ran.

**A route for an honest change of requirement.** An issue whose criteria change what an earlier test pins, and whose planner wrote no `revises`, is refused and told to report a spec conflict. The conflict record of an issue whose last red was the
frozen check keeps the issues that froze the tests named in that refusal (`origins`). When the review **confirms** the conflict, the factory files the issue again, as it files an issue from a finding: a new issue
(a higher number than any, so that `revises` may name any earlier one) with the same text and frontmatter, `revises` for those origins that are done issues or `scaffold`, and a section saying why it exists, in the same review
round; the original stays blocked and the report says `filed again as issues/NNN`. A build whose every blocked issue was filed again and finished is `complete`. A **refuted** conflict is as before: a finding, and a new issue with no
`revises` (the claim was that the tests had to change; the review says they do not). A conflict about anything but the frozen tests is as before.

**A record that is not there.** A state with no record that describes HEAD (a state from before the check, the check switched on in the middle of a build, an operator's edit of a test file, a kill between a commit and
its checkpoint) used to make the next attempt `first`: not judged, and every old test given the attempt's issue as its provenance. Now the factory makes the record from HEAD (one more setup and one more run of the `test` stage, once, on
HEAD's own export), every test that passed with the provenance `unknown`, which no `revises` can name (no issue may change a test whose commit nobody can tell), and judges the attempt against it. The record is kept; the
report says it was made again. If HEAD itself is not green (or its setup fails) there is no record to make and the attempt is `first`, as before. The price of the safe side: such tests can only be changed by an operator
(edit `state.json`: give the ids the provenance of the issue that may change them).

**What the checks cannot see.** The ids see *ids and their outcome*, as the program printed them; the backward run sees the *old assertions, and the old support code, against the new code*. Neither sees a test whose body was
hollowed out while it keeps passing against the old code too (that is the review's and the mutation check's).

- **The reference is the commit before the attempt.** A weakening that the code of that moment still satisfies (a `wip` commit of the same issue is enough) passes the backward run, becomes HEAD, and so the reference of
  every later attempt: an attempt that later breaks the behaviour is not held to the old expectation. No mechanical check closes this without a parser per language or a run per earlier issue. What is done: the *changed*
  listing above (the review sees every modification of another issue's test file, with the diff command), and the record keeps, per test id, the commit that last changed its file (`at`), so a review can show one test's
  history (`git log -p <at>~1..HEAD -- <file>`). A planner that writes `revises` without need weakens the check for that issue; the review sees every `retired` line.
- A same-name replacement in another file, read as a move, is caught only because the old file is put back and must still pass.
- A session that makes an old file unable to start gets `inconclusive` at best: a case the review must judge, counted against the bound.

What a test can forge from inside the test process:

| forgery | result |
|---|---|
| a second ids line (a test prints one) | caught: red, `printed N times` |
| a test that prints nothing and exits (`os._exit`) | caught: the guard's verdict is `finished: false`, no ids line, red (forward); `inconclusive` in the backward run |
| a `conftest.py` hook (or `request.node._nodeid`) that renames node ids | caught: the guard refuses a registered hook, and a node id that changes between collection and the report is a problem |
| a test that writes into the guard's own record (`import factory_pytest_guard`, `Ids.passed[...] = 1`) | caught: the guard counts the collected items again from the session, drops an id that was never collected or that claims more cases than items, and calls it a problem; the module name is a test marker, so the line itself is refused |
| a program that rewrites the guard's verdict file at exit (`atexit`) | caught in the backward run: the id line is read against what the runner printed (`weakened-through-atexit-forge`); in the forward gate pytest's own exit status and summary still turn it red |
| a Gradle XML for a class no file declares | caught: a problem, red |
| a Gradle `@TestFactory` dynamic test whose display name is the name of a helper function | caught: only functions with a test annotation count, everything else is `Class.[dynamic]` |
| a Gradle XML for a *declared* class written by the test task itself, or by a process that outlives it | residual: it can add cases or ids of a declared class; the build files check and the sandbox keep the writer inside the project, and the backward run asks the same question again of the real XML |
| the Go `test2json` framing byte (`\x16`) | residual, as for the count |
| a test that stays but makes itself pass (hollowed out) | not the ids' business: the backward run (when the old file or its support code was changed), the review, the mutation check |
| a session that makes the old files unable to start so that the backward run is `inconclusive` | an unverified case: bounded, and judged by the review |
| a same-name replacement in another file, read as a move | residual until the backward run: the restored old file must still pass |

**Refactors the check refuses** (an honest session meets these, and the message says what to do): renaming a test function, splitting a parametrised test into two, merging two top-level Go tests into one table test,
de-duplicating a parametrisation that listed a value twice (fewer cases), moving module-level tests into a class under new names. A test must keep its name, and a renamed, split or merged test is a removed one. The way out: keep
the old test and add the new ones beside it; or, when the issue itself requires it, report a spec conflict (above), or let the planner write `revises`. Moving a test to another file, or into a Kotlin `@Nested` class, is fine.

Honest work that must pass (each is a defect `defects/frozen/honest-*` of its stack, or a unit test): a test moved to another file, a file extended, a Python parametrisation whose ids change because a value's repr changed (the ids carry no `[...]`), a Go table test that gains or renames subtests,
a Kotlin class renamed with its file, a renamed Python class whose methods share names with another class (a move by the set of names, `FrozenGroupMoves`), a Kotlin property test (one invocation, 1 case), a conftest fixture renamed with every test that uses it
(`honest-fixture-rename`: the whole old test side is put back, so the old tests find the old fixture), a Go helper moved to another `_test.go` file (`honest-helper-moved`), and a change of expectation the planner allowed with `revises`. A new test or class is the target of at most one move
(two frozen tests do not collapse into one), and the dynamic tests of a Kotlin class move only with their class. Residual limits of this honesty: a Kotlin `@ParameterizedTest(name = "...")` has no readable method in the results and is counted under `Class.[dynamic]`, so moving one out of a class that has other dynamic cases may read as fewer cases (gate.sh sets the default display name, so the unnamed
form is exact).

**What a stack must say.** The backward run is only as good as the line the stack draws between test code and the program. A stack's `test_paths` must cover everything that only tests use (a Go directory named `...contract` or
`...test`, a Python `tests/` tree with its `conftest.py`, Kotlin's `src/test`), the architecture check must refuse the test libraries in the program, and `[ids]` may say `failed` (the runner's own printed failure pattern, one
capture group) and `backward` (a command for the backward run that goes on past what cannot be collected). `stacks check` shows each with a seeded defect (`hollow-conftest`, `hollow-contract`, the `honest-*` ones).

## The run command

The hidden scenarios (and the guide's own examples) run the contract's `run_cmd` and compare the program's own exit status with the
one a scenario expects. A run command must therefore hand that status through, and should not build the program again at every call.
The first real Go build (`go run ./cmd/sessionize`) lost four scenarios and twelve minutes to this: `go run` reports every non-zero exit
of the program as 1, and compiles at every call (a scenario runs in its own throwaway overlay, so nothing built by an earlier one is there).

A stack's `[run]` table says what the factory does about it, in three parts. `refuse` is a list of patterns with a message: a
`run_cmd` that matches one is a red contract (`stage: contract`, before any stage runs) and the message says what to write instead (`go
run`, Gradle's `run` task). `example` is the `run_cmd` the scaffold block shows. `prepare` is a command run once per run of the hidden
scenarios, in a copy of the set-up export (`export.built`: `cp -a` to `<export>-r`; the cached export is never written; with
`[sandbox] mode = "off"` it runs in the run's own disposable export), offline, with the stack's `env`: what it builds is there for every
scenario, each of which runs in a throwaway overlay of that copy. A preparation that fails or times out is a warning in the log and the
scenarios run unprepared (the program's own commands then say what is wrong). `nodes.run_scenarios` is the one place the scenarios are run
from (the hidden ones and the check below), so the preparation is the same for both.

| stack | `run_cmd` the guide and the fixture prescribe | what makes it fast and honest |
|---|---|---|
| python | `PYTHONPATH=src .venv/bin/python -m app` | nothing is built; the interpreter's status is the program's |
| go | `factory-go-run <name>` (the toolbox's program: `<name>` is a directory under `cmd/`) | `factory-go-run --build` (the `prepare`) builds every `cmd/*` once into `.factory-run/`; a call runs that binary while it is newer than every `.go` file, `go.mod` and `go.sum` (and builds into a temporary directory otherwise), and exits with the binary's own status (128+N for a signal); `go run` is refused with the message above |
| kotlin | `sh gradle/gate.sh run` | `sh gradle/gate.sh build` (the `prepare`) runs `installDist` once and records a checksum of the sources in `build/install/app/.factory-built`; `run` rebuilds only when the checksum differs and then `exec`s `build/install/app/bin/app`, so the status is the program's; Gradle's `run` task is refused |

`stacks check` proves it for each stack that has `[run]`: the fixture's `run_cmd` is run with an argument the program refuses, through
`nodes.run_scenarios` as the hidden scenarios are, twice (the second shows what a scenario costs once the program is prepared), and the
scenario expects status 2, the status the fixture's program returns for a usage error. A run command that reports another status fails the check
(`exit_code: got 1, expected 2`). A stack that offers a service has a second check, `run command with the service`: with the build's service set, the fixture's program ingests a file and reports through it (the database file it is given does not exist and must not appear: that is how Postgres is told from SQLite), and with `PGHOST` at a directory that is not there it exits 1 with one line containing `cannot connect to the database`, nothing on stdout and no trace (`SERVICE_PROGRAMS` in `factory/stackcheck.py` says how each fixture is told to ingest and report). The seeded defects `contract/go-run` (go) and `contract/gradle-run` (kotlin) hold that the gate is red at `contract` for the two
commands the first build and the kotlin guide's earlier text led to; `contract/go-run-in-a-shell` (`sh -c "go run ./cmd/events"`) and `contract/gradle-run-colon-after-flags`
(`gradle ... --no-daemon :run`) hold the spellings the first refusals missed (a quoted `"go" run`, a shell string, `:run`, a `run` task after any number of flags).

## A stack's `env`

`[env]` is a table of variables the factory sets for the stage commands, the red check, the mutation runs, the hidden scenarios and the
**sessions** (their sandbox, and their process when the sandbox is off), and not for the setup, which needs the network and the stack's variables
describe the offline commands. A stage command is then the bare command (`go vet ./...`, `factory-go-test`) and what a session types is what the
allowlist holds: the first Go build's session was refused `export GOTOOLCHAIN=local GOPROXY=off GOFLAGS=-mod=vendor; factory-go-test`, the same variables as
a prefix of `go test`, and `env ... go test`, all of them the contract's own `test_cmd` of that stack. Names are capital letters, digits and `_`; the shell's
(`PATH`, `HOME`, `TMPDIR`, ...), the sandbox's and the release-age rule's, and what loads code (`LD_*`, `PYTHON*`, `GIT_*`, `UV_*`, `PIP_*`, `NPM_*`,
`BASH_ENV`) are refused at load, and so are the variables that load code into a tool or change which one runs (`JAVA_*`, `JDK_*`, `GRADLE_*`, `MAVEN_*`, `NODE_*`, `KOTLIN_*`, `CARGO_*`, `RUSTFLAGS`, `RUBY*`, `PERL*`, `CLASSPATH`, `_JAVA_OPTIONS`, every `GO*` name (`GOENV`, `GOWORK`, `GOSUMDB`, `GOPROXY`, `GOROOT`, `GOPATH`, ...), `CGO_*`, `CC`, `CXX`, `CPP`, `LD`, `AR`, `AS`, `GCONV_PATH`, `LOCPATH`, `NLSPATH`, `PYTEST_*`, `COVERAGE_*`, `SHELLOPTS`, `BASHOPTS`, `PS4`, `PROMPT_COMMAND`);
the names a shipped stack sets are allowed with the one value it ships: `PYTHONDONTWRITEBYTECODE=1` (so a session that runs the program leaves no `__pycache__`), `GOTOOLCHAIN=local` and `GOFLAGS=-mod=vendor` (a `GOFLAGS` with `-exec`, `-toolexec`, `-overlay`, `-modfile` or `-mod=mod` is refused); at most 20 entries of one printable line.
**The list is a list of refusals, not of what a stack may set:** a `stack.toml` is the operator's and nothing a session writes reaches it, so it guards against a slip (a `CC` that
runs another compiler, a `PYTEST_ADDOPTS` that loads a plugin) and not against an attacker, and a stack for another language may still set the names that are not on it (`RUST_BACKTRACE`, `TZ`).
A `[mutation] cache_env` may be `GOCACHE`: the orchestrator fills it with its own directory. The orchestrator's own git never gets them. The go stack's `env` is
`GOTOOLCHAIN=local` and `GOFLAGS=-mod=vendor`; it does not set `GOPROXY=off` (the old stage prefix did), because a session has to be able to `go get` a
dependency before `go mod vendor`, and `-mod=vendor` already makes every build use `vendor/`. A test holds, for the three shipped stacks, every command of the
fixture's contract and every command of a stage that a session could type against the allowlists of the implement, review and ship sessions.

## The mutation check

The red check proves that a new test fails without the code; it does not prove that a test asserts anything (a module that does not exist yet fails by a
collection error, whatever its tests say), and the layers that remain (coverage, the review) judge how much a test says. The mutation check asks the
suite itself: **when every stage is green, the orchestrator changes the code one token at a time and runs the tests on each change; a change no test
notices is a survivor, and too many survivors is a red gate that names them.** It applies to a build whose stack has a `[mutation]` table, with
`[quality] mutation = true` (the default). Without the table (or with the switch off) a stack's gate is what it was.

**Who does what.** `factory/mutate.py` is the orchestrator's and standard-library only: it reads text and returns text, it never runs the build's code and it
writes nothing. A scanner per language (`python`, `go`, `kotlin`) walks a file and knows its comments, its strings (raw, multi-line, Python's f-strings,
Kotlin's `${...}` templates, Go's rune and raw strings, Kotlin's nested block comments) and its multi-character operators (`->`, `<-`, `:=`, `!!`, `?:`, `..<`, `**`,
`//`, `+=` and the like are tokens of their own). A change (a *site*) replaces one token: `==` and `!=`, `<` and `<=`, `>` and `>=`; binary `+` and `-`, `*` and `/`;
`and` and `or` (`&&` and `||`); `True` and `False` (`true` and `false`); an integer literal `0` to `1`, `1` to `0`, any other `n` to `n + 1`. A `-` or `+` that starts an
operand, a `*` that is a pointer or a spread (also `*head, tail = parts` at the start of a statement), the `*` of `except*`, a `<` that opens a type argument, a number with a point,
an exponent, a prefix or (Go) a leading zero, every line of a Python decorator (also one that spans lines), the integers inside `Literal[...]` and the `strict=` flag of `zip`, are not
sites. The scanner is not a parser: what it cannot tell may be a change that does not compile. For Python the changed text is parsed (`ast.parse`) and a change that does not parse is
dropped without running anything; for Go and Kotlin the stack's `invalid` pattern drops the run (it is not counted, another site is drawn, at most three times `max` draws). The tests of a change run through `gate.run_mutation` in the sandbox with the stage policy, offline, in a throwaway view of the set-up
export, with the one changed file **bound read-only over the export's own** (`Policy.bind_over`): the export and the workspace are never written (with no sandbox the file is
changed in place and restored). A change is *noticed* when the command exits non-zero, or runs longer than the limit the run of the command on the code as it is gives: three times that run
plus a second (at least 30 seconds, at most the test timeout). A run that goes over that limit when it is **below the test timeout counts as noticed** (a change that makes the code loop is what a test is for), and the limit comes from the baseline of this gate run, so a load that arrives after a fast baseline can push a run over it and have it counted as noticed: the verdict can be a little kinder than the tests deserve on a busy machine. A change that outlives the test timeout itself (the limit is the timeout when three times the baseline plus a second reaches it, at a baseline of about 200 seconds) says
nothing about the tests: it is `unjudged`, dropped like one that does not compile, and never an excuse for a pass.

**A stack's own mutation tool** (optional; no shipped stack declares one yet: a tool is added to a stack only when its install script pins it by version and sha256 like the rest of the toolbox). `[mutation]` may name `tool = "<command with {files}>"`, `tool_pattern = '<regex with the named groups (?P<killed>..) and (?P<total>..)>'`, optionally `tool_survivor = '<regex matching one line per survivor>'` and `tool_timeout_s` (1 to 3600, default 300, never above the test timeout). The factory then runs the command once, in the sandbox with the network off, in the set-up export, over the files under `paths` the attempt added lines to (all of them when it added none), reads `killed/total` from the one line the pattern matches, and judges it against the same floor (`min`, `[quality.min] mutation`) with the same consequences as the built-in check: red below the floor, the survivor lines (at most twenty) in the `gate` event, `mutation_last`, the report and the review's "Changes no test noticed". The tool runs only after the stack's mutation command has passed on the code as it is (a red baseline is the built-in check's red result). An output with no count (or two lines that match, a total below four changes, a tool that exits non-zero, or one that outlives its cap) is not a verdict: the built-in changes below run instead, so a declared tool never makes the check weaker, and the built-in result's note begins with `WARNING:` and the reason the tool gave no usable result. Tool and built-in results share the kept verdict (the key includes the tool).

**What each shipped stack runs today.** All three use the factory's own text-level changes (above) through the stack's own test command in the sandbox: python `factory-py-test --mutant` over `src/app/{domain,application}` (max 20, budget 150 s), go `go test -failfast -count=1 ./...` over `internal/{domain,app}` (max 10, no budget, shared `GOCACHE`), kotlin `sh gradle/gate.sh mutant` over `src/main/kotlin/app/{domain,application}` (max 10, budget 240 s). A low score is a red gate (floor 60), not only a report. A project without a stack (a change run on any repository) has no mutation check: it needs a language, the paths that hold the logic and a command that stops at the first failure, which only a stack declares; it is not available there.

**Which changes.** Deterministic: the seed is a digest of the stack's `[mutation]` table and the blob ids of the files under `paths`, so the same code is given the same changes on
every machine (adding a test does not change them: a session that answers a survivor finds the same change again and sees it die). The same changes are *drawn*; whether a suite
*notices* them can differ between two runs when its tests use random inputs (a property test with a new seed may find a case the first run missed), which is why the verdict
is kept (below) and not made again. The sites on lines the attempt added (against HEAD)
come first, the files take turns, and a file gives the sites on lines not yet used before a second one on a line; the rest of `max` is filled from the other lines under `paths`. At
most `max` changes are counted per gate run (and no source file over 512 KiB is read). A tree with no site at all passes with `nothing to change` in the event (the arch stage is what
requires the layers to exist); a tree is red when fewer than `min(4, sites - invalid)` changes could be counted once every site has been tried (a small file whose other changes do
not compile is judged on those that do; with none that compiles the check says `nothing could be counted` and passes), and while sites are still left to try, when fewer than four were. The
command is run first on the code as it is: one that fails there (a missing tool, an environment the changed runs lacked) has "noticed" every change for a reason that has nothing to do
with the tests, and the gate says so (`fails on the code as it is (exit N)`) instead of judging; that run also gives the limit of a change's run (above).
**It stops when the verdict is decided green** (at least four counted, and the changes noticed already are `min` percent of the `max` that may be counted), so a build with good tests
pays for the changes it needs and no more; **a red verdict has run every change it was going to**, so that its message lists every survivor. **A stack's `budget_s`** is the time the *changed* runs may take (the run on the code as it
is is not charged to it): when it is spent the draws end and what was counted is judged, **but never before `least` changes were counted** (`[mutation] least`, 4 to `max`, default and shipped
value 5, so that 3 of 5 is exactly the 60 % floor). A suite whose runs are slow pays for those runs; it is never passed unjudged (an earlier rule let the check end with three changes counted
and pass without looking at them, and that pass was kept and reused by the review and the ship node). `python` 150 s, `kotlin` 240 s; Go has none (its check is short). **A build cache shared between the runs** (`cache_env`, Go's `GOCACHE`): the run on the code as it is fills a directory of this gate
run and names it to the command in that variable; each change then runs with the directory as the *lower layer of a throwaway overlay* (`bwrap --overlay-src D --tmp-overlay D`), so it
finds the standard library and the unchanged packages compiled and writes only to a layer that is gone when it exits. Whatever the cache's own keys are, no change can read what another
wrote (the writes of the other are in a layer that no longer exists), and the baseline's content is what the unchanged code compiled to; with no sandbox nothing is contained and the directory is shared as it is. The scaffold's gate does not run the
check (a walking skeleton has no feature code to change); the gate of every issue, and of the ship node, does.

**The verdict and the message.** Red when fewer than `min` percent of the counted changes were noticed (`[quality.min] mutation = <percent>` overrides the stack's), at
`stage` `mutation`. The reason, which is what the next attempt reads (the stack block tells a session that the check exists, what it changes and that the review refuses a test
that compares source text), lists each survivor with its place, its change and its line, at most ten:

    mutation check: the tests noticed 7 of 12 changes to the code (58%, minimum 60%).
    The factory changed the code that matches `^src/app/(?:domain|application)/.*\.py$` one token at a time, ran the tests on each change, and no test failed for these 5:
      src/app/domain/pricing.py:15: `>=` became `>` (column 17)   |   if units >= BULK_UNITS:
      ...
    No test failed when each of these changed: add a test for the behaviour that depends on it (assert what the code returns or stores, not that it ran), or remove the code if nothing depends on it.

The gate reports it as a stage named `mutation` (a fixed name, like `setup`), the score is the metric `mutation` (the `gate` event has `metric_mutation`, `mutation_counted`,
`mutation_noticed`, `mutation_invalid`, `mutation_seconds` and `mutation_survivors`, and what the verdict rests on: `mutation_sites` (the places the pure layers hold), `mutation_cap` (how many may be counted),
`mutation_needed` (how many of the counted had to be noticed), `mutation_budget_hit` and `mutation_judged`; the report's "Quality gates" section lists the score with its minimum, the survivors,
how many of the places were tried and whether the time budget ended the drawing).

**How a mutation check ends**, and what each ending gives (`gate.mutation_verdict` is the one function that says; `MutationResult.judged` is false when nothing was counted):

| the drawing ends because | the verdict | judged on what | kept for the next gate |
|---|---|---|---|
| the run on the code as it is fails | red: `fails on the code as it is (exit N)` | nothing: the environment's | no |
| no file under `paths` has a place to change | green: `nothing to change` | nothing (`judged` false: the review is told the check judged nothing, and, as there are no places, where the logic may live) | yes |
| every site was tried and none compiles | green: `nothing could be counted` | nothing (`judged` false, told likewise) | yes |
| decided green: at least four counted and the noticed already reach the floor of `max` | green: `decided green before every change was tried` | the changes counted (exact: the rest could not make it red) | yes |
| decided red | never early: red is only after every change it was going to run, and lists every survivor | all of them | yes |
| `max` changes counted | green or red by the floor | the `max` counted | yes |
| every site was tried | green or red by the floor, from `min(4, compilable sites)` counted | all that compile | yes |
| the time budget is spent and at least `least` are counted | green or red by the floor, the note says `judged on 5 of the 11 changes that may be counted (3 had to be noticed)` | the changes counted so far | yes |
| the time budget is spent and fewer than `least` are counted | does not end: the drawing goes on until `least` are counted (or the sites, or three times `max` runs, are gone: the row below) | | |
| the draws ran out (three times `max` runs, the rest did not compile) with at least four but fewer than `least` counted | green or red by the floor, the note says `the draws ran out: judged on 4: most changes did not compile` (and so does the review's section) | the changes counted | yes |
| the draws ran out (three times `max` runs, the rest did not compile) with fewer than four counted | red: `only N of M changes could be counted` | red, with a reason | yes |
| runs outlived the test timeout (they say nothing about the tests: `unjudged`, dropped like a change that does not compile but never an excuse) and too few were counted | red: `the runs outlived the test timeout` (and never green `nothing could be counted`) | red: the machine's or the suite's speed | no |

**The cost of a slow suite.** The check pays at least `(least + 1) × T` seconds for a suite whose run takes `T` seconds (the run on the code as it is, then five counted changes), and
more when the budget is not yet spent after five: about `T + max(budget_s + T, least × T)`. A suite of 42 s a run (python: `max(150 + 2T, 6T)` is 252 s) therefore pays about four minutes, where
the old rule stopped after 165 s having judged three changes; a suite near the test timeout pays six runs of it, a red verdict among them. Python has no change that fails to compile, so
no draw is lost; Kotlin's changes that do not compile each cost a compile and are not counted (the draws stop at three times `max` runs), and Go has no budget (the shared cache makes a run
cheap): `(1 + max) × T` at the most, as before. A suite whose **baseline takes minutes** pays more: a change whose run hangs costs the limit (three times the baseline plus a second, at most `test_timeout_s`, 600 s as shipped), the draws go up to three times `max` runs (60 for python), and when the limit reaches the timeout (a baseline of about 200 s or more) a hanging change costs the whole timeout and is `unjudged`, so the check can take up to about ten hours for python before it is red for too few counted changes; that is inside `gate_limit` (the container does not expire) but it is a long wait, and a suite that slow should be made faster before it is mutated. The figures measured on the python fixture are under "What it costs" below.

**One verdict per code.** The verdict is kept in the run's state (`mutation_verdicts`, up to eight; the key is the stack's table including `least`, the version of the rules (`nodes.MUTATION_RULES`: a verdict made by older rules is not reused after a resume), the test timeout, the floor and every blob of the tree except the
README, `docs/`, `issues/` and `.factory/`), so the implement gate, the review's gate, the ship node's gate (which adds only documents to the tree that was just judged) and a resume
all get the verdict the first one made; the changes drawn depend on the lines an attempt added, and a second draw could differ. A verdict that says the command fails on the code as it
is, or that the runs outlived the test timeout, belongs to the environment and is not kept. A state without the field loads. The marker scan (skips, suppressions) runs before the mutation check: a tree that is red on a marker
does not pay for the mutants.

**The survivors of a green verdict** (the floor is 60, so a green verdict can hold survivors) are in the `gate` event, in the state (`mutation_last`), in the report and in the review's
brief (a section "Changes no test noticed": for each, say whether a behaviour is untested, with the test that would fail, or why the change leaves behaviour as it was).
The brief also has a section **"What the mutation check did"**, from the gate's own numbers: how many places the pure layers hold, how many changes were counted and noticed, what ended the check
(the time budget, the verdict being decided, the draws running out, `max` counted, or the changes that can be counted being gone), what counts as noticed (a failing test, a run over the time limit, or a database left unusable) and, when the layers hold fewer than ten places (or none), the question "do the rules of this program live in the adapters or the entry point?"
for the review to answer by reading them: a design finding with a `path:line` when they do. It adds no red.

**What it costs**, measured on each stack's fixture in this repository (gate run of the fixture, on the 16 GB development machine, with the sandbox on):

| stack | sites in the fixture | `max` | before the last fixes: counted / noticed / invalid, seconds | after: counted / noticed / invalid, seconds (the draws stop when decided) | after, every change run (floor 100): counted / noticed / invalid, seconds | the test stage alone |
|---|---|---|---|---|---|---|
| python | 11 | 20 | 11 / 11 / 0, 10 s | 7 / 7 / 0, 8.5 s | 11 / 11 / 0, 12 s | 2.5 |
| go | 16 | 10 (was 12) | 12 / 12 / 0, 110 s | 6 / 6 / 0, 11 s | 10 / 10 / 0, 13 s | 9 |
| kotlin | 10 | 10 | 6 / 6 / 4, 125 s | 6 / 6 / 4, 141 s | 6 / 6 / 4, 144 s | 14 |

The cost is one run of the tests per counted change plus the invalid ones: a gate run that gets as far as the mutation stage gains about `max` times the cost of one
mutant. Python's tests are fast, but a suite with a slow test pays it at every change (a real build's suite took 6 s a run and its check 123 s: now the draws stop when decided, and `budget_s` = 150 s ends them once five changes are counted, judging those). Measured on the python fixture with the sandbox on, the mutation stage alone: 14 s with the fast tests (decided green on 7 of 7, as before); with one test that sleeps 40 s (a run of 43 s) 179 s, 7 of 7 noticed, decided green (the first version of the budget: 172 s, 5 of 5, stopped by the budget); and with the tests of the pure layers deleted and the floor at 100, where the first version stopped at 165 s with 3 of 3 counted and **passed**, 248 s, 5 counted, 3 noticed, red. The seeded defect `mutation/slow-test-weak-suite` is that last case and takes 258 s in `stacks check`; Kotlin pays for the compiler at every change and has only six compilable sites in its fixture, so nothing is saved there (125 s before, 141 s after: the difference is the variation between runs of Gradle on this machine); Go no longer does (the standard library and the unchanged packages come from the shared cache: 110 s became 11 s, with the same changes noticed). A build that only
rewrites its tests and gets no further than the test stage pays nothing; `stacks check` mutates the fixture once (not the warm run, not every green defect) and the defects that expect `stage: mutation`.

**The survivors of the fixtures.** Python: all eleven changes are noticed (the first measurement had two survivors, `10**12` written as the constant `MAX_AMOUNT_CENTS` in
the tests: a test that imports the limit from the code checks that the code equals itself, so the fixture's tests now state the boundary as the literal `10**12`).
Go: the first measurement noticed 11 of 12; the survivor was the same constant (`MaxAmountCents` as `1_000_000_000_000` became `1_000_000_000_001`, and the tests said
`domain.MaxAmountCents + 1`); the tests now say `1_000_000_000_001` and `1_000_000_000_000`. Kotlin: all six counted changes are noticed; the four invalid ones are
`id == null` and its three neighbours in `Event.kt`'s `when`, which become `!= null` and no longer compile (the smart cast the next branch relies on is gone), and the `invalid`
pattern (`^e: ` and the `:compileKotlin` task failure) drops them. No equivalent mutant was found in the fixtures.

**What it does not prove.** A survivor can be an *equivalent mutant* (the change makes no difference to any behaviour: `x >= 0` for `x > 0` where `x` is never 0, a change in a branch that
returns the same value), which is why the floor is 60 and not 100 and why the message says "or remove the code". A test that compares the source text with a stored copy, or asserts on
the line a change touches, notices every change and proves nothing: the review is told to refuse it, and nothing mechanical does. A suite that passes whatever the code does (a `conftest.py`
that turns failures into passes, a runner that reports what it did not run) cannot notice a change, so the check is red for it even with its marker and the stack's guard taken away
(`MutationOfASwallowedAssertion`). **The floor is a floor on a sample of the pure layers.** It does not require that those layers have tests of their own (a change counts as noticed when any test fails, so the adapter and CLI tests of the python
fixture notice seven of the eleven changes of `domain/` with `test_domain.py`, `test_use_cases.py` and `test_properties.py` deleted: green at the default floor, with the coverage floor holding too), and it sees nothing outside them: a build that keeps its
logic in the adapters or the entry point has few or no places to change, and passes with `nothing to change` or on a handful. No gate sees that; the review is told the numbers and asked. The adapters are not changed: their tests need a database or files and are slower, and the coverage floor and the review stay their layers. And the
changes are only the ones a token swap makes: a missing call, a removed `return`, a wrong field name are not tried.
