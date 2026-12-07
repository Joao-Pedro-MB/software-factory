# Settings and tuning

The settings in `config.toml` and how to tune the prompts.

## Settings

- **A local file.** `config.local.toml`, next to `config.toml`, holds the values that belong to one machine: where
  builds go (`builds_dir`), a toolchain under the home directory (`[sandbox] home_readable`). It is git-ignored, so it
  is never committed or published. `bin/factory` reads it after `config.toml` and before the profile (`--profile`), so
  a profile still wins. The rule: a top-level key of the local file replaces the same key; a table is merged one level
  deep (each key it names replaces that key of the table, and a nested table it names, such as `[tracker.gitlab]`,
  replaces that nested table whole); a list is replaced and never joined, so a local `home_readable` names every path.
  A file that does not parse stops the command with a message that names it. The file is read only when
  `load_config` is given no path: a caller that names a configuration file (the tests, a copy made for a purpose)
  gets exactly that file. The file is the operator's, like `config.toml`; a bench variant still may not set what it
  could not set before, because a variant is an overlay on the merged configuration and its own list of allowed keys
  is unchanged. The checks the variant code makes against the builds directory, the sandbox state directory and the
  holdout store use the merged values, so they guard the real ones. `bin/factory sandbox-check` reads both files.

- **Existing projects.** `[change]` (the delivery branch, what is published, hidden scenarios, the clone) and
  `[tracker]` (the GitHub, GitLab and Jira hosts, the environment variables that hold their tokens, the bounds on an
  issue's text) are described in [existing-projects.md](existing-projects.md#settings).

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
  bound the retries of a transient session failure; see "An outage is not a failed attempt".
- **Fallback models.** `[fallback_models]` maps a node name to an ordered list of models the session falls back to
  when its own model is busy or unavailable (passed as `claude --fallback-model a,b`); `default` covers nodes
  without an entry. `plan_review`, `holdout` and `review` judge other models' work, so they get no fallback unless
  named, even when `default` is set, and a judge's list may not contain the model of the work it judges (`plan_review`
  judges `prd`; `holdout` and `review` judge `implement`): such a config is refused at load. When a session's result
  shows a model other than the one asked for, the run log says so (`answered by X, asked for Y`).
- **Models and effort.** `[models]` holds full model IDs (aliases move when a
  new model ships); `[effort]` sets the reasoning effort per node
  (`low`..`max`), falling back to `effort.default`. A profile can set
  `model_all` and `effort_all`.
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
  check stays red until the factory stops that (not done: it is outside this check's scope).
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

## Tuning

Prompts are in `prompts/*.md` (`_rules.md` is prepended to all of them) — tune
them like `ralph/prompt.md`: watch a run, read the logs, adjust.
