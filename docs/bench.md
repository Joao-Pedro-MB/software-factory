# Bench

Measuring success with checks the factory did not write. The bench's own directory is described in [../bench/README.md](../bench/README.md).

## `factory bench run`

Measures success with checks the factory did not write. The operator keeps ideas in `bench/ideas/<id>/`: `idea.md` (the
idea, exactly as a build receives it) and `scenarios.json` (the owner's grading scenarios, in the holdout format and
checked by the same validator, none of them cut to `max_holdout_scenarios`; see `bench/README.md`; `bench/ideas/wordcount`
is an example). `bench run` builds each chosen idea `--trials` times, one trial after another, each an ordinary run in
`<builds_dir>/bench/<sweep>/<slug>` with the slug `bench.<sweep>.<idea>.base.t<k>`. The sweep id is new every time and
`factory new` refuses a slug beginning `bench.`, so a trial's workspace, run state and holdout store are nobody else's.

Each trial is graded from an export of its release tag (of `HEAD` when the run did not ship): the contract's `setup_cmd`,
then the owner's scenarios, offline, in the command sandbox, never in the workspace. A run that never got as far as a
committed contract scores zero. No trial is ever dropped: a build that fails, or cannot start, has a row.

The command prints the spend ceiling (ideas x trials x `total_budget_usd` of the profile) and refuses above `--max-spend`
(default `bench_max_spend_usd`, 50). It also refuses to start with `[sandbox] mode = "off"`, because the scenarios are
secret only while the sandbox hides `bench_dir` from every process a build starts (it is denied in every policy, like
`holdout_dir`, whether or not a sweep is running).

One row per trial is appended to `<builds_dir>/bench/<sweep>/results.jsonl` as the trial ends (`manifest.json` in the same
directory says what the sweep holds and how each trial stands). Columns: `sweep`, `idea`, `variant` (its name; `base` is the configuration as it is), `trial`,
`slug`, `outcome` (`complete`, `partial`, `failed`, `error` when the run could not even start), `graded_from` (`tag`,
`head`, `none`), `passed`, `total`, `pass_fraction`, `success` (every scenario passes), `failing` (scenario ids), `cost_usd`,
`wall_s` (the build), and `ho_passed`, `ho_total` (the factory's own holdout verdict, for comparing with the owner's).
Only ids, counts and the run's own figures reach a row; nothing of a scenario's command, input, files or expectations
enters a workspace, state, prompt, event or row. This touches G1 (what a sandboxed process can read) and G4 (a hidden
check sees an export, not the workspace); both are tested, G1 with real bwrap.

### Variants

    bin/factory bench run --ideas wordcount --trials 3 --variant base --variant one-review-round --max-spend 100

A variant is an overlay on the configuration, `bench/variants/<name>.toml` (a name matches `[A-Za-z0-9][A-Za-z0-9_-]{0,29}`;
`base` is the configuration as it is and has no file). Without `--variant` a sweep runs `base` alone; a sweep runs exactly
the variants named, so give `base` to keep it beside the others. Every idea is built `--trials` times under each, and the
spend ceiling is ideas x trials x variants x `total_budget_usd`. The variant file is in `bench_dir`, hidden from every build.

