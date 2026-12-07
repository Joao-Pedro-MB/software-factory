---
name: diagnose
description: Use when retrying an issue whose earlier attempt failed the orchestrator's test run. Reproduce first, test ranked hypotheses one at a time, fix the cause.
---

# Diagnose a failed attempt

Do not change code until you have reproduced the failure. Do not guess.

The orchestrator ran the tests on a clean export of your staged tree:
git-ignored files are absent, `setup_cmd` ran fresh, with the default sandbox
there is no network and the home directory is empty. A failure that does not reproduce in the
workspace usually depends on one of those. This skill is for a failed test
run; when the tests were green but the issue unfinished, it is not loaded.

If the failure names a refused path, a protected file, a contract change, a new
skip marker or a falling test count rather than a failing test, there is
nothing to reproduce: fix exactly what it names, then continue with
`factory:tdd`.

## Steps

1. **Reproduce.** Take the failure shown in the task text. Find the narrowest
   command that shows it (one test file or one test, not the whole suite) and
   run it. Read the whole output, not the last line. Confirm it is the same
   failure the orchestrator saw. If a failing test does not reproduce, note
   that in your summary and go on from the output you have.
2. **Hypothesise.** Write three to five hypotheses, ranked. Each must be
   falsifiable: "if X is the cause, then changing Y makes the failure go away".
   A hypothesis with no prediction is a guess; sharpen it or drop it.
3. **Test one variable at a time.** Take the top hypothesis, make one change or
   one probe, run the narrow command, and record what you saw. Undo the probe
   after its run: a probe is not a fix. Then the next. Never stack two changes
   in one run.
4. **Tag debug output.** Temporary prints or logs carry a random tag you make up
   yourself, `DEBUG-` plus four hex characters, without brackets (`DEBUG-a4f2`
   is only an example). Before you return, search the tree for it as a fixed
   string, skipping the repository's metadata
   (`grep -rnF --exclude-dir=.git --exclude-dir=.factory "DEBUG-xxxx" .`), and
   remove every tagged line. Untagged debug output gets left behind.
5. **Fix the cause, not the symptom.** A fix that only hides the failure (a
   special case for the failing input, a swallowed error, a retry) is not a fix.
6. **Test first.** Turn the reproduction into a failing test and watch it fail
   (the red step of `factory:tdd`). Only then write the fix, and watch it
   pass. If a probe already made the failure go away, undo it, write the
   failing test, then re-apply the probe as the fix.
7. **Check.** Run the narrow command, then the full `test_cmd` from
   `.factory/contract.json`. Confirm the same
   `grep -rnF --exclude-dir=.git --exclude-dir=.factory "DEBUG-xxxx" .` finds nothing.

## Never

- Weaken, skip, xfail or delete a test to get green. Never edit an earlier
  test to match wrong behaviour; if the test is wrong, say why in your summary.
- Change `.factory/contract.json` or anything under `.claude/`.
- Commit, branch or edit issue status.

## Three fixes failed

If three fixes have not worked, stop. Do not try a fourth variation. Return
`done: false` and list each hypothesis you tried, the evidence for it and the
evidence against it, and what you would examine next. The orchestrator decides
what happens after that.
