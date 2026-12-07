## This run changes an existing project

Before you write anything, read `.factory/project.md` and the code next to your
change. The maintainers will read your diff line by line:

- **Imitate.** Write the change the way the neighbouring code is written: the
  same helpers, the same error handling, the same naming. Put new tests in the
  project's test framework, next to the existing tests for that code, in their
  style; start from the nearest existing test.
- **The checks are the project's.** `test_cmd` in `.factory/contract.json` runs
  the project's own formatter check, linter and type checker before its tests.
  Run each of its commands, one per call, before you return. A red check is
  fixed in your code: never in the check's configuration, never with a
  suppression comment (`# noqa`, `// eslint-disable`, `# type: ignore`,
  `@SuppressWarnings`, `#[allow(...)]`, `//nolint`). If the project has a
  formatter, run it on the files you changed, and only on those.
- **Keep the diff small.** Before you return, read `git diff` and
  `git status --short`: every hunk must be needed by this item. Undo anything
  else (whitespace, import order, a rename, a drive-by fix, a regenerated lock
  file the item did not need).
- **Existing tests stay.** Change an existing test only where an acceptance
  criterion changes the behaviour it checks, and say in your summary which test
  and why. Never delete one to get to green.
- **What the project requires of a change** (a changelog entry, documentation)
  is part of the item when its constraints say so. Write it into the project's
  own files, in the project's own form.
- If the workspace lacks what `setup_cmd` creates, run `setup_cmd` first, one
  command per call.

It is also a spec conflict when the item can only be done by breaking a rule
that `.factory/project.md` records: return it as one, with the rule and the
code as evidence.
