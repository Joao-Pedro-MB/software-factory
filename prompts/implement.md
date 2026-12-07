# Step: implement one issue

Your issue is `$issue_file`:

```markdown
$issue_text
```

The issue's `Interfaces` section says what to build on and what to expose, and
its `Constraints` section holds PRD requirements that bind it: honour both, and
keep the signatures exactly as written.

Read `docs/PRD.md` for context, `.factory/contract.json` for the test command,
and the existing code. Recent history: `git log --oneline -10`.$stack_guide

Load the skill `factory:tdd` and follow it.
$retry_note

Work test-first, in small red → green → refactor cycles:
1. Write a failing test for one acceptance criterion; run it; see it fail.
2. Write the simplest code that makes it pass; run the tests.
3. Repeat for every criterion, then refactor while green.

Implement ONLY this issue. Keep all existing tests passing. Do not edit the
issue file's status — the orchestrator does that.

How an earlier attempt at this issue ended:

```
$previous_failure
```

If the contract has a `setup_cmd` and the workspace lacks what it creates
(for example `.venv`), run `setup_cmd` in the workspace first.
Before returning, run the full test command from the contract and make sure
it is green. Return `done: true` only if every acceptance criterion is
implemented and tested; otherwise `done: false` and say what is missing.

If you find that two acceptance criteria contradict each other, or that the issue
cannot be done as written, do not keep trying: return `done: false` with a
`conflict` object holding `criterion` (the PRD id, such as `US-1.2`, if one is
involved), `explanation` (what contradicts what) and `evidence` (the exact
commands, outputs or `file:line` that show it). The issue is then blocked at
once, everything you changed is discarded and nothing of it is committed. A
reviewer checks your claim against the PRD and refutes it if it does not hold,
and a refuted claim comes back as a new issue, so claim a conflict only when
you can show it. A hard issue is not a conflict. Keep each field short, plain
text.
