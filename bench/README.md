# bench

The owner's task set for `factory bench run`. Everything here is hidden from every sandboxed process (`bench_dir` in
`config.toml`): the scenarios grade a build, so a build must never see them.

    bench/ideas/<id>/idea.md          the idea, exactly as a build receives it; pin commands, flags, exit codes and formats
    bench/ideas/<id>/scenarios.json   the grading scenarios, in the holdout format (see `docs/hidden-scenarios.md`)

`<id>` matches `[A-Za-z0-9][A-Za-z0-9._-]{0,39}`. A scenarios file the holdout validator refuses stops the sweep before
anything is spent. Write the scenarios yourself, from the idea, not from a build: that is what makes them an independent
grader. `wordcount` is a small example.

A scenario's input `files` are written to a directory of their own, named by `$HOLDOUT_TMP`, not to the directory the
command runs in: write `python3 tool.py "$HOLDOUT_TMP/in.txt"`, not `python3 tool.py in.txt`. A scenario that names its
input bare fails every build, however correct.

Besides the positive expectations, a scenario can assert absence: `stdout_not_contains` and `stderr_not_contains` (lists of
text that must not appear) and `files_absent` (paths below `$HOLDOUT_TMP` that must not exist), for example "no output
file is created when the input is invalid".

    bin/factory bench run --ideas wordcount --trials 2 --profile cheap --max-spend 10

