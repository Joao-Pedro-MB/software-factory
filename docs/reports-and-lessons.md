# Reports and lessons

The report a run leaves, its metrics and event log, and how lessons are drawn from finished runs.

## Report

`docs/FACTORY-REPORT.md` starts with the outcome (`complete` or `partial`, with each reason), then keeps failures and bounds apart: one `## Blocked: <reason>`
section per reason (`stalled`, `oscillating`, `attempt cap`, `not attempted (run
cap)`, `stopped for budget`, `spec conflict`, `dependency`; a plain `## Blocked` for runs from before reasons were recorded; a blocked issue whose criteria done issues after it all claim is not in them but under `## Blocked, delivered by other issues`, with the issues that delivered it), a
`## Serious findings left unfixed` section near the top (one line, severity and title, for each blocker or major finding of the review that the run ends with unfixed, whether it was never filed or its issue did not finish; the same list the first partial reason is made from; a change run's `CHANGE-REVIEW.md` lists them at its top too), `## Bounds reached` section (`plan_revisions`, `review_rounds`, `review_budget` (with its own section "The review stopped for budget": what was left and what was estimated), `implement_runs`, `implement_budget` (`implement` stopped before an attempt because what was left of the budget did not cover it and the review round and ship after it, `budget_stop`; the issues it left are listed under "Blocked: stopped for budget", with the note "Not attempted" for an issue that had no attempt and "Stopped" for one that had), `holdout_skipped`, `criteria_uncovered`, `prd_criteria_limit`, `blockers_invalid`, `kind_invalid`, and for the repair of a PRD from the brief `prd_amendments` (`max_prd_amendments` used up), `prd_amendment_budget` (not enough money left for it), `prd_amendment_failed` (given up on: the checks or the judge refused it past the retries, or a node error on the last try) and `holdout_rewrite_failed` (the hidden scenarios of the affected criteria could not be written again)), a `## PRD amendments` section (one entry per amendment, given up on or not: the round, the claims, for each decision the criterion, the reason and the sentence of the brief it rests on, or that the brief has none, the claims it left as they were, the issues filed again, the affected criteria, that a second session accepted it and why (a model's judgement, not a check), and how many lines of the PRD changed and how many outside the criteria), 
a `## PRD contradictions found by the review` section (one line each: the PRD lines and what became of it; for a claim that the PRD disagrees with the idea also the quoted sentence and the amend session's reason, in complete runs too), `## Earlier tests edited by later issues`, `## Findings withdrawn` (the findings a review took back, with its reason and the line of the PRD it cited), `## Findings whose hidden check was corrected` (the review's own findings whose check the arbiter rewrote: what a later round judged, or that none did and they count), `## Issues filed again too often` (the lineage of an issue that was filed again twice and is still not done), `## Findings outside a later round's scope` (the serious findings of a later review round that were kept as minor because they were not about what changed since the last round; see [Pipeline](pipeline.md)), denied tool calls, a `## Run metrics` section and cost by node.

### Run metrics

