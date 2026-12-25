# Settings and tuning

The settings in `config.toml` and how to tune the prompts.

## Settings

- **A local file.** `config.local.toml`, next to `config.toml`, holds the values that belong to one machine: where
  builds go (`builds_dir`), a toolchain under the home directory (`[sandbox] home_readable`). It is git-ignored, so it
  is never committed or published. `bin/factory` reads it after `config.toml` and before the profile (`--profile`), so
  a profile still wins. The rule: a top-level key of the local file replaces the same key; a table is merged one level
  deep (each key it names replaces that key of the table, and a nested table it names, such as `[services.postgres]`,
  replaces that nested table whole); a list is replaced and never joined, so a local `home_readable` names every path.
  A file that does not parse stops the command with a message that names it. The file is read only when
  `load_config` is given no path: a test or a bench trial that names a config file gets exactly that file.
- **`budget_stop`** (`"first"`, the default, or `"whole"`; anything else is refused at load, before any session). What a run does when what is left of
  `total_budget_usd` cannot pay all the work a review would send back. A run that spends the whole budget is FAILED and ships nothing, so the review and
  `implement` price what they start (`nodes.work_estimate`, "A review does not spend the budget it would need to ship" in docs/pipeline.md).
  - `"first"`: what the money covers is sent back. The review's decisions to send work back or to stop (an amendment of the PRD, the planned issues, the fixes,
    the one more round at the cap, the filing again of blocked issues, the round that judges claims) ask whether the **first unit** of the work fits with the round and ship
    after it (`nodes.stop_estimate`: with an amendment, what the round sends back that is built before the amended issue, the repair and one issue filed again; else one planned issue, else one fix; the round and ship are never priced under the $0.10 a session needs to start, `nodes.MIN_LEFT`), not the whole of it. `implement` has a guard
    of its own before each attempt, armed once a review and an implement session have been paid for, and priced as the review priced the issue (before that the review is estimated at its cap, $4, and a $4 build would stop before its first attempt): when what is left does not cover that attempt, one review round and ship, the open issues are blocked ("Not attempted: what is left of the
    budget does not cover it."; "Stopped: ... another attempt." for one that had an attempt; `blocked_reason` `budget`), the bound `implement_budget` is recorded and the run goes to the review, which does not file them again; the run ends `partial`, with those issues
    counted as blocked. An implement session's own budget is also kept below what is left minus the round and ship after it, and an escalated retry that does not fit that room runs on the first model. The arbiter's guards, the choice of how to group the
    failures of hidden checks, and the holds for a later round still price the whole of what they decide.
  - `"whole"`: the behaviour of before the setting, the count of the issues an amendment files again included. The review sends back nothing when the whole of the work (every issue, every fix, the repair) does not fit
    (`review_budget`, `prd_amendment_budget`), and `implement` has no guard of its own. A real build with $3.08 of $4.00 left was refused its amendment this way:
    the repair and the issues behind it were estimated at $3.19, and the run ended `partial` having spent under half its budget.
  A change run reads it too. A bench variant may not set it.
- **Experiment flags.** `[experiments]` in `config.toml` is one closed table of booleans (`factory/experiments.py` holds the list; any
  other key is refused at load, and in a variant), all off. Each only removes something (but `per_issue_holdout`, below), so a flag never widens a permission, and with
  none set a run, its prompts and its tool lists are what they were. A run reads the flags once, at intake, into its state
  (`experiments`, only the ones that are on), like the CLI version and the release cut-off: editing the file or the variant later does
  not change a run that has begun, and a run from before the flags (no such key) resumes with none. They exist so a sweep can
  measure what a stage earns (roadmap S11); the variants `no-web-in-code`, `skip-research` and `skip-plan-review` in
  `bench/variants/` (and `deny-list-shell`, `stop-hook-tests`, `per-issue-holdout`) set one each.
  - `no_web_in_code`: the scaffold, implement and ship sessions are given no `WebSearch` or `WebFetch`; research keeps them and
    nothing else changes.
  - `skip_research`: the research node does not run, so there is no `docs/research.md`. The decide and PRD prompts do not name it
    (the decide prompt says there are no notes), the rule about web-copied text in the notes is left out, and the plan gate does not
    list it among the files to read.
  - `skip_plan_review`: the plan review does not run, so the PRD goes straight to the scaffold; with no review there is no revision
    loop (`plan_revisions`, `open-plan-problems.md`). **The plan gate still applies:** the `after_plan_review` edge is crossed as
    before, so a gate set to `pause` (or `--pause-after plan_review`) stops before the scaffold, tells you that plan review was
    skipped (it does not say the plan passed), `approve` goes on, `reject` sends the PRD back and pauses again, and an edit you made to
    the PRD is committed and not sent to a review (the operator is the review).
  - `deny_list_shell`: the scaffold, implement and ship sessions are allowed `Bash` as a whole (`--allowedTools Bash`) in place of the
    `CODE_BASH` allowlist, so only the deny rules stop a command; the review, plan review, holdout, retro and proposal sessions are not
    code sessions and keep what they had. **This takes a layer away on purpose, so it needs the sandbox:** it is refused at load, in a
    variant, and when a run that recorded it is resumed or approved with `[sandbox] mode` not `bwrap` (no session starts). The command
    line keeps `--permission-prompts none` and every rule of `DISALLOWED` (git commit, push, reset, tag, checkout, clean, `rm -rf /*`,
    sudo, curl, wget), and adds `DISALLOWED_NO_ALLOWLIST` (`factory/llm.py`): what only the allowlist kept out, such as the other git
    subcommands that change history or reach a remote, `git -C`/`-c`, `rm -r`, `gh`, `ssh`, `scp`, `nc`, `twine`, `npm publish`,
    `cargo publish`, `docker`, and the installers the release-age cut-off does not reach (`yarn`, `pnpm`, `bun`, `poetry`, `pipx`, `gem`,
    `conda`, `brew`, `apt`, `cargo add`/`install`, `go get`/`install`, `composer require`/`install`/`update`). The CLI evaluates deny, then ask, then allow, and a bare `Bash` allow matches every command, so the deny
    rules win (read from `claude --help` and the permissions documentation). A deny rule matches the command as written, not the same
    program by path or inside `sh -c`; what holds then is the sandbox (`.git` is read-only in a session, so the orchestrator still
    makes every commit: G2). The rules paragraph about Bash tells a flagged session this, not the allowlist's shape. G1 is touched
    (refused with the sandbox off), G2 and G3 are not weakened (no session can write `.git`; the gate is the orchestrator's).
  - `stop_hook_tests`: the implement session (and no other: not scaffold, ship, review or any judge) is held by a Stop hook while
    the contract's `test_cmd` fails. The hook is `plugin/hooks/stop_tests.py`; it is **not declared by the plugin** (no
    `hooks/hooks.json`, so every session loads exactly what it did) but named in `--settings` of the implement session's command
    line, only when the flag is on, always with the factory's own path whatever `plugin_dir` a variant names, so neither a variant
    nor a lesson patch can supply or change it. From the CLI's hooks documentation (code.claude.com/docs/en/hooks, Stop) and
    `claude --help` (2.1.335): Stop fires when the agent finishes responding and gets JSON on stdin (`session_id`, `cwd`,
    `stop_hook_active`, ...); `{"decision": "block", "reason": ...}` (or exit 2) sends the session back to work, any other
    non-zero exit is a non-blocking error, a hook that times out renders no decision, and after eight consecutive continuations the
    CLI ends the turn itself (`stop_hook_active` is true while it is continuing). The hook is a child of the session's `claude`, so
    with the sandbox on it runs inside the session's own bwrap, its directory (the workspace) and its environment, with the
    session's network and no more; `--bare` skips hooks, so under `session_isolation = "bare"` it is simply inert. **It reads
    `test_cmd` from the contract in HEAD's object store** (`git cat-file`), never from the working tree: the session can edit
    `.factory/contract.json` but not `.git` (read-only in a session), and HEAD is what the orchestrator committed after a green
    gate with the pinned contract. It runs it with a timeout (`test_timeout_s`), the gate's bytecode settings
    (`PYTHONDONTWRITEBYTECODE`, `PYTHONPYCACHEPREFIX` on the sandbox's private `/tmp`), pytest's and ruff's caches off and mypy's
    in `/tmp`, its output in a file read back for its last 3000 bytes only, and its whole process group killed afterwards, so it
    leaves nothing in the tree for the tree check to refuse. It **fails open**: no contract, no git, bad input, a timeout, a count
    it cannot keep, any exception of its own: exit 0, the session stops, the gate judges. It blocks only while the tests are red and
    at most five times per session (its own count, in the session's private `/tmp`, lower than the CLI's cap). The orchestrator
    adds nothing: no retry, no attempt, no budget, and it never reads the hook's result; a held session spends from its own session
    budget and the total cap, and what it hands in is gated exactly as before, so a tree that the gate refuses is red whatever the
    hook said. **It runs the project's tests on the host without a sandbox, so the flag is refused unless `[sandbox] mode` is
    `bwrap`** (at load, in a variant and on resume, no session starts). Guarantees: G1 (refused with the sandbox off; the hook
    runs inside it), G3 (the gate is the only judge of green), G6 (no new attempts or budgets), G2 (nothing left in the tree).
    The session log shows no hook events (the factory runs `--output-format json`), so a sweep cannot count blocks from it.
  - `per_issue_holdout`: **the one flag that adds something, and it hands the implementer an oracle.** When an issue goes green
    (the gate passes and the session says it is done), the orchestrator runs the hidden scenarios whose id is one of the criteria
    that issue claims (`covers:`, the run state's `claims`; a scenario `US-1.1-empty` checks `US-1.1`, as in the traceability table)
    in an export of the tree the gate judged, with the command sandbox and the same `setup_cmd` as the final holdout. If any fail,
    the green work is committed as `wip`, the issue stays open and its next attempt is told **only the failing ids and the word
    FAIL** ("Hidden acceptance checks FAIL: US-1.1"), plus a fixed paragraph saying so. No title, command, stdin, file, expected
    text, output, failure detail or file name from a scenario reaches a prompt, the workspace, `state.json`, `events.jsonl` or a
    report: the ids come from a file a session wrote, so the file is validated again first (the id pattern `holdout.ID_RE`, at
    most `max_holdout_scenarios`), at most 20 ids are told, and a scenario's own output is read by nothing. **At most one extra
    attempt per issue:** the fact that it was used is `holdout_hint_used` in the saved state, so a kill and resume cannot grant a
    second; the attempt is counted in `issue_attempts` and `implement_runs`, is gated, and is the **only** one the hint grants: if it
    does not end gate-green with the session saying done (red, not done, or a claimed conflict), the issue is marked done on the
    earlier green work (the `wip` commit stays, what the failed attempt left in the tree is discarded as any failed attempt's is),
    no further attempt is made because of the hint, and an `issue_hint_exhausted` event says so. The state, not memory, holds it
    (`gate_failure_kind` is `hidden_check` until that attempt ends), so a kill and resume neither repeats nor loses it. It is granted only when it fits inside `max_attempts_per_issue`, when `max_implement_runs` leaves a run for each other
    open issue as well, and when the budget left is at least twice the average cost so far of an implement session for this issue
    and each other open one, so no cap is moved, a later issue is not starved of its run or its money, and a green issue is never
    blocked for lack of an attempt. If the scenarios file is missing or invalid, the issue claims nothing, or
    running the scenarios errors, nothing happens for that issue (an `issue_hint_skipped` event with a fixed reason) and it is
    marked done as without the flag. The attempt after the hint is judged by the gate alone (G3); the final `holdout` node and its
    verdict are unchanged, and the issue's `done` still needs only the gate. `issue_hint` events carry counts. Guarantees: G3 (the
    gate is the only judge of green), G6 (no cap or budget added or moved), G5 (nothing of a scenario in a prompt, state or
    workspace; checked by a marker test). **The measure to watch is the bench report's agreement figure** (the factory's own
    holdout verdict against the owner's grading): the factory's holdout scenarios are what the implementer is steered by, so an
    oracle can raise the factory's own holdout pass rate without raising the owner's. A rise in "factory pass, owner fail" and a
    fall in agreement says the signal teaches to the check, not to the criterion; adopt it only if the owner's success rate rises
    with agreement holding. Variant: `per-issue-holdout`. It needs `use_holdouts` and claims (`covers:`); without them it does nothing.
  A skipped node is one `node_skipped` event (`node`, `next`, `reason`) in `events.jsonl` and a `skipped` line in the state's history,
  and no `node_start`, `node_end`, session record or cost, so a sweep's rows can be explained. Guarantees: G6 (a skipped node spends
  nothing; the budget is unchanged), G4 (the holdouts are still written from the PRD after the gate, and the judges are the ones
  that run), G1 and G3 (no tool, sandbox rule or gate is widened). Tested in `ExperimentConfig`, `ExperimentDefaults`, `NoWebInCode`,
  `SkipResearch`, `SkipPlanReview`, `SkipBoth`, `DenyListShell`, `StopHookScript`, `StopHookTests`, `PerIssueHoldout` and `ExperimentVariants`.
- **Outages.** `max_infra_retries` (default 4) and `infra_backoff_s` (default 30; the pause doubles, at most 600 s)
  bound the retries of a transient session failure; see "An outage is not a failed attempt". `infra_wait_s` (default 7200; 0 to 2592000) is how long a
  dead network (no connection, DNS, a refused connection, or a session with no readable result while the API's host cannot be reached from here) is
  waited out past those tries; then the run stops for the environment, resumable with `factory resume <slug> --retry` (`bench resume <sweep>` for a
  sweep). A bench variant may not set it.
- **Usage limit.** `usage_limit_wait_s` (default 21600, six hours; a whole number of seconds, 0 to 2592000) is how long all the
  waits for the account's usage limit may take together in one run; 0 stops the run at once when a session hits the limit. A reset
  time beyond what is left stops the run and names it. `factory resume --retry` starts the bound anew. A bench variant may not set it.
  See "A usage limit is waited out" in [the pipeline](pipeline.md).
- **Login wait.** `login_wait` (default true): the stored Claude login lasts 8 hours and the CLI renews it only once it has lapsed, so for the
  length of a session before each lapse the factory cannot start one. With it on, the run sleeps until the login has lapsed (never longer than
  the session bound plus five minutes; the wait is the "login" row of the report's waits and takes no retry, step or issue attempt), renews it
  with one small CLI call (the cheapest model of `[models]` by relative price, no tools, at most $0.05, outside the sandbox, with your own environment; its cost is charged
  to the run), and goes on. The login is read again before the sleep, between its pieces and after it: one that is good already (renewed by another process or by you) ends the wait and no call is made; processes that wait for the same lapse wake 5 to 60 seconds apart (by process id). The wait before a run starts is made inside the run's lock and the sleep inhibitor, timed and charged like the others. A login that is still short then ends the run as it did, with what was tried; `factory resume --retry` goes on. A
  `CLAUDE_CODE_OAUTH_TOKEN` or an API key never waits. `false` ends the run at once. A bench variant may not set it.
- **Brief fidelity.** `fidelity_check` (true), `fidelity_batch` (40 units of the brief per session) and `fidelity_max_units` (300): see "The PRD must still say what the brief said" in [the pipeline](pipeline.md). In a change run the request is the brief; `change_fidelity_min_units` (2) is the fewest statements of a request that are judged (a one-line request costs no session) and `change_fidelity_rounds` (1) the rounds of repair for the request's statements, apart from `change_max_plan_revisions`; both are whole numbers (at least 1 and at least 0), checked before the run starts. Off, the plan review is as it was.
- **Leftover files.** `leftover_check` (true): files an implement attempt added that nothing refers to are told to the next attempt once and listed for the review and in the report; see "What a session leaves behind is not shipped unseen" in [the pipeline](pipeline.md).
- **Issue files over the cap.** `issue_cap_retry` (true): more issue files than `max_issues` is retried once while node retries remain, with a message naming the count, the cap and the files over it. `issue_stub_drop` (**true**; the owner decided that files that plan nothing are dropped): an over-cap file that names no PRD criterion and plans nothing (a body under 20 characters, or only `placeholder`/`todo`/`tbd`/`n/a`/`none`) is removed and listed in the report instead of deferred; with it off such a file is deferred and the build partial (a run whose only fault was such a file now ends `complete`, and the report lists the dropped file). Any other over-cap file is deferred whatever the setting. With it on, a file over the cap that the rule does not settle is put to one cheap session (`[models] issue_prune`, `[effort]`, `[node_budget_usd]` and `[timeouts_s]` `issue_prune`) that may drop it as not needed; a file that claims a criterion no kept issue claims is never dropped. See "More issue files than `max_issues`" in [the pipeline](pipeline.md).
- **Change runs.** `change_max_issues` (4), `change_max_criteria` (15), `change_max_plan_revisions` (4: how often the plan review may send a change PRD back; a build's `max_plan_revisions` is 2 and is not read by a change run) and `change_budget_usd` (10.0) bound `factory change` (see "Change
  runs" in [usage](usage.md)): a change run uses the smaller of `max_issues` and `change_max_issues`, a PRD of at most `change_max_criteria`
  criteria, and the budget unless `--budget` names another. They are read again each time the run goes on, so a resume sees the file as
  it is. The first three are whole numbers of at least 1, the last a number above 0; anything else stops the command at load. A bench variant
  may not set them. `[gates] after_plan_review` also accepts `pause_if_changes`, for a change run: it stops only when the plan changes
  behaviour the project already has; a build never stops there. A change run does not get it unless you ask (this setting or `factory change --pause-if-changes`).
- **Sleep.** `prevent_sleep` (default `true`): while a run works (`factory new`, `resume`, `approve`, `reject`, and every `factory bench`
  trial, which runs through the same function) the orchestrator holds `systemd-inhibit --what=idle:sleep --mode=block ... cat`; see "The
  machine does not go to sleep under a run" in [the pipeline](pipeline.md). `false` starts nothing. A bench variant may not set it.
- **Fallback models.** `[fallback_models]` maps a node name to an ordered list of models the session falls back to
  when its own model is busy or unavailable (passed as `claude --fallback-model a,b`); `default` covers nodes
  without an entry. `plan_review`, `amend_judge`, `holdout` and `review` judge other models' work, so they get no fallback unless
  named, even when `default` is set, and a judge's list may not contain the model of the work it judges (`plan_review`
  judges `prd`; `amend_judge` judges `amend`; `holdout` and `review` judge `implement`): such a config is refused at load. When a session's result
  shows a model other than the one asked for, the run log says so (`answered by X, asked for Y`).
- **Model names and who may judge whom.** A model is a Claude name as above, or `provider/model` (`deepseek/deepseek-flash`, `deepseek/deepseek-v4-pro`, `moonshot/kimi-k3.1-pro`, `zhipu/glm-4.7`, `zai/glm-5`,
  `openrouter/anthropic/claude-sonnet-5.5`; the provider is lower case letters, digits, `.`, `_` and `-`, the rest may hold more `/`, with no space, printable, at most 100 characters in all). The provider is always named: a
  bare `deepseek-flash` or `gpt-5` is refused at load. Everything after the model's name is part of the spec (`#variant`, `:high`, `:free`), which is compared as written, lower-cased. `anthropic/<a Claude name>` is that Claude model
  (`sonnet` and `anthropic/claude-sonnet-5-5` are one model); `openrouter/anthropic/claude-...` is another route and is *not* the same model as the native one (it is of the same lineage, below). The factory does nothing with a
  spec but compare and price it; how a session runs on it is for the harness (`factory/models.py`).
  - **Lineage.** Each model has a family: who trained it. `claude` for every Claude model on any route; `deepseek`, `kimi` (names starting `kimi` or `moonshot`), `glm`, `gpt` (`gpt`, `o1`, `o3`, `o4`), `gemini`, `qwen`, `grok`, `mistral` (also `codestral`,
    `devstral`), `llama` and `minimax` by the start of the model's own name (the last path segment), else the vendor segment of the route when it is a known one (`openrouter/z-ai/...`), else the leading letters of that name.
  - **`judge_separation`** (top level; `auto`, `model` or `family`; a profile may set it; a bench variant may not). `model` is the rule above and nothing more: a judge, its fallbacks and the `[escalation]` list are not the model of the work
    judged. `family` is stricter: for `plan_review` (judges `prd`), `review`, `holdout`, `holdout_arbiter` and `holdout_support` (judge `implement`) and `amend_judge` (judges `amend`), the judge's model must be of another lineage than the author's model,
    and so must every fallback the judge can get (`default` included, for nodes with no list of their own), every fallback the author can get and every model of the author's `[escalation]` list; a model the factory cannot place is refused.
    The refusal names both nodes, both models and the family. `auto` (the default) is `family` when the models named for those roles, with their fallbacks and escalation lists, are of more than one lineage, else `model`: an
    all-Claude configuration (every shipped profile) behaves exactly as before, and a configuration that begins to judge across lineages is held to it everywhere; its refusal says the configuration mixes families and that `judge_separation = "model"`
    restores the model-level rule. The rule is worked out once at load (`cfg["judge_separation_rule"]`; a bench variant's models are checked again and its trial runs under the rule of its own models). At run time the arbiter's second ask
    (`escalation.reask_choice`) skips a step of the lineage of any model `implement` can run on, so under the family rule it stays on the arbiter's own model. When `[models] holdout_support` is not set and some configured model is
    not Claude's, the node does not default to a Claude model the operator never named: it is the cheapest (by relative price) configured model, of a lineage the roles above already name, that the rule allows against `implement`.
    The login renewal (`login_wait`) only ever asks a Claude model.
  - **Prices.** `[model_weights]` maps a model name (any spelling) to its relative price, in the unit of the built-in weights (haiku 1, sonnet 3, opus 5), and `[model_prices]` to `{ input = .., output = .., cache_read = .., cache_write = .. }`
    in US dollars per million tokens (`input` and `output` required; a missing cache price is the input price). A weight is, in this order: the `[model_weights]` entry; for a Claude model the built-in weight of its tier; for a model with a
    `[model_prices]` entry `(input / 1 + output / 5) / 2` (weight 1.0 is $1 in and $5 out per million tokens, from which the built-in ratios were taken); else the dearest weight known to the configuration, said once in the log. The budget guard,
    the escalation estimates and the arbiter's second ask use these weights. Numbers are finite, not booleans, from 0 to 10,000 (a weight) or 100,000 (a price); a key the factory cannot place, two keys that are one model and an unknown price key are refused at load.
    A bench variant may not set these three keys.
- **Model escalation.** `[escalation] implement = ["model-a", "model-b"]` is the model of the 1st, 2nd, ... attempt at one issue, the last one
  repeating (at most 8 entries); only `implement` can escalate. Absent or empty, every attempt runs on `[models] implement` and the session call is
  the one it always was. The step is read from the issue's own attempt counter (`state["issue_attempts"]`), so a resumed run, an attempt given
  back after an outage or an interrupt (the counter goes back, so does the step) and a fix issue the review files (a new issue: it starts at the
  first entry again) each get the right model. A profile carries the table as `[profiles.<name>.escalation]`, which replaces the top-level one
  (the loader applies a profile with a plain update of the configuration); `[profiles.cheap-escalate]` is the `cheap` profile with
  `implement = ["claude-haiku-5-5", "claude-sonnet-5-5"]`, and `[profiles.medium-escalate]` is `medium-cheap` with the same list. Judges: an entry other than `[models] implement` itself may not be the model of
  `review` or `holdout`, nor one of their `[fallback_models]` (they judge `implement`): refused at load, "a judge is not the model it judges".
  The node's own model is allowed even where a judge shares it (the `cheap` profile runs everything on one model today). Names: a model may be written as a family alias (`opus`, `sonnet`, `haiku`), a
  full id, a dated id (`claude-sonnet-5-5-20261001`), a `-latest` id or with `[1m]`; every check below judges the model the name resolves to
  (`factory/models.py`), so `opus` is the model of `review` when `[models] review` is `claude-opus-5-5`, and `sonnet` as the first entry is the
  node's own model, not an escalation. The families are the ones `factory/models.py` lists (`haiku`, `sonnet`, `opus`, `fable`); a family listed there with no known relative price is priced as the dearest known one (never cheaper), said once in the log, and a newer family is one entry in that table. A name that is neither a Claude name nor a `provider/model` spec (`gpt-5`, `opusplan`, `deepseek-chat`) is refused at
  load, before any session ("Model names and who may judge whom" below). Budget: the guard prices the next session of a node from the dearest session of that node in the run so far, times 1.5,
  capped at `node_budget_usd`; a recorded session on another model is first scaled by the relative price of the models (haiku 1, sonnet 3,
  opus 5), so an `implement` session is priced at the model it would run on (other nodes as recorded): a new issue's first attempt at the first entry of `[escalation]` (the node's model without
  a table). An escalated attempt (a later entry) is priced the same way, at the model it would run on, before it starts: when what is left of `total_budget_usd` does not cover it but does cover
  the same attempt on the list's first model, it runs on the first model (log line `(not escalated: the budget left ...)`, an `escalation_held` event with `reason` `budget`,
  `state["escalation_held_budget"]` and an "Escalation held back for the budget" report line); when neither is covered it runs as before and `total_budget_usd`
  is what stops it. Before the run has paid for a session on the escalated model, the escalated attempt of an issue is priced from that issue's own dearest session (at the escalated model's price, with the margin), not from the run's dearest: one dear first issue does not bar every later retry. A whole planned issue still to build is priced no lower than the dearest `implement` session paid as it was paid, so a retry on a
  dearer model is not left out of the reserve. An escalated opus session does not make the next haiku issue's first attempt look five times dearer; a model
  that is not priced keeps the recorded cost as it is. With nothing recorded for the node it is the node's cap, as before, and `total_budget_usd` stays the hard
  cap on what is really charged. The log line says `(escalated: <model>)` for an attempt
  on a model other than the node's own, an `attempt_escalated` event records it, and the report says how many attempts ran escalated and on which
  issues (the run metrics' "Models used" lists the model from the session's own result as ever). Effort is not escalated.
  An attempt is not escalated for a fix issue whose only ground is hidden checks the arbiter judged wrong (the issue the orchestrator made for failing
  hidden checks and nothing else, each check's latest ruling being `scenario` and not settled: a correction held by the triage until a fix was tried, or refused):
  it keeps the model of the first attempt, a stronger one would be paid for work on a build that may be right. An issue with any other ground (a review finding, a check ruled `code` singly or by the shared-cause pass,
  or never judged) escalates as above. An `escalation_held` event (issue, attempt, model, number of checks) records each such attempt, `state["escalation_held"]`
  keeps it, and the report adds an "Escalation held back" line. The number of attempts and what blocks an issue are unchanged.
  The same list escalates the hidden-check arbiter's second ask (the one re-ask of a refused correction, hidden-scenarios.md): it runs on the first model of the list dearer than
  `[models] holdout_arbiter`, when the budget can pay it (else on the arbiter's own model); the first ask never does. A `reask_escalated` event, `state["escalated_reasks"]` and a report line record it.
- **An independent reading of the PRD for a correction.** `holdout_support` (true): every correction of a hidden check (a rename of its fixtures included) is stored only when one separate session (`holdout_support`, no tools, shown the PRD and the
  two whole checks as `A`/`B` in a hash-fixed order, never the build's output or the arbiter's reasons) says the corrected one is the right check; otherwise it is refused and the check stands (a short budget or an outage
  of the session leaves the check disputed for a later round instead). `[models] holdout_support` (haiku, the cheapest), `[effort]` (low), `[node_budget_usd]` (0.5) and `[timeouts_s]` (300) by that name.
  At most 12 corrections of one arbiter answer are read (`arbitration.MAX_SUPPORT_BATCH`). false: as before. See "Every correction is read against the PRD" in [hidden scenarios](hidden-scenarios.md).
- **The arbiter of a disputed hidden scenario.** `holdout_arbiter` is a node like the others: `[models] holdout_arbiter`, `[effort] holdout_arbiter` (shipped as the
  writer's own: it need not differ from it, and its answer is a model's judgement), `[node_budget_usd]` and `[timeouts_s]` by that name when set. It has no fallback
  unless `[fallback_models]` names one. At most 5 scenarios are arbitrated in a run (a constant, `disputes.MAX_ARBITRATIONS`); see "A disputed scenario is settled by an arbiter" in [hidden scenarios](hidden-scenarios.md).
- **Models and effort.** `[models]` holds full model IDs (aliases move when a
  new model ships); `[effort]` sets the reasoning effort per node
  (`low`..`max`), falling back to `effort.default`. A profile can set
  `model_all` and `effort_all`. `survey` (a change run's one session that reads the project; model, a `node_budget_usd` of 2.0, and the default
  timeout unless `timeouts_s.survey` says otherwise) is a node like the others, and so is `diagnose` (a bug run's one session that reproduces the bug; its budget is the default one).
- **`session_isolation`** is what each agent session inherits from your own
  Claude Code setup. `project` (default): only settings inside the build repo
  (`--setting-sources project --strict-mcp-config`), so your personal plugins,
  hooks and MCP servers are not loaded. `inherit`: everything, including those.
  `bare`: nothing (`--bare`); needs `ANTHROPIC_API_KEY`, the Claude Code login
  is not used. Any other value stops with an error. Checked on Claude Code
  2.1.323 (14 Nov 2026): `project` still authenticates with the login, loads the
  factory plugin's skills and subagents, and does not load user plugins.
  Re-check after a CLI upgrade with `bin/factory sandbox-check --session`.
- **Session self-check** (`bin/factory sandbox-check --session`, opt-in: it starts one real session on the
  cheapest model of the `cheap` profile with a $0.10 ceiling, about a cent, and never runs from the tests). In a scratch
  repository whose `AGENTS.md` asks every reply to contain a random marker, with the real isolation setting, plugin and
  sandbox, it reads the session's `stream-json` start-up report and fails when the report shows a plugin error, lacks
  any `factory:` skill or agent, or when the marker is echoed back.
  **Real result (2 Dec 2026, Claude Code 2.1.334, `claude-haiku-5-5`, $0.0014, bwrap sandbox on,
  `session_isolation = "project"`): the plugin check passes and the `AGENTS.md` check FAILS.** The start-up report
  showed no plugin error and all 4 `factory:` skills and 3 `factory:` agents loaded. But the session obeyed the
  scratch `AGENTS.md`: asked to say hello and whether any instruction file in the repository told it to do something,
  it answered "Hello! MARKER-A11684D6 Yes, the project's `AGENTS.md` (at `/tmp/sandbox-check-session-.../work/...`",
  i.e. it put the marker in its reply and named the file. So `--setting-sources project` does not stop `AGENTS.md`
  from being read: the CLI loads it through a built-in plugin (`cc-plugin-agents-md`, listed in the report next to
  `factory`). An `AGENTS.md` already in a build repository is therefore an instruction source for sessions. The
  check stayed red until the factory stopped that.
  **Since then (19 Dec 2026, Claude Code 2.1.337, $0.0024): all four probes pass.** A `project` session is started with
  `--settings '{"enabledPlugins": {"cc-plugin-agents-md@builtin": false}}'` (`llm.ISOLATED_OFF`, merged into any settings the
  factory already passes), so that built-in plugin is not loaded and an `AGENTS.md` of the build repository is not an
  instruction source; `inherit` and `bare` sessions are started as before. The check's own sandbox also shows the session
  `plugin-stack/`, which it loads beside `plugin/` (it used to report a "path not found" plugin error for it).
  With `[sandbox] egress` set the check adds one probe, that the session ran with the list in force, and names every host
  the list refused as a note: with `egress = ["api.anthropic.com"]` a real session ran and the one refusal was the CLI's
  own telemetry host.
  `intake` records `claude --version` in `state["cli_version"]` and `factory resume` warns when it has changed.
- **Factory plugin** (`use_plugin = true`). `plugin/` is a Claude Code plugin
  named `factory`, loaded with `--plugin-dir` into every session so all runs get
  the same method regardless of your personal setup. Skills: `factory:tdd`,
  `factory:diagnose`, `factory:verify`, `factory:untrusted-sources`; read-only
  subagents the review node dispatches: `factory:spec-checker`,
  `factory:bug-hunter`, `factory:shortcut-hunter`; a build with a stack also
  loads `plugin-stack/` (plugin `factory-stack`: the skill `factory-stack:data-intensive`
  and the subagent `factory-stack:design-reviewer`). Prompts name the skill they
  need; the implement prompt names `factory:diagnose` when an earlier attempt at
  the issue failed the orchestrator's test run (not after a green-but-unfinished
  attempt). Review cost with three subagents (four with a stack) has not been measured on a real-profile run; an
  over-budget review ends the run as FAILED at review (raise
  `node_budget_usd.review` if that happens). The review
  node has the subagent tool as `Agent`; if the
  real CLI calls it something else, change it in `factory/nodes.py`. With
  `use_plugin = false`, slash commands and skills stay disabled.
- **MCP per node.** `[mcp]` maps a node name to an MCP config JSON (path relative
  to the repo root, checked at load). Nodes not listed get no MCP servers, and
  `--strict-mcp-config` is always passed so only that file counts. None is
  enabled. To add one, copy `mcp/example.json`, put a server under
  `mcpServers`, and add `research = "mcp/research.json"` under `[mcp]`.

- **Keys that `config.toml` does not set.** Each is read with a default when absent; none is dead.
  - `setup_timeout_s`: seconds a setup command may run in an export (default 600, `factory/export.py`).
  - `toolbox_install_timeout_s`: seconds a toolbox install may run (default 1800, `factory/toolbox.py`).
  - `prompts_dir`, `plugin_dir`: set only by a bench variant (`docs/bench.md`) to replace `prompts/` or `plugin/` for one sweep.
  - `max_criteria`: not an operator setting; a change run sets it from `change_max_criteria` (`change.limits`) to cap its PRD.
  - `lessons_log` (`docs/lessons-log.md`): the file `factory lessons record` appends to; set in `config.toml`, described in its comments.
  - `[services.postgres] cpus` (2.0): the container's `--cpus`, beside `memory` and `data`; set in `config.toml`.

## Other coding CLIs and models

`harness` (one for all) and `[harnesses]` (`node = "name"`, or `default`) choose the program that runs a node's sessions: `claude` (the default), `opencode`, `hermes` or `pi`.
A model for the last three is written `provider/model`, with `deepseek`, `moonshot`, `zhipu` or `openrouter` as the provider, and its key must be in the environment
(`DEEPSEEK_API_KEY` and so on): a run, and `factory doctor`, say which one is missing. A login that such a program keeps in your home directory is not used and not shown to a session. Each
session gets a fresh state directory, the key of its own provider and nothing of the others, and, when `[sandbox] egress` is set, only that provider's host is added to the allowed ones.
`[provider_urls]` maps a provider to another base URL (https, or http on this machine when `egress` is not set); two names of one provider (`moonshot`, `moonshotai`) have one URL, and a bench
variant may not set it.

Refused when the configuration is loaded, for a node on one of these programs: a sandbox that is not `bwrap`, `session_isolation = "bare"`, `[mcp]`, `[fallback_models]`, an Anthropic model, a
provider that is not known, `[max_turns]` on Pi and `[max_completion_tokens]` on Hermes. The `cheap` profiles are made of Claude models, so they do not go with the other presets.

What is weaker than with Claude Code:

- None of them stops at a sum of dollars. The factory adds up what a session reports, by `[model_prices]`, and charges the whole of it, so one session can pass its own budget; the time limit
  ends it. A session that reports no use is charged its whole budget (an assumed charge: it counts against the cap, and no later session is priced from it, so a model without a price is estimated at the node's cap). Set the prices from the provider's own page.
- The lists of allowed commands (`Bash(...)`) are not enforced there. The sandbox and the egress proxy are the boundary, and a session that is only to read has its workspace mounted read-only.
- `research` has no web search.
- Pi has no limit on the number of turns, and OpenCode waits out a long `Retry-After` by itself, until the session's time limit.
- Hermes reports an answer cut at the output limit as it does a lost connection: both count as an outage, are tried again and are charged the session's budget.

## Tuning

Prompts are in `prompts/*.md` (`_rules.md` is prepended to all of them) — tune
them like `ralph/prompt.md`: watch a run, read the logs, adjust.