prints the spend ceiling (ideas x trials x the profile's `total_budget_usd`) and refuses above `--max-spend`. Rows are
written to `<builds_dir>/bench/<sweep>/results.jsonl`.

    bench/variants/<name>.toml        an overlay on the configuration, for comparing models, bounds, prompts or skills

    bin/factory bench run --ideas wordcount --variant base --variant one-review-round --max-spend 20

runs every chosen idea under each named variant (`base` is the configuration as it is) and multiplies the ceiling by the
number of variants. A variant may set `models`, `effort`, `fallback_models`, `node_budget_usd`, `timeouts_s`, the retry and
round bounds, `use_plugin`, `session_isolation` (`project` or `bare`), the `[experiments]` flags (`no_web_in_code`, `skip_research`,
`skip_plan_review`, `deny_list_shell`, `stop_hook_tests`, `per_issue_holdout`; see "Experiment flags" in `docs/settings.md`; `no-web-in-code`, `skip-research`, `skip-plan-review`, `deny-list-shell`, `stop-hook-tests` and `per-issue-holdout` here set one each), and `prompts_dir` / `plugin_dir` (a path relative to
the repository or absolute, outside `bench/`; a missing or incomplete directory refuses the sweep). It may not set the
sandbox, the holdouts, `total_budget_usd`, `bench_dir`, `builds_dir`, `supply_chain` or `mcp`. See "Variants" in the main
README. `one-review-round` is a small example. Like an idea, a variant (and the files of the directories it names) must not
change while a sweep is unfinished: resuming refuses.

A sweep that is stopped (Ctrl-C) or crashes is finished with `bin/factory bench resume <sweep>`: trials that have a row are
kept, one that stopped midway continues, the rest are built. A failed trial is finished and is not retried. Do not edit an
idea or its scenarios while a sweep is unfinished: resuming refuses when they changed.

    bin/factory bench report <sweep>

prints, per idea and variant, successes over trials with a 95% Wilson interval, the mean pass fraction, outcome counts,
cost and wall time per success, the run metrics, how often the factory's own holdout verdict agrees with your grading
(both pass or both fail), and, when a sweep has several variants, the difference between each pair and whether their
intervals overlap. Overlapping intervals mean "cannot be told apart", which is what a few trials usually give. `--csv`
prints the table as CSV; `--out DIR` writes `report.md` and `report.csv`. It only reads.

## How to run it

    bin/factory bench run --ideas ledger --trials 1 --profile cheap --max-spend 6        # one idea, one trial
    bin/factory bench run --ideas wordcount,ledger,ingest-retry,sessions,inventory --profile cheap --max-spend 30   # one pass
    bin/factory bench run --ideas ledger,ingest-retry --trials 3 --profile cheap --stack python --max-spend 30      # chosen ideas, 3 trials, one stack
    bin/factory bench run --ideas tracker --trials 1 --profile medium-cheap --max-spend 10                        # the medium-size idea
    bin/factory bench report <sweep>                                                      # what it says (reads only)

(`orders-pg` is in a default pass when `[services.postgres]` is configured, `docker` answers and the pinned image is here: all three shipped stacks list `services = ["postgres"]`; without Docker or the image `bench run` refuses it with the command to run: see Services below.) A **matrix of stacks** is one sweep per stack (`--stack python`, then `--stack go`),
compared with `--against`. To **compare two versions of the factory**, run the same ideas with the same trial count under each (check out
the version, run, note the sweep id), then

    bin/factory bench report <sweep-of-the-new-one> --against <sweep-of-the-baseline>

which prints, for every idea and variant that both sweeps ran: the successes with their 95% intervals and whether the intervals are apart;
the differences A minus B (A is the first sweep, the one under test; B the baseline) in success rate, mean pass fraction, dollars and wall
seconds per trial, and median mutation score; the factory commit that each sweep's rows name; per pair the trials each side has, how many of
them crashed or could not be graded, and what the success-rate rule can show at those counts; a **Not comparable** list; and a **regressions**
list: an idea and variant whose success rate fell with the intervals apart, or whose median pass fraction fell by 0.1 or more. `--csv` prints
the pairs as CSV, `--out DIR` writes `comparison.md` and `comparison.csv`. Two variants inside one sweep are compared as before, in the plain report.

**What the comparison can say.** The success-rate rule compares two 95% Wilson intervals, and with a few trials they overlap whatever the
rates are. The table below is made by `benchreport.rule_table()` from `benchreport.wilson` (a test holds this text to it), for the same
number of trials on each side:

| trials a side | success-rate rule (a fall with the intervals apart) | smallest fall it can show | median rule (median pass fraction down by 0.1) | a regression is |
|---|---|---|---|---|
| 1 | cannot fire | never | can fire | labelled `not decisive` |
| 3 | cannot fire | never | can fire | labelled `not decisive` |
| 5 | can fire | 0 of 5 against 5 of 5 | can fire | decisive |
| 10 | can fire | 0 of 10 against 6 of 10 | can fire | decisive |

So with 1 or 3 trials a side every regression the report lists comes from the second rule alone, "the median pass fraction fell by 0.1", on
the median of one to three builds, and it is labelled `not decisive`; with 5 the first rule can fire only for 0 of 5 against 5 of 5, and with
10 for 0 of 10 against 6 of 10 (or a bigger fall). "None found" is therefore not a proof that nothing got worse, and a `not decisive` line is a
reason to run more trials of that idea, not a finding.

**What is not counted, and what is not compared.** A trial whose build never ended by itself (the orchestrator died: outcome `error`, or `crashed (<node>)` when it had saved a state at that node; `unknown`; or `stopped`: the operator ended it at a gate, or the factory itself
stopped it for the machine: the login, a service, a tool or an image that is not there) is *crashed*, and one that shipped but could not be graded is *ungraded*: each is counted apart and listed, and is in no
success rate, mean or median (their dollars and seconds are in the cost figures, which are of every trial that ran). A build that failed is a
failure and counts. A pair is listed under **Not comparable**, and never as a regression, when the idea's text or scenarios differ between
the sweeps (the fingerprints), when either sweep's manifest has no fingerprint for the idea (a manifest from before they were kept proves
nothing about the idea being the same), or when the two were built on another stack. The briefs and scenarios of `ingest-retry` and `inventory`
were changed once (a repeated option no longer in a scenario, and the time a program may take on 50,000 movements stated in a brief), so a sweep
made before that is not comparable with one made after for those two ideas.

