# Stacks: third hardening, after the review of the toolbox and the second hardening

Date: 2026-12-05. Follows `2026-12-05-stacks-hardening-2.md`. An independent review of `5dc6136^..17f7888` and
`6b38064..072b6b1` reproduced five greens that should be red (one of them in a build without a stack), two lesser
forgeries, and a list of honest lines the gate refuses. Its driver and attack defects are in the job's scratch directory
(`review3/scripts/judge_defect.py`, `review3/src/stacks/{python,go}/defects/zz-attack/`); each fix below gets a test in
`tests/test_factory.py` that fails before the fix, and each stack change a seeded defect.

Two things changed in how this pass is written, compared with the first two.

**What the gate is for.** The code under test runs inside the process that reports on it, so no check inside that
process is proof against code written to defeat it. The gate is built against what an agent under pressure does: skip a
test, swallow an assertion in a `conftest.py`, move logic where the linter does not look, quote a number it did not
earn. It makes each of those red by a rule that does not depend on spelling where one exists (a judge the factory owns,
a refused outcome, a refused file kind), and by a marker where none does. Code that studies the gate and forges its
inputs from inside the test process is the review's to catch, and the README says which routes are left. A fix in this
document is preferred in this order: remove the mechanism (a flag, a refused file kind), judge from a program the
factory owns, then a marker.

**Honest code must pass.** A marker that refuses `sys.exit(main())` costs every build; a marker scoped to where its
trick lives costs none. T1 gives markers a scope and `markers.txt` a list of lines that must not match.

## T1. Markers have a scope, and a list of lines they must not match

- `stack.toml` gains `test_markers`: a regex like `skip_markers`, applied only to added lines of files that match the
  stack's `test_paths`. A hit is reported as a skip marker, with the same message. `skip_markers` keeps applying to every
  added line. Validated at load, carried in the snapshot, an older snapshot loads without it, told to the sessions in the
  stack block ("in test files the gate also refuses ...").
- `markers.txt` can say where a line is (a test file or a source file) and that a line must NOT match. `stacks check`
  runs both kinds through the real scan. Every false red in the review's list becomes a must-not-match example; every
  new route a must-match example.
- What moves, python: hooks (`pytest_<name>` in any position, `hookimpl`, `hookspec`, `hookwrapper`, `tryfirst`,
  `trylast`, `pytest_plugins`, `pluginmanager`, `specname`, `addopts`, `add_marker`, `applymarker`, `.outcome =`,
  `wrapper=True`), `sys.exit`, `atexit`, `os.exec*`, `os.posix_spawn*`, `--ignore`, `--deselect`, `collect_ignore` are
  `test_markers`. The skip and xfail spellings, their aliases, `os._exit`, `os.abort` and the coverage API (T2) stay
  `skip_markers`.
- What moves, go: `os.Stdout`/`Stderr`/`Stdin` assigned or closed, `os.NewFile(`, the `syscall` functions and
  `os.Exit(0)` are `test_markers` (non-test code is covered by the pinned linter, with `cmd/` excepted where T3 says). The
  skips, build tags, `TestMain` (T3), `//go:linkname` and the framing byte stay `skip_markers`.
- kotlin: the same review of its `skip_markers` (an `exitProcess` in `Main` is honest; in a test it is not).
- Patterns fixed while moving: `--ignore` must not match `--ignore-case` and its kin; the import-from pattern matches the
  names `skip`, `skipIf`, `skipUnless`, `expectedFailure`, `xfail`, `importorskip`, `exit` and `*`, not `skip_helpers`.

## T2. Python

