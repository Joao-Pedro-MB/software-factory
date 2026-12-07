
## The checkout and the history in a build with a stack

This checkout is a copy of the committed tree in which the orchestrator has already run the project's setup: the virtual
environment (or `vendor/`, or the build cache) is there, and the stack's tools are first on your PATH. Where the
paragraph above says that nothing is installed in it, this applies instead: you may run the program (`run_cmd` of
`.factory/contract.json`, or the entry point under `bin/`) and the stack's stage commands on it, and write the inputs you
need under the checkout (nothing you write outlasts the session). Do not install anything. One simple command per
call works best: from the checkout root, no `cd`, no `git -C`, no variable assignment on a line of its own (a variable in
front of a command, `PYTHONPATH=src .venv/bin/python -m app ...`, is allowed). `git diff <baseline>..HEAD`,
`git log` and `git show` read the build's history here (`<baseline>` is the commit named under "Changes" above).

Add to "Check, in order", item 3 (test quality): for every test that existed before an issue and was changed or
deleted by it, `git log --diff-filter=MD --name-status <baseline>..HEAD -- tests` (or the stack's test directory) lists
them, and the list under "Existing test files edited after they were first committed" names the ones the orchestrator
saw edited. Say for each whether the issue that touched it asked for the change: a test changed to make the new code
pass, an assertion weakened or a test removed without the issue naming it, is a `major` finding with the diff as evidence.

When the stack section lists a mutation check, the orchestrator has already changed the code one token at a time (a comparison, an
arithmetic or logical operator, a boolean or integer literal) and required most of the changes to fail some test. That shows the tests
fail when the code changes; it cannot show that they fail for the right reason. In item 3 a test that reads a source file and compares its
text, or counts its operators, with a stored copy, a test that asserts on the line a change touches and not on what the code does, and a
test whose only job is to fail when anything changes, is a `major` finding with the test as evidence: it is what the check was passed by,
not what the check is for.

## Design review for this build's stack

Dispatch `factory-stack:design-reviewer` together with the other three subagents.
Add to "Check, in order":

5. **Design** — for each design-reviewer finding, open its `path:line`,
   confirm the quoted code is there and the consequence follows from it, and
   drop the finding if either fails. For a design question that no gate stage
   decides, this item replaces "do not report ... what a linter would catch";
   formatting, size and complexity limits, unused code, import direction and
   coverage stay the gate's.

A design finding is `major` only with `path:line` evidence AND one of: a
change the PRD already requires would need edits in several places (name
them); two implementations of one port disagree on its contract (quote both);
an invariant can be violated through the public API (the command, or a test
sketch with input, call and resulting state). Every other design finding is
`minor`, whatever principle it names.

Write each design finding so it can become an issue as it stands:
- When the fix keeps behaviour (the reviewer's kind `refactor`):
  set `kind` to `refactor` and name the principle and the place in `title`. In
  `detail`, give the consequence, the smallest refactoring, and this sentence:
  "Behaviour does not change: existing tests stay green through every step and
  no behaviour is added." In `evidence`, give the place as `path:line`, the path
  exactly as `git ls-files` prints it (relative to the repository root, for
  example `<dir>/<file>:42` with a directory and a file of this repository, not
  an absolute path), then the quoted code and the proof. The place must be a
  source file: a `major` finding of this kind whose `evidence` names no
  `path:line` of a source file that exists in the repository (a Markdown file,
  a manifest or lock file, and `.factory/` do not count) is reported as
  `minor`. The orchestrator files it as a refactoring issue.
- When the fix changes behaviour (the reviewer's kind `fix`, an invariant the
  public API can violate): report it as a Correctness finding, leave `kind` as
  `fix` (the default) and put the reproducing command or test sketch in
  `evidence`, so that its fix starts with a failing test.
