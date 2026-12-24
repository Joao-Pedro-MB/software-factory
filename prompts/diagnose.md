# Step: diagnose a bug

`docs/IDEA.md` reports something that is wrong in this project. `docs/SURVEY.md` says how the project is laid out, tested and run.
This step finds the cause and proves the bug with a test. It fixes nothing: a later step, which starts fresh, does that from what
you leave.

Work in this order:

1. **Reproduce first.** Run the program or a small script the way the report describes, and see the symptom yourself. Do not reason
   from the code to a cause you have not seen happen. If the report gives no exact steps, find the smallest input that shows it.
2. **Find the cause.** Follow the wrong value or the wrong state back to the line that makes it wrong. Name at least one other
   cause that would give the same symptom, and what you ran that rules it out. A place where the symptom shows is often not the
   place that is wrong.
3. **Write the reproduction**: one or a few tests, in NEW test files only (a path that this expression matches: `$test_paths`),
   in the project's own test framework and style. The test must
   - fail today because of the reported behaviour: it runs, reaches its assertion and the assertion fails (or the program raises
     the reported error). A test that fails to compile, to import or to find a fixture proves nothing;
   - assert what the project should do according to the report, its documentation and its other callers, not what is convenient;
   - go through the interface where the user meets the bug when that is practical, not a private helper that the fix may rename;
   - give the same result every time: no sleep, no clock, no network, no order of a set or a map. For a race or a bug that comes
     and goes, make the bad order happen on purpose (a fake clock, a barrier, a loop long enough to fail every time).
   Leave every other file as it is. Remove scripts and debug output you made on the way. The file is held by the factory: the fix
   is accepted only when this test, as you wrote it, passes together with the project's own tests.
$run_note
The factory runs the project's test command with your new files, twice. Both runs must fail, and the output must hold the
`failure_text` you return. If one passes, or the text is not there, the step is tried again.

If you cannot make the bug happen after a real attempt, say so: `reproduced: false`, no test, and in `cause` what you ran, what
you saw instead, and what is missing from the report (a version, an input, a setting). A made-up reproduction is worse than none:
the run would fix something nobody reported.

Return:
- `reproduced`: true or false.
- `tests`: the paths of the test files you added ([] when not reproduced).
- `failure_text`: a short exact piece (8 to 200 characters, one line) of what the failing test prints because of the bug, such as
  `AssertionError: '1.10' != '1.9'`; no path, time or address that changes between runs ("" when not reproduced).
- `cause`: the root cause in a few sentences with `path:line` of the code that is wrong, why it gives the symptom, and the other
  cause you ruled out and how.
- `fix_hint`: where the fix belongs and which other callers or inputs have the same fault ("" when not reproduced).
- `summary`: one line.
