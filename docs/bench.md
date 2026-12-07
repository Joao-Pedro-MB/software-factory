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
key; a node the configuration does not name is refused, and a judge's fallback is held to the same rule as the config's own);
the whole numbers `max_node_retries`, `max_infra_retries`, `infra_backoff_s`, `max_plan_revisions`, `max_issues`,
`max_attempts_per_issue`, `max_implement_runs`, `max_review_rounds`, `test_timeout_s`; `use_plugin`; `session_isolation`
(`project` or `bare`, never `inherit`); the `experiments` table ([Experiment flags](settings.md#settings); a flag that does not exist or is not true or false is refused); and two keys that exist only for variants, `prompts_dir` and `plugin_dir`, which make
the factory's own prompts and skills something a sweep can compare. Anything else is refused and nothing is spent: the keys that
guard the guarantees are named in the message (`sandbox`: G1, G3, G5; `holdout_dir`, `use_holdouts`, `max_holdout_scenarios`,
`holdout_scenario_timeout_s`: G4 and equal grading; `total_budget_usd`: G6, so that one per-trial budget makes the ceiling
true, and a `node_budget_usd` cap is still clamped to what is left of it; `supply_chain`: G3; `quality` and `stacks_dir`: the
stacks and their minimums are the factory's own definition of a passing build; `bench_dir`, `builds_dir`,
`bench_max_spend_usd`, `mcp`; `retro`: a trial never runs a retro), and an unlisted key is "unknown".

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
A trial that failed is finished: its failure is its row, and resuming does not retry it. A trial whose saved state cannot be read gets an `error`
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
