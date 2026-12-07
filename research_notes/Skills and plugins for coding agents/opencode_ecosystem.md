# opencode: extension ecosystem and suitability as a headless pipeline backend (as of 2026-11-15)

Method notes. Primary sources are the official docs at opencode.ai and the GitHub repo/advisories. The docs now exist in two versions: "V1" (https://opencode.ai/v1/docs/...) and "V2" (https://opencode.ai/docs/..., index at https://opencode.ai/docs/llms.txt). Several answers differ between them, so each claim is tagged V1 or V2. Pages were read through a summarising fetch tool, so exact wording is paraphrased unless quoted. Web-search-only claims are labelled "snippet-only". Not opened: github.com/awesome-opencode, individual plugin repos (other than oh-my-openagent), agentskills.io, agents.md, ruler/rulesync, the opencode GitHub Action docs, Terminal-Bench leaderboards, platform.inference.net comparison guide (redirect not followed).

## 1. What opencode is today (status, owner, company, hosted offerings, providers, Claude subscription policy)

### Takeaway
opencode is an MIT-licensed TypeScript terminal/desktop/web coding agent with a client/server architecture, now hosted at github.com/anomalyco/opencode (about 227k stars). It was originally under sst, and the same team sells a model gateway (Zen), a flat subscription (Go) and a Console. It is a different project from the archived Go "opencode-ai/opencode", which continues as Charm's Crush. Since early 2026 it cannot legitimately use Claude Pro/Max subscriptions; Claude models need an API key or a cloud provider. The project is mid-transition from a V1 line (1.x) to a V2 line (2.x) with breaking plugin, API and config changes.

### Cited Findings
- Repo is github.com/anomalyco/opencode, tagline "The open source AI coding agent", MIT, about 227k stars, 30.7k forks, 2.6k open issues, 22.7k commits on `dev` (page showed no rename notice; the fetch did not name a company) — [GitHub repo](https://github.com/anomalyco/opencode)
- README built-in agents: build (full access), plan (read-only), plus a general subagent; README asks unrelated projects using "opencode" in their name to say they are not affiliated — [GitHub repo](https://github.com/anomalyco/opencode)
- Release cadence is high: v2.2.3 to v2.2.5 on 30 Oct, v2.2.6 on 6 Nov, v2.2.7 on 10 Nov, v2.3.0 on 13 Nov (year not shown on the page, read as 2026); a separate "process-daemon" package has its own tags (v0.5.2 on 11 Nov). The page does not label V2 stable or pre-release — [Releases](https://github.com/anomalyco/opencode/releases)
- V1 docs still reference 1.x versions (1.15.13 seen in a QA reference; V2 plugin docs mention "OpenCode 1.18.29" as a V1 release supporting the V1 object form) — [V2 server plugin docs](https://opencode.ai/docs/build/plugins/server/)
- V2 has "three intentional breaking changes": plugins, server API/clients, terminal client config. V1 plugin implementations do not run in V2. V1 config syntax still works. V2 renames many config keys (`agent`->`agents`, `command`->`commands`, `permission` becomes ordered `permissions` array, `bash`->`shell`, `task`->`subagent`, `plugin`->`plugins`). `external_directory` is allowed by default in V2. Server auth env var becomes `OPENCODE_PASSWORD` — [Migrate from V1](https://opencode.ai/docs/migrate-v1/)
- V2 migration guide says "LSP config is accepted and preserved, but V2 doesn't run language servers" (as read by the fetch tool; verify before relying on LSP in V2) — [Migrate from V1](https://opencode.ai/docs/migrate-v1/)
- OpenCode Go: optional subscription, $10/month, Go Plus $40, Go Teams $20/member; access to open and other tested models (Grok, GLM, GPT, Claude Haiku, Gemini, Kimi, MiMo, Qwen, DeepSeek listed); per-model 5-hour/weekly/monthly dollar allowances; optional "Extra Usage" fallback to pay-as-you-go Console balance — [Go docs](https://opencode.ai/docs/console/go/)
- Zen ("OpenCode Models"): a curated set of models tested with opencode, API key from opencode.ai/auth, optional; Go is the cheap subscription — [Providers (V1)](https://opencode.ai/v1/docs/providers/)
- Providers: "75+" via AI SDK and Models.dev incl. Bedrock, Azure OpenAI, DeepSeek, GitHub Copilot, GitLab Duo, Vertex, Groq, Ollama, OpenRouter, Together, xAI, local llama.cpp/LM Studio/Ollama, any OpenAI-compatible endpoint. OpenAI supports "ChatGPT Plus/Pro" browser login — [Providers (V1)](https://opencode.ai/v1/docs/providers/)
- Anthropic provider: API key via `/connect`. Claude Pro/Max is not listed as supported; docs say third-party plugins exist, that Anthropic explicitly prohibits this use, and that opencode stopped bundling them in 1.3.0 — [Providers (V1)](https://opencode.ai/v1/docs/providers/)
- Anthropic primary source: OAuth is "intended exclusively for purchasers of Claude Free, Pro, Max, Ultra, Team, and Enterprise" plans for Claude Code and other native Anthropic apps; developers building products, including with the Agent SDK, "should use API key authentication"; Anthropic "does not permit third-party developers to ... route requests through Free, Pro, Max, or Ultra plan credentials on behalf of their users"; enforcement may be without notice. An end user may sign in to the unmodified Claude Code binary with their own subscription — [Claude Code legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)
- Press account (Feb 2026): Anthropic revised terms to say OAuth tokens from Free/Pro/Max in "any other product, tool, or service" are not allowed; Consumer Terms s3.7 bars automated access except via API key; opencode pushed a commit citing "anthropic legal requests" removing Claude Pro/Max support. The article says it quoted the documents rather than reading them, and says the commit also removed Claude API key support, which conflicts with the current provider docs that show API key via `/connect` — [The Register, 2026-02-20](https://www.theregister.com/2026/02/20/anthropic_clarifies_ban_third_party_claude_access); contradicted in part by [Providers (V1)](https://opencode.ai/v1/docs/providers/)
- Snippet-only timeline: 9 Jan 2026 server-side blocks of third-party use of subscription OAuth tokens (Anthropic engineer statement about "spoofing the Claude Code harness"); 4 Apr 2026 extension to all third-party harnesses starting with OpenClaw, with "extra usage" (pay-as-you-go) as the alternative — web search result summaries ([The Register](https://www.theregister.com/2026/02/20/anthropic_clarifies_ban_third_party_claude_access), [The Next Web](https://thenextweb.com/news/anthropic-openclaw-claude-subscription-ban-cost/)); dates not verified from primary text
- Naming: the older Go "opencode-ai/opencode" repo is read-only (banner says archived 18 Sep 2025, other sources say a move notice was added in July 2025) and continues as Charm's Crush (FSL license); sst/opencode is a separate TypeScript codebase. The dispute narrative is secondary and one-sided in places — snippet-only: [opencode-ai/opencode](https://github.com/opencode-ai/opencode), [HN thread](https://hn.svelte.dev/item/44483251), [Zenn article](https://zenn.dev/tkithrta/articles/13b576270f4d18)
- Console breach: reported 16-17 Oct 2026 incident exposing provider keys saved in Console workspaces for about 1.4% of Console users; local CLI keys in `~/.local/share/opencode/auth.json` reportedly not affected; some users report unauthorized charges (one cites about $1,700). All secondary — snippet-only: [CSA research note](https://labs.cloudsecurityalliance.org/research/csa-research-note-opencode-console-provider-key-breach-20261/), [Daily Security Review](https://dailysecurityreview.com/cyber-security/opencode-console-breach-may-have-exposed-saved-ai-provider-api-keys/)
- Docs list "Harnesses" pages under Console (Claude Code, Codex, Hermes, Pi, Raycast), i.e. the Console gateway can also serve other harnesses; not opened — [llms.txt](https://opencode.ai/docs/llms.txt)

### Inferences
- For a pipeline, the legitimate way to use Claude models in opencode is an API key (or Bedrock/Vertex), which is per-token billing, not the subscription the Claude Code sessions may currently use.
- Treat the V1/V2 split as the main integration risk: docs, plugin API, server API and SDK package names (`@opencode-ai/sdk` vs `@opencode/client`) differ, and the repo at v2.3.0 moves fast.
- Console breach affects hosted key storage; keeping provider keys in environment variables and not using Console storage avoids that exposure.

### Gaps
- The company legal name, funding, and the sst to anomalyco rename date were not found in primary sources. Founder names appear only in secondary sources.
- Whether the 2026 commit really removed Claude API-key support (Register) versus only subscription OAuth (docs) was not resolved.
- Zen pay-as-you-go pricing page not opened.

## 2. Extension points (official docs)

### Takeaway
opencode has a rich extension surface: JS/TS plugins with hooks and custom tools, markdown/JSON agents with per-agent model and permissions, SKILL.md skills that also read `.claude/skills` and `.agents/skills`, markdown commands, MCP (local/remote, OAuth), and layered config with a managed-config tier. The plugin API differs substantially between V1 and V2.

### Cited Findings
- Plugins V1: JS/TS module exporting an async function receiving `{ project, client, $, directory, worktree }` and returning a hooks object; typed with `Plugin` from `@opencode-ai/plugin`. Listed events: `command.executed`, `file.edited`, `file.watcher.updated`, `installation.updated`, `lsp.client.diagnostics`, `lsp.updated`, `message.part.removed/updated`, `message.removed/updated`, `permission.asked`, `permission.replied`, `server.connected`, `session.created/compacted/deleted/diff/error/idle/status/updated`, `todo.updated`, `shell.env`, `tool.execute.before`, `tool.execute.after`, `tui.prompt.append`, `tui.command.execute`, `tui.toast.show`; extra hook keys `event`, `tool` (custom tools, Zod args, plugin tool overrides built-in of same name), `experimental.session.compacting` — [Plugins (V1)](https://opencode.ai/v1/docs/plugins/)
- V1 plugin load order: global config, project config, `~/.config/opencode/plugins/`, `.opencode/plugins/`; all hooks run in sequence. Example: throwing in `tool.execute.before` to block `.env` reads — [Plugins (V1)](https://opencode.ai/v1/docs/plugins/)
- Plugins V2: `Plugin.define({ id, async setup(ctx) })` from `@opencode/plugin`; parts for server, TUI (`@opencode/plugin/tui`), experimental GUI, RPC — [Build a plugin](https://opencode.ai/docs/build/plugins)
- V2 server hooks are domain-scoped via `ctx.<domain>.hook(name, cb)`: session (`fork`, `prompt`, `context`, `compaction`, `generate`, `title`, `model.request`, `http.request/response`, `retry`, experimental `model.resolve` and `ws.*`), `ctx.permission.hook("evaluate")` (can set effect allow/ask/deny but an explicit configured deny is final), `ctx.shell.hook("create.before")` (mutate command/env/cwd/timeout), `ctx.tool.hook("execute.before"/"execute.after")`, `ctx.event.subscribe`, tools via `ctx.tool.transform`. V2 ignores V1 `server()` exports — [V2 server plugins](https://opencode.ai/docs/build/plugins/server/)
- Plugins in config are npm names, directories or `file://`; auto-discovery of `.ts`/`.js` and package dirs under `.opencode/plugins/` (V2: local plugins must be directories); `-` prefix disables, `*` selects all — [Plugins (V2)](https://opencode.ai/docs/plugins/)
- Agents: primary (Build, Plan) vs subagents (General, Explore); markdown file in `~/.config/opencode/agents/` or `.opencode/agents/` (filename = agent name) or `agent` key in JSON; fields `description` (required), `mode` (primary/subagent/all), `model` (`provider/model-id`), `temperature`, `top_p`, `steps` (max agentic iterations), `permission` (edit/bash/webfetch/task with globs, last match wins), `prompt`, `disable`, `hidden`, `color`; `tools` deprecated; unknown keys pass through to provider (example `reasoningEffort`); `permission.task` restricts which subagents can be invoked — [Agents (V1)](https://opencode.ai/v1/docs/agents/)
- Skills: same `SKILL.md` layout; searched in `.opencode/skills`, `.claude/skills`, `.agents/skills` (project, walking up to project root) and `~/.config/opencode/skills`, `~/.claude/skills`, `~/.agents/skills` (global), plus a `skills` config array of dirs or HTTP catalogs. The page does not claim conformance to the Agent Skills spec. `description` required; `name` is display only (ID comes from path); `license`/`compatibility` accepted but not interpreted; `disable-model-invocation: true` or `metadata.opencode/autoinvoke: false` hides a skill; permissions via a `skill` action with allow/ask/deny — [Skills (V2)](https://opencode.ai/docs/skills/)
- Commands: markdown in `~/.config/opencode/commands/` or `.opencode/commands/` or `command` JSON key; frontmatter `description`, `agent`, `model`, `subtask`; placeholders `$ARGUMENTS`, `$1..`, `` !`cmd` ``, `@file` — [Commands (V1)](https://opencode.ai/v1/docs/commands/)
- Rules: `AGENTS.md` found by walking up from cwd; global `~/.config/opencode/AGENTS.md`; falls back to `CLAUDE.md` (project) and `~/.claude/CLAUDE.md` only if the AGENTS.md equivalent is absent; first match wins per category; `instructions` array in config for extra files/globs/URLs. Env vars `OPENCODE_DISABLE_CLAUDE_CODE`, `..._PROMPT`, `..._SKILLS` turn off Claude fallbacks — [Rules (V1)](https://opencode.ai/v1/docs/rules/)
- MCP: `type: local` (command array, environment, cwd) or `type: remote` (url, headers); OAuth with dynamic client registration or preregistered clientId/secret; `opencode mcp auth/list/logout/debug`; tools namespaced `servername_tool`; glob enable/disable globally and per agent; default timeout 30000 ms — [MCP (V1)](https://opencode.ai/v1/docs/mcp-servers/)
- Config layers (V1 docs): remote `.well-known/opencode`, global `~/.config/opencode/opencode.json`, `OPENCODE_CONFIG`, project `opencode.json`, `.opencode` dirs, `OPENCODE_CONFIG_CONTENT`, managed files (`/etc/opencode/`), macOS MDM; merged not replaced. `OPENCODE_CONFIG_DIR` adds a dir for agents/commands/plugins. `formatter` and `lsp` are off unless configured; `snapshot` on by default; `small_model` for titles — [Config (V1)](https://opencode.ai/v1/docs/config/)
- Permissions V1: allow/ask/deny per action (`edit`, `bash`, `read`, `webfetch`, `task`, `skill`, ...), glob patterns on tool input with last-match-wins, bash rules match parsed commands (`git *`, `rm *`), defaults mostly `allow` except `doom_loop` and `external_directory` (`ask`) and `.env` reads; per-agent overrides; `--auto` approves everything not explicitly denied — [Permissions (V1)](https://opencode.ai/v1/docs/permissions/)
- V2 adds "policies": allow/deny statements on named actions/resources (providers, tools, MCP servers, skills, plugins, web search), never prompt, can only narrow permissions, can be delivered by Console or managed config; do not sandbox plugin code — [Policies](https://opencode.ai/docs/policies/)
- Formatters have their own docs page and LSP has config (V1); V2 index has Formatters but no LSP page — [llms.txt](https://opencode.ai/docs/llms.txt)

### Inferences
- A plugin hook on `tool.execute.before` (V1) or `ctx.tool.hook("execute.before")` / `ctx.permission.hook("evaluate")` (V2) is the natural place to enforce pipeline-specific tool policy, path restriction and audit logging.
- Skills with only `name` and `description` frontmatter in `.claude/skills` or `.agents/skills` load unmodified.

### Gaps
- Built-in LSP server list and diagnostics feed were not verified (V1 page not opened; V2 says LSP is not run).
- Whether V2 keeps V1 skill and agent frontmatter keys (e.g. `steps`, `mode`) under the renamed `agents` config was not verified.
- Full V2 event name list lives in https://opencode.ai/docs/api/ (not opened).

## 3. Headless / programmatic use and the pipeline's `claude -p` controls

### Takeaway
`opencode run` plus `opencode serve` and the SDK cover model, agent, session continue/fork, NDJSON event output, tool/permission policy and (in the V1 SDK v2 client) JSON-schema structured output. No documented per-session dollar cap, no documented "no persistence" flag, and a documented `--auto` permission switch that conflicts with a claim that `run` auto-approves. Effort is a model "variant" or provider passthrough option.

### Cited Findings
- `opencode run` flags (V1): `--command`, `--continue/-c`, `--session/-s`, `--fork`, `--model/-m provider/model`, `--agent`, `--file/-f`, `--format default|json` (raw events), `--title`, `--attach <url>`, `--password/-p`, `--username/-u`, `--dir`, `--port`, `--variant` (provider-specific variant such as reasoning effort), `--thinking`, `--auto` — [CLI (V1)](https://opencode.ai/v1/docs/cli/)
- `opencode run` (V2 commands page): `--standalone` (private server, recommended in CI), `--model`, `--continue`, `--session`, `--format json` (newline-delimited JSON), `--file`, `--agent`, `--auto`, `--archived`. `--variant`, exit codes and non-interactive permission behavior "not documented" there — [CLI commands (V2)](https://opencode.ai/docs/cli/commands/)
- `opencode serve` flags: `--port`, `--hostname`, `--mdns`, `--cors`; `opencode acp` runs an Agent Client Protocol server over stdio (`--cwd` in V1) — [CLI (V1)](https://opencode.ai/v1/docs/cli/), [CLI commands (V2)](https://opencode.ai/docs/cli/commands/)
- Snippet-only conflict: one search result summary said `run` auto-approves permissions by default; the official docs describe `--auto` as the opt-in (and note explicit deny still applies) — [Permissions (V1)](https://opencode.ai/v1/docs/permissions/). Behavior of `run` without `--auto` when a rule says `ask` is not documented.
- Isolation env vars (V1): `OPENCODE_CONFIG`, `OPENCODE_CONFIG_DIR`, `OPENCODE_CONFIG_CONTENT` (inline JSON), `OPENCODE_PERMISSION` (inline permissions JSON), `OPENCODE_DISABLE_PROJECT_CONFIG`, `OPENCODE_PURE` (no external plugins), `OPENCODE_DISABLE_DEFAULT_PLUGINS`, `OPENCODE_DISABLE_EXTERNAL_SKILLS` (skip `.claude` and `.agents`), `OPENCODE_DISABLE_CLAUDE_CODE*`, `OPENCODE_DISABLE_AUTOUPDATE`, `OPENCODE_DISABLE_AUTOCOMPACT`, `OPENCODE_DISABLE_LSP_DOWNLOAD`, `OPENCODE_DB` (can be `:memory:`), `OPENCODE_EXPERIMENTAL_OUTPUT_TOKEN_MAX`, `OPENCODE_EXPERIMENTAL_BASH_DEFAULT_TIMEOUT_MS` — [CLI (V1)](https://opencode.ai/v1/docs/cli/)
- Server HTTP API (V1): `POST /session`, `POST /session/:id/message` (body `{messageID?, model?, agent?, noReply?, system?, tools?, parts}`, waits), `POST /session/:id/prompt_async` (204), `POST /session/:id/abort`, `POST /session/:id/permissions/:permissionID` (`{response, remember?}`), SSE at `GET /event`; basic auth via `OPENCODE_SERVER_PASSWORD` — [Server (V1)](https://opencode.ai/v1/docs/server/)
- SDK (V1): TypeScript only (`@opencode-ai/sdk`), `createOpencodeClient({baseUrl})`, `session.create/prompt`, `event.subscribe()`. Structured output: `format: { type: "json_schema", schema, retryCount }` (default 2), only on the client from `@opencode-ai/sdk/v2`; result in `result.data.info.structured`, failure as `StructuredOutputError` — [SDK (V1)](https://opencode.ai/v1/docs/sdk/)
- V2 SDK is `@opencode/client` with generated API reference; structured output "not covered" in the V2 migration guide — [Migrate from V1](https://opencode.ai/docs/migrate-v1/)
- Cost/tokens: `opencode stats --cost`, `--json`, `--models`, `--project` exist (V2 commands page); per-message cost/token fields in the HTTP API were not described on the server page. Not documented as a stop condition — [CLI commands (V2)](https://opencode.ai/docs/cli/commands/), [Server (V1)](https://opencode.ai/v1/docs/server/)
- Budgets: only workspace-level "Budgets" pages in the Console (Zen/Go side); no per-run `--max-budget` equivalent documented — [llms.txt](https://opencode.ai/docs/llms.txt)
- Step limit per agent: `steps` (maximum iterations before forced text-only reply) — [Agents (V1)](https://opencode.ai/v1/docs/agents/)
- `session export` (JSON, `--sanitize`), `session list --format json`, `session delete` — [CLI commands (V2)](https://opencode.ai/docs/cli/commands/)
- GitHub integration (`opencode github`, GitHub Action) exists per search results but was not documented on the pages opened — not documented here.
- Third-party Rust crate "harnesscli" wraps `opencode run` (indicates a stable-enough CLI contract to script) — snippet-only: [docs.rs](https://docs.rs/harnesscli/0.1.6/src/harness/agents/opencode.rs.html)

### Inferences
Control mapping for the pipeline (see section 7 table). Practical shape: launch a private `opencode serve` per node (or `run --standalone`), set config through `OPENCODE_CONFIG_CONTENT`/`OPENCODE_CONFIG_DIR`, post a prompt with `format.json_schema` via the SDK, read `info.structured`, and read cost from the assistant message info or `stats` (field names must be confirmed against the generated API schema, which was not read).

### Gaps
- No documented per-session dollar cap, no documented "do not persist session" flag (only `OPENCODE_DB=:memory:` and `--archived` as workarounds).
- `opencode run` has no documented `--json-schema`; structured output is documented only for the SDK.
- Exit codes and behavior when an `ask` permission arises without `--auto` are not documented.
- Tool allow-list as a CLI flag: not documented; tools are controlled by `permission`/`tools` config and agents.
- Whether the V2 server API still accepts the V1 message body shape was not verified.

## 4. Sandboxing and security advisories

### Takeaway
opencode ships no OS-level sandbox (none documented); permissions are in-process policy. Community wrappers use bubblewrap, and a Daytona plugin and containers exist. GitHub shows three advisories, two of them January 2026 local-server issues and one September 2026 npm-install issue.

### Cited Findings
- Advisories at github.com/anomalyco/opencode: GHSA-632h-h47v-g4x4 "Cross-site OpenCode server upgrade request can install arbitrary packages for npm-based installations" (High, 24 Sep 2026); GHSA-c83v-7274-4vgp "Malicious website can execute commands on the local system through XSS in the OpenCode web UI" (Critical, 12 Jan 2026); GHSA-vxw4-wv6m-9hhh "Unauthenticated HTTP Server Allows Arbitrary Command Execution" (High, 12 Jan 2026); no CVE ids shown — [Security advisories](https://github.com/anomalyco/opencode/security/advisories)
- A third-party roundup says "three advisories, including two RCE issues (CVSS 8.8 and 9.4)" and that Claude Code has 36 advisories (not a safety ranking) — [NeuralTrust, 2026-11-09](https://neuraltrust.ai/blog/opencode-vs-claude-code-benchmark)
- Server auth is optional basic auth (`OPENCODE_SERVER_PASSWORD`) — [Server (V1)](https://opencode.ai/v1/docs/server/)
- Docs say policies "do not sandbox plugin code" — [Policies](https://opencode.ai/docs/policies/)
- Community bubblewrap wrappers (snippet-only): dontdrinkandroot/opencode-bubblewrap (ACP, JetBrains), yuis-ice/opencode-bwrap, ribomo/opencode-sandbox, fityannugroho/opencodebox (README warns of TIOCSTI escape on some kernels), and an npm "opencode-sandbox" plugin wrapping agent commands with bwrap/sandbox-exec; Ubuntu 24.04+ AppArmor may block bwrap — [search results page set](https://github.com/dontdrinkandroot/opencode-bubblewrap), [Guillaume A. blog](https://blog.guillaumea.fr/post/sandboxing-opencode-ai-agents-bubblewrap-srt/)
- Ecosystem page lists `opencode-daytona` (sessions in isolated Daytona sandboxes) — [Ecosystem (V1)](https://opencode.ai/v1/docs/ecosystem/)

### Inferences
- The pipeline's existing bubblewrap wrapper can launch the opencode binary (single static-ish Bun binary, home and data dirs under XDG paths) with the same bind mounts; network must allow the provider endpoints and, if used, remote MCP/OAuth.
- If using `serve`, bind to loopback with a password per session and ideally a unix-socket-like isolation (net namespace) because of the January advisories; keep it patched.

### Gaps
- Advisory fix versions and affected version ranges were not captured. CVE ids not shown.
- Internal details of the community wrappers were not read.

## 5. Ecosystem: plugins, distributions, agent packs

### Takeaway
The largest distribution is code-yeongyu's oh-my-opencode, now oh-my-openagent (about 70k stars, SUL-1.0 licence, now built on a fork of the "pi" project with an "OpenCode edition"). The official ecosystem page lists ~30 plugins and several client projects. Many plugins are small and unvetted; subscription-auth plugins carry ToS risk.

### Cited Findings
- oh-my-openagent (formerly oh-my-opencode, npm `oh-my-opencode`): about 70.9k stars, 5.8k forks, 31k commits, license badge SUL-1.0, 1.9k open issues; features "ultrawork"/`ulw`, parallel multi-agent "mass ulw", markdown memory ("Kibitzer"), skills, sign-in for Claude/ChatGPT/Kimi/GLM subscriptions; warns it "spends tokens"; has an "OpenCode edition" and `omo setup` migration; README at fetch time did not mention the rename or any Anthropic ToS warning — [GitHub](https://github.com/code-yeongyu/oh-my-openagent). Older star counts for comparison: 30k (Feb 2026), 42.8k, 66k, 69.8k (Oct 2026) — snippet-only: [Star History](https://www.star-history.com/code-yeongyu/oh-my-openagent)
- Third-party docs say oh-my-opencode has a Claude Code compatibility layer loading `~/.claude/agents`, Claude `settings.json` hooks, skills and commands, toggleable per feature — snippet-only: [lzw.me mirror](https://lzw.me/docs/opencodedocs/code-yeongyu/oh-my-opencode/appendix/claude-code-compatibility)
- oh-my-opencode-slim (alvinunreal): lighter fork, reported 4k+ stars — snippet-only: [ossinsight](https://ossinsight.io/analyze/alvinunreal/oh-my-opencode-slim)
- Official ecosystem list entries (descriptions from the page; stars/dates not captured): opencode-daytona; opencode-dynamic-context-pruning (Tarquinen); opencode-vibeguard (secret/PII placeholders); opencode-notifier; opencode-supermemory; opencode-pty; opencode-shell-strategy (avoid TTY hangs); opencode-scheduler; opencode-conductor; micode; octto; @plannotator/opencode; @openspoon/subtask2; opencode-sentry-monitor; opencode-goal-plugin; auth plugins opencode-openai-codex-auth (ChatGPT Plus/Pro), opencode-gemini-auth, opencode-antigravity-auth; clients kimaki (Discord), opencode.nvim, portal, OpenChamber, OpenWork, ocx, CodeNomad; agents Agentic, opencode-agents — [Ecosystem (V1)](https://opencode.ai/v1/docs/ecosystem/)
- Community awesome list: awesome-opencode/awesome-opencode (CC0); forks differ — snippet-only: [search result](https://www.sourcepulse.org/projects/19686687)
- Superpowers support for opencode exists via a plugin that uses an experimental system-prompt transform hook; separate packages `opencode-agent-skills` (joshuadavidthomas) and `waybarrios/opencode-power-pack` (11 Claude Code skills) and `affaan-m/everything-claude-code` have opencode platform pages — snippet-only: [mintlify superpowers](https://www.mintlify.com/obra/superpowers/development/plugin-system), [socket.dev opencode-agent-skills](https://socket.dev/npm/package/opencode-agent-skills), [brightcoding](https://blog.brightcoding.dev/2026/09/18/waybarriosopencode-power-pack-11-claude-code-skills-for-opencode), [mintlify ECC](https://www.mintlify.com/affaan-m/everything-claude-code/platforms/opencode)

### Inferences
- Subscription-auth plugins (Codex/Gemini/Antigravity, and any Claude one) rely on the vendor tolerating use; OpenAI has publicly endorsed Codex subscriptions in third-party harnesses (per The Register), Anthropic has not. Do not use subscription plugins in an unattended pipeline for Claude.
- oh-my-openagent's "ultrawork" style defaults are aggressive on tokens by its own description; unsuitable as-is for a capped-cost pipeline. Its licence (SUL-1.0) should be read before use.

### Gaps
- Stars, last-commit dates and licences of individual plugins were not retrieved. Whether oh-my-opencode was formally renamed (the repo path is oh-my-openagent, README silent) is inferred from search results.
- Controversy beyond ToS/token use not investigated.

## 6. Compatibility with Claude Code assets

### Takeaway
SKILL.md files, AGENTS.md and CLAUDE.md work natively; subagents, slash commands and hooks do not map one-to-one and need translation or a compat plugin.

### Cited Findings
- Skills: opencode scans `.claude/skills` and `.agents/skills` and `~/.claude/skills`; `name`/`description` frontmatter work; Claude-specific fields (e.g. `allowed-tools`) not mentioned/interpreted; `license`, `compatibility` ignored — [Skills (V2)](https://opencode.ai/docs/skills/)
- CLAUDE.md and `~/.claude/CLAUDE.md` used as fallbacks when AGENTS.md absent — [Rules (V1)](https://opencode.ai/v1/docs/rules/)
- Agents: opencode reads `.opencode/agents/*.md`; frontmatter differs from Claude Code (`mode`, `permission`, provider `model` format `provider/model-id`, `steps`, no `tools:` allow-list (deprecated), no `skills:`). Official docs do not state `.claude/agents` is read — not documented in [Agents (V1)](https://opencode.ai/v1/docs/agents/)
- Commands: `.opencode/commands/*.md` with `$ARGUMENTS`, `$1`, `` !`cmd` ``, `@file` — close to Claude Code commands but different directory; `.claude/commands` reading not documented — [Commands (V1)](https://opencode.ai/v1/docs/commands/)
- Hooks: no Claude Code `settings.json` hook compatibility documented; opencode's equivalent is plugin hooks (`tool.execute.before/after`, `permission.asked`, `session.idle`, V2 `ctx.permission.hook`) written in JS/TS — [Plugins (V1)](https://opencode.ai/v1/docs/plugins/), [V2 server plugins](https://opencode.ai/docs/build/plugins/server/)
- Claude Code plugins (`.claude-plugin/plugin.json`) are not opencode plugins; third-party compat exists via oh-my-opencode and opencode-agent-skills (reads `~/.claude/plugins/cache`) — snippet-only: [socket.dev](https://socket.dev/npm/package/opencode-agent-skills)
- Standards/converters (ruler, rulesync, `npx skills add`, agentskills.io, agents.md) were not opened — not verified.

### Inferences
- For the factory's three skills (tdd, verify, untrusted-sources): place them where both tools read (`.agents/skills` or `.claude/skills`); keep frontmatter to `name` and `description`. Tool-name references inside skill text (Claude's `Bash`, `Edit`, `Task`) differ from opencode tool names (`bash`, `edit`, `task`; lower case) and may need neutral wording.
- For the two review subagents (bug-hunter, spec-checker): translate frontmatter to opencode's (`mode: subagent`, `model: provider/id`, `permission` map replacing `tools:` list). This is a small script, not a standard converter.

### Gaps
- No primary evidence on `.claude/agents`, `.claude/commands`, or hook import in core opencode.
- Exact tool-name set for opencode built-ins (V1 Tools page) not opened.

## 7. Quality evidence and long-run reliability; comparison with `claude -p`; orchestrator changes

### Takeaway
There is no credible, current same-model benchmark of opencode vs Claude Code. The only same-model pair is old (Terminal-Bench 2.0, Opus 4.5: 52.1% vs 51.7%) and statistically unclear. Reliability evidence for unattended runs is anecdotal.

### Cited Findings
- Only same-model pair found: Terminal-Bench 2.0, Opus 4.5, Claude Code 52.1% (±2.5) vs OpenCode 51.7% (no interval); Terminal-Bench 4.0 current leaderboard (66 tasks via Harbor) lists Claude Code at top (Opus 5.5 64.8%, Sonnet 5.5 61.8%) and does not list OpenCode — [NeuralTrust, 2026-11-09](https://neuraltrust.ai/blog/opencode-vs-claude-code-benchmark) (a secondary review that ran no tests itself)
- Artificial Analysis comparison page pairs different models (snippet: Claude Code on Opus 5 vs OpenCode on another model; 63% vs 40%), so not a harness comparison — snippet-only: [Artificial Analysis](https://artificialanalysis.ai/agents/coding-agents/comparisons/claude-code-vs-opencode)
- Harness effect with fixed model: Claude Code beat the reference Terminus 2 harness by 2.7 to 4.3 points on Terminal-Bench 2.1 — snippet-only, not opened: [qepo17 note](https://qepo17.pages.dev/til/2026-04-02-terminal-bench-harness-gap)
- Informal 38-task TypeScript monorepo test: Claude Code 82% vs opencode 74%; other blogs claim the opposite on debugging — snippet-only, small samples: [fast.inference.net guide](https://fast.inference.net/guides/opencode-vs-claude-code), [dev.to](https://dev.to/akaranjkar08/opencode-160k-stars-model-agnostic-and-it-beat-claude-code-on-debugging-e20)
- Known unattended-run hazards in docs: default `external_directory` ask in V1 (allowed in V2); `ask` permissions block without a client unless `--auto`; MCP cold boot per run (mitigated by `serve` + `run --attach`) — [Permissions (V1)](https://opencode.ai/v1/docs/permissions/), [Migrate from V1](https://opencode.ai/docs/migrate-v1/)

### Comparison table (control used by the factory vs `claude -p` vs opencode)

| Control | `claude -p` | opencode |
|---|---|---|
| One-shot headless | `claude -p` | `opencode run "<msg>"` ([CLI](https://opencode.ai/v1/docs/cli/)); or `serve` + SDK |
| Tool allow-list | allowed/disallowed tools flags | No flag. Config `permission` (allow/ask/deny, globs; per agent) and `OPENCODE_PERMISSION`; V2 `policies` |
| Model | `--model` | `--model provider/model`; per-agent `model` |
| Effort / reasoning | effort setting | `--variant` (V1 CLI; not in V2 commands page) or agent passthrough option such as `reasoningEffort`; naming differs by provider |
| JSON-schema final result | `--json-schema` | SDK only: `format: {type:"json_schema", schema, retryCount}` on `@opencode-ai/sdk/v2` client, result in `info.structured`; no documented CLI flag; V2 SDK not verified |
| Streaming/JSON events | stream-json output | `--format json` NDJSON, or SSE `/event` |
| Per-session dollar cap | `--max-budget-usd` | Not documented (only Console workspace budgets; `steps` limits iterations; token cap env `OPENCODE_EXPERIMENTAL_OUTPUT_TOKEN_MAX` per response) |
| Cost reporting | cost in result event | `opencode stats --cost --json`; per-message cost fields not confirmed in docs |
| No session persistence | no-session-persistence flag | Not documented; workarounds `OPENCODE_DB=:memory:`, `--archived`, `session delete` |
| Plugin/skill dir | `--plugin-dir` | `OPENCODE_CONFIG_DIR` (agents/commands/plugins) + `.agents/skills` or `skills` config array |
| Isolation from user config | settings-source flags / env | `OPENCODE_DISABLE_PROJECT_CONFIG`, `OPENCODE_PURE`, `OPENCODE_DISABLE_CLAUDE_CODE*`, `OPENCODE_DISABLE_EXTERNAL_SKILLS`, `OPENCODE_CONFIG_CONTENT`, own XDG home |
| Permission non-interactive | permission modes | `--auto` (explicit deny still wins); behavior without it not documented |
| Subagents | `--agents` / agent files | `.opencode/agents/*.md`, `permission.task` to restrict |
| Sandbox | none built-in beyond own sandbox setting; factory uses bwrap | none documented; same bwrap works; community wrappers |
| Claude subscription | yes (official) | No; API key/Bedrock/Vertex only (ToS) |
| Other vendors' models | no | yes, 75+ providers |

### What would have to change in the orchestrator (inferences)
1. Add a backend abstraction (launch, stream, result, cost, abort) so Claude and opencode implement the same interface; keep node contracts identical.
2. Structured results: drive opencode through `serve` + TypeScript/HTTP (a small Node helper, or raw HTTP from Python) to use `json_schema`; or fall back to "final message must be fenced JSON" validated by the orchestrator with a retry loop. Confirm schema-enforcement behavior in V2.
3. Cost cap: enforce in the orchestrator by tailing `/event` or message info for token/cost, aborting through `POST /session/:id/abort`; combine with `steps` and a wall-clock timeout. Provider-side spend limits on a dedicated API key are the hard backstop.
4. Tool restriction: generate per-node config (`OPENCODE_CONFIG_CONTENT`) with a deny-all-then-allow `permission` block and `--auto` (or pre-answered permissions via API); add a plugin enforcing path rules in `tool.execute.before`.
5. Assets: relocate skills to a shared dir (`.agents/skills`); translate the two subagents to opencode frontmatter; reword tool names; reproduce any Claude Code hooks as a plugin (JS/TS).
6. Isolation: set a private XDG home/`OPENCODE_DB`, disable project config, external skills, Claude fallbacks, autoupdate, LSP downloads and plugin loading; allow network only to chosen providers; handle model-gateway keys via environment, not Console.
7. Effort mapping: per-provider table from the pipeline's effort levels to `--variant` or provider options.
8. Pin the opencode version and test against it; V1/V2 differences are breaking.
9. Treat as untrusted-input hazard: keep the local server on loopback with a password and a net namespace.
10. Use cases where opencode adds value: independent reviewer on a non-Anthropic model (agent `model` override) with read-only permissions.

### Gaps
- No first-hand test was run; every behavior above is documentation-based. A one-hour spike should verify: structured output in the installed version, cost fields, `--auto` semantics, V2 SDK shape.
- No data on long unattended-run failure rates for opencode specifically.
