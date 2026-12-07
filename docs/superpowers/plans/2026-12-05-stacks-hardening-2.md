# Stacks: second hardening, after the review of the hardening and the wiring

Date: 2026-12-05. Follows `2026-12-05-stacks-hardening.md`. An independent review of `a086af8..6eb4c3a` reproduced nine
ways a build is judged green when it should be red (or a build without a stack changes), and six lesser problems. Its
scripts are in the job's scratch directory (`review2/scripts/`); each fix below gets a test in `tests/test_factory.py`
that fails before the fix, and each stack change gets a seeded defect under `stacks/<name>/defects/`.

The common cause of the worst findings: the test stage runs the build's own code, and that code can change what the
runner reports. No single check closes that. The answer is layers that are each cheap, pinned and independent of how
the trick is spelled: forbid the mechanisms in source, refuse any outcome but "passed" in the report, and judge Go from
the event stream with a factory-owned program.

## R1. A stage may refuse output (new stack key)

A `[[stage]]` gains `refuse = [{ pattern = '...', message = '...' }]`. After a stage exits 0, each pattern is searched
in its output line by line; a match makes the stage red with `message` and the matching line (cleaned with
`safefs.text`, at most 3 lines). Validated at load like `metrics`; carried in the snapshot; an older snapshot loads
without it.

Use: outcomes that are legal for the runner and not acceptable to the gate, whatever source spelling produced them.

- python `test`: any summary that reports `skipped`, `xfailed`, `xpassed`, `deselected` or `warnings`.
- kotlin `test`: the count pattern requires `failed=0 skipped=0`.
- go: see R3 (its judge is a program, not patterns).

## R2. Python stack

- **Hooks.** `skip_markers` gains every way a `conftest.py` or a test module changes outcomes: a `def pytest_<name>`
  hook definition, `hookimpl`, `hookwrapper`, `pytest_plugins`, `pluginmanager`, `.outcome =`, `wrapper=True`,
  `specname`, `addopts`, `os._exit`, `sys.exit` and `atexit` in test paths. A stack build needs fixtures, not hooks; the
  guide says so. Residual, stated in the README: a hook registered under a computed name.
