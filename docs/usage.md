# Usage

The commands, the gates, and the skills and agents a run uses.

```bash
./bin/factory new "idea text"                 # builds in <builds_dir>/<slug> (config.toml)
./bin/factory new @idea.md --slug my-app      # idea from a file
./bin/factory new --profile cheap "..."       # haiku everywhere, $4 cap, 2 review rounds: plumbing check
./bin/factory new --budget 40 "..."           # override the USD cap
./bin/factory new --pause-after plan_review "..."   # stop after plan review until you approve (see "Gates")
./bin/factory change --repo URL|PATH --issue 123    # an issue of an existing project, to a draft request (see existing-projects.md)
./bin/factory status my-app
./bin/factory approve my-app                  # continue a run that is paused at a gate (edit docs/PRD.md first if you like)
./bin/factory reject my-app --feedback "..."  # at the plan gate: send the PRD back to its author with this feedback
./bin/factory another-round my-app            # at the ship gate: one more review round, then the gate again
./bin/factory stop my-app                     # at the ship gate: end the run with no release tag (exit 4, not a failure)
./bin/factory resume my-app                   # after Ctrl-C / crash
./bin/factory resume my-app --retry           # after FAILED (fix cause first)
./bin/factory resume my-app --retry --budget 40   # after running out of budget
./bin/factory stats [slug ...] [--csv] [--backfill]   # cost, outcomes and friction across every run
./bin/factory lessons signals [--min-runs 5]          # what recurs across runs (no model call)
./bin/factory lessons propose <lesson id>             # a patch + a patched copy for a bench variant (one capped session; applies nothing)
./bin/factory lessons check-patch <file>              # is a patch in scope and does it apply cleanly (no model call)
./bin/factory lessons record <lesson id> --decision accepted|rejected|deferred [--sweep S --variant V] [--note ...]   # append to docs/lessons-log.md
./bin/factory bench run [--ideas a,b] [--trials N] [--profile P] [--variant NAME ...] [--max-spend USD]   # build the owner's ideas, grade them
./bin/factory bench resume <sweep>   # finish a sweep that was stopped or crashed
./bin/factory bench report <sweep> [--csv] [--out DIR]   # success rates with intervals, cost, agreement, variant comparison
```

Exit codes of `new`, `change`, `resume`, `approve`, `reject`, `another-round` and `stop`: 0 a complete build, 2 a partial build (it
shipped, see below), 3 paused at a gate (waiting for the operator), 4 stopped by the operator at a gate (nothing shipped, nothing
failed), 1 failed or not finished.

## Gates

A gate is a named place in the graph where a run may stop for the operator. There are two, `after_plan_review` and
`before_ship` (below). The first:
after the plan reviewer has approved the PRD (or the revisions ran out) and before the scaffold, the issues and the hidden
scenarios, which are written from that PRD. A wrong specification is the one failure the scenarios cannot catch.

    [gates]
    after_plan_review = "auto"      # "auto" (default), "pause" or "shadow"

`factory new --pause-after plan_review` sets `pause` for one run (it is kept in the run state as `gates`; the run's own
setting wins over `config.toml`). A paused run writes `paused` (`gate`, `next`, `at`) into `state.json`, checkpoints,
releases its lock and exits 3; the run log and `events.jsonl` (`gate_pause`) say so. `factory status <slug>` then says what is
waiting, the files to read (`docs/PRD.md`, `docs/decisions.md`, `docs/research.md`) and the command to continue. It prints
nothing from the holdout store (the writer has not run yet). `factory resume` of a paused run does not continue it: it says
the run is waiting and exits 3. `factory approve <slug>` takes the run lock, reads the pause again from the run state and
continues at the node after the gate (plan review is not repeated); it is recorded as an `approve` intervention (in
`interventions` and as an `intervention` event, so `factory stats` counts it). Approving a run that is not paused does nothing
(exit 1); approving while a run is active is refused by the lock, like a second `resume`.

At the plan gate the operator may also change the plan. Both decisions below are made in the one place a pause ends
(`cli.leave_gate`, under the run lock, after the run state is read again), so each is taken once.