A variant may set only: the tables `models`, `effort`, `fallback_models`, `node_budget_usd` and `timeouts_s` (merged key by
key; a node the configuration does not name is refused, and a judge's fallback is held to the same rule as the config's own; the variant's models are also checked under `judge_separation`, worked out again from the variant's own models, so a variant cannot put a judge in its author's family when the configuration holds that rule; `judge_separation`, `model_weights` and `model_prices` may not be set by a variant);
the whole numbers `max_node_retries`, `max_infra_retries`, `infra_backoff_s`, `max_plan_revisions`, `max_issues`,
`max_attempts_per_issue`, `max_implement_runs`, `max_review_rounds`, `max_prd_amendments`, `test_timeout_s`; `use_plugin`; `budget_stop` (`first` or `whole`, as in `config.toml`: what a budget that cannot pay all the work after a review does); `session_isolation`
(`project` or `bare`, never `inherit`); the `experiments` table ([Experiment flags](settings.md#settings); a flag that does not exist or is not true or false is refused); and two keys that exist only for variants, `prompts_dir` and `plugin_dir`, which make
the factory's own prompts and skills something a sweep can compare. Anything else is refused and nothing is spent: the keys that
guard the guarantees are named in the message (`sandbox`: G1, G3, G5; `holdout_dir`, `use_holdouts`, `max_holdout_scenarios`, `holdout_batch_criteria`, `max_holdout_total`,
`holdout_scenario_timeout_s`: G4 and equal grading; `total_budget_usd`: G6, so that one per-trial budget makes the ceiling
true, and a `node_budget_usd` cap is still clamped to what is left of it; `supply_chain`: G3; `quality` and `stacks_dir`: the
stacks and their minimums are the factory's own definition of a passing build; `bench_dir`, `builds_dir`,
`bench_max_spend_usd`, `mcp`; `retro`: a trial never runs a retro; `usage_limit_wait_s`: how long the owner's account is waited for is the owner's choice, not something a variant compares), and an unlisted key is "unknown".

`prompts_dir` and `plugin_dir` are paths, relative to this repository or absolute. A path that is not a directory, a
`prompts_dir` that lacks any prompt file the factory has, a `plugin_dir` without `.claude-plugin/plugin.json`, a directory
holding a symlink, or one inside or containing `bench_dir`, the holdout store, the sandbox state directory or `builds_dir`
refuses the sweep before it starts; the factory's own directory is never used in its place. A `plugin_dir` is mounted
read-only into the sandbox like `plugin/`. Resuming a sweep (below) reads each variant again and refuses if its file, or any
file in the directories it names, differs from what the sweep began with (a hash of them is in the manifest).

### Resuming a sweep

A sweep can take hours, so stopping it (Ctrl-C) or a crash loses nothing that finished:

    bin/factory bench resume <sweep>      # the id `bench run` printed; also the directory name under <builds_dir>/bench/

A row in `results.jsonl` is the record that a trial is finished; `manifest.json` follows it (`pending`, `running`, `done`,
and for a finished trial its `outcome`). Resuming skips every trial that has a row, so none is built or counted twice,
even when the process died between writing a row and updating the manifest. A trial that stopped midway continues from its
saved run state (like `factory resume`); one that had ended is only graded again; one that never saved a state starts over.
A trial that failed is finished: its failure is its row, and resuming does not retry it. A trial the machine failed (a login that expires, a service or
tool that is missing, an API outage or usage limit that outlasted `max_infra_retries`; a timeout, an untrusted ending or an exit by signal that persisted is not, since the build can cause those, and stays `failed`) is `stopped`, not `failed`, and resuming runs it again from the node it stopped at. A trial whose saved state cannot be read gets an `error`
row. The sweep resumes with the profile and per-trial budget it began with, each remaining trial under the variant it began
with, and refuses to resume when an idea's text or scenarios, or a variant, changed since it began (results compare only
within one version of the ideas and variants); the manifest holds a hash of each, never a scenario. One process works on a sweep at a time (a lock file with its pid). `wall_s` of a resumed
trial counts only the resumed part. The manifest and the rows are read back as data: bounded in size, every field checked,
the trial list must be exactly the one the ideas and `--trials` imply, and a row that is torn, repeated or not the sweep's is
dropped when the file is tidied. Resuming still refuses with the sandbox off, and touches no guarantee beyond those `bench run`
already tests (G1 and G4); it prints nothing of a scenario.

## `factory bench report`

    bin/factory bench report <sweep>            # Markdown to the terminal
    bin/factory bench report <sweep> --csv      # the per-idea, per-variant table as CSV
    bin/factory bench report <sweep> --out DIR  # write DIR/report.md and DIR/report.csv instead

Turns a sweep's rows into what the operator decides on. It only reads: it does not tidy `results.jsonl` (a sweep may be
running) and writes nothing unless `--out` is given. Per idea and variant: successes over finished trials with a 95% Wilson
score interval (a success is a trial in which every one of the owner's scenarios passed; a failed trial, or one that never
scaffolded, is a failure and stays in the denominator, a trial not yet finished is not counted); the mean scenario pass
fraction; outcome counts; cost and wall time per success (the total of every finished trial, failures included, over the
number of successes; none when there is no success); the `factory stats` run metrics taken from each trial's own run state
(a trial whose record is gone is left out of that row); and agreement. **Agreement:** the factory's own holdout verdict on a
trial is a pass when every one of its holdout scenarios passed (`ho_passed == ho_total`, at least one scenario); the owner's
grading is a pass when every one of the owner's scenarios passed; the two agree when they are the same, and the report counts
agreements and each kind of disagreement (factory pass with owner fail, and the reverse). A trial with no factory verdict
is left out of that count and shown separately. The report prints this definition itself.

The variant comparison gives, for every pair of variants on an idea, the difference in success rate in percentage points
and compares the two Wilson intervals. When they overlap the report says the trials cannot be told apart (and that this is
not evidence the variants are equal); only when they are apart does it say one is higher. With a few trials per cell the
intervals are wide (3 of 3 is compatible with a true rate near 44%), so expect "cannot be told apart" until a sweep has
many trials. The rows and manifest are read as data, as `resume` reads them; every cell is one bounded line, a CSV cell that
would start a formula is prefixed with `'`, and Markdown cells have the characters that break a table or add markup escaped.
The report prints no scenario id and nothing else of a scenario. A sweep made before ticket 12 (no idea fingerprints in its
manifest) can be reported, not resumed.

## Ticket cases: `factory bench run --changes`

`bench run` measures product builds. The other half of the factory, tickets delivered into an existing repository with `factory change --queue`, is
measured by a **ticket case**, kept in `bench/changes/<name>/` (`<name>` matches the same pattern as an idea's):

    bench/changes/<name>/repo/          the starting repository as a plain directory tree (no .git: the bench makes the repository)
    bench/changes/<name>/tickets/       one or more Markdown files, run in name order as a queue (`01-task.md`, `02-feature.md`)
    bench/changes/<name>/checkers/*.py  the owner's graders (1 to 10)
    bench/changes/<name>/bench.toml     optional: stack, test_cmd, budget_usd, checker_timeout_s

    bin/factory bench run --changes py-notes,go-kv [--profile P] [--trials N] [--variant V ...] [--max-spend X]

`--changes` with no names sweeps every case; it takes no `--ideas` and no `--stack`. Everything else is the ideas' sweep: the same sweep id and directory,
`manifest.json`, `results.jsonl`, lock, `bench resume <sweep>` and `bench report <sweep>`, and the same refusals (the sandbox must be `bwrap`, and a case, a
variant or the configuration that changed since a sweep began refuses its resume). The manifest says `"kind": "change"`.

**A checker** takes the path of a checkout of the delivered branch as its one argument and prints, as its last JSON line,
`{"keep": [passed, total], "new": [passed, total]}`: `keep` is behaviour that existed and must still hold, `new` is what the tickets asked for. Anything else it
prints is ignored, and so is its exit status (a checker exits non-zero when a check fails). Checkers are the owner's grading: they are never copied into a
workspace and never shown to a session, and nothing of a checker but its two counts reaches a row, the manifest, an event or a report.

**A trial** makes a fresh git repository of `repo/` with one commit (`<sweep>/<slug>/repo`, slug `bench.<sweep>.<case>.<variant>.t<k>`), copies the tickets to
`<sweep>/<slug>/tickets` (so no two trials share a queue record), and runs `tickets.run` on them as `factory change --queue` would, each ticket with its own
budget, with `[gates]` and `[retro]` off. The queue's rules are the product's: it stops at the first ticket that is not delivered complete, and the ones after
it are `not_run`. The last branch the queue delivered (a partial one too) is then exported with `git archive` into an empty scratch directory and every checker
is run on a fresh export of it with `python3 -I -` (the checker's source on its standard input, so it is on no disk the delivered code can read), a private
`HOME` and `TMPDIR`, its own process group and a timeout (`checker_timeout_s`, default 900), outside any run's workspace. When the sandbox is on, the checker runs
under the command policy as a scenario does (no network, the bench directory and the holdouts denied, a throwaway overlay of the checkout, a pid namespace of its
own); with `[sandbox] mode = "off"` it runs on the host, as everything else does then. The owner's repository is recorded again after the grading. A delivered
program that prints a result line after the checker's own can still win it: the checker's output is read by its last JSON line. A trial that delivered nothing has no branch to grade.

**The owner's repository must not move.** The trial records its HEAD, its refs other than the `factory/` branches the queue adds, and its status before and
after; a difference is `owner_moved` in the row, the case fails (`success` is false), and the report lists it under FAILED.

**The spend ceiling** is tickets x trials x variants x the budget of a ticket (`budget_usd` of `bench.toml`, else `change_budget_usd` of the profile), and the
sweep is refused above `--max-spend` as for ideas.

**A case is validated when it is loaded** (and so before anything is spent): the checkers are run on the starting repository, and the case is refused when a
checker gives no usable result there, when a `keep` check does not pass whole (what must still hold does not hold before any work), when a checker's `new` checks
all pass already (the tickets ask for nothing: the case is done), or when no checker has a `new` check. A resume does not validate again: the fingerprint of the
case (its tree, tickets, checkers and `bench.toml`) is what proves it is what the sweep began with. `bench.toml` keys: `stack` (the stack a project the factory
built names in its own contract; checked to be enabled; none for a foreign repository such as the shipped cases), `test_cmd` (pins the project's test command, as
`--test-cmd`), `budget_usd` (per ticket), `checker_timeout_s`.

Rows have the columns of an idea's row (`passed` and `total` count the checks, `keep` and `new` together; `success` needs the outcome `complete`, every `keep` and
`new` check passing, no checker error and the repository unmoved; `failing` is empty) and, for a ticket case: `kind` (`change`), `tickets` (one word per ticket:
`complete`, `partial`, `undelivered`, `failed`, `stopped`, `unfinished`, `not_run`), `keep` and `new` (`[passed, total]` summed over the checkers, `null` when nothing was
graded), `graded_from` (`branch`, or `none` when nothing was delivered), `checker_errors` (`<checker>: timeout`, `no_result`, `bad_result` or `cannot_start`),
`owner_moved`, and `fidelity` (the fidelity check's units, carried, open and unjudged counts summed over the tickets), besides the run's red-check counts and the
other recorded fields of an idea's row, summed over the tickets. The outcome is `complete` (every ticket), `partial`, `failed` (a ticket's run failed: finished, as
for a build), `stopped` (the machine stopped a run; `bench resume` goes on with it from its saved state), `error` (no run could begin) or `crashed (queue)`.

A ticket run's slug is the queue's and says nothing of the sweep, so each run's state carries `bench_group` (`bench-change:<case>:<variant>`), which `factory lessons signals` counts as one run for all the trials of a case and variant, as it does the slugs of an idea's trials.

The report shows ticket cases in their own table: per case and variant the trials that finished, **delivered complete** (every ticket complete) with its 95%
Wilson interval, trials in which every check passed, the mean `keep` and `new` fractions, the trials in which the owner's repository moved, and the cost and time
per trial; then one line per trial (tickets, keep, new, red checks, open fidelity units, notes). A trial that crashed, or whose grading could not start, is listed apart
and is in no rate or mean; a trial whose checker timed out or gave no usable result counts in every rate as a failure and is left out of the keep and new means only.
A trial in which the owner's repository moved is never delivered complete, whatever its tickets did. `bench report --against` does not compare ticket sweeps yet.

The first cases were used by hand before: `py-notes` (a planted id bug, a refactor, a `stats` command) and `go-kv` (a planted prefix bug, an `export` command),
each with its checkers on the final tree. A test checks that every checker passes `keep` whole and no `new` whole on the untouched starting repository.