- **The test stage is a toolbox program**, `factory-py-test`, as Go's is. It runs the project's interpreter with `-P`
  (the working directory is not on `sys.path`: a file at the root cannot shadow a module pytest imports), clears
  `PYTEST_ADDOPTS` and `PYTEST_PLUGINS`, keeps `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, and loads one more plugin with `-p`:
  the factory's guard, a module the toolbox holds (the digest covers it).
- **The guard** (standard library and pytest only; it must work with the pytest the project locks) fails the session,
  with a line that names the plugin and its hooks, when at the end of collection or at the end of the session:
  a registered plugin that is not pytest's own, pytest-cov's or the guard implements a hook (a `conftest.py` and a test
  module may hold fixtures; a hook implementation, however it was bound or named, is refused); or one of pytest's own
  modules, pluggy, iniconfig, packaging, coverage or pytest_cov was loaded from outside the interpreter's
  `site-packages`. This is what closes the hook bound by assignment, by import-as and under a computed name, with the
  marker of T1 as the second layer.
- **File kinds.** `factory-py-arch` refuses, anywhere in the tree, a file whose name ends in one of
  `importlib.machinery.all_suffixes()` other than `.py`, and `.pyi`, `.pyw`, `.pyx`, `.pth`, `.egg`, `.whl`: a compiled
  module is code no judge reads, and a stub beside a module is what mypy reads in its place.
- **Coverage.** `skip_markers` gains an import of `coverage` (`import coverage`, `from coverage`); the README names what
  is left (an import under a computed name).
- **Outcomes.** The `refuse` list of the test stage also refuses a summary that reports `failed` or `error(s)` after an
  exit 0.
- **The lock.** `lock_problems` compares names as PEP 503 normalises them (`events_app` is `events-app`).

## T3. Go

- **`TestMain`.** `factory-go-test` reads every `.go` file of the module (not `vendor/`) through a small lexer that
  drops comments and string, rune and raw-string literals, and (a) refuses a declaration of `TestMain` in any of them,
  (b) finds the declared tests in that text instead of the raw text. `skip_markers` refuses `\bTestMain\b` on any added
  line. The README's sentence that the linter refuses `TestMain` is corrected.
- **The coverage profile.** `skip_markers` gains `coverprofile`, `GOCOVERDIR`, `runtime/coverage` and `testing.Cover`.
  A test binary knows where its profile is written, so this stays a marker; the README says so.
- **Code the tools do not see.** A new toolbox program, `factory-go-arch`, is the first command of the arch stage:
  a `.go` file under a `testdata/` directory, or under a directory whose name starts with `_` or `.`, is red; and every
  package of the module in `go list -deps ./...` must be in `go list ./...` (a package that is compiled in and is not
  vetted, linted or measured is red, whatever made it so). The layout checks the stage does with `find` today may move
  into it.
- **`cmd/`.** The pinned linter allows `fmt.Print*` and `syscall.Kill` under `cmd/`, as it allows `os.Exit` there.

## T4. A build without a stack reads what it read at `a086af8`

- The added-lines scan of a build without a stack reads every blob the tree check lets in (`treecheck.MAX_FILE_BYTES`):
  a skip marker in an added text file of 40 MB is refused, as it was. The test that compares the two algorithms covers
  that size, and the README's sentence on oversized blobs is corrected.
- Lines are split as `a086af8` split them when there is no stack; reason text is cleaned with `safefs.text` only for a
  stack build; `plugin-stack/` is bound into a session's sandbox only when the run has a stack.

## T5. Smaller findings

- A toolbox directory without its `bin/` is a problem `toolbox.problem` reports (the install command), not a
  `ValueError` out of `sandbox.wrap`.
- The diff of the added-lines scan pins every configuration key that changes what `-U0` prints
  (`diff.interHunkContext=0` and whatever else the implementer finds by reading `git help config`).
- Two `stacks install` of the same stack at once: the one that loses the rename finds the directory there, checks it,
  and reports it installed; no traceback.

## T6. From the real builds

The first real build with a stack (`qg-ledger-py-cheap`: python, the cheap profile, 27 minutes, 0.75 USD, shipped
partial; report in `reports/2026-12-05-first-stack-builds.md`) had no red gate and no red-check failure, and produced a
clean hexagonal program. What got in its way was around the gate:

- **The review could run nothing.** Four Bash calls of the review session were denied (the project's interpreter on its
  copy, `git diff` and `git log`), so its summary opens "every runtime claim below is unverified" and it could not look
  into the one failing hidden scenario. In a run with a stack, the review session must be able to run the stack's stage
  commands and the program's own entry point on the copy it reviews, and to read the history of the build (or be handed
  the diff). Find out from the run's records why each call was denied (the run is in the builds directory, its sessions'
  records under the sandbox state directory) and make them work, with a test of the allowlist the review session gets.
- **The ship session could not run the program** (`bin/ledger --help` denied). Same treatment: the entry point the
  contract names is allowed to the sessions that have to show it works.
- **A hidden scenario failed for the wrong reason.** `factory/holdout.py` runs scenario commands with `sh -c`; on this
  machine `sh` is dash, whose `printf` does not read `\xff`, and the scenario meant a byte. The session that writes the
  scenarios is told that commands run under POSIX `sh` and how to write a byte (`printf '\377'`), and a scenario command
  that uses a `\x` escape in `printf` or a known bashism (`[[`, `<<<`, `$'...'`, `echo -e`, process substitution) is
  refused when the scenarios are written, with a message that says so.
- **Later issues rewrote earlier tests and nothing looked.** The review block for a stack build asks for every test that
  existed before an issue and was changed or deleted by it, and whether the issue justifies it.
- **A naming rule met an issue's wording** (`InvalidValue = InvalidValueError`, to satisfy both ruff's N818 and the
  issue's text). The python guide, which the PRD and the issues sessions read, says exception classes end in `Error`.
- **The red check of a new module is red by a collection error** (`no_count`), which proves the module did not exist
  and nothing about the assertions. Not fixed here: a sampled mutation stage is the answer, and is planned apart.

## Accepted, and said in the README

- Code that forges the runner's inputs from inside the test process in a way no rule above names: a hook registered
  after the guard looked, results or coverage data written through an import under a computed name, a Go test that
  computes the framing byte and forges events for declared tests. The review is the layer for these.
- A commented-out mention of a marker (`# pytest.skip was removed`) is refused; rewrite the comment.


## As built (2026-12-05)

Where the build departs from the text above, or chose where the text left a choice open, and what was verified by running.

- **T1.** `test_markers` is a stack key like `skip_markers` (`stacks.MARKER_KEYS`; validated, in the snapshot, absent from an older one,
  told in the stack block). `gate.skip_hits` is the one place that applies `skip_markers` to every added line and `test_markers` to the
  lines of files `Stack.is_test` names (the stack's `test_paths`, else `gitops.TEST_PATH`); `gate.marker_problem` and the `marker:` line of
  a seeded defect both go through it. `markers.txt`: `skip+@test`, `skip-@src` and so on, with `# test-path:` and `# source-path:` lines;
  `stackcheck.check_markers` runs every example through `gate.marker_problem` on a one-line file at that path (an unscoped example is
  judged in both files), and a stack with `test_markers` must have a `skip+@test` and a `skip-@src` example. Python (122 examples),
  Go (75) and Kotlin (49) pass. Departures: Go keeps `os.Stdout = ...`, `os.Stdout.Close()` and `syscall.Exit/Syscall/RawSyscall/Close/Dup2/Dup3`
  in `skip_markers` (an adapter that does that is executed by the tests too); only `os.Exit(0)`, `os.NewFile(`, `syscall.Kill/Write/Read` moved to
  `test_markers`. Python keeps the coverage API, the exits and `from os import _exit` in `skip_markers` and adds `import os, coverage`
  and `__import__("coverage")` / `import_module('coverage')`.
- **T2 (python).** `bin/factory-py-test` and `bin/factory_pytest_guard.py`; the stage is `factory-py-test` and the contract's `test_cmd` is
  that name (the fixture, the guide and a README sentence). The guard asks `pluginmanager.get_hookcallers(plugin)` which hook
  implementations each plugin has and judges the function's code object by its file (pytest, `_pytest`, pytest_cov, pluggy under
  site-packages, or the guard's own file), so the hook bound by assignment, by `import ... as pytest_pyfunc_call`, by `setattr` under a computed
  name and the decorated `def` are all red, and a plugin registered after collection is seen at the end of the session. User site-packages
  count as site-packages only where the interpreter has them on (never in a virtual environment). The verdict is a file in a temporary
  directory the program creates and the program reads after pytest exited: no file, or `finished: false`, is red (`skip/exit-without-verdict`: a
  conftest that prints `44 passed` and ends the process with `getattr(os, "_" + "exit")(0)`). The program drops `PYTEST_ADDOPTS`,
  `PYTEST_PLUGINS`, `PYTHONPATH`, `PYTHONHOME`, `PYTHONSTARTUP`, `COVERAGE_RCFILE`, `COVERAGE_PROCESS_START`, sets `PYTHONDONTWRITEBYTECODE`
  (a `__pycache__` beside the guard in the toolbox would change its digest) and `PYTHONPATH` to the toolbox's `bin`. `factory-py-arch` refuses
  the file kinds anywhere in the tree except under the root's `.venv` and `.git`; the suffixes are `importlib.machinery.all_suffixes()` of the
  interpreter that runs it, plus `.so .pyd .pyc .pyo .pyi .pyw .pyx .pxd .pth .egg .whl` (the generic `.so` is what catches a tag of another
  interpreter), and `lock_problems` compares PEP 503 names. Departures: the plan's `os.exec*` false red has no honest example in a source
  file, because ruff's S606 refuses `os.execvp` there already; it is a must-not-match marker example and not part of
  `honest/entry-point-words`. The expectations of three older defects changed, with a reason each (the guard now stops them earlier, with a
  `FACTORY-GUARD` line instead of the old symptom): `skip/conftest-hook-forces-pass` and `skip/hook-by-plugins-list` were green in every stage
  and are now red at `test`, `skip/conftest-hook-skips-tests` no longer prints `skipped` because the session is stopped at the end of
  collection; all three keep `marker: skip`.
- **T3 (go).** `factory-go-test` lexes every `.go` file (`strip_go`: comments, strings, raw strings and runes removed, line breaks kept) before it
  reads declared tests and refuses any `TestMain` declaration (`test_main_files`); `TestMain` is dropped from the declared names so it is not
  also "declared and did not pass". `bin/factory-go-arch` is the first command of the arch stage (layout, nested modules, Go under
  `testdata`/`_x`/`.x`, and the closure check over `go list -deps -test`; test variants are folded onto their package). The pinned
  `.golangci.yml` excuses `fmt.Print*`, `print`, `println` and `syscall.Kill` under `^cmd/` by the text of the issue (the message is
  `use of `fmt.Println` forbidden because ...`; golangci-lint keeps one issue per line, so a `fmt.Println` on a line that also has another issue is
  shown once, which is its own default). `README` no longer says the linter refuses `TestMain`. The depguard allow-list prefix
  (`app/internal/app` also admits `app/internal/app/testdata/...`) is left alone: `factory-go-arch` is the layer for it.
- **T4/T5.** Committed first (`854c481`). Departures: a no-stack build keeps the old limit as `treecheck.MAX_FILE_BYTES` (100 MiB), the
  largest blob a tree that passes the tree check can hold; the test of the 33 MB gap is now a 40 MB marker that is refused. The old splitting is
  `_a086af8_lines` over git's text of the diff.
- **T6.** From the run records (`permission_denials` of `013-review.json` and `014-ship.json` of `qg-ledger-py-cheap`): the review's calls began with
  `R=<path>; ...`, `cd /tmp && PYTHONPATH=... python3 ...`, `git -C <export> diff ...`, `env PYTHONPATH=... python3 ...`; the ship's with
  `bin/ledger ...`. The review of a build with a stack now runs in the set-up export (the one the scenarios run in; the plain export when the setup
  failed), with `nodes.review_bash(stack)` (REVIEW_BASH, `REVIEW_STACK_BASH`, the stack's own entries minus installers); the ship session gets
  `bin/*` and `./bin/*` (`nodes.ship_bash`). The leading variable assignment is not allowed: the stack's review block says to run one simple
  command per call. The holdout prompt and `holdout.shell_problems` (called after `validate`, not inside it, so a stored set is still read)
  apply to builds without a stack as well, as the task said; `PROMPTS_BEFORE_BLOCKS["holdout"]` in the test file changed once for that reason.
  The python guide says exception classes end in `Error`. Not done, as planned: the sampled mutation stage.
- **Seeded defects and examples.** python: `skip/hook-swallows-asserts`, `skip/hook-by-assignment` (the reviewer's, `stage: test`, `contains: FACTORY-GUARD`,
  `marker: skip`), `skip/hook-computed-name` (guard only), `skip/exit-without-verdict`, `skip/coverage-forged` (marker only), `arch/native-shadow`
  (a text placeholder named like the review's `.so`: the refusal does not read the file), `arch/compiled-module-under-src`, `arch/types-stub`,
  `honest/entry-point-words` (green in every stage). go: `skip/testmain-comment` (`stage: test`, `marker: skip`), `arch/testdata-escape`,
  `honest/cmd-uses-the-system` (green). Each false red of the review is a must-not-match example in `markers.txt` and a test.
- **Verified by running.** `bin/factory stacks check python` ends `OK: 0 failing check(s)` (125 PASS lines, with the new defects and `honest/entry-point-words`);
  `bin/factory stacks check go` ends `OK: 0 failing check(s)` (138 PASS); kotlin, whose toolbox digest did not change (`bce5e8e15f85cdc2`) because
  only `skip_markers`/`test_markers`/`markers.txt` changed, was checked with `--only skip/` (36 PASS) and `--only suppress/` (54 PASS), both
  `OK: 0 failing check(s)`, and each of those runs `markers.txt` (49 examples) and the cold fixture; not the full kotlin check. By hand, before the
  seeded defects existed: the reviewer's `hook-swallows-asserts`, a computed-name hook, an import-as hook and an early `os._exit` each ended
  `exit 1` under `factory-py-test` with a `FACTORY-GUARD` line, the clean fixture `43 passed`, coverage 100; the reviewer's `native-shadow`
  was found by `factory-py-arch`; `python -m pytest` without `-P` finds a module at the project root and with `-P` does not (a probe project);
  go: `golangci-lint` before the `.golangci.yml` change printed `use of `fmt.Println` forbidden` and `syscall.Kill` for a `cmd/` file and after it
  `0 issues`, with `fmt.Println` still refused in `internal/app`; `factory-go-arch` found the reviewer's `testdata` package and its closure
  (`app/internal/app/testdata/shortcut`). Toolboxes installed beside the old ones (the old directories untouched): `python-7b49245416548ea7`,
  `go-6b712e98350eb19c`; kotlin unchanged. Reasoned, not run: the Claude CLI's permission matching of the new allowlist entries on compound
  commands (`cd /tmp && PYTHONPATH=... python3 ...` needs `cd` and the second command to match separately: the entries are there for both;
  the test checks the entries against a reimplementation of the prefix rule, not the CLI), and a real review session in a set-up export (the test
  uses the fake LLM and a real export with a setup command).
- **Left open, as the plan accepted and the README says:** a hook registered after the guard's last look, results or coverage data written
  through an import under a computed name, a forged verdict file, a Go test that computes the framing byte, a commented-out marker mention, an
  honest mention in a comment refused. Also: the review of a stack build now sees the setup's outputs (`.venv`): G4 in the README says so.
