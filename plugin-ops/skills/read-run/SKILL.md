---
name: read-run
description: Use when asked what a factory run is doing or did. Reads `factory status`, the report and the event log, and explains complete versus partial and each reason.
---

# Read a run

Everything here reads only and costs nothing. Run from the factory clone.

```
./bin/factory status my-app
./bin/factory status my-queue
./bin/factory stats
./bin/factory stats my-app --csv
./bin/factory lessons signals
```

`status` takes the slug or the workspace path. It prints the headline (the node the run is at), `workspace:`, `cost:` so far in USD beside the run's own cap (`$1.71 of $10.00`; older runs show the cost alone), the last 15 history lines and, when they apply: `alters:` (a change run), `waiting:`, `read:` and `then:` (a gate), `failure:`, `partial:` (one line per reason), `report:` and, for a change, `delivered:`, `look:` and `merge:`.

A queue of tickets: `./bin/factory status <queue>` (the queue's name, printed first when it starts, or the tickets' directory) shows each ticket as `done complete`, `stopped partial`, `running` or `waiting`, with its branch. `<builds_dir>/queues/<queue>/SUMMARY.md` is the record to read. A change run's write-up is `.factory/CHANGE-REVIEW.md` in its workspace, printed by `status` as `review:`; read it first for a change.

## Outcomes

- `SHIPPED <tag>` (a change run: `CHANGE READY <branch>`) with no `(partial)`: complete. Every planned issue is done and no hidden check fails.
- `SHIPPED <tag> (partial)` (a change run: `CHANGE READY <branch> (partial)`, delivered as `factory/<slug>-partial`): it shipped, but a reason holds. Each reason is printed. Typical ones: hidden checks fail (ids only), an issue is blocked, open or deferred, the review ended at its round cap with a serious finding, a change criterion has no check that proves it. A partial result is usable only after the owner has read the reasons.
- `failed` (the headline names the node, and `failure:` says why): stopped before shipping. See `resume-and-gates`.
- `PAUSED at <gate>`: waiting for the owner. See `resume-and-gates`.
- `STOPPED by you`: the owner ended it at the ship gate. Nothing shipped, nothing failed.

## Where things are

- Workspace: `<builds_dir>/<slug>` (`builds_dir` in `config.toml`).
- The report: `<builds_dir>/<slug>/docs/FACTORY-REPORT.md`. It opens with `**Outcome:**` and the reasons. Read it first.
- The decisions and assumptions the factory made for a thin brief: `docs/decisions.md`; research: `docs/research.md`; the PRD: `docs/PRD.md`; reviews: `docs/review-<N>.md`.
- The event log, one JSON line per event (`node_start`, `node_end`, `gate`, `commit`, `issue_status`, `review`, `verdict`, `limit_wait`, `intervention` and others): `events.jsonl` in the run directory. With the sandbox on that is `<state_dir>/<slug>/run/events.jsonl` (`state_dir` in `config.toml`); with it off, `.factory/events.jsonl` in the workspace. Raw session transcripts are in `logs/` of the same run directory.

Read events with `tail -n 30` or a small `python3 -c` that loads the lines as JSON. They hold ids, titles and counts only.

## Report the answer like this

Outcome, the cost so far against the cap from the `cost:` line, the reasons one per line in plain words, and what the owner can do next (merge, read a review, resume). Do not call a partial run complete.

## Never

- Never read, list or quote the hidden-check store (`holdout_dir` in `config.toml`), including a `results-*.json` in it, or the bench scenario files. The report shows hidden checks by id and title only; that is all you may relay.
- Never edit a run's state or logs by hand.
