---
name: resume-and-gates
description: Use when a factory run is paused at a gate, failed, was interrupted, or ran out of budget. Chooses between resume, resume --retry, approve, reject, another-round and stop.
---

# Resume a run and answer its gates

Run from the factory clone. First read the state: `./bin/factory status <slug>`. Every command here but `status` continues a real run and spends money from its cap. Only one run at a time on a small machine.

## Which situation

```
./bin/factory status my-app
./bin/factory resume my-app
./bin/factory resume my-app --retry
./bin/factory resume my-app --retry --budget 40
```

| `status` says | do |
|---|---|
| the run was interrupted (Ctrl-C, crash, closed terminal, outage, machine slept) | `./bin/factory resume my-app` |
| FAILED at a node | find the cause (the last events, the report), fix it, then `./bin/factory resume my-app --retry` |
| failed for budget | `./bin/factory resume my-app --retry --budget 40` after the owner agrees to the new total |
| waiting at the plan gate | read `docs/PRD.md` in the workspace, then approve, edit-and-approve, or reject below |
| waiting at the ship gate | read the reasons it prints, then approve, another-round or stop below |
| already shipped | nothing to resume; use `read-run` |

`resume` of a run that waits at a gate does not continue it: it prints the wait, a line naming the commands that move it, and exits 3. A usage limit or an API outage is waited out by the run itself (`usage_limit_wait_s`); resume goes on with the rest of the wait. A 401 or 402 stops the run: the owner fixes the login or the billing, then `resume --retry`.

Read the old cap from the `cost:` line of `status`. State the new total to the owner before any `--budget`: "The cap goes from $<old> to $<new>."

## The plan gate (after the plan review)

Set by `--pause-after plan_review` (or `--pause-if-changes` in a change run), or `[gates]` in `config.toml`.

```
./bin/factory approve my-app
./bin/factory reject my-app --feedback "the PRD must also cover import of CSV files"
```

- `approve` continues. You may first edit only `docs/PRD.md` in the workspace; the factory commits that edit and reviews it once more. Any other change in the workspace makes `approve` refuse and name the paths: undo them, then approve again. Keep the acceptance-criterion ids (`US-<story>.<n>`).
- `reject` sends the PRD back to its author with the feedback (not empty, at most 2000 characters). It needs a workspace identical to HEAD. The run pauses at the gate again.
- Decide with the owner. Never approve for them.

## The ship gate (only when `before_ship` is `pause` or `pause_if_partial` in `config.toml`; there is no flag for it)

```
./bin/factory approve my-app
./bin/factory another-round my-app
./bin/factory stop my-app
```

- `approve` ships as it stands. A partial build ships as partial; approval never makes it complete.
- `another-round` grants exactly one more review round, then the gate again. It spends budget.
- `stop` ends the run with no release (exit 4). To try again, start a new run.

Exit codes of these commands: 0 complete, 2 partial, 3 paused, 4 stopped, 1 failed. `approve` on a run that is not waiting does nothing and exits 1.

## Never

- Never `resume --retry` without having read why it failed and said the cause is fixed.
- Never raise the budget without the owner's yes.
- Never edit files in the workspace other than `docs/PRD.md` at the plan gate.
- Never read, list or quote the hidden-check store (`holdout_dir` in `config.toml`) or the bench scenario files.
