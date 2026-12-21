# Step: scaffold

Read `docs/decisions.md` and `docs/PRD.md`. Set up the project skeleton and the
test harness — no features yet:$stack_guide

1. Create the directory layout, package/manifest files, and install dev
   dependencies locally (the checks do not use them: see `setup_cmd` below).
2. Add ONE real smoke test (e.g. the package imports / the CLI prints help) and
   make it pass. It asserts only what the scaffold itself guarantees (the package imports, the entry point exists),
   never a behaviour that an issue will define (what `main()` returns, what a command prints, an exit code).
3. Write `.factory/contract.json`:
   ```json
   {
     "test_cmd": "<single non-interactive command that runs ALL tests from the repo root>",
     "run_cmd": "<how a user runs the app>",
     "install_cmd": "<README text: how a fresh clone installs deps, or empty; never run>",
     "setup_cmd": "<optional: installs the dependencies the tests need, see below>",
     "test_count_regex": "<optional: regex with one capture group = number of passing tests>"
   }
   ```
   `test_cmd` must exit 0 when green and print a count of passing tests (pytest,
   `python3 -m unittest -v`, `node --test`, vitest and jest output are understood
   automatically; otherwise provide `test_count_regex`). If you use a venv, call
   it explicitly, e.g. `.venv/bin/python -m pytest -q`.
   Every check (the tests, the hidden scenarios, the review) runs in a clean
   checkout of the staged tree (what git would commit from your workspace),
   never in your workspace: nothing you installed in the workspace exists
   there, and a git-ignored file is not there either. The orchestrator exports
   the files of the staged tree into a fresh directory, runs `setup_cmd` there
   once (in the checkout root, with network), and then runs `test_cmd`,
   `run_cmd` and the hidden scenarios from that checkout with no network and an
   empty home. (The reviewer's own session gets a checkout without the setup.)
   Anything they need beyond the toolchain listed in the task, such as a
   virtualenv or `node_modules`, must be produced by `setup_cmd`, INSTALLED INTO
   THE PROJECT DIRECTORY (never `~` or a global install). `setup_cmd` is optional:
   leave it out when nothing needs installing. Use only the environment tools the
   toolchain section reports as available: where it says `python venv:
   unavailable`, use uv, e.g. `uv venv .venv && uv pip install --python
   .venv/bin/python -r requirements.txt`, and call `.venv/bin/python` from
   `test_cmd` and `run_cmd`; for node, `npm ci`. Keep `.venv/` and `node_modules/`
   in `.gitignore`, and commit the lock file the install reads. Anything else the
   tests need must be tracked by git or created by the tests themselves.
   `install_cmd` is only text for the README and is never run: it does not
   replace `setup_cmd`. If the tests or the app need what it installs, put the
   command in `setup_cmd`: a red gate on a contract that has an `install_cmd` and
   no `setup_cmd` says so, and the factory report notes that nothing was
   installed in the checkout. The only keys allowed in the contract are `test_cmd`,
   `run_cmd`, `install_cmd`, `setup_cmd` and `test_count_regex`; any other key
   makes the gate red.
4. Static checks. Set up the toolchain's own linter and type checker, install
   them with `setup_cmd` like any other dependency, and chain them before the
   tests in `test_cmd` with `&&`, so that a red check stops the chain and the
   gate is red. The contract is pinned at scaffold: no later session can drop
   them, so choose checks you can keep green. Examples: for Python,
   `ruff check . && mypy . && <tests>` (or `pyright`); for node, `eslint .
   && tsc --noEmit && <tests>` (a `tsconfig.json` with `allowJs`/`checkJs`
   for plain JavaScript, `@types/node` installed and `"types": ["node"]` when
   the code uses node modules); for another toolchain, its standard linter
   and type checker, or just the linter when it has no type checker. Start
   from a permissive configuration that the smoke test passes (a few rules
   that catch real errors beat a strict set that blocks every issue) and
   commit the configuration files. Both must exit 0 on the scaffold. Installs
   run under the release-age cut-off, so do not ask for a version published in
   the last week: let the resolver pick, or pin an older release. The tests'
   own summary line must still be printed (the count is read from it) and
   there is no new key: the checks are part of `test_cmd`, the installs part
   of `setup_cmd`.
5. Run the test command yourself and confirm it is green.

Return a short summary of the layout and the test command.
