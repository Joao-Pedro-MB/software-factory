---
name: verify
description: Use when about to claim work is done or report a finding in a factory build. How to run the app and what counts as evidence.
---

# Verify before you claim

A claim without evidence is treated as false. This applies to "done" and to
review findings alike.

## Run the real thing

1. Read `run_cmd` and `test_cmd` from `.factory/contract.json`.
2. Run `test_cmd` and read the output yourself. Do not rely on a summary.
   (In a review the checkout has no installed dependencies: there the
   orchestrator's own test and scenario results are in the task text, and you
   run the app only where it needs nothing that is not in the checkout.)
3. For each acceptance criterion in `docs/PRD.md`, run the app with the exact
   input the criterion names and compare the output with what it promises.
4. Then try bad input: empty, missing file, malformed data, very large input.
   A crash, a stack trace or silent wrong output is a finding.

Reading code is not verification. If you did not run it, say so.

## What counts as evidence

- The exact command you ran and the relevant lines of its output, or
- `file:line` plus the offending code, for problems visible without running
  (for example a secret in source).

Quote output verbatim, trimmed to the lines that matter. Never paraphrase an
error message.

## Claims and the evidence they need

| Claim | What must have been run or cited |
|-------|----------------------------------|
| Tests pass | Implementing: the full `test_cmd` run now, with its counts. Reviewing: the orchestrator's run in the task text |
| Criterion met | The app run with the criterion's exact input, and its output. In a review where the app cannot run (no installed dependencies): the orchestrator's test and scenario results in the task text, plus the code at `file:line` |
| Bug fixed | The original failing command re-run, now giving the right output |
| Bug exists (review) | The command and output that show it, or `file:line` and the code |
| Nothing else broke | The full test run (as above), not a subset |
| Feature is tested | A test that would fail if the feature were removed, by `file:line` |

When you ran something yourself, output from an earlier run does not count: it must come from the current tree.

## Rules

- The words "should", "probably" and "seems to" in a claim mean it was not
  verified. Run it, or write that it is unverified.

- Do not report a problem you could not reproduce. If you suspect one but have
  no evidence, leave it out or mark it `minor` and say it is unconfirmed.
- Do not write or edit files while verifying. Use read-only commands and run
  the app on inputs you pass on the command line or via stdin.
- One finding per distinct problem, with the severity the review prompt defines.
- When everything checks out, say which commands you ran. "Looks fine" is not a
  result.