- **Plugins.** The test stage sets `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` and names the plugins it needs with `-p`
  (coverage, and Hypothesis's if the fixture needs it: verify by running).
- **Normalisation.** For a build with a stack, each added line is NFKC-normalised before the marker scan (Python folds
  identifiers this way; `@pytest.mark.ｓkip` is a skip). Not applied without a stack.
- **Outcomes.** `refuse` as in R1; `pytest.ini` gets `filterwarnings = error` so the summary of a sound run is exactly
  `N passed in ...`.
- **ruff discovery.** The pinned `ruff.toml` sets `respect-gitignore = false` and `exclude = []` (a tracked `.ignore`,
  a `.gitignore`, or a package named `dist` no longer hides files).
- **Layout.** The arch stage refuses any `*.py` outside `src/app/` and `tests/` (the project's `.venv/` aside).
  `test_paths` becomes `^tests/`.
- **The lock.** A factory-owned check in the arch stage (a script in the toolbox) reads `uv.lock`: every package comes
  from `https://pypi.org/simple` except exactly one, the project itself, which is `virtual`. `pyproject.toml` has no
  `[build-system]`. So the setup runs no code the build wrote, and the test runner in `.venv` is the published one.

## R3. Go stack

- **The test stage is a factory-owned program** in the toolbox (`python3`, standard library only; `python3` joins the
  stack's `tools`). It runs `go test -json` with the flags the stage has today, reads the event stream as JSON, and
  prints the failing output readably, the coverage total once, and one line
  `FACTORY-TESTS passed=<n> failed=<n> skipped=<n>`. It exits non-zero unless: `go test` exited 0; no event has
  `Action` `fail`; no test event has `Action` `skip`; every package with test files reported `pass`. `passed` is the
  number of distinct `(Package, Test)` pairs with a `pass` event whose name is top-level (no `/`) and is declared as
  `func <Name>(` in a `_test.go` file of that package. The count is `mode = "one"` on that line.
- **Coverage** is measured over `./...`, not `./internal/...` (logic moved to `cmd/` no longer escapes the floor).
- **Exit and output tricks in source.** `skip_markers` gains `func TestMain(`, `os.Stdout`/`os.Stderr` reassignment or
  `Close`, `//go:linkname`, and the literals `\x16`, `\u0016`, `\026`. The pinned `.golangci.yml` forbids, with
  type-aware `forbidigo` so an import alias does not evade it: `os.Exit` outside `cmd/`; `syscall.Exit`,
  `syscall.Kill`, `syscall.Syscall*`, `syscall.RawSyscall*`; and with `depguard`: `unsafe`, `golang.org/x/sys/...`
  everywhere, `syscall` in `_test.go` files.
- `tools` lists `gofmt`.
- The setup is `go mod vendor -e` if that is what lets a tree whose tests import a package that does not exist yet be
  set up (verify; see R5).

## R4. Links, and tracked paths under setup outputs

For a build with a stack, at the `stack_files` step (pure function over the tree's entries, in `gate.py`): the tree
holds no symbolic link and no gitlink, and no tracked path lies under one of the stack's `setup_outputs`. Red:
`<path>: a <stack> build may not contain links` / `<path> is under <prefix>, which the setup fills`. A build without a
stack is unchanged; the README says its marker scan does not follow a link.

`export.verify_setup` catches `OSError` while walking and reports `setup changed <relative path>` instead of raising.

## R5. The red check when the tests-only tree cannot be set up

A failed setup, or a failed verification after it, is not proof that a test fails.

- If the tests-only tree (HEAD + the attempt's tests + the attempt's neutral paths) cannot be set up or verified, the
  check builds it again with HEAD's neutral paths and tries once more.
- If that tree sets up: judge by its test stage as today (`red`, `not_red`, `no_count`).
- If it does not: outcome `setup_red`, which fails the attempt: "the tests cannot be set up without the
  implementation; the setup must not depend on it".
- `no_count` stays red only when the setup succeeded and the test stage printed no count (a collection or compile
  error is the honest way for a test of something that does not exist to fail).
- `factory stacks check` gains a check per stack: the fixture with its implementation files removed (tests, neutral
  paths and stack files kept) sets up, and its test stage is red. Each stack's setup must pass it.

## R6. The added-lines scan goes back to positions

`gitops.added_between` keeps reading blob pairs listed by `diff-tree -z` (H1), and takes the added lines from git's own
diff of the two blob ids (`-U0`, no textconv, no external diff), consuming each hunk by the counts of its header. A
marker moved from one test to another is an added line again.

Without a stack the result is what `a086af8` gave for every input the old parser read correctly: a binary or oversized
blob is skipped, not red. With a stack it is the `UNSCANNED` red of H1. Reason text built from a line is cleaned with
`safefs.text`.

## R7. Evidence of a refactor finding

- The export's path prefix is stripped from `evidence` before paths are looked for (review sessions see absolute
  paths); `plugin/agents/design-reviewer.md` asks for the path as `git ls-files` prints it, and reports `kind`
  (`refactor` or `fix`) and `evidence`, the words the review schema uses, instead of `type` and `proof`.
- A cited path counts only if it is source: not Markdown, not a neutral path, not under `.factory/`.
- The path pattern has no nested repetition (the `./` prefix is stripped separately); `gitops.line_counts` reads one
  blob at a time and counts newlines without decoding.
- The "Filed as a fix" note is written only when an issue is filed.
- The review block's example path names no layout.

## R8. A build without a stack gets the plugin it had

The design reviewer and the data-intensive skill move to a second plugin (`plugin-stack/`, plugin name
`factory-stack`), passed to sessions only when the run has a stack. The blocks, guides and tests name
`factory-stack:design-reviewer` and `factory-stack:data-intensive`. A variant's `plugin_dir` replaces the first plugin
only. `plugin/` is byte for byte what it was at `a086af8`, pinned by a test.

## Accepted, and said in the README

- A test that asserts almost nothing passes every layer but the review.
- The extra attempt after a hidden-scenario hint is exempt from the red check.
- A reviewer can file a behaviour change as a refactoring; nothing mechanical checks "behaviour unchanged" beyond the
  existing tests staying green and the count not dropping.
- With the sandbox off, a process the setup leaves running outlives the check after the setup.

## As built (2026-12-05)

Where the build departs from the text above, or chose where the text left a choice open:

- **R1.** `refuse` is validated at load (at most 20 entries, a regex of any group count and a one-line message), carried in the snapshot, and
  told to the sessions in the stack block; the stage is red as `stage <name> printed an outcome the stack refuses: ...`, before the count is read.
- **R2 (python).** `stacks/python/bin/factory-py-arch` (standard library) is the first command of the `arch` stage: layout, `[build-system]`, and the
  lock. `install.sh` takes the stack's `bin/` as a third argument and the `install` command names `{stack}/bin`, so the digest covers it. Verified by
  running: with `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` only `-p pytest_cov.plugin` is needed (Hypothesis runs without its plugin; its health checks are not
  part of this gate) and `filterwarnings = error` leaves the fixture green (`43 passed`). The old `lint/fake-ruff` defect is also red at the lock check
  (a unit test on its own `uv.lock`) but stays `stage: lint`, lint coming first; `arch/path-dependency-innocent` is red at `arch` alone. A tracked
  `.gitignore` hides nothing in the gate's throwaway view (no `.git` there, where ruff reads no ignore file), so `lint/gitignore-hides-source` is red with or
  without `respect-gitignore = false`; it is kept for a gate that ever runs in a repository. `.ignore` and a package named `dist` are red only with the
  pinned `ruff.toml` (checked against the old one).
- **R3 (go).** `stacks/go/bin/factory-go-test`; the stage is `export ...; factory-go-test`; the count is `one` on `FACTORY-TESTS passed=(\d+) failed=0 skipped=0`
  and the stage also has a `refuse` for a count line that says otherwise. Module path `app` is checked by the program. `go mod vendor` needs no `-e`: checked, a
  tests-only tree (even one whose test imports a package that does not exist) sets up without it, and with it a genuinely missing third-party module would
  be hidden until the offline stages, so it is not used. `-coverpkg=./...` leaves the fixture at 91.4%. `forbidigo` runs with `analyze-types`; `os.Exit` is
  excluded under `^cmd/` only; `syscall` is denied in `$test` files by depguard (so `cmd/` may use `syscall.SIGTERM`), and the skip markers name syscall
  functions, not the package. `tools` gained `gofmt` and `python3`.
- **R4.** `gate.stack_tree_problem`, at the `stack_files` step; `stacks check` runs it on the fixture.
- **R5.** `nodes.red_check` retries once with HEAD's neutral paths when the first tests-only tree does not set up or verify; outcome `setup_red` in
  `gate.RED_FAILS`. `stacks check` has the "fixture without its implementation files" check (not run with `--only`).
- **R6.** `gitops.added_between` reads `git diff -U0` per blob pair; a test class runs the `a086af8` algorithm (copied into the test module) against it.
- **R7.** `evidence.relative`, `evidence.is_source`; `gitops.line_counts` reads one blob at a time. The retro and `lessons propose` no longer reach the data
  skill (their vocabulary lists `plugin/skills` only).
- **R8.** `claude --help` shows `--plugin-dir` is repeatable, so a session gets `--plugin-dir plugin --plugin-dir plugin-stack` (`llm.build_cmd` takes a path
  or a sequence); a bench variant's `plugin_dir` replaces the first only. `plugin/` is pinned by a test that hashes its files.
- **R9.** The toolbox is bound read-only into the setup sandbox as well, with its `bin` first on PATH (`cli.Ctx.setup_sandbox`; with the sandbox off
  `export._run_setup` passes `path_first`); the git policy still gets none. The Kotlin stack needs it (Gradle comes from the toolbox).
