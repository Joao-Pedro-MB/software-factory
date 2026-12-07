---
name: tdd
description: Use when implementing an issue in a factory build. Test-first rules, what a real test is, and no shortcuts in delivered code.
---

# Test-driven implementation

No production code without a failing test first. Code this session writes
before its test is deleted and rewritten test-first; do not keep it "as a
reference". Code already in the workspace from an earlier attempt is kept, but
before building on a part of it that no test covers, write the test for it.
Such a test may pass at once; show it is real by breaking the code briefly,
seeing the test fail, then restoring the code.
Work on one acceptance criterion at a time. Never batch them.

## The loop

1. **Red.** Write one test for the next unmet criterion. Run it and read the
   failure. It must fail for the reason you expect (missing behaviour), not
   because of a typo, an import error or a bad fixture. If it passes at once,
   the test proves nothing: tighten it or pick another criterion.
2. **Green.** Write the simplest code that makes that test pass. Run the tests.
   Do not build for criteria you have not tested yet.
3. **Refactor.** With everything green, remove duplication and clarify names.
   Run the tests again after each change.
4. Repeat until every criterion of the issue is covered. One test, then its
   code, then the next test: never write all the tests first and all the code
   after.

## What a real test is

- It asserts observable behaviour through the public interface: the CLI, the
  HTTP route, the exported function. It does not reach into private state or
  structure, so a refactor that keeps behaviour does not break it.
- It uses concrete inputs and checks concrete outputs, including at least one
  bad-input or edge case per criterion (empty, missing, malformed).
- It would fail if the feature were deleted. Before writing it, name the break
  it would catch: a wrong branch, a missing side effect, a boundary. If you
  cannot name one, drop the test.
- Work out the expected value by hand from the criterion and write it as a
  literal. Never copy it from what the code printed, and never compute it with
  the code under test or the same formula.
- Do not mock the thing under test. Assert on a real result wherever one
  exists. Where the behaviour is itself a call to something external, assert
  on what was sent (the arguments), never only on the fact that a mock was
  called.
- Not real tests: `assert True`, asserting only that no exception was raised,
  and tests that restate the implementation.

## No shortcuts in delivered code

In any path this issue delivers:

- No stubs, placeholder return values, `NotImplementedError` or
  `throw new Error("not implemented")`, `pass` bodies or empty functions, or
  TODO/FIXME. An empty body is fine in an exception class definition, an
  abstract method or an interface/protocol declaration. If a criterion cannot
  be met, return `done: false` and say so.
- No broad `except` or empty `catch` that hides a failure; catch the specific
  error you expect, and let the rest surface.
- No fallback that fakes success (a default value or canned result returned
  when the real work failed).
- No branch that special-cases the exact inputs named in the acceptance
  criteria or in the tests. The code must be right for every input of that kind.
- Before writing a helper, search the repository for one that already exists.

Files with no behaviour of their own (configuration, data files, generated
code) need no test. If any other rule here cannot be kept, return
`done: false` and say which rule and why.

## Rules the orchestrator enforces

- Never edit an earlier test to make it pass. If a later issue changes
  behaviour that an old test pins, extend the test or add a new one. Edits to
  earlier test files are flagged for the reviewer.
- Never skip, xfail or delete tests. New skip markers and a falling test count
  turn the gate red.
- Do not touch `.factory/contract.json` or anything under `.claude/`.
- Do not commit, branch or change issue status. The orchestrator does that.

## Before you return

Run the full `test_cmd` from `.factory/contract.json` and confirm it is green.
Report `done: true` only if every criterion is implemented and tested.