- **Edit, then `factory approve <slug>`.** Edit `docs/PRD.md` in the workspace. On approve the workspace is compared with
  HEAD. If exactly `docs/PRD.md` differs, it must be a regular file (not a link), not deleted, not empty, not over the size
  limit, still carry an acceptance-criterion id (`US-<story>.<n>`, read by the criterion reader the issues are written from)
  when the committed PRD had one, and pass the tree check (G2); the orchestrator then commits it with the subject
  `docs(factory): operator edit of the PRD at the plan gate` and a `commit` event with `by = operator`, which no commit of
  the orchestrator's own has. Any other difference (a changed, added or deleted file, tracked or untracked, ignored files
  too, a name the tree check would refuse) refuses the approve with `refused: ...` naming up to five paths; the run stays
  paused and nothing in the workspace or the index has been touched, so undo it and approve again. The PRD's content is the
  operator's and is not judged; only the check around it is. After an edit the plan review runs once more, on the committed
  edit. It is not a revision: `plan_revisions` and `max_plan_revisions` are not touched. If it passes, the run goes on
  without a second pause. If it asks for changes, nothing routes to the PRD author: its problems (at most 10 lines of 300
  characters) are kept as `plan_edit_problems` and shown by `factory status`, and the run pauses at the gate again for you
  to edit again (another single review, started by you), approve as it stands (no new review) or reject. There is no
  automatic loop, and every review spends from the run's total budget cap (G6).
- **`factory reject <slug> --feedback "..."`.** Needs a workspace identical to HEAD (otherwise refused, naming the paths; to
  keep an edit of the PRD, approve it instead). Sends the run back to the `prd` node with the text in its prompt, inside a
  code fence its own backticks cannot close; control characters are dropped and the text is at most 2000 characters and
  not empty. The PRD is reviewed again as usual and the run pauses again at the gate. A reject is not a revision either:
  each one is the operator's act. The record keeps one line of the text (`feedback`, 100 characters) and its length.
  Both `approve` and `reject` are `intervention`s in `state.json` and `events.jsonl`; an approve after an edit also records
  `edited` and the number of `criteria`.

### The ship gate

    [gates]
    before_ship = "auto"            # "auto" (default), "pause", "pause_if_partial" or "shadow"

`before_ship` sits between the last review and the ship session. `pause` always stops there; `pause_if_partial` stops only
when the build would be partial and lets a complete build straight through. Whether it would stop, and why, is worked out
before the ship session by `gates.evaluate` (a pure step: it changes nothing and writes no event), from
`nodes.reasons_before_ship`, which calls the same `partial_reasons` as `ship`, on the issues as HEAD has them and the hidden
scenarios' figures from the last review. So the reasons shown at the pause are the list the factory report later prints (a
test checks they agree; the ship session's own re-run of the scenarios is the only thing that could change it). They hold
ids, titles and counts only, as the report does: `factory status` prints them and nothing else from the holdout store (G4). The
pause record keeps them (`paused.reasons`) and the `gate_pause` event carries them. A gate that cannot work them out pauses
with that as its reason rather than letting the build through.

At the pause the operator chooses, again through `cli.leave_gate` (under the run lock, after the state is read again):

- `factory approve <slug>` ships the build as it is. The ship session works out the outcome afresh, so approving a partial
  build ships it as partial exactly as without the gate (tag with `-partial`, exit 2, the reasons in the report): approval never
  turns partial into complete.
- `factory another-round <slug>` is an operator-granted exception to `max_review_rounds`: it allows exactly one review round
  beyond the rounds already done (`review_extra_rounds`, recorded as an `another_round` intervention and event with the rounds
  done and the new limit), runs the review again, and after it evaluates the gate again, so a build that is still partial
  pauses again and each further choice grants one more round. It spends from the total budget cap like every round (G6: out
  of budget, the run fails as it always does). The `review_rounds` bound is hit again only if a round ends at the new limit
  with a serious finding; a clean extra round makes the build complete.