Each row of `results.jsonl` also records, from the trial's own state (an old row lacks them and is still valid): `stack`, `services`,
`factory_commit` (`+dirty` when tracked files differ from it), `coverage`, `mutation` (the mutation check's score), `partial_reasons` as
short codes (`holdout_fail`, `holdout_skipped`, `blocked`, `open`, `deferred`, `unclaimed`, `spec_conflict`, `dependency`, `review_cap`, `review_budget`,
`other`: never the sentence), the outcome counts of `red_checks` and `frozen_checks`, `gate_s`, `holdout_s`, `session_s`, `sessions` and
`denials`. The plain report shows them under "What the builds recorded".

## The regression ideas

`wordcount` is a smoke test. The other five are small and data-intensive: each brief pins its subcommands, flags, exit codes and the exact
standard output and error formats the scenarios check (and nothing about how to design the program), so the same brief builds in
Python, Go or Kotlin, and each has 14 to 18 scenarios written from the brief alone. `tracker` is the one medium-size idea, written the
same way at about three times the size (a brief of about 17,000 characters, 60 scenarios, a reference of about 800 lines), to see whether
the factory delivers a product of about 8 issues `complete`: build it with the `medium-cheap` profile (`config.toml`: Haiku on every node
at low effort, $10, at most 8 issues). The cheap profile's 3 issues are too few for it, and a sweep without `--ideas` builds it too,
under whatever profile is named. What a trial of it costs has not been measured.

| id | default stack | what it tests |
|---|---|---|
| `wordcount` | python, no stack | the smoke test |
| `ledger` | python | idempotent load, all or nothing (invalid rows and conflicts reject the whole file), exact money (no float: a 15-digit amount that a double cannot hold), as-of balances, a daily running balance with an opening balance, 50,000 rows |
| `ingest-retry` | python | ingestion with retries: transient (exit 75) and permanent failures, exponential backoff, a commit per page, resume after a failure, the first copy of an id wins, malformed lines, a count of retries kept across runs; the source is a script the scenario writes, which logs every call |
| `sessions` | go | deduplication with a deterministic winner among differing copies, out-of-order and late events, order independence (A then B = B then A = A and B concatenated), the gap boundary (exactly 30 minutes), offsets near midnight, the rejects file, nearest-rank percentiles, 60,000 events in descending order |
| `inventory` | kotlin | stock levels as of an instant, the order of movements at one instant, negative-stock crossings, transfer matching (unmatched, mismatched, same warehouse), export, 50,000 movements |
| `tracker` | python | medium size: projects and tasks in one store file, a workflow whose moves have rules (an assignee, every dependency done, dates that do not go back), dependencies with cycles refused through other tasks, time entries that may not overlap (touching ones may) and run past midnight, a query language with precedence and precise errors, sorting with missing values last both ways, a workload report per ISO week (week 1 of 2025 starts in 2024) and a progress report, CSV and JSON export, an import that round-trips and is all or nothing, an undo of the last 3 changes that restores the id counters |
| `orders-pg` | go, with `services = ["postgres"]` | Postgres: a schema migrated from a previous version with data, a versioned upsert (late corrections, replays), UTC days on a server whose zone is Asia/Kolkata, two imports at the same time on overlapping files (OP-5 and OP-5b: a correct build passes them every time, a build with a lost update fails one or both, which one is the race's to say: they grade a wrong build noisily and a correct one stably), the connection from the environment |

**`{app}`.** A scenario's `cmd` names the program under test as `{app}`, for example
`{app} load --db "$HOLDOUT_TMP/l.db" "$HOLDOUT_TMP/a.csv"`. Before a scenario runs, the grader replaces `{app}`, as text, with the
`run_cmd` of the graded tree's contract (`PYTHONPATH=src .venv/bin/python -m app`, `factory-go-run orders`, `sh gradle/gate.sh run`), so
one `scenarios.json` grades a build in any stack. It keeps working after a `VAR=x ` prefix (`PGHOST=/nonexistent {app} report`), inside
`$( )`, and backgrounded with `&` (twice in one scenario is fine): a `run_cmd` that is a plain command line goes in as it is, and one that
is not (a quote, `&&`, `;`, a redirect) goes in as `sh -c '<run_cmd> "$@"' sh`, which a scenario uses the same way. A contract with no
`run_cmd` fails the scenarios that use `{app}` (the others run), and so does one that cannot take arguments after it: it ends in `;`, `&` or `|`, or holds an
unquoted `#` (the arguments would run as a command of their own, or be dropped); `bench run` says why when it grades such a trial. A scenario without the placeholder runs as it always did (`wordcount`).
Scenarios therefore never `cd`, never use `env -i`, never put `{app}` after a command word, and name every file through `$HOLDOUT_TMP`.
Only `cmd` is substituted, not `files` or `stdin`. The briefs call the program `ledger`, `sessionize`, `inventory`, `ingestor`, `orders`
only to write examples.

**`bench.toml`** (next to `idea.md`, optional): `stack = "go"` is the stack the idea is built in, and `services = ["postgres"]` the
services its scenarios need (a service needs a stack). Unknown keys, a bad stack name, an unknown or repeated service and a file over 4 KB
are refused when the idea is loaded, before anything is spent. A trial's state gets `stack` the way `factory new --stack` sets it (intake
pins its definition and probes its tools) and `services` and `service_images` (the image `config.toml` names now) the way `factory new --service` sets them. An idea
without the file is built as before and decides its own stack.

    bin/factory bench run --ideas ledger,sessions --stack go

`--stack NAME` builds every idea that names a stack in this one instead: a matrix of stacks is one sweep per stack, compared with
`bench report --against`. An idea with no `bench.toml` (`wordcount`) is not changed by it. A stack has to be in `[quality] stacks` of
`config.toml` (which ships `"python", "go", "kotlin"`) and has to load; both are checked before anything
is spent.

**Grading** goes the way a run's own hidden scenarios go (`nodes.run_scenarios`): in an export of the tagged tree (HEAD when the run did
not ship), after the contract's `setup_cmd` and the stack's `[run] prepare` (a `go build` or Gradle `installDist`, done once and not once
per scenario), with the command sandbox, the stack's toolbox on `PATH` and its `env`. The owner's scenarios are graded; the build's own
hidden scenarios are recorded separately (the agreement column).

