# Official documentation: capabilities and practices for an orchestrator built on headless Claude Code (state as of 2026-11-15)

All pages below were opened on 2026-11-15 through a fetch tool that summarizes pages with a small model. For several long pages only the first 100,000 characters were read; this is noted per item. "Not opened" lists are in each Gaps section. Claude Code doc URLs have a `.md` twin; the HTML form is cited.

## 1. Claude Code headless / `claude -p`: flags and exact semantics

### Takeaway
Nearly every capability the factory lacks (stream-json, `--json-schema`, session resume/fork, `--max-turns`, `--max-budget-usd`, `--fallback-model`, `--effort`, `--bare`, `--agents`, `--permission-prompts none`, `--no-session-persistence`) exists as a flag today. The docs name `--bare` "the recommended mode for scripted and SDK calls", to become the default for `-p` in a future release. `--bare` has side effects the factory must check (no OAuth/keychain, no hooks from `--settings`, no background tasks).

### Cited Findings
Output and input
- `--output-format` accepts `text` (default), `json`, `stream-json`. `json` returns result, session ID and metadata; `total_cost_usd` and a per-model cost breakdown are in the payload — [Headless](https://code.claude.com/docs/en/headless); [CLI reference](https://code.claude.com/docs/en/cli-reference)
- `stream-json` needs `--verbose`; add `--include-partial-messages` for token deltas. The last line is a `result` message with final text, cost and session metadata — [Headless](https://code.claude.com/docs/en/headless)
- `--input-format stream-json` (print mode) lets you push further user turns on stdin; `--replay-user-messages` re-emits them on stdout (needs both stream-json formats) — [CLI reference](https://code.claude.com/docs/en/cli-reference)
- `--json-schema '<schema>'` (print mode only) with `--output-format json`: validated output lands in the `structured_output` field. Invalid schema makes `claude` exit with `Error: --json-schema is not a valid JSON Schema`. `format` is accepted as an annotation but not enforced. If the run ends without valid structured output (e.g. Claude declined) the field is absent, so the caller must check presence — [Headless](https://code.claude.com/docs/en/headless)
- `system/init` event (first in the stream) reports model, tools, MCP servers, loaded plugins, `plugin_errors`, `mcp_servers`, `mcp_server_errors`, and a `capabilities` array for feature-detection. Skipped `--mcp-config` entries do not fail the run; only these fields reveal them — [Headless](https://code.claude.com/docs/en/headless)
- `system/api_retry` events carry `attempt`, `max_retries`, `retry_delay_ms`, `error_status`, `error` category (`rate_limit`, `overloaded`, `billing_error`, `max_output_tokens`, ...). With `--output-format stream-json`, denials appear as `permission_denied` system messages and the final result lists them in `permission_denials` — [Headless](https://code.claude.com/docs/en/headless)
- Exit code 0 on success, non-zero on failure; failures inside the run (e.g. missing auth) print as the result on stdout. SIGTERM exits 143, records no result for the in-flight turn, runs `SessionEnd` hooks; SIGINT ends the turn cleanly; `CLAUDE_CODE_RESUME_INTERRUPTED_TURN=1` continues an interrupted turn on resume — [Headless](https://code.claude.com/docs/en/headless)
- Piped stdin is capped at 10 MB — [Headless](https://code.claude.com/docs/en/headless)

Limits and cost
- `--max-turns N` (print mode only), no limit by default. A run hitting the limit "exits with an error" — [CLI reference](https://code.claude.com/docs/en/cli-reference); [Best practices](https://code.claude.com/docs/en/best-practices)
- `--max-budget-usd N` (print mode only) stops once the client-side estimate reaches N; subagent spend counts; "spend can pass the cap, so leave headroom"; totals restored from earlier runs via `--continue/--resume` do NOT count against it; from v2.1.217 at the cap new subagent spawns fail with `Budget limit reached` and background subagents are stopped — [CLI reference](https://code.claude.com/docs/en/cli-reference)
- `total_cost_usd` and `costUSD` are client-side estimates from a bundled price table, not billing data. Result `usage` EXCLUDES subagent tokens; `total_cost_usd` and `modelUsage` INCLUDE them. On `error_max_budget_usd`, `usage` omits the response that crossed the cap but `total_cost_usd` and `modelUsage` include it. Error results also carry cost fields; after a crash `error_during_execution` the cost fields may be zeroed. `modelUsage[].costBasis` is `list`, `managed` or `unknown` (v2.1.246+) — [Cost tracking](https://code.claude.com/docs/en/agent-sdk/cost-tracking)
- A resumed/continued session reports the whole session's total (earlier spend included; v2.1.277+). Summing resumed results double-counts — [Cost tracking](https://code.claude.com/docs/en/agent-sdk/cost-tracking)
- A `modelPricing` setting overrides the price table — [Cost tracking](https://code.claude.com/docs/en/agent-sdk/cost-tracking)

Sessions
- `--continue/-c`, `--resume/-r <id|name|path to .jsonl>`, `--fork-session` (new ID on resume), `--session-id <uuid>` (caller-chosen ID), `--name/-n`, `--no-session-persistence` (print mode: nothing saved, cannot be resumed) — [CLI reference](https://code.claude.com/docs/en/cli-reference); [Headless](https://code.claude.com/docs/en/headless)
- System-prompt flags are recorded on a conversation's first request and reused on resume; `--system-prompt-snapshot off` (v2.1.257+) rebuilds them every request — [CLI reference](https://code.claude.com/docs/en/cli-reference)

Prompt and config
- `--append-system-prompt[-file]`, `--system-prompt[-file]` (replacing drops the git-status snapshot) — [Headless](https://code.claude.com/docs/en/headless)
- `--append-subagent-system-prompt[-file]` (print mode, v2.1.205+/v2.1.261+) appends to every subagent's prompt, nested included, except forks — [CLI reference](https://code.claude.com/docs/en/cli-reference)
- `--exclude-dynamic-system-prompt-sections`: moves per-user context (e.g. memory location) from the system prompt to the first user message to improve cross-machine prompt-cache reuse; only with the default system prompt — [CLI reference](https://code.claude.com/docs/en/cli-reference)
- `--settings <file|json>` (regular file, max 2 MiB; overrides same keys), `--setting-sources user,project,local`, `--agents <json | file path with --print (v2.1.281+)>` validated at startup (v2.1.242+), `--plugin-dir` (directory or .zip, repeatable), `--plugin-url`, `--mcp-config`, `--strict-mcp-config`, `--add-dir`, `--tools` (restricts built-in tool set; `""` disables all; does not affect MCP), `--debug-file` — [CLI reference](https://code.claude.com/docs/en/cli-reference)
- `--fallback-model sonnet,haiku` (comma list, tried in order when the primary is overloaded or unavailable); persistent equivalent is the `fallbackModel` setting — [CLI reference](https://code.claude.com/docs/en/cli-reference)
- `--effort low|medium|high|xhigh|max|ultracode` (levels depend on model; session-only; `ultracode` = xhigh with ultracode on, v2.1.203+). `--model` takes aliases `sonnet`, `opus`, `haiku`, `fable` or full IDs — [CLI reference](https://code.claude.com/docs/en/cli-reference)
- `--betas` (API key users only) — [CLI reference](https://code.claude.com/docs/en/cli-reference)
- `--init` / `--maintenance` (print mode) run `Setup` hooks; `--init-only` runs Setup and SessionStart hooks then exits — [CLI reference](https://code.claude.com/docs/en/cli-reference)
- `--worktree/-w [name|#PR|URL]` creates `<repo>/.claude/worktrees/<name>` — [CLI reference](https://code.claude.com/docs/en/cli-reference)
- `--include-hook-events` (stream-json) surfaces hook lifecycle events; `--forward-subagent-text` emits subagent text/thinking with `parent_tool_use_id` (nested depth supported v2.1.275+) — [CLI reference](https://code.claude.com/docs/en/cli-reference); [Headless](https://code.claude.com/docs/en/headless)

Permissions
- Since v2.1.302, `claude -p` with no permission mode set starts in Manual (`default`): calls needing approval are denied unless allowed by rule, hook, `canUseTool`, or `--permission-prompt-tool` — [Headless](https://code.claude.com/docs/en/headless); [Permission modes](https://code.claude.com/docs/en/permission-modes)
- `--permission-mode` values: `default`/`manual`, `acceptEdits`, `plan`, `auto`, `dontAsk`, `bypassPermissions` — [CLI reference](https://code.claude.com/docs/en/cli-reference)
- `dontAsk` denies everything that would prompt; actions covered by `--allowedTools`/`permissions.allow` still run — [Headless](https://code.claude.com/docs/en/headless)
- `--permission-prompts none` (v2.1.259+): nobody to ask, so prompts are denied, Claude is told not to retry, and `AskUserQuestion`-style tools are removed; `PermissionRequest` hooks still decide first. `permissions.denyInsteadOfPrompting` is the persistent setting — [Headless](https://code.claude.com/docs/en/headless)
- `--allowedTools` is auto-approve, NOT restriction ("To restrict which tools are available, use `--tools`"). `--disallowedTools` with a bare name removes the tool from context; a scoped rule like `Bash(rm *)` leaves the tool and denies matching calls — [CLI reference](https://code.claude.com/docs/en/cli-reference)
- Auto mode (`--permission-mode auto`): a separate classifier reviews shell/network/other actions; edits in the working directory skip it. In `-p` a block does not stop the run: the action does not run and Claude continues. After 3 consecutive or 20 total blocks it would normally fall back to prompting (not configurable); with no prompt available in `-p` the blocked action simply does not run. Broad allow rules such as `Bash(*)`, `Bash(python*)`, `Agent` are dropped on entering auto mode. Requires Sonnet 4.6+/Opus 4.6+/Haiku 5.5/Fable on the Anthropic API. `CLAUDE_CODE_AUTO_MODE_MODEL` picks the classifier; `claude auto-mode defaults` prints the rule lists; `autoMode.environment`/`autoMode.allow` tune it — [Permission modes](https://code.claude.com/docs/en/permission-modes)
- `bypassPermissions`: deny and ask rules still apply; refuses to start as root; "use only in isolated environments" — [Permission modes](https://code.claude.com/docs/en/permission-modes)

Isolation (`--bare`)
- `--bare` skips auto-discovery of hooks, skills, commands, subagents, installed plugins, MCP servers, auto memory and CLAUDE.md; Claude keeps Bash, Read and Edit. It never reads OAuth credentials or the keychain: auth must come from `ANTHROPIC_API_KEY`, an `apiKeyHelper` in `--settings`, or Bedrock/Vertex/Foundry credentials. Hooks passed via `--settings`, or from a plugin loaded with `--plugin-dir`, DO NOT run under `--bare`. It also suppresses system reminders (skill list not shown) and disables background tasks (v2.1.286+). Sets `CLAUDE_CODE_SIMPLE` — [Headless](https://code.claude.com/docs/en/headless); [CLI reference](https://code.claude.com/docs/en/cli-reference)
- Without `--bare`, `-p` runs the hooks in a project's `.claude/settings.json` and connects `.mcp.json` servers "even in a folder you've never trusted" with no trust dialog — [Headless](https://code.claude.com/docs/en/headless)
- Background work at exit: `-p` waits for background commands, subagents, workflows, Monitor watches, `/loop` wakeups; the 10-minute cap is `CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS`; a subagent's long command can move to background at timeout and the run can exit 0 before it finishes — raise `BASH_DEFAULT_TIMEOUT_MS` — [Headless](https://code.claude.com/docs/en/headless)

Flags checked and absent
- No `--max-tokens`-style per-run token cap flag was seen in the CLI reference grep; the cost/turn caps are `--max-turns` and `--max-budget-usd`. (Grep of the saved CLI reference page, not a full manual read.) — [CLI reference](https://code.claude.com/docs/en/cli-reference)
- `--rewind-files <uuid>` exists but is NOT in `--help`; needs `CLAUDE_CODE_ENABLE_SDK_FILE_CHECKPOINTING=true` — [File checkpointing](https://code.claude.com/docs/en/agent-sdk/file-checkpointing)
- `--remote` is a deprecated alias of `--cloud` — [CLI reference](https://code.claude.com/docs/en/cli-reference)

### Inferences
- A factory that parses only the final JSON can cheaply adopt `--json-schema` (typed node verdicts instead of text parsing) and `--permission-prompts none` plus `--fallback-model` with no architectural change.
- If the factory uses `--bare`, hooks must be loaded another way (they will not run from `--settings` or a plugin under `--bare`); if it authenticates with a subscription login, `--bare` breaks it.
- Because `usage` excludes subagents while `total_cost_usd` includes them, a budget meter should read `total_cost_usd`, and treat it as an estimate with headroom.

### Gaps
- Exact result-JSON field list (`subtype` values such as `error_max_turns`, `terminal_reason`) was not read from the SDK TypeScript/Python reference pages (not opened): https://code.claude.com/docs/en/agent-sdk/typescript
- CLI reference was machine-grepped rather than read in full; flags not in my grep pattern may exist.

## 2. Agent SDK vs shelling out to `claude -p`

### Takeaway
The SDK is "a library that runs the Claude Code binary" and exposes the same loop in Python/TypeScript. The docs frame `claude -p` as the right route for other languages and one-shot scripts; the SDK adds in-process callbacks (permissions, hooks), typed messages, session/checkpoint control. No page opened states a stronger "use SDK when" rule than the comparison table.

### Cited Findings
- Comparison table: SDK = embed Claude Code's agent in your own Python/TypeScript process; CLI = interactive and one-off tasks; Client SDK = write your own tool loop; Managed Agents = Anthropic hosts the agent. "To drive the same agent loop from a language other than Python or TypeScript, run the CLI as a subprocess with `-p` and `--output-format json`" — [SDK overview](https://code.claude.com/docs/en/agent-sdk/overview)
- Listed SDK capabilities: built-in tools, hooks, subagents, MCP, permissions, sessions (resume/fork), skills/commands/memory loaded from `.claude/`, plugins by local path — [SDK overview](https://code.claude.com/docs/en/agent-sdk/overview)
- The headless page itself says `claude -p` "is available as a CLI for scripts and CI/CD" and points to the SDK for "structured outputs, tool approval callbacks, and native message objects" — [Headless](https://code.claude.com/docs/en/headless)
- Permission callback: `canUseTool` in the SDK; with `-p` the equivalent is `--permission-prompt-tool mcp__server__tool` — [Headless](https://code.claude.com/docs/en/headless); [CLI reference](https://code.claude.com/docs/en/cli-reference)
- File checkpointing/rewind: `enable_file_checkpointing=True` / `enableFileCheckpointing`, plus `replay-user-messages`, then `rewind_files(uuid)`. Tracks only Write/Edit/NotebookEdit edits made in the main conversation; Bash-made changes and subagent edits are not undone; directories not restored; same-session only — [File checkpointing](https://code.claude.com/docs/en/agent-sdk/file-checkpointing)
- SDK usage: per-step usage on assistant messages (dedupe by message id), `ResultMessage.total_cost_usd`, `model_usage`; streaming-input mode emits one result per turn with running totals; `max_budget_usd` counts only the call's own spend — [Cost tracking](https://code.claude.com/docs/en/agent-sdk/cost-tracking)
- SDK env: options accept `env` (e.g. `ENABLE_PROMPT_CACHING_1H`) — [Cost tracking](https://code.claude.com/docs/en/agent-sdk/cost-tracking)
- Package/versions mentioned: TypeScript SDK v0.3.239+, Python SDK v0.2.144+ for data-residency pricing; GitHub repos `claude-agent-sdk-typescript` and `claude-agent-sdk-python` hold the changelogs — [SDK overview](https://code.claude.com/docs/en/agent-sdk/overview); [Cost tracking](https://code.claude.com/docs/en/agent-sdk/cost-tracking)
- Terms: unless approved, third parties may not offer claude.ai login or rate limits in SDK-built products; use API keys. Branding: "Claude Code" naming is not permitted for products built on the SDK — [SDK overview](https://code.claude.com/docs/en/agent-sdk/overview)
- Dynamic workflows (JavaScript orchestration scripts that run many subagents) are an in-product alternative: [Workflows](https://code.claude.com/docs/en/workflows) (listed in the earlier catalog; page not opened by me)

### Inferences
- Moving to the SDK is not required to get streaming, structured output, resume or cost data; those are CLI flags. What the SDK adds that `-p` lacks is in-process permission callbacks and typed hook callbacks. `-p` can approximate callbacks through command/`http` hooks and `--permission-prompt-tool`.

### Gaps
- No page opened states an explicit "choose the SDK over the CLI when X" rule. SDK hooks and sessions pages not opened: https://code.claude.com/docs/en/agent-sdk/hooks, https://code.claude.com/docs/en/agent-sdk/sessions, https://code.claude.com/docs/en/agent-sdk/structured-outputs

## 3. Hooks

### Takeaway
The current hook set is 33 events with five handler types. A `Stop` hook that exits 2 (or returns `decision: "block"`) prevents the turn from ending and feeds stderr back to the model, enforced by the harness, with a block cap of eight consecutive blocks (raisable). Docs say hooks are for rules with zero exceptions; CLAUDE.md is advisory.

### Cited Findings
- 33 events: SessionStart, Setup, SessionEnd, UserPromptSubmit, UserPromptExpansion, Stop, StopFailure, PreToolUse, PermissionRequest, PermissionDenied, PostToolUse, PostToolUseFailure, PostToolBatch, SubagentStart, SubagentStop, TaskCreated, TaskCompleted, TeammateIdle, PreCompact, PostCompact, PreModelSwitch, PostModelSwitch, Elicitation, ElicitationResult, InstructionsLoaded, ConfigChange, CwdChanged, DirectoryAdded, FileChanged, WorktreeCreate, WorktreeRemove, Notification, MessageDisplay — [Hooks reference](https://code.claude.com/docs/en/hooks) (first 100k of 293k characters read)
- Common input fields: `session_id`, `prompt_id`, `transcript_path`, `cwd`, `scratchpad_dir`, `permission_mode`, `effort`, `hook_event_name`; subagent contexts add `agent_id`, `agent_type`; tool events add `tool_name`, `tool_input`, `tool_use_id` — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Decision control: exit 0 = success (JSON on stdout applied); exit 2 = blocking error on events that can block, stderr is the reason; other codes = non-blocking unless `onFailure: "block"`. JSON: `continue:false` + `stopReason`, `systemMessage`, top-level `decision`/`reason` (UserPromptSubmit, PostToolUse, Stop, SubagentStop, ConfigChange, PreCompact), `hookSpecificOutput` (PreToolUse `permissionDecision` allow/deny/ask/defer; PermissionRequest `decision.behavior`) — [Hooks reference](https://code.claude.com/docs/en/hooks)
- `Stop`/`SubagentStop`: block with exit 2 or `decision:"block"`+`reason`; `additionalContext` feedback; `last_assistant_message` is provided (preferred over parsing `transcript_path`, which may lag). `onFailure:"block"` has no effect on them — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Anti-loop: "If the hook blocks eight stops in a row with no tool call between them, Claude Code overrides the next block and ends the turn"; raise with `CLAUDE_CODE_STOP_HOOK_BLOCK_CAP` — [Best practices](https://code.claude.com/docs/en/best-practices). The `stop_hook_active` field was not confirmed in the pages I read.
- `PreToolUse` can rewrite input via `updatedInput` (replaces the whole object; permission rules are evaluated against the rewritten input; in auto mode a changed call can be denied) and `defer` is honored only in `-p` — [Hooks reference](https://code.claude.com/docs/en/hooks)
- `PostToolBatch`: fires once per tool batch before the next model request; `decision:"block"` or `continue:false` stops the loop — [Hooks reference](https://code.claude.com/docs/en/hooks)
- `Setup` fires only with `--init-only`, `--init` or `--maintenance`; cannot block — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Handler types: `command` (default 600 s), `http`, `mcp_tool`, `prompt` (model decides, 30 s), `agent` (subagent verifier, experimental, 60 s). All support `if` (permission-rule syntax), `timeout`, `once`. Docs warn prompt/agent hooks "aren't deterministic" and recommend `command`/`http` with `onFailure:"block"` for real enforcement — [Hooks reference](https://code.claude.com/docs/en/hooks); [Best practices](https://code.claude.com/docs/en/best-practices)
- Best-practices rule: "If something has to happen every time, make it a hook, a deny rule, or a managed setting"; "if you ever find yourself at forty of them, most are probably preferences" — [Best practices](https://code.claude.com/docs/en/best-practices)
- Hook scoping: command hooks, status lines and MCP servers run OUTSIDE Claude Code's native sandbox — [Sandboxing](https://code.claude.com/docs/en/sandboxing)
- Under `-p`, `PermissionRequest` hooks still run; if none decides, background-subagent requests are denied — [Hooks reference](https://code.claude.com/docs/en/hooks)
- `/goal <condition>` is a session-scoped prompt-based Stop hook: after every turn a small fast model judges the condition from the transcript (no tool use of its own), verdicts: not met / met / impossible; works with `-p` ("runs the loop to completion in a single invocation"); the condition can be 4,000 characters and may include "or stop after 20 turns"; unavailable if `disableAllHooks` is true; evaluator model set through `ANTHROPIC_DEFAULT_HAIKU_MODEL`; evaluation is deferred while background work runs — [Goal](https://code.claude.com/docs/en/goal)
- Docs say the goal evaluator "doesn't run commands or read files independently" and judges what Claude surfaced in the conversation — [Goal](https://code.claude.com/docs/en/goal)

### Inferences
- A deterministic Stop hook running the node's own acceptance command (tests, linter, artifact-exists check) gives an in-session retry loop of up to eight blocked stops; each retry keeps context and prompt cache, which the factory's external re-launch does not. The hook must live in `--settings`/plugin without `--bare`.
- Hooks run outside the native sandbox; with an outer bubblewrap around the whole CLI they would be inside it.

### Gaps
- Per-event input schemas, the `Stop` input section ("stop-input"), and `stop_hook_active` were in the unread final 193k characters of the hooks page; I read characters 0 to 200,000 via two summary calls and the Stop input table was not surfaced. Re-read https://code.claude.com/docs/en/hooks.md directly.
- Hooks guide page not opened: https://code.claude.com/docs/en/hooks-guide

## 4. Sandboxing and secure deployment

### Takeaway
Claude Code has a native sandbox (bubblewrap on Linux/WSL2, Seatbelt on macOS) with filesystem and proxy-domain allow-lists, but it is off by default, covers only shell commands, and fails open unless `failIfUnavailable` is set. The docs themselves point to `@anthropic-ai/sandbox-runtime` wrapping the whole Claude Code process as the way to cover tools the sandbox does not, which is the factory's current approach.

### Cited Findings
- Scope: OS-enforced boundary around Bash, PowerShell and Monitor commands and their children. Read/Edit/Write file tools, WebFetch, MCP servers, command hooks, status lines and LSP servers run OUTSIDE it — [Sandboxing](https://code.claude.com/docs/en/sandboxing) (first 100k of 111k chars read)
- Enable with `"sandbox": {"enabled": true}` or `/sandbox`. Linux uses bubblewrap + `socat`; a separate network namespace has no direct route out — [Sandboxing](https://code.claude.com/docs/en/sandboxing)
- Defaults: writes to the working directory, a temp dir and added dirs; reads most of the machine including `~/.ssh` and `~/.aws/credentials`; config `sandbox.filesystem.allowWrite/denyRead/allowRead`; protected paths (`.claude/settings*.json`, `.bashrc`, `.git/hooks`) stay write-denied — [Sandboxing](https://code.claude.com/docs/en/sandboxing)
- Network: all traffic through a local proxy that checks hostnames against `sandbox.network.allowedDomains`/`deniedDomains` (wildcards like `*.npmjs.org`); allow-list starts empty; tools ignoring proxy variables (plain ssh, most DB drivers) and non-TCP traffic cannot connect; TLS is not inspected unless experimental `network.tlsTerminate` — [Sandboxing](https://code.claude.com/docs/en/sandboxing)
- Non-allow-listed host: interactive modes prompt, `dontAsk` refuses, `bypassPermissions` allows unless `strictAllowlist` or `allowManagedDomainsOnly` — [Sandboxing](https://code.claude.com/docs/en/sandboxing)
- Fail-open default: if the platform or dependency is missing, commands run unsandboxed unless `sandbox.failIfUnavailable: true` — [Sandboxing](https://code.claude.com/docs/en/sandboxing)
- Escape hatch: a failed command may be retried with `dangerouslyDisableSandbox`; strict mode is `allowUnsandboxedCommands: false` + `failIfUnavailable: true`; `excludedCommands` run unsandboxed — [Sandboxing](https://code.claude.com/docs/en/sandboxing)
- Caveats: `docker` incompatible; in unprivileged containers bubblewrap may fail to mount `/proc` (`enableWeakerNestedSandbox`); `allowNestedUserNamespaces` weakens the boundary — [Sandboxing](https://code.claude.com/docs/en/sandboxing)
- "The `@anthropic-ai/sandbox-runtime` package can wrap the Claude Code process itself, giving you a single boundary for the tools and processes the sandbox doesn't cover" — [Sandboxing](https://code.claude.com/docs/en/sandboxing); source repo https://github.com/anthropics/sandbox-runtime (not opened)
- A `WebFetch` deny rule for a domain does nothing about `curl` to that domain unless the sandbox is on; for security-relevant limits use deny rules AND the sandbox — [Best practices](https://code.claude.com/docs/en/best-practices)
- Auto mode "is a classifier model judging each action rather than a hard rule"; "your 'never' rules belong in deny rules or hooks" — [Best practices](https://code.claude.com/docs/en/best-practices)
- Project `.claude/settings.json` allow rules wait for the trust dialog, deny rules apply immediately; under `-p` there is no trust dialog — [Best practices](https://code.claude.com/docs/en/best-practices); [Headless](https://code.claude.com/docs/en/headless)
- Cloud sessions: Anthropic-managed isolated VMs, network access "Limited" by default and configurable, git credentials kept outside the sandbox behind a proxy, "network secrets" attached to matching requests after they leave the VM — [Cloud sessions](https://code.claude.com/docs/en/claude-code-on-the-web)
- Copilot cloud agent honors repository/organization firewall allow-lists; gh-aw gives agents zero secrets in the sandbox and an API proxy that holds credentials, with a network allow-list ("Agent Workflow Firewall") — [Copilot agent](https://docs.github.com/en/copilot/concepts/agents/coding-agent/about-coding-agent); [gh-aw](https://github.github.com/gh-aw/)

### Inferences
- The factory's outer bubblewrap already covers what the native sandbox excludes (file tools, hooks, MCP). Possible additions: a domain-filtering proxy for egress (outer bubblewrap with `--unshare-net` gives none by itself), and credential-by-proxy (secrets injected outside the sandbox) as the cloud and gh-aw designs do.
- The docs treat the sandbox as one layer; deny rules plus sandbox are the stated pairing.

### Gaps
- "Security limitations" and troubleshooting tail of the sandboxing page (about 11k chars) not read. Anthropic's separate secure-deployment guide (https://platform.claude.com/docs/en/agent-sdk/secure-deployment) and devcontainer docs were not opened.

## 5. Subagents, teams, skills, plugins, memory, context, long unattended runs

### Takeaway
Subagent frontmatter now includes per-agent `model`, `effort`, `maxTurns`, `permissionMode`, `isolation: worktree`, `memory`, `skills` and scoped `hooks`; plugin-shipped agents lose `hooks`, `mcpServers` and `permissionMode` for security. Anthropic's long-run guidance converges on: explicit definition of done, a check the model can run, bounded scope, caps on turns/spend, and human sign-off at the end.

### Cited Findings
- Subagent fields: `tools`, `disallowedTools`, `model` (`sonnet|opus|haiku|fable|inherit|ID`), `permissionMode`, `maxTurns` (on reaching it output is marked partial, resumable), `skills` (preloaded, up to 32), `mcpServers`, `hooks`, `memory` (`user|project|local`), `background`, `omitClaudeMd` (v2.1.271+), `effort`, `isolation: worktree`, `autoCompactWindow` (100k to 1M, v2.1.296+), `experimental.cacheTtl` — [Subagents](https://code.claude.com/docs/en/sub-agents) (first 100k of 116k chars)
- Model resolution: per-invocation alias, then definition `model`, then `CLAUDE_CODE_SUBAGENT_MODEL`, then parent. `CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1` (v2.1.257+) forces one model — [Subagents](https://code.claude.com/docs/en/sub-agents)
- Limits: nesting depth default 3 (`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`), concurrency default 20 (`CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS`, v2.1.217+); `CLAUDE_AGENT_SDK_DISABLE_BUILTIN_AGENTS=1` removes built-in agent types in non-interactive mode — [Subagents](https://code.claude.com/docs/en/sub-agents)
- Plugin subagents ignore `hooks`, `mcpServers`, `permissionMode`; they are namespaced `plugin:agent` — [Subagents](https://code.claude.com/docs/en/sub-agents)
- Subagent permission inheritance: if the parent is in `bypassPermissions`, `acceptEdits` or auto, that mode wins over the subagent's `permissionMode` — [Subagents](https://code.claude.com/docs/en/sub-agents)
- Fork mode is on by default in interactive sessions only per the page; `CLAUDE_CODE_FORK_SUBAGENT=0` disables — [Subagents](https://code.claude.com/docs/en/sub-agents)
- Separate review: "Don't drop the `skip style` part of that prompt. A reviewer that's asked to find problems will always find something" — [Best practices](https://code.claude.com/docs/en/best-practices)
- Fresh session for the build from a written `SPEC.md` "so the build begins with a clean context and a written definition of done" — [Best practices](https://code.claude.com/docs/en/best-practices)
- Unattended checklist, five questions: does it know what done looks like; can it check its own work; what may it touch; what stops it (`--max-turns`, `--max-budget-usd`, spend limit); where does the result go and who signs off — [Best practices](https://code.claude.com/docs/en/best-practices)
- Script example uses `--bare -p ... --allowedTools ... --permission-mode dontAsk --max-turns 20`; "Try it on three files first" — [Best practices](https://code.claude.com/docs/en/best-practices)
- Prompt caching: cache entries for own turns use a 5-minute TTL by default with an API key or on Bedrock/Vertex/Foundry; `ENABLE_PROMPT_CACHING_1H` requests 1 hour (higher write cost); `CLAUDE_CODE_PROMPT_CACHE_TTL` and `CLAUDE_CODE_SUBAGENT_PROMPT_CACHE_TTL` (settings `promptCacheTtl`, `subagentPromptCacheTtl`) control the two buckets separately — [Cost tracking](https://code.claude.com/docs/en/agent-sdk/cost-tracking)
- Auto-compaction triggers before the window fills; `CLAUDE_CODE_AUTO_COMPACT_WINDOW` and `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE` adjust it; hooks `PreCompact`/`PostCompact` exist — [Cloud sessions](https://code.claude.com/docs/en/claude-code-on-the-web); [Hooks reference](https://code.claude.com/docs/en/hooks)
- Skills: `/skill-name` in a `-p` prompt expands before running; a skill's `allowed-tools` frontmatter pre-approves tools; `context: fork` runs a skill in a subagent — [Headless](https://code.claude.com/docs/en/headless); [GitHub Actions](https://code.claude.com/docs/en/github-actions); [File checkpointing](https://code.claude.com/docs/en/agent-sdk/file-checkpointing)
- Agent teams are "experimental and disabled by default" (`CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1`) — [Cloud sessions](https://code.claude.com/docs/en/claude-code-on-the-web); status label also in earlier catalog
- Memory/CLAUDE.md hierarchy, output styles, memory tool, 1M context pages: not opened (see Gaps).

### Inferences
- The factory's per-node model/effort could be pushed down into agent definitions (`--agents` JSON) so the review subagents carry `model`, `effort`, `maxTurns`, `isolation: worktree` themselves; the plugin route cannot carry hooks or permission mode for agents.
- Setting `ENABLE_PROMPT_CACHING_1H` or `--exclude-dynamic-system-prompt-sections` matters most for many short sessions sharing a long prefix, which is the factory's shape.

### Gaps
- Not opened: https://code.claude.com/docs/en/memory, https://code.claude.com/docs/en/skills, https://code.claude.com/docs/en/plugins/overview, https://code.claude.com/docs/en/output-styles, https://code.claude.com/docs/en/agent-teams, https://code.claude.com/docs/en/context-window, https://code.claude.com/docs/en/prompt-caching.

## 6. Observability

### Takeaway
Claude Code exports OpenTelemetry metrics, logs/events and (beta) traces via standard `OTEL_*` variables, and `-p` sessions can be parented under an inbound `TRACEPARENT`. This is a zero-code way to get per-node cost, tokens, tool results, and API errors.

### Cited Findings
- Enable: `CLAUDE_CODE_ENABLE_TELEMETRY=1`, `OTEL_METRICS_EXPORTER`, `OTEL_LOGS_EXPORTER` (`otlp|prometheus|console|none`), `OTEL_EXPORTER_OTLP_PROTOCOL/ENDPOINT/HEADERS`; defaults 60 s metrics, 5 s logs — [Monitoring](https://code.claude.com/docs/en/monitoring-usage) (first 100k of 176k chars)
- Metrics: `claude_code.session.count`, `lines_of_code.count`, `pull_request.count`, `commit.count`, `cost.usage` (USD), `token.usage`, `code_edit_tool.decision`, `active_time.total` — [Monitoring](https://code.claude.com/docs/en/monitoring-usage)
- Events: `user_prompt`, `assistant_response`, `tool_result`, `tool_decision`, `api_request`, `api_error`, `api_refusal`, `api_request_body`/`api_response_body` (need `OTEL_LOG_RAW_API_BODIES`); named but cut off: `system_prompt`, `managed_settings_resolved`, `plugin_loaded`, `mcp_server_connection`, `subagent_completed`, `safety_event` — [Monitoring](https://code.claude.com/docs/en/monitoring-usage)
- Traces (beta): needs `CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1` and `OTEL_TRACES_EXPORTER`; spans `claude_code.interaction`, `llm_request` (model, effort, ttft_ms, token and cache counts, stop_reason), `tool`, `tool.blocked_on_user`, `tool.execution`, subagent spans — [Monitoring](https://code.claude.com/docs/en/monitoring-usage)
- Headless: "Headless and Agent SDK sessions read inbound `TRACEPARENT`/`TRACESTATE` to parent spans under the caller's trace"; detailed beta tracing needs no allow-listing for `-p`; `--debug-file` shows exporter failures — [Monitoring](https://code.claude.com/docs/en/monitoring-usage)
- Privacy defaults: prompts redacted unless `OTEL_LOG_USER_PROMPTS=1`; tool details gated by `OTEL_LOG_TOOL_DETAILS`; raw API bodies include the full conversation — [Monitoring](https://code.claude.com/docs/en/monitoring-usage)
- Analytics dashboard and costs pages exist: https://code.claude.com/docs/en/analytics, https://code.claude.com/docs/en/costs (linked from GitHub Actions page; not opened). Admin/Usage API not opened.

### Inferences
- Setting `TRACEPARENT` per node spawn and exporting OTLP gives one trace per pipeline run with a span per node, without parsing stream events.

### Gaps
- Remaining 76k chars of monitoring page (full event attribute lists) not read; Analytics/Usage/Cost Admin APIs not opened.

## 7. Anthropic-hosted options

### Takeaway
Cloud sessions, cloud scheduled tasks, GitHub Actions, Code Review and Managed Agents each cover pieces of what a local orchestrator does, but none is documented as a multi-node pipeline runner. Managed Agents (beta) is the closest hosted equivalent of a custom harness.

### Cited Findings
- Cloud sessions: run on Anthropic-managed VMs (or self-hosted environments); start with `claude --cloud "task"`; send a follow-up with `claude -p "msg" --cloud <session-id>` (returns `{ok, session_id, url}` with `--output-format json`); `--teleport` pulls a session local; require claude.ai login (not API key, not Bedrock/Vertex); share rate limits with other usage; not available for ZDR/HIPAA/CMEK orgs; GitHub only for clone/PR; environment expires after inactivity — [Cloud sessions](https://code.claude.com/docs/en/claude-code-on-the-web)
- Auto-fix PRs: Claude watches CI failures and review comments and pushes fixes; requires the Claude GitHub App — [Cloud sessions](https://code.claude.com/docs/en/claude-code-on-the-web)
- Cloud scheduled tasks (called routines earlier; research preview per earlier catalog) run on schedule, API call, or GitHub events: https://code.claude.com/docs/en/routines (not opened)
- GitHub Actions (`anthropics/claude-code-action@v1`): inputs `prompt`, `claude_args` (any CLI flag e.g. `--max-turns`, `--model`, `--allowedTools`), `settings`, `plugins`, `plugin_marketplaces`; interactive mode (@claude) vs automation mode (when `prompt` is set); skills can be the prompt; checks write access and rejects bot actors unless `allowed_bots`; OIDC workload-identity federation avoids long-lived keys; commits made with the default `GITHUB_TOKEN` do not trigger CI — [GitHub Actions](https://code.claude.com/docs/en/github-actions)
- Managed Agents (beta, header `managed-agents-2026-04-01`): hosted harness with agent/environment/session/events concepts, cloud sandbox or self-hosted sandbox, SSE event stream, steer/interrupt, built-in prompt caching and compaction, scheduled deployments, not ZDR/HIPAA eligible (except self-hosted); outcomes/multi-agent/memory features not verified — [Managed Agents overview](https://platform.claude.com/docs/en/managed-agents/overview)
- Models named as supported include claude-fable-5-2, claude-mythos-5-2, claude-opus-5-5, claude-sonnet-5-5, claude-haiku-5-5 — [Managed Agents overview](https://platform.claude.com/docs/en/managed-agents/overview)
- Messages API tools (code execution, memory, tool search, programmatic tool calling): not opened.

### Inferences
- A local factory using subscription login cannot use cloud sessions from API-key mode, and cloud sessions cannot run through the factory's own bubblewrap or per-node API key accounting.

### Gaps
- Not opened: https://code.claude.com/docs/en/routines, https://code.claude.com/docs/en/code-review, https://code.claude.com/docs/en/ultrareview, Managed Agents `outcomes`/`dreams`/`scheduled-deployments`/`reference` pages, https://platform.claude.com/docs/en/agents-and-tools/tool-use/overview, `anthropics/claude-code` and `claude-agent-sdk-*` changelogs (feature dates beyond the version numbers quoted above are therefore unknown).

## 8. Anthropic engineering guidance

### Takeaway
The consistent Anthropic message: keep the harness as simple as the model allows, put state in files and git, verify with a separate skeptical evaluator that can run the thing, and grade outcomes not paths.

### Cited Findings
Long-running harness (initializer + coding agent)
- Initializer session writes feature-list JSON (each with `passes: false`), `init.sh`, progress log and initial commit; later sessions do one feature, commit, update progress; "It is unacceptable to remove or edit tests"; JSON chosen because the model is less likely to overwrite it; startup routine reads git log/progress/feature list and smoke-tests the app; end-to-end browser testing needed because the agent marked features done without it — [Effective harnesses for long-running agents](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)
- The two agents differ only in initial user prompt; same system prompt, tools, harness — same page
- Open question stated: single general agent versus specialized testing/QA agents — same page

Planner/generator/evaluator (published 2026-03-24 per fetched page)
- Planner expands 1-4 sentences into a spec focused on product and high-level design, not granular technical detail, "so spec errors don't cascade"; generator builds in sprints; evaluator uses Playwright MCP to test the running app and fails a sprint when any criterion is below threshold — [Harness design for long-running application development](https://www.anthropic.com/engineering/harness-design-long-running-apps)
- Sprint contracts: generator proposes what it will build and how success is verified; evaluator reviews; iterate until agreed — same page
- Evaluator out of the box "found real issues, then talked itself into approving the work"; tuned by reading its logs and editing its prompt over several rounds; few-shot score examples reduce drift — same page
- Context resets (fresh agent + structured handoff) were needed with Sonnet 4.5 ("context anxiety") but dropped with Opus 4.5; "treat each harness component as an assumption about what the model can't do alone" and remove one component at a time; sprint construct removed with Opus 4.6, planner and evaluator kept, evaluator moved to one final pass — same page
- Cost: solo run 20 min/$9 (broken result), full harness 6 h/$200, simplified harness 3 h 50 min/$124.70; QA rounds about $3-4 each — same page
- Agents communicate through files — same page

Context engineering
- Right-altitude prompts, just-in-time retrieval, tool-result clearing ("one of the safest, lightest forms of compaction"), compaction tuned for recall first, structured note-taking (NOTES.md), sub-agents returning 1,000-2,000 token summaries; "do the simplest thing that works" — [Effective context engineering](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)

Multi-agent research system
- Agents use about 4x chat tokens, multi-agent about 15x; token use explained about 80% of performance variance in their BrowseComp analysis; pattern "fits poorly with tasks that need shared context or many dependencies, such as most coding tasks"; save the lead plan to external memory; effort-scaling rules embedded in prompts; resumable checkpoints; rainbow deployments; an LLM judge with a single 0-1 prompt was most consistent; start with about 20 queries — [Multi-agent research system](https://www.anthropic.com/engineering/built-multi-agent-research-system)

Evals
- Deterministic graders first (tests, fail-to-pass, static analysis), LLM rubric for code quality calibrated to humans; grade outcome not path; pass@k vs pass^k (75% per trial gives about 42% pass^3); clean state per trial; read transcripts; a 0% task is suspect before the agent is; reference solution per task; capability vs regression suites; start with 20-50 tasks from real failures — [Demystifying evals for AI agents](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)

Prompting guide for current models (Fable 5.x, Mythos 5.x, Opus 5/5.5, Sonnet 5/5.5, Haiku 5.5, Opus 4.x, Sonnet 4.6)
- Multi-window workflows: different prompt for the first window (set up tests/scripts), tests in structured `tests.json`, `init.sh`, progress notes, git for state, consider a fresh window over compaction because models "are extremely effective at discovering state from the local filesystem" — [Prompting best practices](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices) (section headings and lines 794-1020 grep-read; per-model pages for Sonnet 5.5 and Opus 5.5 listed there but not opened)
- Subagent orchestration: models spawn subagents proactively and can overuse them; supply guidance on when not to; over-engineering and hard-coding-to-pass-tests each have sample mitigation prompts; "Reduce file creation in agentic coding" section exists — same page
- Context awareness: Sonnet 5, 4.6, Haiku 4.5 track remaining context — same page
- Per-model pages exist for Fable 5.2, Opus 5, Opus 4.8 etc. at `.../prompt-engineering/prompting-claude-<model>` — same page

### Inferences
- The factory's separate hidden-scenario writer and review subagents match the evaluator-separation finding; Anthropic says the evaluator needs prompt tuning from its logs, and that each component should be re-tested as models change.
- Anthropic states multi-agent designs suit coding poorly, supporting a pipeline of independent single-agent nodes with file handoff.

### Gaps
- "Building effective agents", "Writing tools for agents", and "Claude Code best practices" (engineering post) not opened; the docs best-practices page was read instead. Per-model prompting pages (Sonnet 5.5) not opened.

## 9. OpenAI

### Takeaway
Only `codex exec` was opened. It has a close analogue of nearly every headless flag, plus `--output-schema` and a `--sandbox` mode default of read-only.

### Cited Findings
- `codex exec "<task>"`: progress to stderr, final message to stdout; `--json` JSONL events (`thread.started`, `turn.started/completed/failed`, `item.*`, `error`); `-o/--output-last-message <file>`; `--output-schema <file>`; `--ephemeral`; `codex exec resume --last|<id>`; `--sandbox read-only|workspace-write|danger-full-access` (default read-only); `--full-auto` removed in favor of `--sandbox workspace-write` or `--approve-for-me`; `--ignore-user-config`, `--ignore-rules`; requires a git repo unless `--skip-git-repo-check`; `CODEX_API_KEY`; required MCP server failing to start fails the run; `openai/codex-action` keeps the key behind a proxy; pattern "run Codex after failed CI, save a patch artifact with read-only permissions, apply in a separate job" — [Codex non-interactive mode](https://learn.chatgpt.com/docs/non-interactive-mode) (redirected from developers.openai.com/codex/noninteractive)

### Inferences
- The patch-artifact-then-apply-in-separate-job pattern is a documented least-privilege split the factory's ship node could mirror.

### Gaps
- Not opened: AGENTS.md pages, Codex cloud, Codex SDK, Agents SDK (handoffs, guardrails, tracing), OpenAI harness-engineering post, OpenAI agent eval guidance.

## 10. GitHub

### Takeaway
gh-aw and the Copilot cloud agent encode the strongest documented least-privilege patterns: read-only agent job, declared "safe outputs" applied by a separate job, threat-detection scan, credential proxy, firewall.

### Cited Findings
- gh-aw: markdown workflows in `.github/workflows/` compiled by `gh aw compile` to hardened, pinned Actions YAML (`*.lock.yml`); agents read-only by default; "Only the writes you declared are applied" by a separate job with its own permissions; `staged: true` previews; threat-detection job scans proposed outputs; secrets kept in an API proxy; untrusted GitHub content integrity-filtered; engines Copilot, Claude Code, Codex, Antigravity, Pi; status not stated, page uses "technical preview" for its deck — [gh-aw](https://github.github.com/gh-aw/)
- Copilot cloud agent: cloud sandbox or Actions-based environment; one branch at a time, one PR per task; rulesets can block it; Actions sessions max 59 minutes; firewall allow-lists honored; hooks, custom agents, agent skills, agents panel with scheduled and event automations — [Copilot agent](https://docs.github.com/en/copilot/concepts/agents/coding-agent/about-coding-agent)

### Inferences
- Declared-writes-applied-by-separate-job maps directly to the factory's "ship cannot change a status" and commit gating: the agent proposes, the orchestrator applies.

### Gaps
- Not opened: gh-aw safe-outputs and threat-detection reference pages, Copilot hooks and custom-agent pages, Copilot code review.

## 11. Google, Cursor, Amazon, Cognition

### Takeaway
Not researched.

### Cited Findings
- None.

### Gaps
- Jules, Gemini CLI headless, ADK, Cursor CLI/Bugbot, Kiro, AgentCore, Devin docs: none opened (tool budget spent on Claude and primary-vendor pages).

## 12. Open standards: Agent Skills, AGENTS.md, MCP

### Takeaway
Agent Skills and MCP specs are current and stable enough to package against; AGENTS.md was not opened.

### Cited Findings
- Agent Skills spec: directory with `SKILL.md`; frontmatter `name` (max 64, lowercase/digits/hyphens, must match directory), `description` (max 1024), optional `license`, `compatibility` (max 500), `metadata`, `allowed-tools` (space-separated, experimental); progressive disclosure (about 100 tokens metadata, under 5000 tokens body recommended, resources on demand); keep `SKILL.md` under 500 lines; validate with `skills-ref validate` — [Agent Skills specification](https://agentskills.io/specification)
- Claude Code skill frontmatter adds fields beyond the open spec (`disable-model-invocation`, `context: fork`, per earlier fetches) — [Subagents](https://code.claude.com/docs/en/sub-agents); [File checkpointing](https://code.claude.com/docs/en/agent-sdk/file-checkpointing)
- MCP: latest specification schema dated 2026-07-28; stateless self-contained requests with per-request capability negotiation; server features resources/prompts/tools; client feature elicitation; optional extensions Tasks (async long-running operations with polling and durable handles), Skills over MCP, MCP Apps — [MCP specification](https://modelcontextprotocol.io/specification/latest)
- Claude Code: `-p` waits for MCP servers from `--mcp-config` up to `MCP_TIMEOUT` (30 s); MCP tasks running on the server are not awaited by `-p` — [Headless](https://code.claude.com/docs/en/headless)

### Inferences
- Skills authored to the open spec need only `name` and `description` to be portable; Claude-specific fields reduce portability.

### Gaps
- AGENTS.md (agents.md), MCP registry status, and governance/foundation status not verified. Claude Code's own AGENTS.md handling is in https://code.claude.com/docs/en/memory (not opened).