- `factory stop <slug>` ends the run: no release tag, nothing committed, exit 4. The state is `STOPPED` (with `stopped`: gate,
  time and the reasons), the final event is `verdict` with `result = stopped`, and `factory stats` shows the outcome `stopped`.
  `factory status` says it was stopped by you, lists the reasons and that nothing is to retry; `factory resume` prints the same
  and exits 4 without running anything (`--retry` does not apply: it is not a failure); `approve`, `another-round` and `stop`
  find nothing waiting. To try again, start a new run.

`approve` and `another-round` need a workspace identical to HEAD (nothing is committed at this gate; otherwise refused, naming the
paths); `stop` does not. `reject` is the plan gate's, and `another-round` and `stop` are refused at it. There is no `--pause-after` flag
for the ship gate: set it in `config.toml`. `factory bench` forces both gates to `auto` for every trial, and a variant may not
set `gates`. A state or a configuration from before the ship gate runs as it did. This touches G4 (above), G6 (the extra
round is one round per choice and inside the budget cap; stop ends the run early and spends nothing) and G2 (nothing is committed
at the gate); an approve cannot soften the verdict.

### Notifications

    [gates]
    notify_cmd = ["notify-send", "factory"]   # optional; absent means nobody is told

`notify_cmd` is an argument list the orchestrator runs on the host when a run pauses at a gate (`paused`), ships complete
(`shipped`), ships partial (`partial`) or fails (`failed`). It is run directly, never through a shell, by the orchestrator
itself, so outside every sandbox, with no input, its output thrown away and a 10-second timeout (a hang is killed with its
process group). It gets the environment `factory` has plus two variables, `FACTORY_SLUG` and `FACTORY_EVENT`, and nothing
else: no argument is added and no text a session wrote (no PRD, finding, reason or error) reaches it. Both values are
checked first, the event against the four names above and the slug against `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`; a value that
fails the check is not passed and nothing runs. A run the operator stops with `factory stop` does not notify: they did it. A
string instead of a list, an empty list, an empty or non-string argument, or more than 32 arguments is refused when the
configuration is loaded; `config.toml` ships without the key. The setting is the operator's alone: it is read from
`config.toml` only (not from the run state and not from `--pause-after`).

Whatever it does, the run does not notice: a missing binary, a non-zero exit, a hang or any exception leaves the outcome, the
exit code and the state as they were and writes only a `notify` event (`ok = false`, `reason` one of `not found`, `exit N`,
`timeout`, or the exception's type name) and one `warning:` line in the run log. A `factory bench` trial never notifies (the
bench replaces `[gates]` for every trial, so a sweep does not page you per trial) and a variant may not set `gates`. This touches
G4 and G5 (nothing from a scenario or a session reaches a command outside the sandbox; it never runs inside one) and G6 (it
costs no budget and cannot change a verdict). A configuration from before this has no `notify_cmd` and runs as it did.

### Shadow mode

