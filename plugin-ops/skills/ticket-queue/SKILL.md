---
name: ticket-queue
description: Use when the owner has several tickets for one repository to be done in order. Lays out the ticket files, states the spend ceiling, runs `factory change --queue`, and handles each stop with the command the factory prints.
---

# Run a queue of tickets

Run from the factory clone. A queue is many `factory change` runs in a row and spends real money. Never start one before the owner says yes to the ceiling in step 2. The repository checks of `change-repo` apply to the project.

## 1. When a queue, when single runs

- Use a queue for two or more tickets on the same repository where a later one may build on an earlier one.
- Use single runs (`change-repo`) for one ticket, or for tickets that do not depend on each other and that the owner wants to merge separately.

Lay out the tickets as files in one directory, for example `/tmp/tickets/`: names `01-...`, `02-...`, ending `.md`, `.markdown` or `.txt`, run in name order. A file's whole text is its request, and its first heading or line is its title. One change per file. Put prerequisites first. Do not put anything else in the directory.

## 2. Ceiling, then start

Without `--max-spend` the ceiling is every ticket's full budget (`change_budget_usd`, $10 by default, or `--budget`) times the number of tickets. Work it out and say: "This runs <N> tickets, up to $<ceiling> of real model sessions, one at a time, as local branches on top of each other. Nothing is merged and nothing is pushed. Start?" Wait for a yes. Pass the agreed ceiling as `--max-spend`.

```
./bin/factory change --queue /tmp/tickets ~/code/project --max-spend 30
./bin/factory change --queue /tmp/tickets ~/code/project --max-spend 30 --budget 8
```

The queue's name is printed first. Each ticket is a change run with workspace `<queue>-<NN>` and branch `factory/<queue>-<NN>`, started on the branch the previous ticket delivered, and only if that ticket ended `complete` and was delivered.

## 3. Stops

Exit 0: every ticket was delivered complete. Exit 2: the queue stopped for the owner to decide. Exit 1: a ticket failed or was refused. At a stop the last lines say which ticket stopped and print the exact command that goes on. Use that printed command as it is. Do not compose or edit a continue command yourself, and do not add `--continue-on-partial`, `--rerun-changed` or a higher `--max-spend` unless the owner has decided it and the printed command carries it.

| stop | meaning | what to do |
|---|---|---|
| a ticket ended partial | its branch has known gaps; later tickets were not stacked on it | read its write-up (`change-repo`, step 4), tell the owner, and let them choose: fix it, or go on from the last complete branch with the printed command that has `--continue-on-partial` |
| a ticket delivered nothing | same stop | same |
| the next ticket's budget does not fit in what is left | the ceiling would be passed | ask the owner for a new ceiling; run the printed command, which carries the ceiling that lets it start |
| a ticket file changed after its run began | refused | the owner decides; the printed command with `--rerun-changed` runs it and the later ones again, and the old runs' cost still counts |
| exit 1 | a run failed or was refused | `./bin/factory status <slug>` of that ticket, then `resume-and-gates` |

## 4. Result

`<builds_dir>/queues/<queue>/SUMMARY.md` lists each ticket with its state, outcome, branch, cost and the path of its write-up, then the git commands to look at, merge or drop the chain. Read it and each partial ticket's write-up, and summarise them to the owner. The result is a chain of local branches in the project. Nothing is merged and nothing is pushed. Merge only when the owner says so.

## Never

- Never start a queue without the owner's yes to the ceiling, and never run another heavy build beside it.
- Never merge, push or delete a branch on your own.
- Never read, list or quote the hidden-check store (`holdout_dir` in `config.toml`) or the bench scenario files.
