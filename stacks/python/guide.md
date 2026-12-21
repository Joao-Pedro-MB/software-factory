# Stack: python

The factory judges a Python build with five stages: `format`, `lint`, `types`, `arch`, `test`. Their commands and the
tool configuration are the factory's. You make the project conform; you do not change them.

## Layout (fixed: the `arch` stage depends on it)

```
pyproject.toml  uv.lock  .gitignore  .factory/contract.json
src/app/__init__.py
src/app/domain/        entities, value objects, invariants. Pure: no I/O, no driver, no framework.
src/app/application/   use cases, and the ports they need declared as typing.Protocol. Imports domain only.
src/app/adapters/      SQLite/files/HTTP/CLI parsing implementing the ports. Imports application and domain.
src/app/__main__.py    composition root: the only module that builds adapters and passes them to use cases.
tests/                 test_*.py (no __init__.py needed)
```

Assertions live in `tests/` (its `conftest.py`, helpers and data included): the factory puts every file there back as the last commit had it when it
checks that an attempt kept the earlier tests, and a file under `src/app/` that imports `pytest`, `unittest`, `hypothesis` or `doctest` is refused.

Python lives only in `src/app/` and `tests/`: a `*.py` anywhere else (a `logic.py` at the root, a `scripts/` directory) is refused,
because no stage would look at it. `src/` holds only `app`. So is a file of a kind no judge reads, anywhere in the tree: a compiled
module (`*.so`, `*.pyd`, `*.pyc`), a stub (`*.pyi`: mypy would read it in the place of the module beside it), `*.pth`, `*.egg`, `*.whl`. The project is a `virtual` uv project: `pyproject.toml` has no
`[build-system]` (and `uv.lock` therefore lists the project as `virtual`). Every package in `uv.lock` must come from
https://pypi.org/simple: a path, git or other-index dependency is refused (installing one runs code the build wrote).

The import package is always `app`. Dependencies point inward: `adapters -> application -> domain`. Why: the domain stays
testable with no database and the storage engine can change without touching rules. `arch` enforces it: a fourth
package under `app/` is refused, nothing may import `app.__main__`, `app.domain` may not import `sqlite3`, `os`, `csv`,
`json`, `logging`, `click`, `requests`, `pydantic` or similar, and `app.application` may not import a driver or `click`.
Declare what a use case needs (a store, a clock) as a Protocol in `application/ports.py`, implement it in `adapters/`.

## Contract: write `.factory/contract.json` exactly like this

```json
{
  "stack": "python",
  "test_cmd": "factory-py-test",
  "setup_cmd": "uv sync --locked --all-groups",
  "run_cmd": "PYTHONPATH=src .venv/bin/python -m app",
  "install_cmd": "uv sync --locked --all-groups"
}
```

`test_cmd` and `setup_cmd` must be these strings byte for byte (a mismatch is a red gate). Do not add `test_count_regex`.

`run_cmd` is how the hidden acceptance scenarios start your program, with their own arguments after it, and they compare the program's own exit
status with the one they expect (2 for a usage error, say): write the plain command with no `--help` and nothing after it, and let the program
return its status (`raise SystemExit(code)` in the composition root).

## The stages, in order (the first red one ends the gate); run them from the project root after `uv sync --locked --all-groups`

`ruff`, `mypy` and `lint-imports` are the factory's own copies, installed outside the project; they are first on your PATH, so
run them by bare name exactly as below (the gate does the same). The project does not declare them: its dev group holds
`pytest`, `pytest-cov` and `hypothesis`, which must import the project's dependencies and so live in `.venv`. Do not add
`ruff`, `mypy` or `import-linter` to `pyproject.toml`, and do not put a program of those names anywhere in the project: no stage
would run it.

| stage | command | what it rejects |
|---|---|---|
| format | `ruff format --check --diff --config ruff.toml src tests` | unformatted files (fix: `ruff format --config ruff.toml src tests`) |
| lint | `ruff check --config ruff.toml --no-cache --ignore-noqa --output-format concise src tests` | unused imports/variables/arguments, blind or swallowed `except`, `print`, SQL built by string formatting, naive datetimes, cyclomatic complexity over 10, more than 5 arguments, more than 4 nested blocks, more than 50 statements in a function, commented-out code |
| types | `mypy --python-executable .venv/bin/python --config-file mypy.ini src tests` | anything `mypy --strict` rejects, plus unreachable code |
| arch | `factory-py-arch && PYTHONPATH=src lint-imports .importlinter --no-cache --no-logo` | the layout and `uv.lock` rules above, then layer and purity violations |
| test | `factory-py-test` | a failing test, no tests, coverage below 80%, any run that skipped, xfailed, deselected a test or printed a warning, and a hook of your own (see below) |

`factory-py-test` is the factory's program, first on your PATH like the other judges: it runs the project's `.venv/bin/python -P -m pytest`
with `pytest.ini`, pytest-cov and the factory's guard, no `PYTEST_ADDOPTS` or `PYTEST_PLUGINS`, and no plugin that loads itself. `-P`: the
project root is not on the import path, so only `src/` (through `pytest.ini`) and `tests/` are. `pytest.ini` makes every warning an error. A
sound run prints exactly `N passed in ...s`: a `skipped`, `xfailed`, `xpassed`, `deselected`, `failed` or `warnings` in the summary is a red
stage, whatever caused it. For a single test while you work, `.venv/bin/python -m pytest tests/test_x.py` is allowed; only `factory-py-test`
is the gate.

Lint output names rules (`too-many-arguments`, `blind-except`); `ruff rule <name>` explains one. Each stage runs
alone, offline, in a throwaway copy: nothing one stage writes is seen by the next.

## Files that are the factory's: never create, edit or delete them

