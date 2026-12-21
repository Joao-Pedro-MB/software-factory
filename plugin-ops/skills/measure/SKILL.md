---
name: measure
description: Use when the owner wants to measure the factory itself with its bench. Sets a spend ceiling before `factory bench run`, resumes a sweep, reads `factory bench report`.
---

# Measure the factory (bench)

`factory bench run` builds the owner's ideas as ordinary runs, then grades them with scenarios the factory did not write. It is the most expensive thing the factory does: ideas x trials x the run's budget.

## Before you start

- Ask the owner which ideas, how many trials, and which profile. Ideas are the directories of `bench/ideas/` (list the names only with `ls bench/ideas`).
- Work out the ceiling: ideas x trials x the profile's cap (`cheap` $4, `medium-cheap` $10, default $25). The factory refuses above `bench_max_spend_usd` in `config.toml` unless `--max-spend` says otherwise. Always pass `--max-spend` yourself, equal to the ceiling the owner agreed to.
- Say it: "This is up to $<ceiling> of real model sessions, one build at a time, nothing is pushed." Wait for a yes. Run no other build at the same time.

```
./bin/factory bench run --ideas wordcount --trials 1 --profile cheap --max-spend 4
./bin/factory bench resume <sweep>
./bin/factory bench report <sweep>
./bin/factory bench report <sweep> --against <baseline-sweep> --out /tmp/report
```

`run` prints the sweep id. A sweep that stopped or crashed is finished with `resume`: finished trials are kept. `report` reads only: success rates with intervals, cost, agreement with the factory's own checks, and a comparison of variants (`--variant NAME` on `run`, repeated, compares configuration overlays). `--against` compares with a baseline sweep and lists regressions.

## Reading a report

Give the success rate with its interval and the number of trials, the cost per build, and any regression against the baseline. A rate from one or two trials is an anecdote; say so.

## Never

- Never read, open, list or quote the bench scenario files or the hidden-check store (`holdout_dir`, `bench_dir` in `config.toml`). They grade the builds, so builds, and you, must not see them. The report is the only view you use.
- Never run `bench run` without the owner's yes to the ceiling.