**Services.** `orders-pg` needs the service `postgres` (a container the orchestrator starts, with the database reset before every scenario
and `PGHOST`, `DATABASE_URL`, ... in each scenario's environment: `factory/services.py`, `[services.postgres]` in `config.toml`). `nodes.run_scenarios`
starts it for the scenario run from `state["services"]` and `state["service_images"]`, and `bench.grade` hands it the trial's final state, so grading
is the way a run's own hidden scenarios go. Before anything is spent a sweep checks that `[services.postgres]` is configured, that its image is on
the machine (`bin/factory services pull postgres`) and that the idea's stack lists the service (`services = [...]` in its `stack.toml`: all three shipped
stacks do; on a machine without Docker or without the image `bench run` refuses `orders-pg` with the command to run (`bin/factory services pull postgres`, or install Docker), and
you name the other ideas with `--ideas`: a default sweep takes every idea in the directory). A trial graded with an image other than the one it was built with is refused.

**Volume scenarios are modest** (50,000 rows, 60,000 events, 10,000 orders: generated by a few lines of `awk` inside the
scenario, a few seconds for a reasonable program in any of the three languages, the limit being `holdout_scenario_timeout_s`,
30 s). They show streaming and the summary numbers; the scenario format has no way to measure a program's memory, so "bounded
memory" is in the briefs and not graded.

**Proving the scenarios.** `bench/reference/<id>/ref.py` is a small reference program (standard library only) written from
each brief, and `bench/check_reference.py` runs every scenario of an idea against it with the holdout runner itself:

    python3 bench/check_reference.py                   # ledger, sessions, inventory, ingest-retry, tracker: every scenario must pass
    python3 bench/check_reference.py --breaks          # and for each seeded break (REF_BREAK=<name>), at least one must fail
    python3 bench/check_reference.py --ideas orders-pg --pg-image IMAGE --breaks