`ruff.toml`, `mypy.ini`, `.importlinter`, `pytest.ini`, `.coveragerc` are copied into the project and compared byte for
byte. `ruff.toml` turns off ruff's own skipping (`.gitignore`, `.ignore`, and the default excludes such as a package named `dist`),
so every file of `src` and `tests` is judged. `[tool.ruff]`, `[tool.mypy]`, `[tool.pytest.ini_options]`, `[tool.coverage]` and `[tool.importlinter]` in
`pyproject.toml` are never read, so do not write them. If a rule is wrong for the spec, use the spec-conflict exit.

## What is rejected by scan, in lines you add

- Suppressions: `# noqa`, `# ruff:`, `# flake8:`, `# type: ignore`, `# mypy:`, `# pyright:`, `# pragma: no cover|no branch`,
  `# nosec`, `# fmt: off|skip`, `# isort:`, `@no_type_check`. Lint also runs with `--ignore-noqa` and coverage ignores
  `# pragma: no cover`, so they would not help. Fix the cause.
- Skips: `pytest.mark.skip|skipif|xfail`, `pytest.skip(`, `pytest.importorskip(`, `unittest.skip*`, `.skipTest(`,
  `collect_ignore`, `pytest_collection_modifyitems`, `--deselect`, and an import of `skip`, `xfail` or `importorskip` from
  `unittest` or `pytest` (aliased or not; `import pytest as p` too). A test that cannot pass is deleted or fixed. Lines are
  compared after Unicode NFKC folding, as Python folds identifiers, so a fullwidth letter is no way round it.
- Hooks and exits, in files under `tests/`: any `pytest_<name>` (a hook however it is defined, assigned, imported or named), `hookimpl`,
  `hookspec`, `pluginmanager`, `addopts`, `specname`, `add_marker`, `applymarker`, `.outcome =`, `wrapper=True`, `sys.exit`, `atexit`,
  `os.exec*`, `--ignore`, `--deselect`, `collect_ignore`. Tests need fixtures, not hooks, and the test stage's guard fails a run in which
  any plugin that is not pytest's own implements a hook, whatever the code calls it. The composition root ends the process with
  `raise SystemExit(code)` (`sys.exit(main())` in `src/app/` is fine) and a test checks it with `pytest.raises(SystemExit)`.
- Everywhere: `os._exit` (however imported), `os.abort`, an import of `coverage` (test code that touches the coverage data), and the names of the factory's own
  test protocol (`FACTORY-TEST-IDS`, `FACTORY_GUARD_REPORT`, `factory_pytest_guard`): a program has no reason to hold them.
- Tests may use `assert`, literals and long functions; no other rule is relaxed for them.

## Names a rule decides (write the PRD and the issues with them)

ruff's `N` rules run in the `lint` stage, so a name in the PRD or in an issue that breaks one cannot be satisfied twice. Exception classes
end in `Error` (`InvalidValueError`, not `InvalidValue`: N818); say so in the PRD's vocabulary and in each issue that names an exception,
and do not write an alias (`InvalidValue = InvalidValueError`) to keep an old wording: the issue's text follows the rule, the rule does
not follow the text. Functions and variables are `snake_case`, classes `CapWords`, constants `UPPER_CASE`, modules `lower_case`.

## A program that runs a command it was given

Run it with `subprocess.run` and an argument list, never through a shell: `subprocess.run([*shlex.split(command), str(page)], stdin=subprocess.DEVNULL,
capture_output=True, timeout=..., check=False)`. That is argv as a list (no `shell=True`, no `os.system`, no f-string handed to a shell: ruff's S602, S604 and S605
refuse them), input closed (`DEVNULL`, so the command never waits on the terminal), and a time limit (`timeout=`; `TimeoutExpired` is the command's failure to handle).
Read the exit status from `returncode`, as the PRD says what each status means. S603 (a subprocess call with a non-literal argument) is **not** selected: it cannot be
satisfied by a program whose job is to run the user's command, and lint runs with `--ignore-noqa`. Do not move to `os.posix_spawn`, `os.fork` or `ctypes` to get round
a rule: they are no better and no rule looks at them. A test may start the program with `sys.executable` the same way. `stacks/python/defects/honest/runs-a-given-command`
is an example the gate keeps green; `defects/lint/shell-true` is the red one.

## Coverage floor

`test` prints line+branch coverage of `src/app` and the gate requires at least 80.0%. A module no test imports counts as
0%, so untested code is visible. Only `if __name__ == "__main__":` and `if TYPE_CHECKING:` are excluded.

## Adding a dependency

`uv add <package>` (runtime) or `uv add --group dev <package>` (test libraries). Commit `pyproject.toml` and `uv.lock`; never
edit `uv.lock` by hand. The gate runs `uv sync --locked`, which fails when the lock does not match `pyproject.toml` or
was made without the release-age cut-off in `UV_EXCLUDE_NEWER` (keep that variable set when you run `uv`). A package
released inside the cut-off does not resolve: choose an older version. The gate has no network: whatever `uv sync` did
not install into `.venv` is missing. `.venv/` is git-ignored.

## Testing a data-intensive application in this stack

The method (what to test, and how) is the skill `factory-stack:data-intensive`; what happens to a bad record is the PRD's decision.
What is specific to this stack:

- SQLite adapters: test them against `sqlite3.connect(":memory:")` or a `tmp_path` file. Close every connection (a fixture that
  yields from a context manager); an unclosed one is a `ResourceWarning`.
- Property tests use Hypothesis (in the dev group). Few distinct ids make duplicates common. Use `@settings(deadline=None)`: the
  first example pays interpreter start-up in a cold run and a deadline would make the test flaky.
- Money and other exact decimals are `decimal.Decimal` built from a string, never from a float.
