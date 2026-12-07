# opencode 2.0.x fact-check and deepening (as of 2026-11-15)

Evidence labels: **[FH]** first-hand (installed binary, help output only); **[P]** primary page opened (WebFetch returns a summarised page, so wording is paraphrased unless in quotes); **[P-spec]** primary machine-readable file downloaded and parsed (https://opencode.ai/docs/openapi.json); **[S]** secondary; **[SN]** search snippet only. "not documented" means absent from the help output / pages opened, not proven absent.

Method limits: only `--version` and `--help` were run against ~/.opencode/bin/opencode (cwd /tmp, stdin from /dev/null, 20 s timeout, nothing hung). I did NOT run `auth login --help`, no session, no serve/web/acp/TUI, no upgrade, no credentials/service.json read. GitHub's unauthenticated API was rate-limited, so per-repo star counts come from repo pages (no last-commit dates shown by the fetch tool). The Anthropic help-center article could not be opened (404 on a guessed URL).

---

## 1. First-hand facts from the installed binary (help output only)

### Takeaway
2.0.18 is a V2-line binary: its own help calls `serve` "Start the v2 API and web server". It is well behind the current release line (GitHub releases page shows v2.2.1 to v2.3.0 between 29 Oct and 13 Nov; no 2.0.x row on page 1 [P]). The CLI surface differs markedly from the V1 CLI docs: no `--variant`, `--attach`, `--dir`, `--port`, `--password`, no `models` flags beyond server selection, new `service`, `api`, `mini`, `pair`, `reload` commands. Several flags that the V2 docs list (`--archived`) are NOT in 2.0.18's `run --help`, so docs are ahead of the binary.

### (a) Verbatim inventory [FH]

`opencode --version` -> `opencode v2.0.18`

Top-level usage: `opencode <subcommand> [flags] [<directory>]` (argument `directory`: "Directory to start OpenCode in (optional)").

Top-level flags (the same set is on `run`/`mini` where marked below):
```
--standalone            Run with a private server instead of the background service
--server string         Connect to a server URL instead of the background service
--auto                  Auto-approve permissions that are not explicitly denied
--continue, -c          Continue the last session
--session, -s string    Session ID to continue
--prompt string         Prompt to use
```
Global flags (every command):
```
--help, -h
--version, -v
--wizard                Start wizard mode for a command
--completions <bash|zsh|fish|sh>   Print shell completion script
--log-level <all|trace|debug|info|warn|warning|error|fatal|none>   Sets the minimum log level
--print-logs            Print logs to stderr (server logs require --standalone)
```
Subcommands: `upgrade|update`, `uninstall`, `acp`, `api`, `debug`, `auth`, `mcp`, `plugin`, `models`, `stats`, `mini`, `run`, `session`, `service`, `reload`, `pair`, `serve`.

**`opencode run [flags] [<message...>]`** ("Run OpenCode with a message") verbatim flags:
```
--standalone            Run with a private server instead of the background service
--server string         Connect to a server URL instead of the background service
--continue, -c          Continue the last session
--session, -s string    Session ID to continue
--fork                  Fork the session before continuing
--model, -m string      Model to use in the format provider/model#variant
--agent string          Agent to use
--format choice         Output format (choices: default, json)
--file, -f string       File to attach to the message
--title string          Session title
--thinking              Show thinking blocks
--auto                  Auto-approve permissions that are not explicitly denied
```
**`opencode serve [flags]`** ("Start the v2 API and web server") verbatim flags:
```
--hostname string
--port integer
--cors string           Additional allowed CORS origin (repeat for multiple origins)
--service
--stdio
```
(`--hostname`, `--port`, `--service`, `--stdio` carry no help text. No password/auth flag, no `--mdns`.)

Other commands [FH]:
- `acp`: no flags besides global. `mini` ("minimal interactive interface"): `--standalone --server --continue --session --fork --replay (--no-replay) --replay-limit integer (default 200) --model/-m provider/model --agent --prompt`.
- `api [flags] <operation | method path...>` ("Make a request to the running server"): `--standalone --server --data/-d --header/-H name:value --param key=value`; argument is an OpenAPI operation ID or `METHOD path`. This lets the CLI call any endpoint (e.g. `session.prompt`).
- `debug`: subcommands `agents` (List all agents), `config` (List configuration sources), `paths [db|home|data|config|cache|state|tmp|bin|log|repos]`.
- `auth`: `list` (`--format default|json`), `login`, `logout`, `switch [target] [credential]`. (login help not run by design.)
- `mcp`: `list`, `add <name> [<command...>]` (`--url --header key=value --env key=value --global`), `auth`, `logout`.
- `plugin`: `list`, `add <package>` ("Install a plugin and add it to the global configuration"; npm or Git specifier), `check`, `update`, `remove` ("from global configuration").
- `models`: only `--standalone --server`. No provider filter, no `--refresh`, no `--verbose`.
- `stats`: `--standalone --server --days int ("0 means today") --year int --all --project string ("." = current) --models --tools --cost --full --limit int --json`.
- `session`: `list` (`-n/--max-count` default 100, `--format table|json`), `delete <sessionID>` ("and its child sessions"), `export [session]` (`--sanitize` "Redact sensitive transcript and file data"), `import <file|URL>` (`--directory`).
- `service`: `start|restart|status|stop|get|set|unset`; `set <key> <value> [<env-value>]` "Service setting or env" (a way to set environment variables for the background server).
- `reload` ("Reload configuration"; `--standalone --server`), `pair [--url]` (one-time links to connect browser/app), `upgrade [target] [--method/-m curl|npm|pnpm|bun|yarn|vp|brew]`, `uninstall`.
- Architecture hint [FH]: by default commands talk to a **background service** (shared server); `--standalone` gives a private server. For a pipeline node this matters: omitting `--standalone` shares state/config with a long-lived daemon.

### Control-by-control map for 2.0.18 (help output only) [FH]

| Control the pipeline uses | In 2.0.18 help? | Notes |
|---|---|---|
| Choose model | Yes: `run --model/-m provider/model#variant` | |
| Choose agent | Yes: `run --agent`; `debug agents` lists them | |
| Reasoning effort / variant | Yes, folded into the model string: `provider/model#variant` | No `--variant` flag. Valid variant names per model: not documented in help (docs example `anthropic/claude-sonnet-5-5#high`, [P]) |
| Machine-readable output | Yes: `run --format json` | Event schema not in help; `stats --json`, `session list --format json`, `auth list --format json`, `session export` (JSON) also exist |
| JSON-schema-constrained final answer | Not in help | Not on `run`. See section 6: not in V2 OpenAPI either |
| Cost / budget cap | Not in help | Only reporting (`stats --cost`) |
| Step/turn limit | Not in help (CLI) | Agent config `steps` exists in docs [P] |
| Non-interactive permission handling | `--auto`: "Auto-approve permissions that are not explicitly denied" | Behaviour without `--auto` when a rule says ask: not documented in help |
| Disable session persistence | Not in help | Only `session delete` after the fact |
| Custom config/skills/plugin dir | Not in help | No `--config`/`--plugin-dir`; positional `[<directory>]` sets the working dir; `plugin add` writes **global** config |
| Ignore user-level config | Not in help | `debug config` lists sources (not run) |
| Attach files | Yes: `run --file/-f` | single string in help (docs say repeatable) |
| Continue / fork | Yes: `--continue/-c`, `--session/-s`, `--fork` | |
| Run against a server | Yes: `--server URL`, `--standalone` | |
| Timeout / abort | Not in help | |

---

## 2. Verification table for web items (b)

| # | Claim | URL | What it says | Verdict |
|---|---|---|---|---|
| 1a | 2.0.x line = "V2" docs at opencode.ai/docs | https://opencode.ai/docs/migrate-v1/ [P]; binary help [FH] | Guide speaks only of "OpenCode 2"/"V2", never the string "2.0"; binary describes `serve` as "the v2 API" | **Confirmed by inference** (docs/binary both "v2"); 2.0.18 is also an old build of that line (releases at v2.3.0) |
| 1b | V1->V2 breaking changes | same [P] | Three intentional: (1) plugins: new API, "V1 plugin implementations do not run in V2", `plugin`->`plugins`, tuple -> `{package, options}`, local paths must be directories; (2) server API/clients: new contracts, `@opencode/client`, `OPENCODE_PASSWORD` (old `OPENCODE_SERVER_PASSWORD` still works), `OPENCODE_SERVER_USERNAME` dropped (user always `opencode`); (3) terminal config: layered `tui.json(c)` -> single `~/.config/opencode/cli.json` | Confirmed |
| 1c | Config renames | same [P] | `agent`/`mode`->`agents`; `prompt`->`system`; `permission`->`permissions` (ordered array); `maxSteps`->`steps`; `command`->`commands`; `mcp`->`mcp.servers`; `skills.paths/urls`->one `skills` array; `provider`->`providers`; `variant` -> `model#variant`; `small_model`->`agents.title.model`; `autoupdate`->`update`; `snapshot`->`snapshots`; `logLevel`->`OPENCODE_LOG_LEVEL`; `enabled/disabled_providers`->policies. Actions: `bash`->`shell`, `task`->`subagent`, `write`/`patch`->`edit`. `external_directory` now allowed by default. LSP config preserved but "V2 doesn't run language servers" | Confirmed (existing notes correct) |
| 1d | Plugin API V1->V2 | https://opencode.ai/docs/build/plugins/migrate-v1/ [P] | `Plugin.define({id, setup(ctx)})` from `@opencode/plugin`; `tool.execute.before/after` -> `ctx.tool.hook`; `permission.ask` -> `ctx.permission.hook("evaluate")`; `shell.env` -> `ctx.shell.hook("create.before")`; `chat.*`/system transforms -> `ctx.session.hook("context"/"prompt"/...)`; some experimental V1 hooks have no V2 equivalent; "V1 object entrypoints work in OpenCode 1.18.29 and later" with dual-export pattern | Confirmed (new detail) |
| 1e | V2 release status | https://github.com/anomalyco/opencode/releases [P] | Page 1: v2.3.0 (13 Nov), v2.2.7 (10 Nov) ... v2.2.1 (29 Oct); no Latest/Pre-release labels; no 2.0.x on page 1 | Gap: V2 stable vs pre-release unlabelled; 2.0.18 is several minors old |
| 2a | Skills dirs | https://opencode.ai/docs/skills/ [P] | Project (walking up to project root): `.opencode/skills`, `.claude/skills`, `.agents/skills`. Global: `~/.config/opencode/skills`, `~/.claude/skills`, `~/.agents/skills`. Extra sources: `skills` array in opencode.json(c): relative, `~/`, absolute paths, or http(s) catalogs. Layouts: root-level `*.md` or `SKILL.md` nested; hidden dirs and `node_modules` skipped; depth limit six dirs | Confirmed |
| 2b | Skill frontmatter honoured | same [P] | `name` display label only (ID from path); `description` used to advertise (skills without one not advertised); `metadata.opencode/autoinvoke: false` or `disable-model-invocation: true` hides from model (autoinvoke wins if both); `license`, `compatibility` accepted, not interpreted; `allowed-tools` not mentioned | Confirmed. Note spec requires name == directory name (agentskills.io) so keep them equal |
| 2c | Surfaced via a `skill` tool | same [P] | Each model step lists permitted skills (ID, name, description); model loads via `skill` tool with `{"id": "<skill-id>"}`; user can `@skill-id` in prompt. The V2 prompt API also takes a `skills` array of attachments [P-spec] | Confirmed |
| 2d | Per-agent skill permissions | same [P] | Rules use action `skill`, resource = skill ID, effect allow/ask/deny, last match wins; global under `permissions`, per agent under `agents.<id>.permissions` | Confirmed |
| 2e | Env var/config to stop reading Claude dirs | skills page [P]; V1 CLI docs [P, prior notes] | V2 skills page: "not mentioned". Previously recorded V1 docs: `OPENCODE_DISABLE_EXTERNAL_SKILLS`, `OPENCODE_DISABLE_CLAUDE_CODE*` | **Not documented for V2**; V1 vars unverified on 2.0.18. A pipeline that wants isolation can instead point the `skills` array at its own dir, but cannot (as documented) switch off `.claude/skills`; test with `debug config` or a throwaway session |
| 3a | Agent frontmatter schema (V2) | https://opencode.ai/docs/agents/ [P] | Same fields as an `agents` config entry: `description`, `mode` (primary/subagent/all; default primary), `model` (`provider/model#variant`), `permissions` (ordered `{action,resource,effect}` list), `steps` (positive int), `hidden`, `color` (#rrggbb), `disabled`, `request` ("V2 session runner does not yet send these"); `system` in JSON, **body text in markdown**. V1 fields (`temperature`, `top_p`, `prompt`, `permission`, `tools`, `disable`, `maxSteps`) deprecated/avoid. Agent.Info in OpenAPI has `id,name,model,request,system,description,mode,hidden,color,steps,permissions` [P-spec] | Confirmed. `temperature`/`top_p` have no V2 home (not documented) |
| 3b | Agent file locations | same [P] | `~/.config/opencode/agents/<name>.md`, `.opencode/agents/<name>.md` (searched up to project root); nested path becomes ID (`team/reviewer`) | Confirmed |
| 3c | `.claude/agents` read? | same [P] | Page does not mention it | **Not documented** (do not rely on it) |
| 3d | Subagent invocation | same [P] | Via a `subagent` tool; the primary agent is asked ("Use the reviewer subagent..."); children run in own sessions with fresh context, **always in the background**; parent receives report when child goes idle; parent's `subagent` permission rules control which can be launched. `@mention` not described | Confirmed; "always background" differs from Claude Code's blocking Task |
| 4a | Permission schema (V2) | https://opencode.ai/docs/permissions/ [P] | Top-level `permissions` array of `{action, resource, effect}`; effect allow/ask/deny; last matching rule wins; no match -> ask (same page elsewhere says the base policy allows all by default, so the net default is unclear: treat as not reliably documented); multiple resources: any deny wins, else any ask | Confirmed; internal tension noted |
| 4b | Bash patterns | same [P] | Action `shell`; whole-value wildcards `*` (matches `/` too), `?`; trailing ` *` also matches bare command (`git status *` matches `git status`); compound commands checked per subcommand | Confirmed |
| 4c | external_directory / webfetch | same [P] | `external_directory` checked before read/edit, default allow in V2; add `{action:"external_directory",resource:"*",effect:"ask"}` to prompt; `~`/`$HOME` expanded. `webfetch` resource = URL; no example | Confirmed |
| 4d | Read-only reviewer | same [P] | Docs example: `reviewer` subagent with `{action:"edit",resource:"*",effect:"deny"}` only; docs warn this denies only edit and a top-level shell rule still applies; built-in `explore` still permits shell | Confirmed; a truly read-only agent needs explicit `shell` handling |
| 4e | `ask` in non-interactive `run` | same [P] | "Non-interactive clients must decide how to handle approval requests; configured deny rules always remain enforced." `--auto` help: approves "not explicitly denied" [FH] | **Not documented** what plain `run` does on ask (hang vs reject). Must be tested |
| 5a | JSON-schema final result, V1 SDK | https://opencode.ai/v1/docs/sdk/ [P] | `client.session.prompt` with `format: { type: "json_schema", schema, retryCount }` (default 2), only on the `@opencode-ai/sdk/v2` client; read `result.data.info.structured`; failure `result.data.info.error.name === "StructuredOutputError"` (`.data.message`, `.data.retries`) | Confirmed for **V1 server** |
| 5b | Same in V2 | https://opencode.ai/docs/build/sdk/ [P]; openapi.json [P-spec] | V2 SDK page: package `@opencode/sdk`, `opencode.sessions.prompt({ sessionID, text })`; no structured output mention. OpenAPI `POST /api/session/{sessionID}/prompt` body properties exactly: `id, text, files, agents, skills, metadata, delivery, resume` (required: `text`). Zero occurrences of `json_schema`, `structured`, `format` as output spec in the 886 KB spec. Model/agent set by separate `POST /api/session/{id}/model` and `/agent` (204) | **Not supported in the V2 HTTP API as of the spec downloaded** (spec says "Experimental HttpApi surface", version 0.0.1). A V2-line binary has no documented structured output. `opencode run` has no such flag [FH] |
| 5c | Other V2 "generate" endpoints | openapi.json [P-spec] | `POST /api/experimental/generate`, `/generate/text`, `/generate/image`, `/generate/decisions` (answers to question lists: choice/predicate/score), `POST /api/session/{id}/generate` (`{prompt}` -> `{text,tokens,cost}`) | Experimental; `decisions` is a judge-style structured answer, not a schema-constrained final result |
| 6a | Usage in V2 objects | openapi.json [P-spec] | `Session.Info` has `cost` (USD number), `tokens`, `outcome` (succeeded/failed/interrupted), `agent`, `model`; `Session.Message.Assistant` has `cost`, `tokens`, `finish`, `error`, `retry`; `TokenUsage.Info` = `{input, output, reasoning, cache:{read, write}}`; events `session.usage.updated {sessionID,cost,tokens}`, `session.usage.recorded {source: title|compaction|generate}`, `session.step.ended {finish: stop|length|tool-calls|content-filter|error|unknown}`; stats at `GET /api/experimental/session/stats` (sessions, subagents, prompts, steps, tokens, cost, per-model) | Confirmed from the spec (not from prose docs) |
| 6b | Budget cap | https://opencode.ai/docs/llms.txt [P]; spec [P-spec]; help [FH] | Only Console workspace "Budgets" page (billing side). `UsageLimits.Budget/Go/Meter` schemas relate to the Console/Go plan limits, not per-run caps. No per-session cap flag or field | **Not documented** for run-time cap; implement in orchestrator by watching `session.usage.updated` and calling interrupt (`POST /api/session/{id}/interrupt`) |
| 6c | `opencode stats` | binary [FH]; https://opencode.ai/docs/cli/commands/ [P] | Flags above; `--json` available | Confirmed |
| 6d | `--format json` event schema | commands page [P] | "not covered" (event types undocumented) | Not documented; capture a sample during a spike |
| 7a | Anthropic models in opencode | https://opencode.ai/docs/providers/ [P] (V2) | V2 provider page does not describe Anthropic API-key setup or Claude subscription login; mentions Vertex single `google-vertex` ID for Anthropic models, Bedrock default credential chain / `AWS_BEARER_TOKEN_BEDROCK`, `anthropic` and `anthropic-compatible` runtime packages, an `anthropic` baseURL proxy example, and OpenAI "Sign in with ChatGPT" (counts against plan; no cost shown). CI example uses `ANTHROPIC_API_KEY` with `--standalone` [P, commands page]. V1 page (prior notes) says Anthropic key via `/connect`, Pro/Max not supported | API key / Bedrock / Vertex work; **Claude Pro/Max login: not offered in V2 docs**; ChatGPT Plus/Pro login is offered |
| 7b | Anthropic policy | https://code.claude.com/docs/en/legal-and-compliance [P] | OAuth "intended exclusively for purchasers" of plans, for "Claude Code and other native Anthropic applications". Developers building products "should use API key authentication". Anthropic "does not permit third-party developers" to "route requests through" plan credentials for users. Not restricting "an end user from signing in to the unmodified Claude Code binary" with own plan. Usage limits "assume ordinary, individual usage of Claude Code and the Agent SDK". Enforcement "without prior notice". Own API keys in a dev environment/secrets manager are explicitly fine if billed to the key owner | Confirmed. Reading: opencode + API key/Bedrock/Vertex = allowed; opencode + subscription OAuth = disallowed (a user driving a third-party tool with their own subscription is not expressly addressed, but the "native Anthropic applications" wording points against it) |
| 7c | Anthropic help-center / April 2026 change | search results [SN]: https://thenewstack.io/anthropic-claude-harness-restrictions/ and others | Snippet: from 4 April, third-party harnesses on a Claude account "draw from extra usage" instead of the subscription; "applies to all third-party harnesses"; May 2026 GIGAZINE report of Agent SDK credits with a Help Center article "Using the Claude Agent SDK with your Claude plan" | Snippet only; primary article not opened (guessed URL 404). Matters for the factory: headless `claude -p` on a subscription may fall under this "Agent SDK credits" regime; **re-check before assuming subscription billing for pipeline runs** |
| 8 | Security advisories | https://github.com/anomalyco/opencode/security/advisories and each GHSA page [P] | See section 8 below | Confirmed: 3 advisories; 2.0.18 not in any stated affected range |
| 9 | Ecosystem | https://opencode.ai/docs/ecosystem/ [P]; https://github.com/awesome-opencode/awesome-opencode [P] | See section 9 | Confirmed; V2 compatibility mostly unstated |
| 10 | Cross-tool packaging | agentskills.io, vercel-labs/skills, ruler, rulesync [P] | See section 10 | Confirmed |
| 11 | Same-model comparison | https://capitalandcompute.net/blog/opencode-vs-claude-code-vs-openclaude/ [S] | Only same-model pair: Terminal-Bench 2.0, Opus 4.5: Claude Code 52.1% (+/-2.5) vs OpenCode 51.7% (no CI); TB 2.0 later revised (28 of 89 tasks flawed); OpenCode absent from 2.1/3.0/4.0 boards. Builder.io Jan 2026 test (4 tasks, 9m09s vs 16m20s) model unstated | Weak evidence; still no credible current same-model comparison |

---

## 3. Corrected comparison table (c): pipeline control -> `claude -p` -> opencode 2.0.x

`claude -p` column is the orchestrator's existing usage (as described in the task), not re-verified here.

| Pipeline control | `claude -p` | opencode 2.0.x (installed 2.0.18 help [FH] unless marked) |
|---|---|---|
| One-shot headless run | `claude -p` | `opencode run [flags] [message...]`; use `--standalone` so no shared background service (CI example in docs [P]) |
| Restricted tool list | allow/deny tool flags | No flag. Per-agent `permissions` array (action `shell`, `read`, `edit`, `subagent`, `skill`, `webfetch`, `external_directory`; last match wins) in config or agent file [P]. Whether `glob`/`grep` are separate action names: implied by docs ("explore" agent), not spelled out |
| Per-node model | `--model` | `--model provider/model#variant`; per-agent `model` [P] |
| Reasoning effort | effort setting | `#variant` suffix on the model; variant names are provider/model specific, no list in help |
| JSON-schema final result | schema flag | **None in CLI; none in the V2 OpenAPI.** Only V1 server/SDK (`format.json_schema`, `info.structured`) documented. Fallback: fenced JSON in final message validated by orchestrator, retry loop |
| Machine-readable stream | stream-json | `run --format json` (NDJSON per docs; event schema undocumented); server SSE `GET /api/event` (volatile, may drop events); durable log `GET /api/experimental/session/{id}/log` [P] |
| Per-session dollar cap | `--max-budget-usd` | **Not documented.** Cost is reported (`Session.Info.cost`, `session.usage.updated`), so orchestrator must enforce with interrupt; provider-side key limit as backstop |
| Turn limit | max-turns | Agent `steps` (positive int) in agent config [P]; no CLI flag |
| Non-interactive permissions | permission mode | `--auto` approves everything not explicitly denied; plain behaviour on `ask` not documented. Safest: deny-by-default rules + `--auto`, so nothing asks |
| No session persistence | no-persistence flag | **Not documented**; `session delete <id>` afterwards (also deletes children); `--archived` documented for V2 but absent from 2.0.18 help |
| Private plugin/skills dir | plugin-dir flag | No flag. Config `skills` array (paths/URLs), `.opencode/skills`, `.agents/skills`; agents in `.opencode/agents`; plugins via `plugins` config dirs. Config-dir override env var not documented for V2 |
| Ignore user-level config | settings-source flags | Not in help; V2 config layering documented (global `~/.config/opencode`, project, `/etc/opencode`, managed), no off switch documented [P]. `debug config` shows sources. Practical: private HOME/XDG dirs under bwrap |
| Attach files | `@file`/stdin | `run --file/-f` |
| Continue / fork | `--continue`/`--resume` | `--continue/-c`, `--session/-s`, `--fork` |
| Subagents | agent files, `--agents` | `.opencode/agents/*.md`, `subagent` tool, background child sessions; `permissions` `subagent` rules restrict targets |
| Skills | `.claude/skills` | `.claude/skills`, `.agents/skills`, `.opencode/skills` read natively; `skill` tool; `skill` permission |
| Hooks | settings.json hooks | No settings hooks; JS/TS V2 plugins (`ctx.tool.hook("execute.before")`, `ctx.permission.hook("evaluate")`) [P] |
| Cost reporting | cost in result event | `Session.Info.cost/tokens`, per-message `cost`, `stats --cost --json` |
| Other vendors | no | yes (providers via models.dev; ChatGPT Plus/Pro login offered) |
| Claude subscription | official | Not offered; API key/Bedrock/Vertex only; Anthropic policy forbids third-party subscription routing [P] |
| Sandbox | factory bwrap | none built in documented; bwrap around the binary should work (not tested) |
| Server hardening | n/a | `serve --hostname --port --cors`; auth by `OPENCODE_PASSWORD` (user `opencode`) [P]; no auth flag on 2.0.18 `serve --help` |

Practical consequence: for the "independent reviewer on another vendor's model" use case, structured output is the main loss on the V2 line; reviewer can instead emit a fenced JSON block parsed by the orchestrator.

---

## 4. Worked translation: Claude Code subagent -> opencode V2 agent (item 3)

Claude Code `.claude/agents/bug-hunter.md`:
```markdown
---
name: bug-hunter
description: Finds defects in a diff. Use after implementation.
tools: Read, Grep, Glob, Bash
model: sonnet
---
You review the change for bugs...
```
opencode V2 `.opencode/agents/bug-hunter.md` (filename is the agent ID; no `name` field) [format from docs [P]; the rule list is a **proposal**, action names `grep`/`glob` and wildcard action `*` are not confirmed by the docs opened]:
```markdown
---
description: Finds defects in a diff. Use after implementation.
mode: subagent
model: openai/<model-id>#high        # provider/model#variant; replaces model: sonnet
steps: 30                             # optional turn cap
permissions:
  - { action: "edit",  resource: "*", effect: deny }
  - { action: "shell", resource: "*", effect: deny }
  - { action: "shell", resource: "git diff *", effect: allow }
  - { action: "shell", resource: "git log *",  effect: allow }
  - { action: "read",  resource: "*", effect: allow }
---
You review the change for bugs...
```
Mapping notes: `tools:` allow-list becomes ordered `permissions` (deny first, then narrow allows; last match wins); `Bash` becomes constrained `shell` patterns; `name` is the filename; Claude aliases (`sonnet`) must be full `provider/model`; no `skills:`/`color`-equivalent beyond `color`; V1-style `tools:`/`permission:` keys are deprecated. Caveat: V1 and V2 agent frontmatter differ (V1 uses singular `permission` object; the existing notes' V1 schema applies to 1.x, not 2.0.18). rulesync claims to convert subagents for target `opencode` (OpenCode 2.x) vs `opencodev1` [P], conversion details not documented.

---

## 5. Security advisories (item 8) [P]

Index https://github.com/anomalyco/opencode/security/advisories lists three:

| GHSA / CVE | Title | Severity | Affected | Fixed | 2.0.18 affected? |
|---|---|---|---|---|---|
| GHSA-632h-h47v-g4x4 (no CVE), published 24 Sep 2026 | Cross-site OpenCode server upgrade request can install arbitrary packages for npm-based installations | High, CVSS 7.5 (v3.1, AV:N/AC:H/UI:R) | `>=1.14.30`; author estimate 1.14.30 to 1.18.16; npm/pnpm/Bun installs running `opencode serve` | 1.18.22 (PR #44686) | Not by stated range (2.0.18 > 1.18.22); advisory does not discuss the 2.x code line; `/global/upgrade` endpoint existence in V2 not verified |
| GHSA-c83v-7274-4vgp / CVE-2026-22813, 12 Jan 2026 | Malicious website can execute commands on the local system through XSS in the OpenCode web UI | Critical, CVSS 9.4 (v4.0) | `<1.1.10` | 1.1.10 | No |
| GHSA-vxw4-wv6m-9hhh / CVE-2026-22812, 12 Jan 2026 | Unauthenticated HTTP Server Allows Arbitrary Command Execution | High, CVSS 8.8 (v3.1) | npm `opencode-ai` `<1.0.216` | 1.0.216 | No |

Pattern: all three are "local server reachable by browser/other process = RCE" (permissive CORS, no auth, `--mdns` binds all interfaces, `/pty/` API). Mitigation for a pipeline: do not run `serve`; use `run --standalone`, or bind loopback inside a network namespace with `OPENCODE_PASSWORD`. Console key breach (Oct 2026) remains secondary/snippet-only (see ecosystem notes).

---

## 6. Ecosystem (item 9)

Official ecosystem page https://opencode.ai/docs/ecosystem/ [P] lists 30 plugins, 10 projects, 2 agent packs (see its content; not repeated in full). awesome-opencode https://github.com/awesome-opencode/awesome-opencode [P]: CC0-1.0, 11.0k stars, 1.1k forks, 621 commits, no activity dates shown. Stars below are from repo pages opened [P]; "last commit" was not shown by the fetch tool for any repo (GitHub API rate-limited), so activity is unknown unless stated. Superpowers star count (317.9k) is suspiciously high versus the previously noted opencode 227k; treat as page-reported.

| Project | URL | What it does | Stars / licence | V2 compat / cautions |
|---|---|---|---|---|
| oh-my-opencode / oh-my-openagent | https://github.com/code-yeongyu/oh-my-opencode | Background agents, LSP/AST/MCP tools, curated agents, Claude Code compat; "ulw"/"mass ulw" | 70.9k, SUL-1.0 (read LICENSE.md), 31k commits | README now describes a `omo` command running on "senpi, a fork of pi", with migration from the "OpenCode edition"; no V2 statement; says it "spends tokens"; supports subscription logins for Claude/ChatGPT/Kimi/GLM without a ToS caveat. **Avoid for capped-cost pipelines and for Claude subscription use** |
| oh-my-opencode-slim | https://github.com/alvinunreal/oh-my-opencode-slim | Lighter fork: background tasks, tmux visibility | not retrieved (snippet: 4k+ [SN]) | unverified; lighter alternative to try only after reading its source |
| Superpowers | https://github.com/obra/superpowers | Composable skills (spec, plan, TDD, subagent dispatch, review) | 317.9k (page), MIT | Per-harness install: tell opencode to fetch `.opencode/INSTALL.md`; plugin line not read. Optional telemetry-ish logo fetch disable via `SUPERPOWERS_DISABLE_TELEMETRY` |
| opencode-agent-skills | https://github.com/joshuadavidthomas/opencode-agent-skills | Skill loader tools `use_skill`, `read_skill_file`, `run_skill_script`, `get_available_skills`; scans `.opencode/.claude` skills and `~/.claude/plugins/cache` | 288, MIT | README itself: project in maintenance mode, "no longer necessary" given native `skill` tool; needs V1 >= 1.0.110, V2 not mentioned. **Skip** (native skills suffice) |
| opencode-dynamic-context-pruning | https://github.com/Tarquinen/opencode-dynamic-context-pruning | Prunes stale tool output, dedups calls, purges failed-call inputs | 4.5k, **AGPL-3.0-or-later** | Documents V2 install `opencode plugin add @tarquinen/opencode-dcp@latest`; development slowing ("new features land in Sleev first"); AGPL licence a concern for embedding. Optional, long sessions only |
| opencode-notifier | https://github.com/mohak34/opencode-notifier | Sounds/desktop notifications on permission, completion, error | 865, MIT | Explicit V1+V2 support; V2: `opencode run` gets no popups (terminal component not loaded), custom server commands do run. Interactive use only |
| opencode-mission-control | https://github.com/nigel-dev/opencode-mission-control | Parallel sessions each in git worktree + tmux; merge train, PR | 28, MIT | tmux hard requirement; V2 not mentioned; small project. Reference design for worktree/parallel, not a dependency |
| opencode-ensemble | https://github.com/hueyexe/opencode-ensemble | Parallel agent teams with peer messaging, task board | not retrieved | Unvetted [awesome list entry only] |
| opencode-swarm | https://github.com/zaxbysauce/opencode-swarm | Verification-gated swarm (architect, review, test, security agents) | not retrieved | Unvetted |
| micode | https://github.com/vtemian/micode | Brainstorm-plan-implement with worktree isolation | not retrieved | Unvetted |
| ocx | https://github.com/kdcokenny/ocx | Extension manager with portable, isolated profiles | not retrieved | Relevant to per-node isolated profiles; unvetted |
| opencode-vibeguard | https://github.com/inkdust2021/opencode-vibeguard | Redacts secrets/PII before LLM calls | not retrieved | Useful when sending code to another vendor; unvetted |
| opencode-supermemory / Honcho / Mem0 / Operator Memory / OpenCode Claude Memory | https://github.com/supermemoryai/opencode-supermemory, https://github.com/plastic-labs/opencode-honcho, https://github.com/aerovato/operator-memory, https://github.com/kuitos/opencode-claude-memory | Memory layers (hosted/vector/markdown); the last shares Markdown memory with Claude Code | not retrieved | Hosted memory sends data off-machine; markdown-based ones lower risk. Not needed for pipelines |
| opencode-llm-proxy / opencode-litellm / opencode-failover | https://github.com/KochC/opencode-llm-proxy, https://github.com/yuseferi/opencode-litellm, https://github.com/bulutmuf/opencode-failover | Model routing/gateways, key rotation | not retrieved | Routing: LiteLLM provider discovery is the least exotic; failover rotates keys across providers, which may breach terms/billing assumptions |
| opencode-daytona | https://github.com/daytona/integrations/tree/main/packages/opencode-plugin | Runs sessions in Daytona sandboxes | not retrieved | Sandbox alternative to bwrap; remote service |
| Sandbox wrappers (bwrap) | https://github.com/dontdrinkandroot/opencode-bubblewrap and others from prior notes | bubblewrap wrappers around opencode | not retrieved [SN] | Prior notes: one README warns of TIOCSTI escape; factory already has its own bwrap launcher, reuse that |
| ruler/rulesync/skills CLI | see section 7 | | | |

### (d) Worth trying vs avoid
Worth trying (for interactive use or a spike): native `skill` tool with shared `.agents/skills` (no plugin); `opencode-notifier` (V1+V2, interactive only); `opencode-dynamic-context-pruning` if long sessions hurt and AGPL is acceptable; Superpowers' opencode install for interactive work (read INSTALL.md first); `ocx` isolated profiles and `opencode-vibeguard` as candidates for the reviewer backend (unvetted: read source); opencode-mission-control as a worktree design reference.
Avoid: oh-my-opencode/openagent in a cost-capped pipeline (token-heavy by design, SUL-1.0 licence, now built on a pi fork, V2 compatibility unstated, subscription-login features); opencode-agent-skills (maintenance mode, redundant); any Claude-subscription auth plugin (policy, section 2 row 7b); subscription auth plugins generally in unattended pipelines; hosted memory plugins for proprietary code; failover/key-rotation plugins.

---

## 7. Cross-tool packaging (item 10)

- **Agent Skills spec** https://agentskills.io/specification [P]: `SKILL.md` with YAML frontmatter. `name` (required, <=64 chars, lowercase letters/digits/hyphens, no leading/trailing/double hyphen, **must match parent directory name**), `description` (required, <=1024), optional `license`, `compatibility` (<=500), `metadata` (string map), `allowed-tools` (space-separated, **experimental**, support varies). Dirs `scripts/`, `references/`, `assets/`. Progressive disclosure: ~100 tokens metadata at startup, body on activation (<5000 tokens, <500 lines recommended).
- **skills CLI** https://github.com/vercel-labs/skills [P]: `npx skills add <source>`, `-a claude-code`, `--skill`, `-g`, `--rename`, `--frozen-lockfile`, lockfile `skills-lock.json`; commands `find list use check update remove init`; names OpenCode and Claude Code among supported agents (+ ~75); project installs into `.agents/skills/<name>`; ~39.5k stars; MIT; Node >= 22.20. Symlink vs copy and per-agent paths: not documented on the page.
- **ruler** https://github.com/intellectronica/ruler [P]: MIT, 3.0k stars, "Beta Research Preview". Sources in `.ruler/`; concatenates rules into each agent's file (`CLAUDE.md` for Claude Code, `AGENTS.md` for opencode); MCP via `ruler.toml` -> `.mcp.json` / `opencode.json`; skills (experimental) -> `.claude/skills/`, `.opencode/skills/`; subagents (experimental, off by default) -> `.claude/agents/`, `.opencode/agents/`. README silent on hooks and commands.
- **rulesync** https://github.com/dyoshikawa/rulesync [P]: MIT, 1.6k stars; generates rules, commands, MCP, ignore, subagents, skills; hooks and permissions in support matrix; target `opencode` = OpenCode 2.x, `opencodev1` = 1.x; conversion details not on the page.
- **Shareable as-is**: SKILL.md directories (opencode reads `.claude/skills` and `.agents/skills`; Claude Code reads `.claude/skills`; one copy in `.claude/skills` or a symlink satisfies both [inference]); AGENTS.md (opencode native; Claude Code reads CLAUDE.md, so make CLAUDE.md a pointer/symlink [inference]; opencode falls back to CLAUDE.md only when AGENTS.md absent per prior V1 notes); MCP server definitions (different file formats, tools convert).
- **Not shareable**: hooks (Claude settings.json hooks vs JS/TS plugins; ruler silent, rulesync lists hooks for some tools but opencode support not verified); subagent frontmatter (translate, section 4); slash commands (different dirs/syntax; `.claude/commands` reading by opencode not documented); `allowed-tools` in skills (experimental, opencode doesn't interpret); tool names inside skill bodies (`Bash` vs `shell` etc.); `${CLAUDE_PLUGIN_ROOT}`-style plugin packaging (Claude plugin manifests are not opencode plugins).
- Skill name must equal directory name for spec conformance; opencode takes ID from path anyway, so equal names avoid ambiguity [inference].

---

## 8. Quality evidence (item 11)

- Only same-model harness pair found: TB 2.0, Opus 4.5, Claude Code 52.1% (+/-2.5) vs OpenCode 51.7% [S: capitalandcompute.net article above; also quoted in earlier notes via NeuralTrust]. TB 2.0 was later revised (28/89 tasks flawed); opencode is absent from TB 2.1/3.0/4.0 boards per the article and per search snippets [SN: https://qepo17.pages.dev/til/2026-04-02-terminal-bench-harness-gap and others]. Search results also warn vals.ai TB 2.1 uses the Terminus 2 harness for all models while tbench.ai uses native harnesses [SN].
- No first-hand practitioner write-up with same-model detail was verified. Builder.io Jan 2026 (4 tasks) model unstated [S].
- tbench.ai leaderboard itself was not opened (gap).

---

## Gaps and recommended spike (30 minutes, in a throwaway HOME, with an API key, outside this task's limits)
1. What `run` does on an `ask` rule without `--auto` (hang, auto-reject, exit code).
2. Exact NDJSON event schema of `run --format json` and whether it carries cost.
3. Whether 2.0.18 honours `OPENCODE_CONFIG_*`/`OPENCODE_DISABLE_*` env vars from V1; `debug config` output shows config sources safely.
4. Whether `.claude/agents` or `.claude/commands` are read.
5. Whether any structured-output option exists in 2.3.x (upgrade the binary first; 2.0.18 is stale and docs/OpenAPI are for a newer build).
6. Variant names valid for chosen reviewer model; `#variant` mapping to provider effort.
7. Primary Anthropic help-center text on Agent SDK credits / third-party harnesses (also relevant to the factory's existing `claude -p` billing).
8. Per-plugin last-commit dates (GitHub API rate-limited; use `gh` once available).
