# Software factory (local repo, branch main): capability profile as of 2026-11-15

All citations are file:line in <repo> unless noted. Sources read: README.md (full), config.toml, factory/{graph,nodes,gate,llm,cli,holdout,export,treecheck,gitops}.py (full or targeted), prompts/*.md, plugin/agents/*.md, plugin/skills/*/SKILL.md, mcp/example.json, runs/tracer-export5. Not run: tests, ./bin/factory (only --help). sandbox.py/safefs.py/procio.py were skimmed via grep and README, not read line by line. docs/superpowers/plans/*.md not read (design intent only; four files: clean-export-verification, gate-hardening, sandboxing, holdout-scenarios).

## 1. Pipeline: nodes, order, models, loops

### Takeaway
A plain-Python state graph of 11 nodes; every LLM node is a fresh headless `claude -p` session; the orchestrator owns tests, git and routing. One linear path with three bounded loops (prd<->plan_review, implement per issue, review->implement).

### Cited Findings
- Nodes registered: intake, research, decide, prd, plan_review, scaffold, holdout, issues, implement, review, ship (factory/nodes.py:1043-1048). Runner is `Graph.run`, nodes are `fn(ctx,state)->next_name` (factory/graph.py:1-8, 41-99). No LangGraph/LangChain (README.md:10).
- Order and edges: intake->research (nodes.py:632), research->decide (640), decide->prd (648), prd->plan_review (657), plan_review->scaffold or ->prd (664-676), scaffold->holdout if holdout store else ->issues (689), holdout->issues (759/784), issues->implement (799), implement->implement until no open issue then ->review (807-809, 851, 879), review->ship or ->implement (959-976), ship->END (1040).
- What each produces: intake = git repo, `docs/IDEA.md`, .gitignore, toolchain probe string, baseline commit (nodes.py:613-632); research = `docs/research.md` (635-640); decide = `docs/decisions.md` (643-648); prd = `docs/PRD.md` (651-657); plan_review = structured {approved, problems} only, no file (660-676, schema 57-62); scaffold = skeleton + smoke test + `.factory/contract.json`, must pass the gate (679-689); holdout = hidden `scenarios.json` in external store (710-784); issues = `issues/NNN-*.md` (787-799); implement = code+tests, one commit per green issue (806-879); review = `docs/review-N.md` + new issues (900-976); ship = README.md, CHANGELOG.md, `docs/FACTORY-REPORT.md`, annotated git tag (979-1040).
- Models (config.toml:47-58): default/research/plan_review/issues/scaffold/implement = claude-sonnet-5-5; decide/prd/review/holdout = claude-opus-5-5; ship = claude-haiku-5-5. Intake runs no LLM. README table says the same (README.md:24-36).
- Reasoning effort (config.toml:61-67): default medium; decide, prd, review, holdout = high; ship = low. Effort passed as `--effort` per session and never changed in-session (llm.py:254-255, config.toml:60).
- Different-model review: plan authored by opus (prd), reviewed by sonnet; code written by sonnet, reviewed by opus; holdout writer is opus (config.toml:45-46, 48-58). Note the holdout writer is not a different model from the reviewer or PRD author (all opus), only different from the implementer.
- Per-session spend caps: default 3.0, research 3.0, implement 4.0, review 4.0, ship 1.0 USD (config.toml:75-80). Timeouts s: default 900, research 1200, implement 1800, review 1200 (config.toml:82-86).
- Loop and retry caps (config.toml:6-12; graph.py): `max_node_retries=2` (node error retried, then run FAILED; graph.py:68-86); `max_plan_revisions=2` (nodes.py:667-673; on exhaustion it proceeds, writes `docs/open-plan-problems.md`, records bound); `max_issues=8` (extra issues marked `deferred`, nodes.py:793-794); `max_attempts_per_issue=3`; `max_implement_runs=30` (nodes.py:810-823); `max_review_rounds=2` (962-966); `test_timeout_s=600`; hard step limit `max_steps=300` (graph.py:41,51); `setup_timeout_s` default 600, not in config.toml (export.py:24,84).
- Progress-based stopping: failure signature = hash of normalised reason + last 40 lines of output (gate.py:98-109). Same signature twice with no gain in count -> `stalled`; A,B,A -> `oscillating`; else attempt cap (nodes.py:858-871). On give-up: discard workspace, mark issue `blocked` with note, commit (872-878).
- Per-node timing: every successful step appends {node,next,secs,cost_usd} to `state["history"]` (graph.py:91-94); errors append {node,error} (graph.py:80). `factory status` prints the last 15 history entries (cli.py:~500-505).
- Cheap profile: haiku everywhere, low effort, $4 cap, max_issues 3, attempts 2, review rounds 1 (config.toml:90-96).

### Inferences
- The "cheap" profile is a plumbing smoke test, not a benchmark (config.toml:88-89 comment).
- Because planning nodes get only Read/Write/Edit (decide, prd, issues) while research gets web tools, only research and ship/scaffold/implement (CODE tool set includes WebSearch/WebFetch, nodes.py:41) can touch the web.

### Gaps
- Exact per-node Claude CLI turn limits are not set anywhere in the factory (no `--max-turns` in llm.py:235-265); only USD and wall-clock caps bound a session.

## 2. Inputs and scope (greenfield vs brownfield, languages)

### Takeaway
Greenfield only. A run starts from a one-line idea or an idea file; there is no way to point it at an existing repo or spec. Language-agnostic by prompt, but the toolchain probe, test-count parsers, skip-marker regex and bash allowlist favour Python and Node, with Rust/Go partly supported.

### Cited Findings
- CLI: `factory new "<idea>"` or `@path/to/file.md` (cli.py:~464-466; README.md:440-441). Idea text is the only input; stored as `docs/IDEA.md` (nodes.py:628).
- `new` refuses an existing non-empty target dir ("pick another --slug, or resume") and builds in `<builds_dir>/<slug>` (cli.py:~469-473; config.toml:3). `intake` runs `git init -b main` only if no `.git` exists (gitops.py:267-272), but the CLI guard prevents reuse of a populated dir, so brownfield is not reachable. No flag takes a repo path, spec file path, or issue list as input.
- Toolchain detection (nodes.py:576-596): python3, node, npm, cargo, go, docker versions, python venv/ensurepip availability, pip, uv. Result is given to every prompt as `$toolchain` (prompts/_rules.md:25-27).
- Test-count parsers: vitest, jest, cargo, node --test, python unittest, pytest; custom `test_count_regex` allowed (gate.py:28-35, 112-117). Skip/xfail regex covers pytest, unittest, jest/vitest `it/test/describe.skip/todo`, `xit/xdescribe/xtest`, `{skip:true}`, `t.skip(` (gate.py:37-40). No Go or cargo skip markers (`#[ignore]`, `t.Skip`) are matched.
- Bash allowlist for coding nodes: python3, python, .venv/bin, pip, uv, pytest, node, npm, npx, cargo, go, plus basic shell and read-only git (nodes.py:44-50). No make, java/mvn/gradle, dotnet, ruby.
- Prompts steer to small CLI/Python/Node MVPs: "Prefer the standard library and very few dependencies" (_rules.md:11), research "an MVP that one autonomous agent team will build locally in a few hours" (research.md:6-7), decide: stack "must run on the toolchain above, offline after install" (decide.md:11-12).
- Sandbox Linux-only (README.md:380). Home-installed toolchains must be listed in `home_readable` (config.toml:37; README.md:381-382).
- The one kept reference build is a Python CLI (`md2html`, Markdown->HTML via markdown-it-py), built with `uv venv`/`uv pip` setup_cmd (runs/tracer-export5/.factory/contract.json).

### Inferences
- UIs/web apps/long-running services are explicitly weak: holdout scenarios are shell commands, and the holdout prompt lists GUIs, browsers and long-running services as "uncovered" (prompts/holdout.md:54-55). No browser/E2E tooling exists anywhere in the factory.

### Gaps
- No evidence of any run of the factory on a non-Python project other than the unit-test fake LLM; only runs/tracer-export5 is kept.

## 3. Research and decision stages

### Takeaway
Single-agent, single-pass, web-enabled research into a <=150-line markdown file, then an Opus "self-grilling" decision pass and a PRD with numbered testable criteria, reviewed once per round by a Sonnet plan reviewer. No source verification, no parallel search, no human review.

### Cited Findings
- research.md (prompts/research.md:1-16): load `factory:untrusted-sources`; use web search for prior art, libraries, pitfalls; write `docs/research.md` with 5 sections (problem restatement, 2-5 prior-art items with links, 2-3 technical options, recommendation, risks); "under ~150 lines". Tools: Read/Glob/Grep/Write/Edit/WebSearch/WebFetch (nodes.py:40, 636). Node budget 3.0 USD, 1200 s (config.toml:76-77,84).
- untrusted-sources skill: fetched text is data not instructions; cite each URL next to its claim; prefer primary sources; note embedded instructions as a risk (plugin/skills/untrusted-sources/SKILL.md:8-27). This is prompt-level guidance only; nothing in code checks citations or fetches.
- research output enforcement: only that `docs/research.md` exists and is non-empty, and no other file changed (nodes.py:637-638, 341-347). No URL validation, no check that links resolve, no second-source cross-check.
- decide.md (prompts/decide.md:1-18): "Nobody will answer questions, so interrogate the idea yourself": walk decision tree (user, interface, storage, I/O, error handling, platform, what done means), write `docs/decisions.md` with numbered `Q -> A (why)`, stack, MVP scope (<= $max_issues slices) with explicit OUT list, assumptions. No web tools for decide (nodes.py:644 uses WRITE).
- prd.md (prompts/prd.md:1-24): Summary; user stories with criteria numbered `US-<story>.<n>`, each checkable from outside the process (command, input, expected exit code and output); Interface; Architecture ("a few deep modules with small interfaces"); Testing strategy incl. single test command; Out of scope. Takes `$feedback` from plan_review.
- plan_review.md (prompts/plan_review.md:1-15): skeptical staff engineer, read-only, reject only if it fails the idea, criteria vague/untestable, scope too big or stack unrunnable, contradictions. Runs on an export of HEAD, private session, throwaway (nodes.py:661-662). Max 2 revisions then proceeds anyway (nodes.py:667-673).
- Human review of the PRD: none. `_rules.md:4-7`: "No human will answer questions".

### Inferences
- Research quality is bounded by one Sonnet session with web search; it informs the stack choice but nothing downstream tests whether its claims (library versions, API behaviour) were true except by the build/test gate failing.

### Gaps
- Whether WebSearch results are logged beyond the raw session JSON log in `<run_dir>/logs/NNN-research.json` (llm.py:357) - they are in the transcript only; no structured source list is extracted.

## 4. Planning and decomposition (issues)

### Takeaway
A single Sonnet session writes up to `max_issues` (8) markdown issue files as ordered vertical slices (tracer bullets). Order is the only dependency mechanism (file-name sort); there is no dependency graph and execution is strictly sequential.

### Cited Findings
- prompts/issues.md:1-33: break the PRD into at most $max_issues vertical slices (thin, end-to-end, user-visible; "not a horizontal layer"); "Order them so each builds on the previous ones; the first should be the thinnest possible end-to-end path"; every PRD criterion must be covered by some issue. Format `issues/NNN-short-slug.md` with YAML frontmatter `id`, `title`, `status: open` and sections What / Acceptance criteria (checkbox list) / Notes.
- Orchestrator checks after the issues session: only `issues/*.md` changed (nodes.py:789), at least one file (792), extras beyond `max_issues` -> `status: deferred` (793-794), unknown statuses reset to `open` (795-797). It does not verify that every PRD criterion is covered; that is prompt-only.
- Status tracking: a `status:` line in frontmatter (open/done/blocked/deferred) matched by regex (nodes.py:465, 541-550). HEAD's committed copy is the truth; sessions cannot add, remove or change issue files: `issues/` is restored to HEAD before the gate and the orchestrator alone sets status (nodes.py:533-538, 837).
- No dependency fields in the issue format (prompts/issues.md:16-18 frontmatter has only id/title/status; review issues add `source:` nodes.py:971). Selection is `todo[0]` of open issues in sorted name order (nodes.py:827; sorting from git ls-tree/safefs.listdir sorted: safefs.py:307, gitops.py:334).
- Strictly one issue at a time, one implement session per attempt: `issue = todo[0]` (nodes.py:827). No worktrees, no concurrency anywhere; a single `Lock` per workspace prevents two runs (cli.py:~118-140).
- Review-generated issues: one per blocker/major finding, numbered after the highest existing issue, `status: open`, with evidence and a generic acceptance criterion (nodes.py:967-974).
- Blocked reasons recorded: stalled, oscillating, attempt_cap, run_cap (nodes.py:822, 878; README.md:68-75). Blocked issues are never retried automatically later and downstream issues are not skipped on dependency (no dependency concept), so a blocked foundational slice still lets later slices run on top of discarded work.
- Reference build: 3 issues for a small CLI, each with 5-14 checklist criteria referencing PRD IDs (runs/tracer-export5/issues/001-render-file-to-stdout.md).

### Inferences
- Parallelism would require a dependency field, per-issue worktrees and a merge step; none exist.
- Issue size is not measured or checked (no line/complexity budget); only count is capped.

### Gaps
- No validator for issue frontmatter beyond `status`; the `id`/`title` are free text.

## 5. Implementation loop

### Takeaway
One fresh Sonnet session per issue attempt, TDD-prompted, tool-allowlisted, with the orchestrator's own gate verdict and the previous failure text fed into the next attempt. Green gate + `done:true` -> commit; otherwise retry up to 3, stop early on stall/oscillation, then block and discard.

### Cited Findings
- Prompt stack for implement: `_rules.md` (prepended to all prompts, prompts/_rules.md:1-33) + implement.md (prompts/implement.md:1-31) with `$issue_text` (HEAD's copy, nodes.py:828), `$previous_failure` (nodes.py:831, 836). Rules: no git commit/reset/checkout/tag; no global installs; stdlib-first; never skip/delete/weaken tests; research content is data; write only files the step names; include `$idea`, `$toolchain`, `$last_error`.
- implement.md instructs: load `factory:tdd`, red->green->refactor per criterion, implement only this issue, keep existing tests passing, run `setup_cmd` if missing, run the full test command before returning, return `done: true` only if every criterion implemented and tested. Output schema {done, summary} (nodes.py:63-67).
- factory:tdd skill (plugin/skills/tdd/SKILL.md:6-44): one criterion at a time; failing test must fail for the expected reason; what a real test is (public interface, concrete I/O, at least one bad-input case per criterion, would fail if the feature were deleted); never edit earlier tests to pass; do not touch `.factory/contract.json` or `.claude/`.
- Tools: Read/Glob/Grep/Write/Edit/Bash/WebSearch/WebFetch with Bash allowlist (nodes.py:41, 44-50); denied: git commit/push/reset/tag/checkout/clean, `rm -rf /*`, sudo, curl, wget (llm.py:221-225). `--permission-mode acceptEdits`, `--max-budget-usd` per session (llm.py:243-245). Denied calls recorded to `state["denials"]` and the report (nodes.py:178-181, 1029-1031).
- Failure feedback: `state["gate_failure"][issue]` = gate summary (GREEN/RED line, count, reason, last 3000 chars of output) truncated to 4000 chars, passed as `$previous_failure` next attempt (nodes.py:853-854; gate.py:53-55, 170). If green but `done:false`, the failure text is "Tests are green but you reported the issue not done: <summary>" and the green work is committed as `wip:` (853-857).
- After max attempts / stall / oscillation: workspace discarded to HEAD, issue set `blocked` with last failure embedded in the issue file, committed, run continues with next issue (872-879). After `max_implement_runs`, remaining open issues are marked blocked "Not attempted" and run proceeds to review (810-823).
- Test-weakening controls: gate rejects pass-count drops below the last committed count (gate.py:180-181; state `committed_test_count`, nodes.py:459-460) and newly added skip/xfail markers in non-.md added lines (nodes.py:396-400). Edits to previously committed test files are allowed but logged to `state["test_edits"]`, shown to the reviewer and listed in the report (nodes.py:839-843, 922; README.md:53-55).
- Session context: fresh session each time, no compaction; repo on disk is the only memory (llm.py:1-5). Previous sessions' transcripts exist as normal Claude Code sessions in `~/.claude`-equivalent unless `private` (README.md:456), but sessions are not resumed (`--no-session-persistence` only for judges, llm.py:250-251).
- Plugin: `--plugin-dir plugin/` loaded into every session when `use_plugin = true` (llm.py:257-260; config.toml:28); `Skill` tool added automatically (nodes.py:140-148). Skills: tdd, verify, untrusted-sources. Agents: spec-checker, bug-hunter (review only).
- Session isolation default `project` (`--setting-sources project --strict-mcp-config`): user plugins/hooks/MCP/CLAUDE.md not loaded (llm.py:228-232; config.toml:25).
- MCP per node: `[mcp]` table; none enabled; `mcp/example.json` is `{"mcpServers": {}}` (config.toml:71-72; mcp/example.json:1).

### Inferences
- No code-level planning or repo-map step before implement: each session discovers the codebase by reading files and `git log --oneline -10`.
- Attempt feedback is only the last 3000 chars of test output; no structured test-failure parse and no diff of the last attempt is passed (the work stays in the workspace, so a retry sees its own uncommitted changes; discard only happens on give-up).

### Gaps
- Exact behaviour when the Claude CLI hits its own turn limits is not specified in this repo (see section 1).

## 6. Verification: gate, exports, holdouts, review

### Takeaway
Verification is a single orchestrator-run test command (test pass + count monotonic + no new skips), run offline on a git export of the exact tree, backed by a tree-as-data safety check, hidden shell-level acceptance scenarios, and a read-only Opus review with two subagents. There is no lint, type check, coverage, mutation, property-based, security or dependency scanning.

### Cited Findings
- Gate rule (gate.py:1-6, 165-182): `test_cmd` exit 0; a test count parsed from output (else red, ask for `test_count_regex`); count > 0; count >= last committed count; plus no new skip/xfail added lines (nodes.py:396-400). That is the entire definition of green.
- Gate pipeline (nodes.py:356-403): stage workspace -> `treecheck.problems` on tree listing -> read contract from the git tree, compare SHA-256 to the one pinned at scaffold (383-385) -> `export.prepared` (export of the tree + `setup_cmd`) -> `run_gate` in a throwaway view with command sandbox (offline) -> skip-marker scan.
- Contract (gate.py:62, 66-89): only keys `test_cmd`, `run_cmd`, `install_cmd`, `setup_cmd`, `test_count_regex`; any other key makes the gate red; contract <= 1 MB; `install_cmd` is README text only, never run (gate.py:92-95).
- treecheck (factory/treecheck.py:1-40, README.md:214-224): refuses protected names (`.claude/`, `CLAUDE.md`, `CLAUDE.local.md`, `.mcp.json`, any depth, case/NFKC-insensitive), `__pycache__`/`.pyc`/`.pyo`, gitlinks, files >100 MB, paths >1024 bytes or >64 levels, non-regular contract, `docs`/`issues`/`.factory` not directories, escaping or absolute symlinks. Pure function of a tree listing (names, modes, sizes, link text).
- Exports (export.py:1-8; README.md:277-283): git writes the tree into a fresh directory; with sandbox on cached by tree id (`<tree>-s`/`-p`) with a completion marker; with sandbox off nothing cached. `setup_cmd` runs once per distinct tree+command, with network, in a private empty home, deleted afterwards (README.md:262-271, export.py:84). No dependency cache across setups (README.md:266 "nothing is cached between setups").
- Holdout writer (prompts/holdout.md:1-57; nodes.py:710-784): a separate Opus high-effort session reads only `docs/PRD.md` (Interface + criteria) and `run_cmd`; writes `.factory/holdout/scenarios.json`: scenarios {id (criterion id), title (<=120 chars, no expected values), cmd, optional stdin, files (fixtures under $HOLDOUT_TMP), expect {exit_code, stdout, stdout_contains, stdout_json (type-strict), stderr_contains, files}} plus `uncovered` list. At most `max_holdout_scenarios` (40). Session runs in an export of HEAD with only `.factory/holdout` writable, private, no persistence; file is validated (holdout.py:108, keys at 26-27, id regex at 23, 1 MB cap at 24), moved to `<holdout_dir>/<slug>/scenarios.json` (default `~/.local/state/software-factory/holdouts`, config.toml:17; holdout.py:277-295); its transcript is moved into the store (nodes.py:768-783). Invalid after 2 retries -> run continues, `holdout_skipped` bound (nodes.py:756-759).
- Holdout run (holdout.py:241-275; nodes.py:882-897): each scenario runs `sh -c cmd` in an ephemeral overlay of an export of HEAD (after `setup_cmd`), offline, 30 s timeout (config.toml:19), `$HOLDOUT_TMP` fixtures, checked key by key (holdout.py:214-238). Result per scenario {id,title,ok,why}; `why` only in the store's results-*.json. Run at review (rounds) and again at ship (nodes.py:914, 988).
- Scoring and thresholds: no numeric pass-rate threshold anywhere. Soft gate: at review a failing scenario must be covered by a blocker/major finding (`holdout_ids`) or disputed with evidence (`holdout_disputes`), otherwise the orchestrator files a major finding/issue automatically (nodes.py:928-938; README.md:405-410). At ship, holdout results are only reported (nodes.py:988, 1008-1019); a failing holdout at ship does not block the tag.
- Review node (prompts/review.md:1-57; nodes.py:900-976): preflight login check, discard any uncommitted workspace change, treecheck HEAD, gate HEAD, run holdouts, then an Opus high-effort private session in a throwaway export with tools Read/Glob/Grep/Bash/Agent and a read-only Bash allowlist (nodes.py:51-52, 919-923). Told to load `factory:verify` and dispatch `factory:spec-checker` and `factory:bug-hunter` in parallel, then check their reports. Checks, in order: Spec, Correctness, Test quality (shown the list of edited earlier tests), Safety (data loss, injection, secrets in code). Severity: blocker/major/minor; findings need `evidence` (command+output or file:line) or blocker/major is downgraded to minor (nodes.py:924-927). Routing follows findings not verdict; a `changes` verdict with no serious finding is overridden (941-945).
- spec-checker (plugin/agents/spec-checker.md:1-25): one line per criterion `id | implemented | tested | file:line code | file:line test | note`; "tested" must fail if the feature is removed. bug-hunter (plugin/agents/bug-hunter.md:1-28): runs the app with bad/edge-case input, reports only reproduced failures with command and output. Both read-only (tools Read, Grep, Glob, Bash), model inherit.
- Ship thresholds: ship happens when no serious finding remains, or after `max_review_rounds`=2 regardless (nodes.py:959-966); the report then lists bounds reached. There is no minimum holdout pass rate, minimum test count, or coverage threshold. Ship also re-gates after writing README/CHANGELOG and aborts+discards if it broke the build (nodes.py:983-986).
- Checked for and not found (grep of factory/, prompts/, plugin/, config.toml, README for lint, mypy, ruff, coverage, mutation, hypothesis, bandit, pip-audit, npm audit, semgrep): none present. The only "security" element is the reviewer's "Safety" bullet (prompts/review.md:49-50) and the sandbox itself.

### Inferences
- Quality of verification depends on what test command the scaffold agent writes into the contract; nothing forces linters or type checks into it. A scaffold agent could include them in `test_cmd`, but no prompt suggests it.
- Because holdouts are generated from the PRD only, they check the documented interface, not internals, and cannot cover GUIs/services (prompts/holdout.md:45-46, 54-55). In the reference build 29/29 passed but 2 criteria were uncovered by the available assertion keys (runs/tracer-export5/docs/FACTORY-REPORT.md).

### Gaps
- Whether the gate is ever run on the scaffold with any non-smoke acceptance; scaffold requires only one smoke test (prompts/scaffold.md:8-9).

## 7. Sandbox and security

### Takeaway
A strong bubblewrap-based sandbox (private home, read-only FS, per-policy network, orchestrator state hidden), a git-objects-as-truth design (exports, tree checks), and a symlink-safe file layer. Network is on for sessions and `setup_cmd`, off for tests, scenarios and orchestrator git.

### Cited Findings
- Modes: `[sandbox] mode = "bwrap"` (default in config.toml:34) or `off`; fails closed if bwrap unusable (README.md:336-339; cli.py check_sandbox ~line 110-130). Keys: mode, state_dir, home_readable, deny_read, extra_writable, command_network, command_cache (config.toml:34-43; README.md:331-333).
- Policies and network (README.md:123-150; sandbox.py:259-260 `--unshare-net` when `not policy.network`; sandbox.py:348, 378-379): session = network on, private home, login copy bound over ~/.claude; command (tests, scenarios) = `command_network=false`, empty home, `PYTHONNOUSERSITE=1`, bytecode to tmpfs; setup = command policy with network and per-run home; git = command policy, writable .git except hooks/config, no network.
- Environment scrubbing: vars matching *TOKEN*, *SECRET*, *PASSWORD*, *CREDENTIAL*, *_KEY, AWS_*, SSH_AUTH_SOCK, DBUS removed; ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN, CLAUDE_CODE_OAUTH_TOKEN kept for sessions only (README.md:110-113). IPC/UTS/cgroup namespaces and an empty session keyring (README.md:115-121).
- Session result trust: output over a socket pair (llm.py:322-358), believed only if exit 0, a single JSON doc and finite positive `total_cost_usd` (llm.py:367-409); cost charged clamped to [0,budget]; non-trusted endings charge the whole session budget (llm.py:352, 391-392; nodes.py:100-105).
- `sandbox-check` probes (cli.py:~190-400; README.md:339-348): real home invisible, no docker.sock, denied paths hidden, .git read-only, writes outside refused, network unreachable for command policy, state invisible, git sandboxed, export `.git` read-only, no reopening of session stdout, ptrace_scope >= 1, and more.
- Git hardening: `core.fsmonitor=false`, `core.hooksPath=/dev/null`, literal pathspecs, `--attr-source=<empty tree>` (git 2.40+), 300 s timeout per call (README.md:292-299). All orchestrator workspace I/O via safefs.py, which never follows symlinks (README.md:299-304; safefs.py 480 lines).
- Claude Code's own sandbox deliberately not used (README.md:350-354).
- Planning-node confinement: research/decide/prd/issues may write only their own artifact (nodes.py:341-347; README.md:56-59).
- Login handling: refuses to start a session if the stored OAuth login expires within the session timeout + 300 s unless `CLAUDE_CODE_OAUTH_TOKEN` set (README.md:161-173).

### Guarantees G1-G6 (README.md:235-246, short form, as stated)
- G1 Containment: the `sandbox-check` probes hold (count depends on configuration).
- G2 Commits: every commit the orchestrator makes has a tree for which `treecheck.problems` is empty.
- G3 Gate: a gate result is the outcome of the pinned contract's `test_cmd` run offline in a fresh overlay of an export of exactly one tree, after that contract's `setup_cmd`; a commit recorded as green differs from that tree only in paths the orchestrator itself wrote.
- G4 Judges: judging sessions see only the plain export of HEAD (plus read-only .git); hidden scenarios see an export of HEAD as setup_cmd left it (plus read-only .git); neither sees the workspace.
- G5 State: run state, the holdout store and a session's result cannot be forged from inside a sandbox (documented residuals).
- G6 Budget: the total budget is enforced however a session ends (documented residual).
- Scope: these hold only with `mode = "bwrap"`; "offline" in G3 means `command_network = false`; with `off` G1 does not apply and parts of G4/G5 are not enforced (README.md:248-252).

### Admitted residual limits (README.md:356-392)
Weak/dishonest agent tests possible; `setup_cmd` is agent-chosen code with network; sessions hold the Claude token and network (exfiltration possible); a writer can sabotage later sessions via the workspace; hygiene before `git add` is best effort; a child inheriting the session's stdout can forge a small cost then exit 1 (budget bounded by steps x node budget; reproduced only with a stand-in `claude`); sandboxed Python ~3x slower (no bytecode reuse); `/proc/1/cmdline` shows holdout path; sessions share host network namespace (127.0.0.1 reachable); Linux only; home-installed toolchains invisible unless listed; offline tests need `command_cache` for e.g. cargo registry; OAuth refresh inside a session is discarded; state lives under `state_dir`, not the repo.

### Gaps
- sandbox.py (522 lines) and safefs.py (480) were not read in full; claims about them are from README, cli.py probes and targeted lines.

## 8. State, resume, observability, cost

### Takeaway
Atomic checkpoint after every node and on error; `factory resume` restarts at the saved node; costs tracked per node and capped; logs are raw session JSON plus run.log. No metrics, traces or telemetry export.

### Cited Findings
- Checkpoint: state.json written via tmp + atomic replace (cli.py `checkpoint`, ~lines 92-99), called after every node and on failures/KeyboardInterrupt (graph.py:66, 85, 97-98). State lives in `<state_dir>/<slug>/run/` with sandbox on (hidden from sandboxed processes), `.factory/` of the workspace with it off (README.md:323-329, 450-454).
- Resume: `factory resume <slug|path>` loads state.json and continues at `state["node"]`; `--retry` for FAILED (resets failed node's retry count; `failed_at`); `--budget` raises cap (cli.py ~509-540). A stale lock (dead pid) is ignored (cli.py Lock ~118-140). Because commits are gate-verified and the node restarts from its start, in-flight work is discarded by node logic (e.g. discard before review, nodes.py:903-905). A build started without sandbox cannot be resumed with it (cli.py resolve_ws ~447-455).
- Step budget does not reset on resume (`steps` kept in state, graph.py:46,50-53), so a very long run could hit the 300-step limit (inference).
- Logging: `<run_dir>/logs/NNN-<node>.json` = raw JSON output of each session (llm.py:357; nodes.py:146); `logs/run.log` appended by `ctx.log` with timestamps (cli.py `log`); `errors.log` for unexpected exception tracebacks (cli.py `record_error`); `state["history"]` with per-node secs and cumulative cost (graph.py:91-94); `state["denials"]`.
- Cost tracking: `state["cost_usd"]` and `cost_by_node` updated after every session (nodes.py:174-177); per-session cap `min(node_budget, remaining)` passed as `--max-budget-usd` (nodes.py:131; llm.py:245); refuse a session if less than $0.10 remains, raising `BudgetExceeded` -> run FAILED, resumable with `--budget` (nodes.py:129-130; graph.py:59-61). Total default 25.0 USD (config.toml:4); `new --budget N` override (cli.py ~478).
- Final report `docs/FACTORY-REPORT.md` (nodes.py:996-1036; README.md:458-468): idea, passing test count, total cost, issue counts (done/blocked/deferred/open), final review verdict and round, setup/install note, ignored issue files, holdout pass rate with failing, disputed and uncovered lists, `## Blocked: <reason>` sections, `## Bounds reached`, denied tool calls, earlier tests edited by later issues, cost by node. Also `docs/review-N.md` per round (nodes.py:946-950). It does not include per-node timing, token counts or model names.
- `factory status <slug>` prints state summary and last 15 history items (cli.py ~500-506).
- Other state keys: contract_sha, test_edits, failure_sigs, blocked_reason, bounds_hit, holdout (counts and ids) (README.md:466-468).

### Inferences
- No streaming progress beyond stdout lines from `ctx.log`; no dashboards, OpenTelemetry, token-level accounting, or cross-run aggregation (grep found none).

### Gaps
- Wall-clock per session is only derivable from `history[].secs` per node step, not per attempt inside implement (each implement call is its own step, so it is in fact per attempt; confirmed by graph.py:91 being per node call).

## 9. Human in the loop

### Takeaway
None by design. No approval gates, notifications or steering inputs; the only interventions are stopping (Ctrl-C), editing config/prompts/files and resuming.

### Cited Findings
- `_rules.md:4-7`: "No human will answer questions"; `decide` is a self-interrogation (prompts/decide.md:3-4).
- Operator controls: `resume`, `resume --retry` (after fixing a cause), `--budget` (cli.py ~509-540), editing prompts/config between runs (README.md:499-502). Manual repair of legacy builds with protected paths (README.md:285-290).
- No webhook, email, Slack, or file-based "pause/approve/steer" mechanism found in factory/ (grep). The CLI prints to stdout only.

### Gaps
- A resumed run does read the workspace as the base, so an operator could edit docs/PRD.md or issues/ files by hand and commit before `resume`; nothing in the README documents this as a supported steering path (inference).

## 10. Memory and learning across runs

### Takeaway
None. Every run starts from the idea alone; nothing is carried between builds, and the factory writes no CLAUDE.md/AGENTS.md into build repos (it forbids them).

### Cited Findings
- Per-run isolation: intake resets the holdout store and wipes private homes for a reused slug (nodes.py:621-625); `new` refuses a populated dir (cli.py ~469).
- CLAUDE.md, CLAUDE.local.md, `.claude/`, `.mcp.json` in a build tree are refused at any depth by the tree check (treecheck.py:31-32; README.md:216-218), so the factory cannot and does not write project instruction files into the build repo.
- Session isolation `project` means the operator's own CLAUDE.md, user skills and memory are not loaded (llm.py:229-231; README.md:476-483).
- The only reusable assets are the factory's prompts, plugin skills/agents and config (prompts/, plugin/), edited by the operator ("tune them like ralph/prompt.md: watch a run, read the logs, adjust", README.md:499-502).
- No lessons file, failure-pattern database, skill-learning, or run history index across builds found (grep of lessons|memory in factory/ prompts returned nothing relevant).

## 11. Delivery (what "ship" does)

### Takeaway
Ship writes README + CHANGELOG (0.1.0) with a Haiku session, re-gates, writes the factory report, and creates a local annotated tag `v0.1.N`. No push, PR, CI config, release artifact or deploy.

### Cited Findings
- prompts/ship.md:1-14: write README.md (what, install via install_cmd, real runnable examples checked by the agent, how to test, layout, Limitations from out-of-scope list and blocked issues); CHANGELOG.md with a 0.1.0 entry; ensure an obvious entry point; do not change behaviour. Tools = CODE set (nodes.py:980).
- Orchestrator: `require("README.md")`, re-gate, discard + fail the node if the build broke (nodes.py:981-986); commit; run holdouts (reporting only); write `docs/FACTORY-REPORT.md`; commit; `gitops.tag` creates annotated `v0.1.N` with message "software-factory release v0.1.N" (nodes.py:1038; gitops.py:466-473).
- Agents cannot push (disallowed `git push*`, llm.py:40; _rules.md:9); the orchestrator never pushes (no `push` in nodes.py; confirmed by grep of factory/ for push returning only the deny entry).
- Nothing writes CI config (.github/), Dockerfiles, package publishing, or deploy steps (grep returned none; the ship prompt asks only for README/CHANGELOG/entry point).
- Reference build tags `v0.1.0`; 12 commits; build repo holds README.md, CHANGELOG.md, pyproject.toml, requirements.txt, docs/, issues/, tests/ (runs/tracer-export5).

## 12. Self-evaluation / benchmark

### Takeaway
Only unit/integration tests of the orchestrator with a fake LLM. No benchmark of the factory's success rate across ideas.

### Cited Findings
- tests/ holds one file, tests/test_factory.py with 619 `def test_` functions; README.md:507 says "fake LLM, real git + real test gate, no cost".
- `--profile cheap` is for a plumbing check only (config.toml:88-89; README.md:442).
- One kept real build, runs/tracer-export5 (cost $0.15, 41 tests, 29/29 holdouts, 3 issues, review round 1 ship) - a single data point (runs/tracer-export5/docs/FACTORY-REPORT.md). The report records cost and pass counts per run but nothing aggregates across runs.
- No idea set, scoring harness, success-rate, cost-per-success or regression-over-prompts mechanism found (grep and directory listing: runs/ has one build; no bench/ or eval/ directory).

## 13. CLI surface and settings

### Cited Findings
- Subcommands (cli.py main, ~lines 435-450; `./bin/factory --help`): `new idea [--slug] [--profile] [--budget]`, `resume target [--retry] [--budget]`, `status target`, `sandbox-check`. `idea` accepts `@file`.
- Exit status: 0 only if the run ended at END (cli.py run, ~line 275-280).
- Config settings in config.toml: builds_dir; total_budget_usd; max_node_retries; max_plan_revisions; max_issues; max_attempts_per_issue; max_implement_runs; max_review_rounds; test_timeout_s; use_holdouts; holdout_dir; max_holdout_scenarios; holdout_scenario_timeout_s; session_isolation (inherit|project|bare); use_plugin; [sandbox] mode, state_dir, home_readable, deny_read, extra_writable, command_network, command_cache; [models]; [effort]; [mcp]; [node_budget_usd]; [timeouts_s]; [profiles.*] (model_all, effort_all, plus any override key). Undocumented-in-file key read by code: `setup_timeout_s` (export.py:24,84).
- `load_config` validates isolation, sandbox policy, and mcp file existence (cli.py ~100-117). Only `config.toml` at repo root is read (cli.py `ROOT / "config.toml"`); no per-run config override beyond `--profile` and `--budget`. Resume re-reads config.toml but keeps the original profile and budget (cli.py ~522-526).

## 14. Known limitations (README admissions + provable from code)

- README-admitted: see section 7 "Admitted residual limits"; hold-out-specific limits (README.md:421-435: scenarios run in an export not the workspace, free-text titles/uncovered not content-policed, scenarios use orchestrator env and up to max_scenarios x timeout seconds per stage); soft holdout gate (README.md:405-408); `setup_cmd` agent-chosen with network (README.md:359-361); session token exposure (README.md:374-375).
- From code: strictly sequential single-machine execution (nodes.py:827); no brownfield input (cli.py `new`); no dependency graph between issues; blocked issue gives no re-plan (blocked slices only reported, nodes.py:872-879); no multi-language skip-marker coverage beyond py/js (gate.py:37-40); no lint/type/coverage/security gates; no dependency cache between setups (README.md:266); PRD and decisions never human-reviewed; plan_review failure after 2 rounds proceeds anyway (nodes.py:667-673); review failure after 2 rounds ships anyway with findings recorded (962-966); holdout failure at ship does not block the tag (988); all quality signal depends on an agent-written test command and agent-written tests (README.md:358-359); LLM-written README examples are checked only by the agent itself (ship.md:6-7), not by the orchestrator; holdout covers only shell-observable behaviour (holdout.md:54-55); Linux/bubblewrap only (README.md:380); research and decision single-pass, uncited-claims unchecked; no cross-run learning; the scaffold agent decides the test command, setup command and test layout alone.
- Potential README/code differences checked: README says "Bash ... denied calls are recorded in the report" - confirmed (nodes.py:1029-1031). README says review rounds and holdouts "again at ship" - confirmed run, but report-only (nodes.py:988). README says a Claude-generated `docs/FACTORY-REPORT.md` includes "cost by node" - confirmed (1035). README's "Report" lists `implement_runs`, `holdout_skipped`, `plan_revisions`, `review_rounds` bounds - confirmed via bound_hit calls (nodes.py:669, 757, 820, 965). No discrepancy found in the claims checked. Not independently verified: sandbox.py's exact mount arguments.

## Capability checklist

| capability | status | evidence (file:line) |
|---|---|---|
| brownfield support (existing repo / spec as input) | absent | cli.py `new` takes idea text or @file only and refuses a populated dir (~464-473); nodes.py:613-632 intake builds from IDEA.md |
| parallel issue execution | absent | nodes.py:827 `todo[0]`; no worktrees or concurrency anywhere |
| issue dependency graph | absent (order only) | prompts/issues.md:8, 14-31 (no deps field); sorted selection nodes.py:827, safefs.py:307 |
| resume after crash | present | graph.py:65-66, 97-98; cli.py checkpoint/resume ~92-99, 509-540; README.md:78-79 |
| human approval gates | absent | prompts/_rules.md:4-7; no pause mechanism in factory/ |
| cross-run memory | absent | nodes.py:621-625 (reset per run); treecheck.py:31-32 forbids CLAUDE.md in builds; no store found |
| lint / type-check gate | absent | gate.py:165-182 (tests only); grep for lint/mypy/ruff negative |
| coverage or mutation testing | absent | gate.py (no coverage); grep negative |
| security / dependency scanning | absent (reviewer prose only) | prompts/review.md:49-50 "Safety"; grep for bandit/audit/semgrep negative |
| hidden holdout scenarios | present (soft gate) | prompts/holdout.md:1-57; nodes.py:710-784, 882-897, 928-938; holdout.py:214-275 |
| independent-model review | present (plan: sonnet vs opus author; code: opus vs sonnet implementer) | config.toml:45-58; nodes.py:660-662, 919-923 |
| sandboxed execution | present (bwrap, Linux) | config.toml:34; README.md:87-189; sandbox.py:259-260; cli.py check_sandbox |
| network isolation for tests | present (default offline) | config.toml:40; sandbox.py:259-260, 348; README.md:136, 248 |
| budget cap | present (per session + per run) | config.toml:4, 75-80; nodes.py:126-131, 174-177; llm.py:245, 391-399; graph.py:59-61 |
| per-node telemetry/timing | partial (secs + cumulative cost per step in state.json; cost_by_node; no tokens) | graph.py:91-94; nodes.py:176-177, 1035 |
| traces | partial (raw per-session JSON logs + run.log; no structured tracing/OTel) | llm.py:357; nodes.py:146; cli.py log |
| factory benchmark suite | absent (only unit tests with fake LLM; 1 kept sample build) | README.md:507; tests/test_factory.py (619 tests); runs/ has one build |
| CI / PR / push delivery | absent (local annotated tag only) | nodes.py:1038; gitops.py:466-473; llm.py:40 denies push |
| dependency cache | absent by design (setup home wiped each run; only read-only `command_cache` for tests) | README.md:266; config.toml:41-43 |
| research source verification | absent (prompt-level citing + untrusted-sources skill only) | prompts/research.md:1-16; plugin/skills/untrusted-sources/SKILL.md:20-23; nodes.py:635-640 |
| multi-language support | partial (Python and Node first-class; Rust/Go via toolchain probe, count parsers and bash allowlist; skip-marker detection py/js only) | nodes.py:44-50, 580-583; gate.py:28-40 |
| other worth noting: tree-as-data commit checks, clean git exports, test-count monotonicity, skip-marker ban | present | treecheck.py; export.py; gate.py:180-181; nodes.py:396-400 |
| other: stall/oscillation detection | present | gate.py:98-109; nodes.py:858-871 |
| other: parallel review subagents | present (spec-checker + bug-hunter, read-only) | prompts/review.md:6-8; plugin/agents/*.md |
| other: human-readable per-issue history in repo | partial (issues carry status+failure note; commits per issue) | nodes.py:541-550, 848, 875-877 |