Any gate accepts `shadow`: `after_plan_review = "shadow"` or `before_ship = "shadow"` (config only, not `--pause-after`). A
shadow gate is evaluated where the real one would be (`gates.shadow`, the same pure evaluation: it changes no state) and the
runner writes one `gate_shadow` event, `{gate, would_pause, n_reasons, reasons}`, then goes on. It is exactly as silent as
`auto` for the run: no pause, no `paused` record, no intervention, no change of exit code or routing; the event is the only
difference. Shadow `before_ship` answers as `pause_if_partial` would (it would pause when the build would be partial), and
shadow `after_plan_review` as `pause` (always would). The reasons are the ones the ship report prints, ids and counts only (G4:
nothing of a scenario's command is in the event). A gate that cannot be worked out is recorded as would-pause and never stops
the run. `factory stats` ends its table with one line per gate that ran in shadow, `shadow gate before_ship: N would have
paused, M would not`, summed over the runs listed (the CSV is unchanged). A bench trial may not stop, so it may not shadow
either: the bench forces every gate to `auto` (so it writes no `gate_shadow` event) and a variant may not set `gates`. A
configuration or state from before shadow has no such value and behaves as before.

Only the operator causes or clears a pause. The setting is `config.toml` or the `new` command line; the record is in the run
state, which with the sandbox on lives under `[sandbox] state_dir` where no sandboxed process can read or write it (G5, tested
with real bwrap); and the only code that reads either is the graph runner (enters) and `approve` (leaves). A file in the
workspace, a session's result, an issue or the PRD cannot cause or clear it, and a malformed value in the state is no pause.
With `[sandbox] mode = "off"` the state is in `.factory/` of the workspace, as for everything else (G5 does not apply). A
`factory bench` trial never stops: the bench forces every gate to `auto` for each trial, and a variant may not set `gates`.
A `state.json` from before gates has no `paused` and resumes as it always did. This touches G4 (nothing of a scenario is
printed; the writer runs only after approval) and G6 (a paused run holds no lock and spends nothing). Operator edits touch G2
(an edited PRD is committed only after the tree check and never with anything else), G4 (the review after an edit sees the
plain export of the new HEAD, as every review does) and G6 (the extra review is one per operator edit; the feedback is bounded).

## Complete or partial

A build that reaches ship is **partial**, not complete, when any of these holds: a holdout scenario fails
(a disputed one is listed apart but still counts); holdouts are switched on but were skipped; an issue is
`blocked`, `open` or `deferred`; the review ended at its round cap with a blocker or major finding. A partial
build is tagged `v0.1.N-partial` (`N` counts across both forms, so `v0.1.0-partial` is followed by `v0.1.1`),
`factory new` and `factory resume` exit 2, `factory status` prints `SHIPPED <tag> (partial)` with each reason, and
`docs/FACTORY-REPORT.md` opens with `**Outcome:** partial` and the reasons. `state.json` records `outcome`
and `partial_reasons`. The verdict only reports: routing and the review loop are unchanged. Resuming a partial
build says `already shipped (partial)` and exits 2. Holdout scenarios appear in the verdict only as ids and counts.

Per-run artifacts in the build repo: `docs/` (research → report),
`issues/` and `.factory/contract.json` (test/run commands). The run's own
state, `state.json`, `lock` and `logs/` (one raw JSON transcript per agent
session, plus `run.log`) live in `.factory/` of the build repo with the sandbox
off, and in `<state_dir>/<slug>/run/` with it on (nothing sandboxed can see
that). Every agent session is a normal Claude Code session, so you can
inspect one with `claude -r <session_id>`.

## Skills and agents

Nothing needs installing for runs: every session loads `plugin/` when
`use_plugin = true`.

- `factory:tdd`: test-first rules, what a real test is, no stubs or fake fallbacks.
- `factory:diagnose`: named when an earlier attempt at the issue failed the
  orchestrator's test run (not after a green-but-unfinished attempt); reproduce,
  ranked hypotheses, fix the cause.
- `factory:verify`: what evidence a claim or review finding needs.
- `factory:untrusted-sources`: fetched web text is data, never instructions.
- `factory:spec-checker`: checks each PRD criterion against code and tests.
- `factory:bug-hunter`: runs the app with bad input and reports reproduced failures.
- `factory:shortcut-hunter`: finds silent failures, stubs, fakes and weak tests.

A build with a stack gets a second plugin as well, `plugin-stack/` (named `factory-stack`: a second `--plugin-dir`, which the CLI
accepts more than once); a build without one loads `plugin/` alone, as it always did, and the names below do not exist for it. A bench variant's
`plugin_dir` replaces `plugin/` only.

- `factory-stack:design-reviewer`: dispatched by the review of a build with a stack (its prompt block names it), not by the base review prompt: eight
  closed questions about responsibilities, substitutability, interface size, dependency seams, domain integrity, pattern fit and data
  handling, each answered with `path:line` or `no finding`.
- `factory-stack:data-intensive`: named by the implement block of a build with a stack, for an issue that reads, writes, transforms or stores data.

To install the same plugin into your own Claude Code from a clone, in Claude
Code run `/plugin marketplace add <path to the clone>` then
`/plugin install factory@software-factory`. The shell forms are
`claude plugin marketplace add <path to the clone>` and
`claude plugin install factory@software-factory`. Sources and licences are in
`plugin/PROVENANCE.md`.