Every agent session leaves one record in `state.json` under `sessions`: step, node, issue file (for `implement`),
the model asked for, the models the result says answered, whether it succeeded, ran and was transient, the cost
charged (with `assumed: true` when the session did not report it and it is the most it may have spent; `state.json` keeps their sum in `cost_assumed_usd` and their number in `cost_assumed_sessions`, and the report's cost line says them), turns, seconds (measured by the orchestrator), tokens (in, out, cache read, cache write) and the number of
denied calls. Tokens are those of the whole session, the subagents' included: the sum over the models of the result's `modelUsage`
when every one of its entries (at most 64) has all four figures as bounded whole numbers, and otherwise the main thread's figures from
`usage` for all four (never a mix of the two). Sessions recorded before this change, and `state.json` files that hold them, counted the main
thread only (in the review sessions measured, `modelUsage` came to several times as much), so a run's token figures from before are
not comparable with a later run's. Numbers the session reports (turns, tokens) are data: only known keys survive, as whole,
finite, non-negative values below 10^12; names are short single lines and at most eight models are kept. At most 2000
records are kept (`sessions_dropped` counts the rest). `node_seconds` splits each node's time into `session`, `gate`
and `holdout` seconds. A holdout run contributes only its duration; the holdout writer's record holds the same fields
as any other. These numbers are informational: nothing routes or budgets on them. A `state.json` from before resumes
and its report simply has no Run metrics section.

### Where the time went

`state["timings"]` and the report section `## Where the time went` say where a build's wall time was spent, so that a stage can be
sped up, cached or run in parallel on evidence. Measurement only: nothing routes or budgets on it, and no event was added (the stage runs
would bloat `events.jsonl`; the `gate`, `red_check`, `frozen_check` and `holdout_run` events keep what they had). The state holds totals and
counts per key, at most 32 keys a group, never one entry per run:

- `wall_s`, `segments`: the seconds the factory process ran for, over all the segments of the run. A resume adds a segment; the time
  while no process ran is not counted. `wall_s` is brought up to date at every checkpoint (`seg_base` and `seg_t0` are the open
  segment's). `partial` is set when the run began before the record was kept: only what happened since is counted.
- `session`: by node `{n, s}`, a failed session and one that raised included (the older `sessions` records and `node_seconds` are
  unchanged).
- `gate`: `all` is the whole of `nodes.gate` (stages, set-up, export, service start-up and the rest). `stage`: by stage name `{n, s, fail,
  re, re_s, cached}`, from the runs the stack's gate reports; the mutation check is the stage `mutation`. `re`, `re_s`: runs on a tree the same
  stage already ran on (the last 64 tree-and-stage pairs are kept in `seen`). `cached`: a mutation verdict that was kept and not run
  again, which counts no run and no time.
- `scenario`: by label `{n, s}`, each run of the hidden scenarios (`review-N`, `ship`, `base`, `target`, `hint`, `ship_clean`, `other`), with the
  set-up of its export and its service. `check`: `red_check`, `frozen_check` and `kept_tests`.
- `service`: `start` (the container's start-up, inside the gate's or the scenario run's time) and `reset` (inside the stages' times).
- `wait`: `usage_limit` and `outage`, the time slept waiting them out. A wait is never work.

The time is read from `ctx.mono()` (`cli.Ctx.mono`, `time.monotonic`; a test replaces it), as `ctx.sleep` and `ctx.clock` are.

The section gives the wall time and its segments, the waits on a line of their own, the work time (wall time less the waits) and one table
of category, item, runs, total seconds, mean seconds and share of the work time, sorted by total: sessions by node, gate stages by stage
(with how many were re-runs and how many were red), the gate's own set-up and the rest, hidden-scenario runs by label, and the other checks;
then a row `orchestrator and unaccounted` (the work time less every row above: git, staging, prompts, the probes of a limit wait) and the total.
A sentence names the largest single item. A state without `timings` has no such section. `factory bench report` shows the mean seconds per trial
in sessions and in the gate, from the trial's row (`session_s`, `gate_s`), in the table `What the builds recorded`.

### Event log and interventions

The orchestrator appends one JSON line per event to `events.jsonl` in the run directory, so a person (and later
`factory stats` and the retro) can read what happened. Kinds: `node_start` and `node_end` (ok, next node or error line,
seconds, cost so far), `gate` (ok, test count, first line of the reason), `commit` (sha and subject), `issue_status`
(done, blocked with its reason, deferred, opened from review with the finding's title), `review` (round, verdict, findings by severity),
`holdout_run` (stage, passed, total), `holdout_arbitrated` (the ids of the disputed scenarios an arbiter answered for, and how many were settled, overruled or left as they were), `holdout_probed` (how many probes an arbiter asked for and how many ran), `holdout_shared` (a shared-cause pass: how many checks it was shown, its verdict, how many corrections were accepted and refused), `holdout_triaged` (failing hidden checks judged before any fix issue was filed: their ids, how many were settled, found the code's, held until a fix, or left), `bound_hit`, `verdict` (complete, partial or failed, with the reasons),
`repro_check` (a bug run: whether the held reproduction runs and passes on the finished fix), `node_skipped` (the node, the node that comes next, the experiment flag that skipped it), `gate_pause` (gate, the node that comes next), `gate_shadow` (gate, `would_pause`, the reasons), `prd_amended` (round, the affected criteria, counts) and `prd_judged` (round, the judge's verdict, a count: never its reason), `issue_hint` and `issue_hint_skipped` (`per_issue_holdout`: the issue and a count, or a fixed reason), `issue_hint_exhausted` (the issue: its one extra attempt did not end green and done, so it was marked done on the earlier work), `conflict_ignored` (the issue: a `conflict` object came with `done: true` and was not acted on), `attempt_escalated` (`[escalation]`: the issue, the attempt, the model it ran on), `escalation_held` (an attempt kept on the model of the first attempt because the issue's only ground is hidden checks the arbiter judged wrong: the issue, the attempt, the model, a count of checks; also an attempt kept on the first model because the budget left could not pay the next one, with `reason` `budget`), `reask_escalated` (the arbiter's second ask run on the next model up: the kind of ask, the scenario ids, a count, the model), `delivery` (a change run's delivery: the ref and whether it was delivered), `red_check_unapplied` (a change run planned before the check was told to its planner: a fixed reason, once), `red_check` (a build with a stack, or a change run: the issue, the outcome, `skipped` with its reason for a `skipped` one, `red_kind` for a `red`, the attempt's count, the number of test paths, the count the tests-only run printed, seconds, `why` `hidden_hint` for the extra attempt of `per_issue_holdout`, `leftover_tidy` for the extra session told about leftovers; never a test's output), `frozen_check` (a build with a stack whose test stage prints ids: the issue, the outcome `first`, `ok`, `red` or `inconclusive`, and counts: `frozen`, `missing`, `fewer`, `broken`, `moved`, `retired`, `backward` `none`, `ran` or `no_ids`, seconds; never a test id or an output), `stack_none` (a build with allowed stacks whose `decide` named none: the allowed stacks, the name it found), `left_out` (a stack or a service this machine cannot run, left out of what `decide` offers: a count and up to three of the lines the operator was shown), `limit_wait` (a usage limit waited out: the node, `wait_kind` `reset` or `pause`, the seconds, the epoch it ends, the seconds used and the bound, whether the probe answered), `notify` (event, ok, a short reason when it failed) and `intervention`. Every field is data: a bounded single line (100 characters), a finite number or a short list of those;
the whole line is capped at 1000 bytes (a longer one is replaced by a `truncated` marker), control characters are
escaped by JSON, and the file stops growing at 8 MB. A hidden scenario never appears: `holdout_run` holds counts, and a
failing scenario shows in state and report by id and title only.

Each `factory resume`, `resume --retry`, `factory approve`, `factory reject` and `--budget` change is recorded as an intervention, in `state.json` under
`interventions` (`action`, time, node or the old and new budget; at most 200, `interventions_dropped` counts the rest)
and as an `intervention` event. Resuming a run that already ended, or a failed one without `--retry`, does nothing and
records nothing.

The log is in the run directory, so with the sandbox on it sits under `state_dir` where no sandboxed process can see
or write it (G5, tested with real bwrap). With the sandbox off it is `.factory/events.jsonl`: new builds ignore it
(`.gitignore` and `.git/info/exclude`, so a build that predates the log or an agent-written ignore file cannot commit
it), and a discard of the workspace keeps it.

### `factory stats`

One row per run on this machine and a totals row: every run under `[sandbox] state_dir` (`<state_dir>/<slug>/run`) and
every build made with the sandbox off (`<builds_dir>/<slug>/.factory`). Columns: outcome (`complete`, `partial`,
`failed`, or the node a run is at), cost, wall time (the sum of the nodes' seconds), issues done and blocked (the issue files that ended `blocked`, from the `issue_status` events: including those the report does not count because the issues after them delivered their work), cost per
done issue, attempts per issue, the share of implement attempts whose gate was red, the share of issues that came from
review, review rounds, the run's own holdout pass rate, denied calls per session, interventions, tokens by model
(in/out/cache read/cache write) and the share of session, gate and holdout seconds spent in gates and holdout runs, then two more: `factory_commit`, the
commit of the factory that built the run, and `serious_by_round`, the blockers plus majors the reviewer found in each
round, in order (`3,1`; a round that appears twice in the log counts once, with its last event). Tokens are those of the
whole session, subagents included, for sessions recorded from now on (see Run metrics).
A run records the factory's commit in `state.json` under `factory_commits` each time it starts or resumes under a commit
that differs from the last one recorded (at most eight, the latest; `+dirty` after a commit when tracked files differed
from it; nothing when the checkout is not a git checkout). The table shows the latest, cut to ten characters, with the
number of different commits in brackets when there was more than one (`1f2e3d4c5b+dirty (3)`); the CSV has every commit,
whole, separated by `;`. A run made before this has no commit and shows none; a run without an event log, or whose log has
no review event, shows `serious_by_round` empty, not 0. The totals row leaves both columns empty.
Totals add the numerators and denominators, so a ratio is never an average of ratios. Issue and attempt figures come
from `events.jsonl`; a run without a log shows them empty, as it does any ratio with nothing to divide by. `--csv`
prints the same rows as CSV for a spreadsheet: a cell that would start a formula (`=`, `+`, `-`, `@`) is prefixed with
`'`, and every text is one bounded line, so a cell can neither run a formula nor add a row. Slugs after `stats` limit it
to those runs.

The command only reads. State files, event logs and session logs are data another process wrote, so only the fields the
table needs are taken, each number is checked and each text is bounded; nothing of a hidden scenario is read beyond its
count. A state that cannot be read (not JSON, a link, over 16 MB) or that was made before sessions were recorded is
skipped with one `warning: skipped ...` line on stderr. `--backfill` derives the missing session records in memory
from `logs/NNN-node.json` (cost, turns, tokens, models, denied calls and API seconds; the issue and the model asked for
are not in a log) and writes nothing to the run. It works on `tracer-export5` and `tracer-plugin1`, which have no
`events.jsonl`, so their issue and gate columns stay empty.

Denied calls per session, cheap profile, same kind of idea: `tracer-export5` 0.36, `tracer-plugin1` 1.08, and
`tracer-denials1` 0.17 (2 denied calls, $0.16, made with `--permission-prompts none` and the Bash paragraph in the
rules). One run each, so it is a direction, not a measurement.

New `state.json` keys: `gates`, `paused`, `review_extra_rounds`, `stopped`, `plan_edit`, `plan_edit_problems`, `gate_passed`, `interventions`, `contract_sha`, `test_edits`, `failure_sigs`,
`blocked_reason`, `bounds_hit`, `outcome`, `partial_reasons`, `holdout` (counts and ids only), `claims`, `criteria`, and, for a build with a stack, `stack`, `stack_def` (the run's own copy of the stack's definition, guide and files), `stack_files` (path to git blob id), `quality` (metric to value), `red_checks` (issue file to the last 10 outcomes of the red check; a change run has it too, with `red_skipped`: the reason of each skipped check to how many, and `change.red_told` / `change.red_unapplied` for a run planned before the check) and, when the tests are frozen, `frozen_tests` (the tree the record describes and, per test id, the issue whose commit first made it pass and its number of cases), `frozen_checks` (issue file to the last 10 outcomes of the frozen-tests check), `frozen_notes` (the retirements and moves the review is told), `frozen_unverified` (the cases the review must judge: attempts whose earlier tests could not all be run again, with their verdicts), `frozen_changed` (the earlier test files that attempts modified), `frozen_refusals` (the issues that froze the tests a refusal named, for a conflict claimed after it), `frozen_rebuilt` (how many times the record was made again from HEAD), `refiled` (blocked issue to the issue that replaced it after a confirmed conflict) and `revises_granted` (the earlier tests an issue made from a review finding may change). A `state.json` written before they existed
resumes normally.

### `factory lessons signals`

`factory lessons signals [--min-runs N]` clusters what recurs across the runs on this machine (the same runs `factory stats`
reads) and prints a cluster only when it was seen in at least N runs (default 5; a cluster counts a run once however often
it repeats there). It makes no model call and needs no LLM configuration; it only reads `state.json` and `events.jsonl`,
and a run with no event log is skipped with a `warning: skipped ...: no event log` line on stderr. Output is grouped by
kind, most widespread first, at most 30 clusters and 3 examples each.

| Cluster | Built from | Limit |
|---|---|---|
| failure signatures by node | `gate` events that were red: the node and the first line of the reason | the log keeps one line of reason, not the test output |
| denied calls | `state["denials"]`: the node and what was attempted (`command npm install`, or the first input name such as `file_path`), never its arguments | the state keeps the first 300 characters of each call (enough to read a command), made printable, at most 20 distinct calls per session; the report's "Denied tool calls" section shows the same |
| blocked reasons | `issue_status` events that are `blocked` (with their reason, or "(no reason)") and the `verdict` event's reasons | a verdict keeps 8 reasons |
| criteria that fail hidden checks | `state["holdout"]["failing"]`: the **id** of each failed check, reduced to its story (`story US-2`) | ids are per PRD, so this says which story slot fails, not what the criterion asked; the title next to an id, and anything else of a scenario, is never read |
| recurring review findings | the `title` that `issue_status` events now carry for an issue opened from a serious review finding | recorded since this ticket (older runs have none); a finding tied to a hidden check is recorded by id only, because its issue title holds the scenario title |

Everything read was written by other processes and much of it by agents, so each text is made one bounded line and then a
cluster key: lower case, with paths, hashes (7 or more hex digits), criterion ids and numbers replaced by `<path>`,
`<hash>`, `<ids>` and `<n>`, cut to 100 characters. Two failures that differ only in a temp path, a line number or a commit
id share a key. Examples are the first distinct raw lines (bounded, control characters removed). A bench trial is an
ordinary run, but the trials of one idea under one variant count together as one run toward `--min-runs`: one idea built
many times is not evidence the failure recurs. Guarantee G4 is untouched: nothing of a hidden scenario beyond an id is read,
tested with a marker string. The only addition to what runs record is that `title` on review-opened `issue_status` events
(a bounded line, as every event field is).

### The retro: candidate lessons from a finished run

```toml
[retro]
enabled = false     # off by default
budget_usd = 0.5    # this one session's own cap (the run's total budget caps it too)
timeout_s = 300
```

With `enabled = true`, after a run ends (shipped, partial or failed; not paused and not stopped by you) one session reads a
summary of the run and proposes at most five candidate lessons about the factory's own prompts, skills, gate checks or
configuration. They are written to `<[sandbox] state_dir>/lessons/<slug>.json` (the form a later `factory lessons propose` reads:
`version`, `slug`, `outcome`, and per lesson an `id` (`<slug>.<n>`), `observation`, `evidence`, `target` (`kind` one of `prompt`, `skill`, `gate_check`,
`config`, and a `name`) and `deterministic` with a one-sentence `check` for whether a deterministic check could replace it) and
`<slug>.md` (for you). This is the first place a session's output is meant to influence the factory, so both ways are narrow.
Nothing is loaded, applied or committed: no prompt, plugin, configuration or run reads that directory (tested: a second run
makes the same prompts with and without lessons files), a person reads the lessons, and the later steps (a patch limited to
`prompts/` and `plugin/`, then a bench comparison before the owner merges it) are what stand between a build and the factory's
definition.

What goes in. The summary is built by the orchestrator from the run's events, session metrics, the last two review documents and
the notes on blocked issues; it never reads the holdout store, holds a hidden scenario's id and pass or fail only (every title the state keeps, `holdout.titles` and `holdout.failing`, is cut out of every text in any case, spacing or file-name form, and an issue is shown by its number only: its file name is made from a title), and is bounded as a whole (20000 characters) and per part. Each piece of agent-written
text is bounded, stripped of control characters and put in a fence its own backticks cannot close, and the prompt says a fence
is data. The session has no tools at all, no plugin and no factory rules, runs in an empty directory with a private home, and,
sandboxed, cannot see the prompts, plugin, MCP or builds directories, any other run (the sandbox state directory is masked), the
holdout store or the bench directory; it never runs with `session_isolation = "inherit"` (the operator's own MCP servers and hooks would be tools): `project`, or `bare` when configured. What comes out is validated against a schema and again by hand: at most five lessons,
every field bounded and printable, `target` named from what exists (a prompt file, a plugin skill, an unprotected configuration
key; a gate check only by a plain name), anything else dropped. Written atomically outside the build, never through a link.

A retro never changes a run. It runs after the verdict and the notification; an exception, a timeout, an outage (it is not
retried and nobody waits for it), unusable output, or no budget left is one `retro` event and a warning line, and the outcome,
the exit code and the checkpoint are as they were. Its cost joins the run's (a session record for node `retro`, `cost_by_node`)
inside the total budget cap (G6). `factory bench` trials never run a retro (the bench replaces `[retro]` for every trial) and a
variant may not set it. Guarantees touched: G4 (nothing of a scenario beyond an id and pass/fail reaches the summary; tested with
markers in a scenario's title, command, input and expectations, the store and its results file), G5 (the lessons are outside the
build and the sandbox, and nothing reads them back) and G6 (above). G1 is touched only in the stricter direction (a policy for this session that hides more than a build's own; tested at the policy level, not by a bwrap probe, and with `mode = "off"` nothing is contained). Not weakened: G2, G3. A title is cut out only as the state holds it: text in which an agent paraphrased a title is not.

### From a lesson to a change: `factory lessons propose` and `record`

**The risk, in plain words.** A run's output is text an agent wrote. The retro reads it and writes a lesson, and a lesson can ask
for a change to a prompt or a skill that every later build reads. That is an instruction path from one build into all the
builds after it, and the only one the factory has: whoever (or whatever) can put a sentence into a run's output could try to
put it into the factory's own definition. Nothing is applied automatically, and three defences stand on this path.

1. **Patch scope, enforced by the orchestrator on the patch itself.** The patch is parsed and refused whole unless every path
   it names (old and new name, in every header) is an existing regular file that is `prompts/<name>.md` or markdown below
   `plugin/skills/`. Refused: `factory/`, `bin/`, `config.toml`, `tests/`, `mcp/`, the bench, anything else; a path with `..`,
   an absolute path, a backslash, or a path through a link; a new, deleted, renamed, copied, mode-changed, linked or binary
   file; a patch that does not apply cleanly to the tree as it is now (no fuzz); text with control or invisible characters;
   and the prompts of this machinery (`retro`, `propose`). Inside `plugin/` only text a session *reads* is in scope: hooks,
   scripts, JSON and settings files, agent definitions (their front matter grants tools), the manifest, and the front matter
   of a skill (`allowed-tools`, hooks) are refused, whoever wrote the patch. `factory lessons check-patch FILE` applies the same
   check to a patch you wrote or edited.
   (File names must carry git's `a/` and `b/` prefixes, so that git and this check read the same path; a test compares
   `git apply --numstat` with the check.)
2. **A person.** `propose` writes files below `proposals/<lesson id>/` (`proposals_dir`, git-ignored, never inside `prompts/` or
   `plugin/`; not in `<state_dir>/lessons/patches/` as the roadmap first said, because a variant's `prompts_dir` may not lie inside the
   sandbox state directory) and prints how to continue; it never writes `prompts/` or `plugin/` and never touches the git index (tested: both
   directories, the status, the staged diff and the index file are the same after it). Nothing in the factory reads `proposals/`.
   Adopting a patch is your own apply of `patch.diff` after reading it.
3. **The bench.** The patched copy (`proposals/<id>/prompts/` or `plugin/`, the factory's own directory with the patch applied)
   is what a bench variant points at: `prompts_dir = "..."` or `plugin_dir = "..."` in `bench/variants/<name>.toml`, which
   `factory bench run --variant base --variant <name>` builds and grades with your scenarios, and `factory bench report`
   compares with Wilson intervals (and says plainly when they cannot be told apart). `record --decision accepted` is refused
   without a sweep in which the variant and `base` both finished trials, and when the variant is lower with intervals that do not
   overlap. It is a tripwire, not a proof: overlapping intervals are not evidence that the patch is no worse.

Who writes the patch text: one private session with no tools, no plugin, no factory rules and an empty directory, under the
retro's own cap (`[retro] budget_usd`, `timeout_s`; it needs no `enabled`, because you asked), sandboxed with the factory's
directories and every other run masked. It is given only the lesson (fenced as data, read back through the retro's validator
because the file sits on disk where it could have been edited) and the target file's current text, and answers with at most
five exact replacements. It names no path and writes no file; the orchestrator makes the diff itself and runs it through the same
scope check as any patch. Every target kind needs a session (a lesson is prose). A lesson aimed at a `gate_check` or a `config`
value cannot be patched under the scope rule: `propose` refuses it and says to change it by hand, then `record` what happened.
Prefer a deterministic check to more prompt text where the lesson says one could replace it.

`docs/lessons-log.md` is append-only for commands and yours to read and edit. One entry per decision, in a fixed shape: a heading
`## <date> <lesson id>` and the lines `lesson`, `evidence`, `target`, `bench` (the sweep id and the report's own figures for the
variant and `base`, read from the sweep, not typed), `decision` and `note`, each one printable line of a bounded length. Lesson
text can therefore not start another entry or change a field; the entry is parsed back before it is written, a linked log is
refused, and a lesson that fails the validator is not copied in.

Guarantees touched: G4 (the session sees one lesson and one file of the factory's own, never a scenario; the lesson came from the
retro's sanitised summary), G5 (the lessons are read back as untrusted, the session cannot see the state directory, nothing a
run's own sandbox can reach is written, and the log and proposals are outside every build), G6 (one session under a cap; `record`
and `check-patch` spend nothing), and G1 only in the stricter direction (a session that sees less than a build's). G2 and G3 are
not touched: no commit is made and the gate does not change. Tested in `PatchScope`, `LessonPropose`, `LessonsLog` and `LessonsCli`.
