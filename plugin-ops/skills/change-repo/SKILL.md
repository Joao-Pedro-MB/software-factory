---
name: change-repo
description: Use when the owner has a ticket or feature request for an existing repository and wants the factory to implement it on a local branch. Turns the ticket into a request, checks the repository, runs `factory change`, then inspects, merges or discards.
---

# Make one change in an existing repository

Run commands from the factory clone (the directory that holds `bin/factory`). `factory change` spends money. Start it only after the owner says yes to the cost line in step 3.

Use it for one bug fix, feature or refactoring. For a new product use `start-product`. A change is bounded: at most 4 issues and 15 criteria, a $10 cap by default.

## 1. Check the repository (the factory refuses otherwise)

- It is a plain git checkout: not a linked worktree, not a submodule, not a repository whose git directory is elsewhere.
- The project's tests run and pass at the commit you start from. If they fail, either the owner fixes them first, or the request is to fix them and you add `--red-baseline`. If the factory cannot find the test command, or the suite is slow or needs a service, pass `--test-cmd "<one line>"`.
- Uncommitted work is not part of the run. The run starts from `HEAD` (or `--from REV`) and none of the uncommitted work is in the change or the tests. Tell the owner, and ask them to commit or stash first if they want it included.
- The sandbox must be on (`[sandbox] mode = "bwrap"` in `config.toml`); otherwise the command is refused before anything is spent.

## 2. Turn the ticket into the request

The request is plain words or `@path/to/file.md`, at most 20000 characters. Write it to a file:
- the behaviour wanted, and the observable result (a command and what it prints, an input and the output);
- for a bug: how to reproduce it, what happens, what should happen;
- constraints (do not change the public API, keep a format);
- the ticket's text kept as the owner wrote it, not summarised away.
One change per request. If the ticket holds several, say so and split them into separate runs, one after another, or into a queue (`ticket-queue`).

## 3. Cost, then start

Say: "This runs real model sessions on a clone of the repository, up to $<cap> (`change_budget_usd`, or `--budget`), and nothing is pushed anywhere. Start?" Wait for a yes.

```
./bin/factory change @/tmp/request.md ~/code/project --slug leap-day --budget 10
./bin/factory change @/tmp/request.md ~/code/project --pause-if-changes
./bin/factory change --red-baseline "make the failing tests in tests/test_dates.py pass" ~/code/project
./bin/factory change @/tmp/request.md ~/code/project --no-deliver
```

`--pause-if-changes` stops after the plan review only when the change alters behaviour the project already has. `--pause-after plan_review` always stops there. `--no-deliver` leaves the branch in the factory's workspace until `factory deliver`. Exit codes: 0 complete, 2 partial, 3 paused (see `resume-and-gates`), 1 failed.

## 4. What you get, and how to inspect it

The factory writes one thing into the repository: a local branch `factory/<slug>` (`factory/<slug>-partial` when the outcome is partial). It does not touch your working tree, index or `HEAD`, and pushes nothing.

```
./bin/factory status leap-day
./bin/factory deliver leap-day
./bin/factory deliver leap-day --as factory/leap-day-2
```

`status` prints `delivered:`, `look:` and `merge:` lines with the exact git commands. In the project: `git log --oneline <start>..factory/<slug>` and `git diff <start>..factory/<slug>`. Read the report (`docs/FACTORY-REPORT.md`, see `read-run`) before merging. A partial branch needs each listed reason checked by hand first. `deliver` is for `--no-deliver` or a refused delivery (`status` shows `delivery: REFUSED` and why).

Before any merge, read the write-up (`.factory/CHANGE-REVIEW.md` in the run's workspace; `status` and the end of the run print its path as `review:`). If it opens with `PARTIAL`, say that first, with the reasons, in plain words. Then summarise to the owner: what changed, how it was verified, what the review found, and what is not verified. It shows hidden checks by id and title only; relay no more than that.

Merge only when the owner says so: `git merge factory/<slug>` from the branch they want. Discard with `git branch -D factory/<slug>` only when the owner says so.

## Never

- Never merge, push or delete a branch on your own.
- Never read, list or quote the hidden-check store (`holdout_dir` in `config.toml`) or the bench scenario files.
- Never run a second heavy run while another one is running on a small machine.
