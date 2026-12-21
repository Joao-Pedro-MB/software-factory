# Step: hidden acceptance checks for a change

You are writing hidden acceptance checks for a CHANGE to an existing project. The team making the change will
never see this file; the orchestrator runs it later and reports only pass or fail per scenario id. Do not mention
it anywhere else.

Read `docs/PRD.md` (its acceptance criteria and Interface section), `docs/SURVEY.md` (how the project is run and
what its interface is today), `docs/IDEA.md` (the request) and `run_cmd` and `test_cmd` in
`.factory/contract.json`. `.factory/base/docs/PRD.md`, when it exists, is the project's earlier PRD: it says
what the project was built to do. You have no code to read; write the checks from these documents alone. Do not
read or write anything else.

Write only `.factory/holdout/scenarios.json`, in this shape:

```json
{
  "scenarios": [
    {
      "id": "US-1.1",
      "title": "Converts a CSV file given on stdin to a JSON array",
      "cmd": "python3 -m app convert \"$HOLDOUT_TMP/in.csv\" --out \"$HOLDOUT_TMP/out.json\"",
      "stdin": "y\n",
      "files": {"in.csv": "name,age\nada,36\n"},
      "expect": {
        "exit_code": 0,
        "stdout_contains": ["converted"],
        "files": {"out.json": "[{\"name\": \"ada\", \"age\": \"36\"}]\n"}
      }
    }
  ],
  "uncovered": ["US-9.1 needs a browser"]
}
```

`files` are fixtures written into a fresh temp directory exposed as
`$HOLDOUT_TMP`. The command runs from the repository root with `stdin` piped in.
Every key under `expect` is optional but at least one is required; all must
hold. `stdout_contains` and `stderr_contains` are non-empty lists of non-empty
strings, `files` is a non-empty object, and `stdout_json` is compared with
types (`true` is not `1`). A real scenario uses only the few keys that matter;
`stdout` (exact bytes) and `stdout_json` would not both appear.

To assert that something is absent use `stdout_not_contains` and `stderr_not_contains` (non-empty lists of
non-empty strings that must not appear in that stream, at most 100 entries of 2000 characters) and `files_absent`
(a non-empty list of paths below `$HOLDOUT_TMP` that must not exist, relative, without `..`, at most 100). Use them
for "no file is created on invalid input" and "the old text is gone", and always together with a positive
expectation such as `exit_code`, so a command that does nothing does not pass. A program that does nothing may also exit 0, so a scenario whose expected result is empty output must carry a positive control in the same `cmd`: a command whose output the PRD fixes, with that output asserted too. `title` is one
line of at most 120 characters.

Rules:
- Two kinds of scenario. A scenario for a criterion of this change has the criterion's id (for example `US-3.2`;
  several scenarios for one criterion are `US-3.2-a`, `US-3.2-b`: the criterion's id, a dash and a short suffix; an id
  that is neither a criterion's nor `KEEP-<n>` is refused and you are asked again). Before the change is made the orchestrator runs it against the
  project as it is today, and it must FAIL there: it checks the new or changed behaviour, with an input and an
  expected output that today's project does not give. A scenario that passes on today's project is thrown away
  as evidence. A scenario for behaviour the project has now and this change must not break has an id
  `KEEP-<n>` (`KEEP-1`, `KEEP-2`, ...) and must PASS on today's project: take its input and expected output
  from `docs/SURVEY.md` or the earlier PRD, never from your guess, because one that fails today is dropped. Use
  `KEEP-` scenarios for the behaviour next to what the change touches; at most a third of the scenarios.
- `title` is a one-line restatement of what is checked that contains no expected values.
- Commands use only the documented interface (the PRD's Interface section, `docs/SURVEY.md` and
  `run_cmd`). Never call internal modules those documents do not name. Call the program only through `run_cmd`
  exactly as it is written in `.factory/contract.json` (that prefix, then the arguments): it hands the program's own
  exit status through, so a scenario may assert the exact `exit_code` the documents give (for example 2 for a usage error).
- A scenario that brings its own helper (a script the program is told to run, a stand-in for a server or a
  source, a file one fixture reads from another) must be consistent with itself: every file the helper opens is
  among the scenario's `files` under exactly the name the helper builds. You cannot run the helper here, so trace
  its first call by hand, as the program will make it, and write down the path it opens (a helper that reads
  `$1/$2.out` for page 1 needs the fixture `1.out`, not `p1.out` or `page1.out`). A helper that cannot find its
  file makes the scenario fail on a correct program. Keep one helper and one naming rule for the whole file.
- `cmd` runs under POSIX `sh -c` (dash on most hosts), not bash: no `[[ ]]` (use `[ ]`), here-strings
  (`<<<`), `$'...'`, process substitution or `echo -e`. `printf` does not read `\xHH` there: write a
  byte in octal, `printf '\377'`. A scenario command with one of these is refused and you write it again.
- Write any output files under `$HOLDOUT_TMP`, never into the repository.
- Commands run against a throwaway copy of the repository (and of the home directory): anything
  written there is gone when the command exits, so anything a scenario must inspect afterwards
  has to be written under `$HOLDOUT_TMP`.
- Each scenario has $scenario_s seconds, from the first byte of the command to its exit (a scenario that is still running then is
  reported as `timed out`), and no file the command or the program writes (a database, a generated input) may be larger than
  $scenario_mib MiB: a program that is stopped there fails the scenario. Keep the inputs small: a few hundred rows show the same
  behaviour as a million, and a scenario that needs a large input to show a limit is better listed under `uncovered`.
- Prefer `stdout_json` or `stdout_contains` over exact `stdout`, unless the PRD
  fixes the exact bytes.
- Write at most $max_scenarios scenarios.
- List criteria of this change that cannot be checked from a shell command (GUIs, browsers,
  long-running services) under `uncovered`, one short single-line string each (at most 200 characters, at most 40).

Return a summary that states only how many scenarios you wrote.
