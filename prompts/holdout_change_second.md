# Step: hidden acceptance checks for a change, a second look

You wrote hidden acceptance checks for a CHANGE to an existing project. The orchestrator ran them on the project as
it is today, before any change. Every check you wrote for these criteria PASSES on the project as it is:

$ids

A check of a criterion of the change must fail today. The files are in the current directory (paths are relative to
it; do not look anywhere else, there is nothing for you outside it): read `docs/PRD.md` (the criteria), `docs/SURVEY.md`
(how the project is run and what its interface is today), `docs/IDEA.md` (the request) and `.factory/contract.json`
(`run_cmd`, `test_cmd`). You have no code to read. The one file you write is `.factory/holdout/answers.json`.

For each criterion above decide which of two things is true:

```json
{
  "answers": [
    {"id": "US-1.2", "already_true": true},
    {"id": "US-1.3", "scenarios": [ {"id": "US-1.3", "title": "...", "cmd": "...", "expect": {"exit_code": 0, "stdout_contains": ["..."]}} ]}
  ]
}
```

- `already_true`: the criterion states behaviour the project already has, so it was never something to change. It
  becomes behaviour that must stay.
- `scenarios`: the criterion does state something the project does not do today, and your first check did not catch
  it. Write it again (same shape, rules and id form as before: the criterion's id, with a dash and a suffix when there
  are several) with an input and an expected output that today's project does not give.

A check for behaviour of something that does not exist yet often passes today for the wrong reason: a new command
that is an unknown command today already exits 2 with nothing on stdout, a new option an old parser already refuses.
Assert something only the new behaviour produces: its own message, its own output, a field of its own. A rewrite is
run on the project as it is today again: if it still passes, nothing is changed.

Answer each criterion once, with one of the two. A criterion you do not answer stays as it is. Return a summary that
states only how many criteria you answered.
