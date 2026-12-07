# Hidden acceptance scenarios

The acceptance scenarios the build agents never see.

With `use_holdouts = true` (the default), a separate session reads the PRD and
writes declarative acceptance scenarios (`cmd`, optional `stdin` and fixture
`files`, an `expect` block) that the build agents never see. The orchestrator
moves them out of the repo to `<holdout_dir>/<slug>/scenarios.json`
(default `~/.local/state/software-factory/holdouts`), runs them itself at
`review` and again at `ship`, and tells the reviewer only each scenario's id,
title and PASS/FAIL. Nothing else about a scenario enters the repo,
`state.json`, a prompt or an issue.

The gate is soft. A failing scenario does not block shipping on its own, but at
review it must be covered by a blocker or major finding (`holdout_ids`) or
disputed by the reviewer with evidence (`holdout_disputes`); otherwise the
orchestrator files an issue with the scenario's id and title. `max_review_rounds`
still bounds the loop. `docs/FACTORY-REPORT.md` states the pass rate and lists
the failing, disputed and uncovered criteria. If the holdout session cannot
produce a valid file within its retries, the run continues and records
`holdout_skipped` under "Bounds reached". A run from before this feature
resumes and ships without holdouts.

A scenario can also say what must be absent: `stdout_not_contains` and `stderr_not_contains` (non-empty lists of
non-empty strings that must not appear in that stream) and `files_absent` (non-empty list of paths below
`$HOLDOUT_TMP` that must not exist). Paths follow the rules of `files` (relative, no `..`) and are looked up without
following a link: a link, a directory or a link on the path counts as present or unverifiable, so a failure. Each list
holds at most 100 entries, texts at most 2000 characters, paths at most 1024. Scenario files written before these keys
existed stay valid. This touches G4 (hidden scenarios): a failed negative expectation is described only in
`results-*.json`; state, events, prompts and the report still get only id, title and pass/fail (tested in
`HoldoutSchema` and `HoldoutRunner`).

A person can read `scenarios.json`, `results-review-N.json` and
`results-ship.json` (with the reason for each failure) and the holdout session's
log in `<holdout_dir>/<slug>/`. The store is outside the build repo and, with the
sandbox on, masked from every process a build starts (see [Sandbox](sandbox.md)). The holdout
session's transcript is never persisted.