A break is the reference made wrong in one realistic way (reload stores duplicates, money as a float, dedup keeps the first
copy, a transient failure not retried, a failed page leaves its records, the day taken in the server's zone, two imports that
deadlock, a carriage return kept in a record...). `orders-pg` needs Docker and a Postgres 18 image that is already present locally
(nothing is pulled): the checker starts one throwaway container with the factory's own service (`factory.services.start`: the same
`docker run` and the same `start.sh`, `setup.sql` and `reset.sql` as a run, `--network none`, `--memory 1g`, a socket directory,
`timezone=Asia/Kolkata`, removed afterwards) and resets the database before every scenario (`Running.reset`), which is what the grader
does too. These files are hidden from builds with the rest of `bench/`
(`sandbox.policies` denies `bench_dir` to every session and command, which holds with `[sandbox] mode = "bwrap"`; `bench run` and `bench resume`
refuse to start without it, and from a checkout outside the home directory: the sandbox hides the home and not the rest of the disk, so the
checkout's git history, which holds every committed scenario and reference, and the worktrees beside it would be readable by a build), so a
reference solution here does not leak.

**What a pass costs: estimates, not measurements.** (The cheap profile. Wall and cost per trial are from the six builds measured in
section C.4 of the plan; the rows marked "assumed" are guessed from them, and Python with the mutation check has never been measured.
Nothing in this table comes from a run of `bench run`.)

| idea | wall | cost |
|---|---|---|
| wordcount | 0.15 h | $0.15 |
| ledger | 0.5 h | $0.8 |
| ingest-retry | about 0.6 h | about $0.9 (assumed like ledger) |
| sessions | 1.1 h | $1.1 |
| orders-pg | about 1.2 h | about $1.3 (assumed like sessions, plus about 1 min of service overhead) |
| inventory | 1.5 h | $2.1 |
| **one trial of each, one after another** | **about 5 h** | **about $6.4** |

Without `orders-pg` a pass is about 3.8 h and about $5.1. The ceiling `bench run` prints is an upper bound it
enforces: ideas x the profile's `total_budget_usd` ($4 at the cheap profile, so $24 for 6 ideas, $20 for 5); the figures above are
estimates of what a pass will actually cost. **A sweep's `partial` outcomes depend on the profile's round cap** (`max_review_rounds`): the cheap profile allows 4
review rounds (it had 2 until 2026-12-17 and 1 before that, and the three real builds of `orders-pg` on go, python and kotlin all ended `partial` with "the review ended at its round cap with a blocker
or major finding": with one round a finding can never become an issue that is fixed); sweeps made before this change are not comparable on `partial`, and
two sweeps are compared with the same profile. Comparing two
versions needs at least 4 trials per idea per version for the success-rate rule to be able to fire at all (0 of 4 against 4 of 4; 5 or more to see less than
that): about 40 h and $51 per version pair at 4. In practice: one quick pass (1 trial) on every change, which can only say that a build got worse
by 0.1 of its scenarios and is not decisive, and 4 or more trials on the ideas the quick pass flags.

## Ticket cases

    bench/changes/<name>/repo/          the starting repository as a plain tree (no .git)
    bench/changes/<name>/tickets/       the tickets, Markdown files in name order, run as a `factory change --queue`
    bench/changes/<name>/checkers/*.py  graders: each takes the path of a checkout of the delivered branch and prints a last JSON line {"keep": [p, t], "new": [p, t]}
    bench/changes/<name>/bench.toml     optional: stack, test_cmd, budget_usd, checker_timeout_s

    bin/factory bench run --changes py-notes,go-kv --trials 1 --max-spend 60

On the starting repository every `keep` must pass and no checker's `new` may pass whole, or the case is refused when it is loaded. See `docs/bench.md`.
