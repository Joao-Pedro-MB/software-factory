# Annotated index of official documentation for agentic software development (state as of November 2026)

All pages below were fetched on **2026-11-14** unless marked otherwise. Verification levels used in the tables:

- **P** = page fetched individually and read (fully, or its first 100k characters where noted "truncated").
- **I** = URL and one-line description taken from the vendor's own machine-readable index (`llms.txt`) fetched on 2026-11-14; the page itself was not opened.
- Status words (GA / stable / beta / research preview / experimental) are quoted from the page; "none stated" means the page carries no status label.

Claude Code doc URLs are given in the `.md` form the index publishes; dropping `.md` gives the HTML page.

---

## What is the complete current feature surface of Claude Code and the Agent SDK for autonomous development, and where is each documented?

### Takeaway
Claude Code's docs (204 English pages at code.claude.com/docs) now document five parallelism mechanisms (subagents, agent view, agent teams, projects, dynamic workflows), six permission modes with auto mode as the default start mode, cloud sessions, cloud scheduled tasks (formerly routines), self-hosted environments, plugins plus a new "mods" layer, and an Agent SDK that is "Claude Code as a library". Most core features carry no status label; the explicitly non-GA pieces are agent teams (experimental), agent view (research preview), cloud scheduled tasks (research preview), projects (public beta), Code Mode (experimental), `agent`-type hooks (experimental), Trusted Devices (beta), Managed Agents (beta) and the MCP connector (beta).

### Cited Findings

#### A. Claude Code: index and orientation

| Page | URL | Covers | Status | Verif. |
|---|---|---|---|---|
| Docs index | https://code.claude.com/docs/llms.txt | Machine-readable list of all 204 English pages, plus 11 translated indexes | n/a | P |
| Overview | https://code.claude.com/docs/en/overview.md | "Agentic coding tool that reads your codebase, edits files, runs commands"; terminal, IDE, desktop app, browser | none stated | I |
| How Claude Code works | https://code.claude.com/docs/en/how-claude-code-works.md | Agentic loop, built-in tools, project interaction | none stated | I |
| Extend Claude Code | https://code.claude.com/docs/en/features-overview.md | When to use CLAUDE.md, skills, subagents, hooks, MCP, plugins | none stated | I |
| .claude directory | https://code.claude.com/docs/en/claude-directory.md | Where CLAUDE.md, settings.json, hooks, skills, commands, subagents, workflows, rules, auto memory live | none stated | I |
| Best practices | https://code.claude.com/docs/en/best-practices.md | Sections: deterministic vs non-deterministic instructions; tell Claude what it can't see; give Claude a check to run (incl. Stop-hook enforcement); enforce rules with hooks, permission rules and sandbox; change a default; steer the session; let Claude run without you (scripts, schedules/events, parallel sessions); what you can stop doing | none stated | P |
| Feature availability | https://code.claude.com/docs/en/feature-availability.md | Per-provider and per-plan matrix (see below) | n/a | P |
| Changelog | https://code.claude.com/docs/en/changelog.md | Release notes by version; latest seen 2.1.325 (13 Nov 2026) | n/a | P (truncated: only newest ~8% read) |
| Glossary | https://code.claude.com/docs/en/glossary.md | Definitions of agentic loop, compaction, CLAUDE.md, hooks, subagents, MCP | n/a | I |

- The index lists "about 204 documentation pages" in English and equal-sized indexes in 11 other languages — [Claude Code llms.txt](https://code.claude.com/docs/llms.txt)
- Best-practices page states the defaults: new terminal and VS Code sessions "start in auto mode, where a classifier reviews anything risky before it runs"; Claude "delegates to subagents" on its own; the conversation "is compacted automatically before the context window fills"; default is "Claude Opus 5.5 at medium effort on most plans and providers" — [Best practices](https://code.claude.com/docs/en/best-practices.md)

#### B. Claude Code: memory, skills, subagents, parallel agents

| Page | URL | Covers | Status | Verif. |
|---|---|---|---|---|
| Memory / CLAUDE.md | https://code.claude.com/docs/en/memory.md | CLAUDE.md locations, `.claude/rules/`, `@path` imports, AGENTS.md support, auto memory | none stated | P |
| Skills | https://code.claude.com/docs/en/skills.md | SKILL.md authoring, custom commands merged into skills, bundled skills | none stated | P (truncated) |
| Commands reference | https://code.claude.com/docs/en/commands.md | All built-in commands and bundled skills | none stated | I |
| Subagents | https://code.claude.com/docs/en/sub-agents.md | Custom subagents, built-ins, fork mode, background, nesting | none stated | P (truncated) |
| Run agents in parallel | https://code.claude.com/docs/en/agents.md | Comparison of the five approaches | mixed (see below) | P |
| Agent view | https://code.claude.com/docs/en/agent-view.md | `claude agents`: dispatch and monitor background sessions | "Research preview" (per agents.md) | I + status from P |
| Agent teams | https://code.claude.com/docs/en/agent-teams.md | Lead + teammates, shared task list, mailbox messaging | "experimental and disabled by default" | P |
| Cross-session messaging | https://code.claude.com/docs/en/cross-session-messaging.md | Claude lists and messages your other sessions | none stated; needs v2.1.224+ | I + P (feature-availability) |
| Dynamic workflows | https://code.claude.com/docs/en/workflows.md | JavaScript orchestration scripts running many subagents; `/deep-research`; `ultracode` | none stated | P |
| Projects | https://code.claude.com/docs/en/claude-projects.md | One conversation coordinating parallel cloud "threads" | "Public beta on Pro, Max, and Ultra" (per agents.md) | I + status from P |
| Worktrees | https://code.claude.com/docs/en/worktrees.md | `--worktree`, subagent isolation, `.worktreeinclude`, cleanup | none stated | I |
| Goal | https://code.claude.com/docs/en/goal.md | `/goal` completion condition; Claude keeps working until met | none stated | I |
| Scheduled prompts in-session | https://code.claude.com/docs/en/scheduled-tasks.md | `/loop` and cron tools inside a session | none stated | I |
| Channels | https://code.claude.com/docs/en/channels.md | MCP servers pushing webhooks/alerts into a running session | none stated; claude.ai / Console only | I + P (feature-availability) |
| Artifacts | https://code.claude.com/docs/en/artifacts.md | Publish session output as pages on claude.ai | none stated | I |
| Large codebases | https://code.claude.com/docs/en/large-codebases.md | Monorepo setup: nested CLAUDE.md, sparse worktrees, per-package skills | none stated | I |

- Memory: auto memory loads "first 200 lines or 25KB" each session; target "under 200 lines per CLAUDE.md file" — [Memory](https://code.claude.com/docs/en/memory.md)
- AGENTS.md: "Claude Code can read AGENTS.md as your project instructions"; by default only when no `CLAUDE.md`, `.claude/CLAUDE.md` or `CLAUDE.local.md` exists in the working directory or above; "Reading AGENTS.md directly requires Claude Code v2.1.277 or later"; a `/config` "Project instructions" setting offers `claude-md-or-agents-md` (default), `claude-md-and-agents-md`, `managed-only` — [Memory](https://code.claude.com/docs/en/memory.md)
- Skills: custom commands in `.claude/commands/` "have been merged into skills"; skills "follow the open Agent Skills standard"; locations are managed settings, `~/.claude/skills/`, `.claude/skills/`, nested dirs, `--add-dir` dirs, plugins, and skills synced from claude.ai; frontmatter fields: `name`, `description`, `when_to_use`, `argument-hint`, `arguments`, `disable-model-invocation`, `user-invocable`, `allowed-tools`, `disallowed-tools`, `model`, `effort`, `context`, `agent`, `background`, `hooks`, `paths`, `shell`, `metadata`, `license`, `compatibility`; bundled skills named: `/doctor`, `/code-review`, `/batch`, `/debug`, `/loop`, `/claude-api`, `/run`, `/verify`, `/run-skill-generator`, `/skill-doctor`; keep SKILL.md under 500 lines; descriptions truncated at 1,536 characters — [Skills](https://code.claude.com/docs/en/skills.md) (summary of first 100k chars)
- Subagents: built-ins Explore, Plan, general-purpose (plus helpers statusline-setup, claude-code-guide); locations in priority order managed settings, `--agents`, `.claude/agents/`, `~/.claude/agents/`, plugin `agents/`; fork mode "on by default in interactive sessions" (`CLAUDE_CODE_FORK_SUBAGENT=0` disables); nesting "up to three layers deep by default" (`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`); "Up to 20 run concurrently" (`CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS`) — [Subagents](https://code.claude.com/docs/en/sub-agents.md) (summary of first 100k chars)
- Five ways to parallelise: subagents; agent view ("Research preview"); agent teams ("Experimental and disabled by default"); projects ("Public beta on Pro, Max, and Ultra"); dynamic workflows. `/batch` "split[s] one large change into 5 to 30 worktree-isolated subagents" — [Run agents in parallel](https://code.claude.com/docs/en/agents.md)
- Agent teams: enabled with `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1`; not spawned in `-p` / Agent SDK sessions; display modes in-process or split panes (tmux / iTerm2) via `teammateMode`; state under `~/.claude/teams/{team-name}/` and `~/.claude/tasks/{team-name}/`; hooks `TeammateIdle`, `TaskCreated`, `TaskCompleted`; limitations: no resume of in-process teammates, one team per session, no nested teams, fixed lead; recommended "3-5 teammates" — [Agent teams](https://code.claude.com/docs/en/agent-teams.md)
- Agent teams "use approximately 7x more tokens than standard sessions when teammates run in plan mode" — [Costs](https://code.claude.com/docs/en/costs.md)
- Dynamic workflows: "available on all paid plans, with Anthropic API access, and on Amazon Bedrock, Google Cloud's Agent Platform, and Microsoft Foundry"; a workflow is "a JavaScript script that orchestrates many subagents at once"; script API `agent()`, `pipeline()`, `parallel()`, `phase()`, `log()`, `args`; saved to `.claude/workflows/` or `~/.claude/workflows/`; limits: "Up to 16 concurrent agents by default" (configurable 1–256), "Up to 4,096 items" per `parallel()`/`pipeline()`, "1,000 agents total per run"; `Date.now()`, `Math.random()` throw inside scripts; triggered by the keyword `ultracode`, by asking for a workflow, or session-wide with `/effort ultracode`; `Large workflow` warning above 25 agents or 1.5 million projected tokens; size guideline `small`/`medium`/`large`/`unrestricted`; works in CLI, Desktop, IDE extensions, `claude -p`, Agent SDK; disable with `disableWorkflows` or `CLAUDE_CODE_DISABLE_WORKFLOWS=1` — [Dynamic workflows](https://code.claude.com/docs/en/workflows.md)

#### C. Claude Code: hooks, MCP, plugins, mods

| Page | URL | Covers | Status | Verif. |
|---|---|---|---|---|
| Hooks guide | https://code.claude.com/docs/en/hooks-guide.md | How-to for automating with hooks | none stated | I |
| Hooks reference | https://code.claude.com/docs/en/hooks.md | Events, schema, JSON I/O, exit codes, async/HTTP/prompt/MCP-tool hooks | `agent` handler type "experimental" | P (truncated at 100k of 294k chars) |
| MCP quickstart | https://code.claude.com/docs/en/mcp-quickstart.md | Add and verify an MCP server | none stated | I |
| MCP | https://code.claude.com/docs/en/mcp.md | Connecting tools via MCP, tool search, MCP tasks, elicitation | none stated | I |
| Managed MCP | https://code.claude.com/docs/en/managed-mcp.md | Org allowlists / denylists for MCP servers | none stated | I |
| Plugins overview | https://code.claude.com/docs/en/plugins/overview.md | What a plugin is and when to use one | none stated | I |
| Install plugins | https://code.claude.com/docs/en/plugins/install.md | Install from a marketplace, scopes, update/remove | none stated | I |
| Anthropic marketplaces | https://code.claude.com/docs/en/plugins/anthropic-marketplaces.md | Official and community marketplaces | none stated | I |
| Create a plugin | https://code.claude.com/docs/en/plugins/create.md | Build and test a plugin; convert a `.claude/` setup | none stated | I |
| Plugin components | https://code.claude.com/docs/en/plugins/components.md | Adding skills, hooks, MCP servers etc. to a plugin | none stated | I |
| Plugin evals | https://code.claude.com/docs/en/plugin-evals.md | `claude plugin eval`: eval cases, grading, baseline, CI gating | none stated | I |
| Create a marketplace | https://code.claude.com/docs/en/plugins/create-marketplace.md | `marketplace.json` | none stated | I |
| Manifest / marketplace refs | https://code.claude.com/docs/en/plugins/manifest-reference.md ; https://code.claude.com/docs/en/plugins/marketplace-reference.md | `plugin.json` and `marketplace.json` field references | none stated | I |
| Plugin security | https://code.claude.com/docs/en/plugins/security.md | Trust decisions before installing | none stated | I |
| Org plugin management | https://code.claude.com/docs/en/plugins/org.md | Managed-settings control of plugins | none stated | I |
| Code intelligence plugins | https://code.claude.com/docs/en/plugins/code-intelligence.md | LSP plugins: type errors after edits, symbol navigation | none stated | I |
| Mods overview | https://code.claude.com/docs/en/plugins/mods/overview.md | Mods add "panes, commands, and tool call rules" to Claude Code | none stated | I |
| Mods reference / API / events / test / admin | https://code.claude.com/docs/en/plugins/mods/reference.md ; .../mods/api.md ; .../mods/events.md ; .../mods/test.md ; .../mods/admin.md | Hooks module layout, mods API, event handling, automated tests, org controls | none stated | I |

- Hook events visible in the lifecycle table (33): SessionStart, Setup, UserPromptSubmit, UserPromptExpansion, PreToolUse, PermissionRequest, PermissionDenied, PostToolUse, PostToolUseFailure, PostToolBatch, Notification, MessageDisplay, SubagentStart, SubagentStop, TaskCreated, TaskCompleted, Stop, StopFailure, TeammateIdle, InstructionsLoaded, ConfigChange, CwdChanged, DirectoryAdded, FileChanged, WorktreeCreate, WorktreeRemove, PreCompact, PostCompact, PreModelSwitch, PostModelSwitch, Elicitation, ElicitationResult, SessionEnd. Handler types: `command`, `http`, `mcp_tool`, `prompt`, `agent` ("experimental"). Exit 2 is a "blocking error" on events that can block — [Hooks reference](https://code.claude.com/docs/en/hooks.md) (summary of first 100k chars; the list may be incomplete)
- MCP tool definitions "are deferred by default, so only tool names and server instructions enter context until Claude uses a specific tool" — [Costs](https://code.claude.com/docs/en/costs.md)

#### D. Claude Code: permissions, sandboxing, settings

| Page | URL | Covers | Status | Verif. |
|---|---|---|---|---|
| Permissions | https://code.claude.com/docs/en/permissions.md | Permission rules, modes, managed policies | none stated | I |
| Permission modes | https://code.claude.com/docs/en/permission-modes.md | The six modes and how to switch | none stated | P (truncated) |
| Auto mode config | https://code.claude.com/docs/en/auto-mode-config.md | Trusted repos/buckets/domains for the classifier; `auto-mode` CLI subcommands | none stated | I |
| Sandboxed Bash tool | https://code.claude.com/docs/en/sandboxing.md | OS-level sandbox for shell commands | none stated | P (truncated) |
| Sandbox environments | https://code.claude.com/docs/en/sandbox-environments.md | Compare built-in sandbox, sandbox runtime, dev containers, Docker, VMs | none stated | I |
| Dev containers | https://code.claude.com/docs/en/devcontainer.md | Running Claude Code in a dev container | none stated | I |
| Settings | https://code.claude.com/docs/en/settings.md | Settings files, scopes, precedence | none stated | I |
| All settings | https://code.claude.com/docs/en/settings-reference.md | Reference for every `settings.json` key | none stated | I |
| Managed / server-managed settings | https://code.claude.com/docs/en/managed-settings.md ; https://code.claude.com/docs/en/server-managed-settings.md | Org-wide enforcement | none stated | I |
| Env vars | https://code.claude.com/docs/en/env-vars.md | Environment variable reference | none stated | I |
| Security | https://code.claude.com/docs/en/security.md | Safeguards and safe-usage practices | none stated | I |
| Checkpointing | https://code.claude.com/docs/en/checkpointing.md | "Track, rewind, and summarize Claude's edits and conversation" | none stated | I |
| Output styles | https://code.claude.com/docs/en/output-styles.md | Built-in styles (Concise, Explanatory) and custom styles | none stated | I |
| Model configuration | https://code.claude.com/docs/en/model-config.md | Aliases, effort, extended context, auto-compact window | none stated | P (truncated) |
| Fast mode | https://code.claude.com/docs/en/fast-mode.md | `/fast` for faster Opus and Fable responses | none stated in index | I |
| Advisor | https://code.claude.com/docs/en/advisor.md | Pair the main model with a stronger advisor model | none stated in index | I |
| Code Mode | https://code.claude.com/docs/en/code-mode.md | Claude writes JavaScript that makes several tool calls in one step | "experimental" | I + P (feature-availability) |
| Costs | https://code.claude.com/docs/en/costs.md | Tracking, org spend controls, token reduction | none stated | P |
| Monitoring | https://code.claude.com/docs/en/monitoring-usage.md | OpenTelemetry for Claude Code | none stated | I |

- Permission modes (config values): `default` (Manual; CLI alias `manual`), `acceptEdits`, `plan`, `auto` ("A classifier model reviews actions instead of you"), `dontAsk` ("Denies anything that would prompt, for locked-down CI"), `bypassPermissions`. Auto mode: all plans; models Opus 4.6+, Sonnet 4.6+, Haiku 5.5 or Fable on the Anthropic API (Sonnet 5+, Opus 4.7+, Haiku 5.5 or Fable on Bedrock / Agent Platform / Foundry); "Auto is the built-in starting mode for terminal and VS Code sessions on v2.1.283+"; admins disable with `permissions.disableAutoMode: "disable"` — [Permission modes](https://code.claude.com/docs/en/permission-modes.md) (summary of first 100k chars)
- `claude -p` runs "start in Manual mode when nothing sets a permission mode" on v2.1.302 or later — [Headless](https://code.claude.com/docs/en/headless.md)
- Sandbox: off by default, enabled with `/sandbox` or `sandbox.enabled`; macOS (Seatbelt), Linux/WSL2 (bubblewrap and socat); native Windows unsandboxed; covers shell commands only (file tools, MCP servers, hooks run outside it) — [Sandboxing](https://code.claude.com/docs/en/sandboxing.md) (summary of first 100k chars)
- Changelog 2.1.325: "Sandboxed Bash follows the normal permission flow by default; `sandbox.autoAllowBashIfSandboxed: true` restores prompt-free runs" — [Changelog](https://code.claude.com/docs/en/changelog.md) (summary)
- Cost benchmarks: "around $13 per developer per active day and $150-250 per developer per month, with costs remaining below $30 per active day for 90% of users" — [Costs](https://code.claude.com/docs/en/costs.md)

#### E. Claude Code: headless, CI, cloud, scheduling, remote

| Page | URL | Covers | Status | Verif. |
|---|---|---|---|---|
| Run programmatically (headless) | https://code.claude.com/docs/en/headless.md | `claude -p`, `--bare`, output formats, permissions in unattended runs | none stated | P |
| CLI reference | https://code.claude.com/docs/en/cli-reference.md | All commands and flags | none stated | I |
| Tools reference | https://code.claude.com/docs/en/tools-reference.md | Built-in tools and their permission requirements | none stated | I |
| GitHub Actions | https://code.claude.com/docs/en/github-actions.md | `@claude` mentions, issue-to-PR automation | none stated | I |
| GitHub Actions on cloud providers | https://code.claude.com/docs/en/github-actions-cloud-providers.md | Actions via Bedrock, Agent Platform, Foundry | none stated | I |
| GitLab CI/CD | https://code.claude.com/docs/en/gitlab-ci-cd.md | GitLab pipeline integration | none stated | I |
| Code Review (managed) | https://code.claude.com/docs/en/code-review.md | PR review with inline comments; Team and Enterprise | none stated | I |
| Local `/code-review` | https://code.claude.com/docs/en/code-review-local.md | In-session branch review | none stated | I |
| Ultrareview | https://code.claude.com/docs/en/ultrareview.md | `/code-review ultra`: multi-agent cloud review | none stated | I |
| Cloud sessions | https://code.claude.com/docs/en/claude-code-on-the-web.md | `--cloud`, `--teleport`, auto-fix PRs, sharing | none stated | P |
| Cloud quickstart | https://code.claude.com/docs/en/web-quickstart.md | First cloud session from the browser | none stated | I |
| Cloud environments | https://code.claude.com/docs/en/cloud-environments.md | Network levels, env vars, setup scripts, caching | none stated | I |
| Self-hosted environments | https://code.claude.com/docs/en/self-hosted-environments.md (+ -quickstart, -deploy, -configuration, -testing, -reference, -identity) | Run cloud sessions on your own runners | none stated | I |
| Cloud scheduled tasks (routines) | https://code.claude.com/docs/en/routines.md | Schedule / API / GitHub-event triggers | "research preview" | P |
| Desktop scheduled tasks | https://code.claude.com/docs/en/desktop-scheduled-tasks.md | Recurring tasks in the Desktop app | none stated | I |
| Remote Control | https://code.claude.com/docs/en/remote-control.md | Steer a local session from phone/browser | none stated; Trusted Devices sub-feature "beta" | P |
| Desktop app | https://code.claude.com/docs/en/desktop.md | Parallel sessions with Git isolation, Dispatch, previews, PR monitoring | none stated; Linux build "(beta)" | I |
| VS Code | https://code.claude.com/docs/en/vs-code.md | Extension: inline diffs, @-mentions, plan review | none stated | I |
| JetBrains | https://code.claude.com/docs/en/jetbrains.md | JetBrains IDE plugin | none stated | I |
| Chrome | https://code.claude.com/docs/en/chrome.md | Browser testing and automation | none stated | I |
| Computer use (CLI) | https://code.claude.com/docs/en/computer-use.md | GUI control on macOS from the CLI; Pro/Max/Ultra | none stated | I + P (feature-availability) |
| Slack / Claude Tag | https://code.claude.com/docs/en/slack.md ; https://code.claude.com/docs/en/claude-tag.md | Delegating coding tasks from Slack | none stated | I |
| Sessions | https://code.claude.com/docs/en/sessions.md | Name, resume, branch, export; `--continue`, `--resume`, `--from-pr` | none stated | I |

- Headless: `--bare` skips "hooks, skills, custom commands, subagents, installed plugins, MCP servers, auto memory, and CLAUDE.md", never reads OAuth credentials, and "is the recommended mode for scripted and SDK calls, and will become the default for `-p` in a future release"; output formats `text`, `json`, `stream-json`; `--json-schema` returns `structured_output`; `--permission-prompts none` (v2.1.259+) denies anything that would prompt; `--max-budget-usd` caps spend; piped stdin capped at 10MB — [Headless](https://code.claude.com/docs/en/headless.md)
- Cloud sessions: "available on Pro, Max, Ultra, and Team plans, and for Enterprise users with premium seats or Chat + Claude Code seats"; "no separate charge for the cloud VM"; `claude --cloud "<task>"` creates a session (`--remote` is a deprecated alias), `claude --teleport` pulls one to the terminal; auto-fix watches a PR for CI failures and review comments and requires the Claude GitHub App; repository cloning and PR creation "require GitHub"; unavailable with ZDR, HIPAA configuration or CMEK — [Cloud sessions](https://code.claude.com/docs/en/claude-code-on-the-web.md)
- Cloud scheduled tasks: "Scheduled tasks are in research preview"; "formerly a routine"; triggers Schedule, API (`/fire` endpoint under beta header `experimental-cc-routine-2026-04-01`), GitHub; plans Pro, Max, Ultra, Team, Enterprise; managed at claude.ai/code/routines or `/schedule`; limits "100 per hour" scheduled runs per account and "30 per hour" manual/API fires per task — [Cloud scheduled tasks](https://code.claude.com/docs/en/routines.md)
- Remote Control: "available on Pro, Max, Ultra, Team, and Enterprise plans. API keys are not supported"; Team/Enterprise Owner must enable it; "Trusted Devices is currently in beta" — [Remote Control](https://code.claude.com/docs/en/remote-control.md)
- Features requiring a claude.ai subscription (not reachable with a Console API key or third-party provider): cloud sessions, mobile, Slack, Desktop, cloud scheduled tasks, Ultrareview, Code Review, Remote Control, Chrome extension, computer use, Artifacts, voice dictation — [Feature availability](https://code.claude.com/docs/en/feature-availability.md)
- Features working on every provider: CLI and Agent SDK, VS Code and JetBrains extensions, subagents, hooks, commands, skills, CLAUDE.md memory, plugins, MCP servers, checkpoints, sandboxing, Workflows, OpenTelemetry, managed settings file — [Feature availability](https://code.claude.com/docs/en/feature-availability.md)

#### F. Claude Agent SDK (documented inside the Claude Code docs)

| Page | URL | Covers | Verif. |
|---|---|---|---|
| Overview | https://code.claude.com/docs/en/agent-sdk/overview.md | "Build production AI agents with Claude Code as a library"; comparison with CLI, Client SDK, Managed Agents | P |
| Quickstart | https://code.claude.com/docs/en/agent-sdk/quickstart.md | First agent in Python or TypeScript | I |
| Migration guide | https://code.claude.com/docs/en/agent-sdk/migration-guide.md | From the Claude Code SDK packages to the Agent SDK | I |
| Agent loop | https://code.claude.com/docs/en/agent-sdk/agent-loop.md | Message lifecycle, tool execution, context window | I |
| Configuration | https://code.claude.com/docs/en/agent-sdk/configuration.md | Options object, model, environment, limits | I |
| Claude Code features in SDK | https://code.claude.com/docs/en/agent-sdk/claude-code-features.md | Loading project instructions, skills, hooks | I |
| Sessions / session storage | https://code.claude.com/docs/en/agent-sdk/sessions.md ; .../session-storage.md | continue / resume / fork; mirroring transcripts to external stores | I |
| Streaming input / output | https://code.claude.com/docs/en/agent-sdk/streaming-vs-single-mode.md ; .../streaming-output.md | Input modes; real-time output | I |
| Approvals and user input | https://code.claude.com/docs/en/agent-sdk/user-input.md | Surfacing approval requests and questions | I |
| Structured outputs | https://code.claude.com/docs/en/agent-sdk/structured-outputs.md | Validated JSON via JSON Schema, Zod, Pydantic | I |
| Custom tools | https://code.claude.com/docs/en/agent-sdk/custom-tools.md | In-process MCP server tools | I |
| MCP / tool search | https://code.claude.com/docs/en/agent-sdk/mcp.md ; .../tool-search.md | Transports, auth; "thousands of tools" on demand | I |
| Subagents | https://code.claude.com/docs/en/agent-sdk/subagents.md | Defining and invoking subagents | I |
| System prompts | https://code.claude.com/docs/en/agent-sdk/modifying-system-prompts.md | `claude_code` preset vs custom prompt | I |
| Skills / plugins | https://code.claude.com/docs/en/agent-sdk/skills.md ; .../plugins.md | Controlling skills; loading plugins by path | I |
| Permissions / hooks | https://code.claude.com/docs/en/agent-sdk/permissions.md ; .../hooks.md | Modes, `canUseTool`, allow/deny rules; lifecycle hooks | I |
| File checkpointing | https://code.claude.com/docs/en/agent-sdk/file-checkpointing.md | Rewind file changes | I |
| Cost tracking / observability | https://code.claude.com/docs/en/agent-sdk/cost-tracking.md ; .../observability.md | Usage and cost; OpenTelemetry traces/metrics/events | I |
| Todo tracking | https://code.claude.com/docs/en/agent-sdk/todo-tracking.md | Rendering Claude's progress | I |
| Hosting / secure deployment | https://code.claude.com/docs/en/agent-sdk/hosting.md ; .../secure-deployment.md | Subprocess architecture, scaling, multi-tenant isolation; credential and network controls | I |
| TypeScript reference | https://code.claude.com/docs/en/agent-sdk/typescript.md | Full API reference | I |
| Python reference | https://code.claude.com/docs/en/agent-sdk/python.md | Full API reference | I |
| TS V2 session API | https://code.claude.com/docs/en/agent-sdk/typescript-v2-preview.md | Titled "(removed)" in the index | I |

- The Agent SDK is "A library that runs the Claude Code binary, with Claude Code's capabilities, such as built-in tools, permissions, sessions, and hooks"; capabilities listed: built-in tools, hooks, subagents, MCP, permissions, sessions, skills/commands/memory, plugins — [Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview.md)
- "Unless previously approved, Anthropic does not allow third party developers to offer claude.ai login or rate limits for their products, including agents built on the Claude Agent SDK." — [Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview.md)
- Use is "governed by Anthropic's Commercial Terms of Service"; branding: "Claude Agent" allowed, "Claude Code" or "Claude Code Agent" not permitted — [Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview.md)
- Changelogs live on GitHub: https://github.com/anthropics/claude-agent-sdk-typescript/blob/main/CHANGELOG.md and https://github.com/anthropics/claude-agent-sdk-python/blob/main/CHANGELOG.md (linked from the overview; not fetched) — [Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview.md)
- Agent teams are not available in SDK sessions: "In non-interactive mode with the `-p` flag, including Agent SDK sessions, Claude doesn't spawn teammates" — [Agent teams](https://code.claude.com/docs/en/agent-teams.md)

#### G. Claude Developer Platform (platform.claude.com/docs)

| Page | URL | Covers | Status | Verif. |
|---|---|---|---|---|
| Docs index | https://platform.claude.com/llms.txt | Index of platform docs and API reference | n/a | P (first 100k of 102k chars) |
| Models overview | https://platform.claude.com/docs/en/models/overview (also reachable as /docs/en/about-claude/models/overview) | Current lineup, IDs, context, prices, retirement | n/a | P |
| Pricing | https://platform.claude.com/docs/en/about-claude/pricing | All price tables | n/a | P |
| Model deprecations | https://platform.claude.com/docs/en/about-claude/model-deprecations | Lifecycle status and dates | n/a | P |
| Release notes | https://platform.claude.com/docs/en/release-notes/overview | Dated platform changes | n/a | P |
| Managed Agents overview | https://platform.claude.com/docs/en/managed-agents/overview | Hosted agent harness: agent, environment, session, events | **beta**, header `managed-agents-2026-04-01` | P |
| Managed Agents quickstart / sessions / tools / memory / MCP | https://platform.claude.com/docs/en/managed-agents/quickstart ; .../sessions ; .../tools ; .../memory ; .../mcp-connector | Getting started and sub-features | beta | I |
| Agent Skills overview | https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview | Skills concept, progressive disclosure, surfaces, limits | **stable** | P |
| Agent Skills quickstart / best practices / API guide | .../agent-skills/quickstart ; .../agent-skills/best-practices ; https://platform.claude.com/docs/en/build-with-claude/skills-guide | API usage and authoring guidance | stable | I |
| Tool use overview | https://platform.claude.com/docs/en/agents-and-tools/tool-use/overview | Client vs server tools, pricing | none stated | P |
| Tool reference | https://platform.claude.com/docs/en/agents-and-tools/tool-use/tool-reference | Type strings, versions, beta headers for all Anthropic tools | n/a | I |
| Tool runner (SDK) | https://platform.claude.com/docs/en/agents-and-tools/tool-use/tool-runner | SDK-driven tool loop ("beta tool runner" per Agent SDK overview) | beta | I |
| MCP connector | https://platform.claude.com/docs/en/agents-and-tools/mcp-connector | Remote MCP servers from the Messages API | **beta**, headers `mcp-client-2026-09-15`, `mcp-client-2025-11-20` | P |
| Computer use tool | https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool | Screenshot + mouse/keyboard toolset | toolset stable; SDK toolset classes beta | P (truncated) |
| Browser use (SDK) | https://platform.claude.com/docs/en/agents-and-tools/tool-use/browser-use-sdk | Browser and computer use with SDK toolsets | see release notes | I |
| Code execution tool | https://platform.claude.com/docs/en/agents-and-tools/tool-use/code-execution-tool | Sandboxed Bash/Python container | **stable** | P |
| Memory tool | https://platform.claude.com/docs/en/agents-and-tools/tool-use/memory-tool | Client-side file-based memory under `/memories` | **stable** | P |
| Context editing | https://platform.claude.com/docs/en/build-with-claude/context-editing | Clearing tool results / thinking blocks | **beta**, header `context-management-2025-06-27` | P (truncated) |
| Compaction overview | https://platform.claude.com/docs/en/build-with-claude/compaction | Server-side summarisation; on-demand vs threshold | both variants "in beta" | P |
| Compaction sub-pages | .../compaction-on-demand ; .../compaction-background ; .../compaction-threshold ; .../compaction-keep-recent-turns | Each mode | beta | I |
| Prompt caching | https://platform.claude.com/docs/en/build-with-claude/prompt-caching | Automatic and explicit caching | stable | P (truncated) |
| Thinking | https://platform.claude.com/docs/en/build-with-claude/thinking | Adaptive thinking, display, tools, caching | **stable** | P |
| Extended thinking (legacy) | https://platform.claude.com/docs/en/build-with-claude/extended-thinking | Manual `budget_tokens` mode; labelled "(legacy)" in the index | legacy | I |
| Effort | https://platform.claude.com/docs/en/build-with-claude/effort | `output_config.effort` levels and per-model advice | **stable** | P |
| Per-message effort | https://platform.claude.com/docs/en/build-with-claude/effort-per-message | Changing effort mid-conversation | "(beta)" in the index | I |
| Structured outputs | https://platform.claude.com/docs/en/build-with-claude/structured-outputs | `output_config.format`, strict tool use | stable | P (truncated) |
| Batch processing | https://platform.claude.com/docs/en/build-with-claude/batch-processing | Message Batches API | **stable** | P |
| Prompt engineering overview | https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/overview | Entry point | n/a | I |
| Prompting best practices | https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices | Model-specific guidance, tool use, thinking, "Agentic systems" | n/a | P |
| Client SDKs | https://platform.claude.com/docs/en/cli-sdks-libraries/sdks/python.md ; .../sdks/typescript.md | Client SDK pages | n/a | I |

- Managed Agents: "pre-built, configurable agent harness that runs in managed infrastructure"; built-in tools Bash, file operations, web search and fetch, MCP servers; environments are an Anthropic-managed cloud sandbox or a self-hosted sandbox; "Managed Agents are in beta on every model"; on Claude API, Claude Platform on AWS, Claude Models on Google Cloud (Anthropic managed); "not currently eligible for Zero Data Retention or HIPAA"; MCP tunnels and dreaming are "in a more limited research preview"; supports cron "scheduled deployments" — [Managed Agents overview](https://platform.claude.com/docs/en/managed-agents/overview)
- Managed Agents pricing: tokens at model rates plus "$0.08 USD per session-hour" metered on `running` status only; no Batch discount — [Pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- Agent Skills: status "stable"; three loading levels (metadata ~100 tokens, SKILL.md body under 5k tokens, resources as needed); pre-built skills `pptx`, `xlsx`, `docx`, `pdf`; API use requires the code execution tool and runs with "no network access and no runtime package installation"; "Custom Skills do not sync across surfaces"; `name` max 64 chars and cannot contain `anthropic` or `claude`; `description` max 1,024 chars; pre-built document skills "are not available in Claude Code" — [Agent Skills overview](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview)
- Tool taxonomy: client tools with Anthropic schemas are memory, bash, text editor, computer use, browser use; server tools are web search, web fetch, code execution, advisor, tool search, MCP connector — [Tool use overview](https://platform.claude.com/docs/en/agents-and-tools/tool-use/overview)
- MCP connector limitation: "The server must be publicly exposed through HTTP (supports both Streamable HTTP and SSE transports). Local STDIO servers cannot be connected directly"; version `mcp-client-2025-04-04` is deprecated — [MCP connector](https://platform.claude.com/docs/en/agents-and-tools/mcp-connector)
- Computer use versions: `computer_toolset_20260801` (no beta header), `computer_20251124`, `computer_20250124`; "Not available in Managed Agents" — [Computer use tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool) (summary of first 100k chars)
- Code execution versions: `code_execution_20250825` (Bash + files), `code_execution_20260120` (adds REPL state persistence and programmatic tool calling), `code_execution_20260521` (same runtime; describes a 90-second wall-clock limit per Python cell); container data retained up to 30 days — [Code execution tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/code-execution-tool)
- Memory tool: type `memory_20250818`, client-side, commands `view`, `create`, `str_replace`, `insert`, `delete`, `rename`; the API auto-injects a memory protocol instruction; page documents a "Multisession software development pattern" (initializer session, progress log, feature checklist, one feature at a time verified end to end) — [Memory tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/memory-tool)
- Compaction: "replaces the older turns of a conversation with a summary that Claude writes on the server"; on-demand uses beta header `compact-2026-09-04`; "Use on-demand compaction wherever it is available" — [Compaction overview](https://platform.claude.com/docs/en/build-with-claude/compaction)
- Context editing strategies: `clear_tool_uses_20250919` and `clear_thinking_20251015` — [Context editing](https://platform.claude.com/docs/en/build-with-claude/context-editing) (summary of first 100k chars)
- Effort levels `low`, `medium`, `high`, `xhigh`, `max`; `xhigh` is for "Long-running agentic and coding tasks (over 30 minutes) with token budgets in the millions"; "Effort is a behavioral signal, not a strict token budget" — [Effort](https://platform.claude.com/docs/en/build-with-claude/effort)
- Thinking: "On Claude 5 and later models and Claude Mythos Preview, thinking is already on and needs no configuration. `display` defaults to `"omitted"`"; thinking text returned is a summary, not the raw chain of thought — [Thinking](https://platform.claude.com/docs/en/build-with-claude/thinking)
- Batches: limit "100,000 Message requests or 256 MB"; most complete "within 1 hour", 24-hour window; results available 29 days; 50 percent discount — [Batch processing](https://platform.claude.com/docs/en/build-with-claude/batch-processing)
- Prompt caching: automatic (single top-level `cache_control`) or up to 4 explicit breakpoints; TTL 5 minutes default or 1 hour at 2x; minimum cacheable prompt 512 to 4,096 tokens depending on model — [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) (summary of first 100k chars)
- Structured outputs limitations: no recursive schemas or external `$ref`; `additionalProperties` must be `false` — [Structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs) (summary of first 100k chars)
- Prompting best practices "Agentic systems" headings: long-horizon reasoning and state tracking; context awareness and multiwindow workflows; workflows across multiple context windows; state management; balancing autonomy and safety; research and information gathering; subagent orchestration; chain complex prompts; reduce file creation in agentic coding; overeagerness; avoid focusing on passing tests and hardcoding; minimizing hallucinations in agentic coding — [Prompting best practices](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices)

#### H. Anthropic official non-doc material

| Resource | URL | Covers | Verif. |
|---|---|---|---|
| Engineering blog index | https://www.anthropic.com/engineering | 29 articles listed; 24 captured | P |
| Claude Cookbook | https://platform.claude.com/cookbook | Recipes tagged Agent Patterns, Claude Agent SDK, Claude Managed Agents, Skills, Tools, Evals, Observability, etc. | P |
| Anthropic Academy | https://anthropic.skilljar.com/ | 23 courses listed | P (catalogue only; content behind login) |
| System cards | https://www.anthropic.com/system-cards | Index of all model system cards | P |
| Usage Policy | https://www.anthropic.com/legal/aup | Effective 12 November 2026 | P |
| Agent SDK demos | https://github.com/anthropics/claude-agent-sdk-demos | Example agents (linked from SDK overview) | not fetched |
| Skills repo | https://github.com/anthropics/skills | Open-source skills incl. the Claude API skill (linked from Skills overview) | not fetched |
| Harness blog post | https://claude.com/blog/a-harness-for-every-task-dynamic-workflows-in-claude-code | "how the Claude Code team uses dynamic workflows" (linked from SDK overview) | not fetched |

- Engineering articles from 2026 (title, date): Building strong safety evaluations (Nov 13); The components of agent memory (Nov 6); Redesigning source control at Anthropic (Oct 13); How we contain Claude across products (May 25); An update on recent Claude Code quality reports (Apr 23); Scaling Managed Agents: Decoupling the brain from the hands (Apr 8); How we built Claude Code auto mode: a safer way to skip permissions (Mar 25); Harness design for long-running application development (Mar 24); Eval awareness in Claude Opus 4.6's BrowseComp performance (Mar 6); Building a C compiler with a team of parallel Claudes (Feb 5); Quantifying infrastructure noise in agentic coding evals (Feb 5); Designing AI-resistant technical evaluations (Jan 21); Demystifying evals for AI agents (Jan 9) — [Anthropic Engineering](https://www.anthropic.com/engineering)
- Earlier foundational articles on the same index: Effective harnesses for long-running agents (Nov 26, 2025); Introducing advanced tool use (Nov 24, 2025); Code execution with MCP (Nov 4, 2025); Beyond permission prompts (Oct 20, 2025); Equipping agents for the real world with Agent Skills (Oct 16, 2025); Effective context engineering for AI agents (Sep 29, 2025); Writing effective tools for agents (Sep 11, 2025); How we built our multi-agent research system (Jun 13, 2025) — [Anthropic Engineering](https://www.anthropic.com/engineering)
- Cookbook agent recipes named: "The chief of staff agent", "Hosting your agent", "Building a session browser", "Orchestrate subagents at scale with dynamic workflows" (Agent SDK); "Iterate on a failing test suite", "Build agents that remember your users", "Multiagent: coordinate a specialist team", "Budgets: cap what a session can spend" (Managed Agents); "Introduction to Claude Skills", "Building custom Skills for Claude"; "Programmatic tool calling", "Automatic context compaction", "Context engineering: memory, compaction, and tool clearing" — [Claude Cookbook](https://platform.claude.com/cookbook)
- Academy courses relevant to agentic development: Claude Code 101, Claude Code in Action, Claude Platform 101, Building with the Claude API, Introduction to Model Context Protocol, Model Context Protocol: Advanced Topics, Introduction to agent skills, Introduction to subagents — [Anthropic Academy](https://anthropic.skilljar.com/)
- System cards exist for Claude Fable 5.2 and Mythos 5.2 (November 2026), Haiku 5.5 (October 2026), Sonnet 5.5 and Opus 5.5 (September 2026), Fable 5.1 and Mythos 5.1 (September 2026), Opus 5 (July 2026), Sonnet 5 and Fable 5 / Mythos 5 (June 2026), Opus 4.8 (May 2026), Opus 4.7 and Mythos Preview (April 2026), Sonnet 4.6 and Opus 4.6 (February 2026) — [System cards](https://www.anthropic.com/system-cards)
- Usage Policy (effective November 12, 2026), agent-relevant points: "Users are responsible for ensuring that agents they build or deploy" comply, including actions through tools, browsers or connected systems; consumer-facing agents must disclose AI at least at session start or in the interface; high-risk recommendations (legal, medical, credit, employment, housing) need review by a qualified person before use; high-risk physical actions need a qualified individual able to observe and stop equipment, with limits enforced by a controller independent of model output — [Usage Policy](https://www.anthropic.com/legal/aup) (summary)

### Inferences
- The autonomy stack a practitioner can assemble entirely from documented, non-preview parts is: auto permission mode + sandboxed Bash + hooks (deterministic gates) + subagents + dynamic workflows + headless `claude -p --bare` or the Agent SDK + GitHub Actions. Agent teams, agent view, projects and cloud scheduled tasks all carry a pre-GA label and should be treated as subject to change.
- Dynamic workflows are the only documented multi-agent mechanism that is both label-free and available in headless/SDK runs; agent teams are explicitly excluded from `-p` and SDK sessions. For a scripted "software factory", workflows (or an external orchestrator calling the SDK) are the supported path.
- Anthropic documents three distinct agent-hosting models with different billing and auth: Agent SDK (your process, API key, Commercial Terms), Managed Agents (Anthropic-hosted or self-hosted sandbox, beta, session-hour fee), and Claude Code cloud sessions (subscription-only, no API-key access).
- The Agent SDK docs moved under code.claude.com; the platform `llms.txt` contains no "Agent SDK" entry, only client SDK pages.

### Gaps
- Roughly 150 Claude Code pages were verified only through the index (marked I); their status labels were not individually checked, so "none stated" for those rows means "not stated in the index line".
- Hooks, permission modes, sandboxing, skills, subagents and model-config pages exceed the fetch window; only their first 100k characters were summarised, so lists such as hook events and frontmatter fields may be incomplete.
- Plugins overview, mods, checkpointing, output styles, desktop, IDE and GitHub Actions/GitLab pages were not opened; details beyond the index description are unverified.
- The "building with Claude" agent guides requested in the brief were not found as a distinct section in the truncated platform index; the closest verified pages are tool-use "How tool use works" / "Tutorial: Build a tool-using agent" (linked from the tool-use overview, not fetched).
- Engineering blog: the fetch summary reported article paths under `/research/...`, which could not be confirmed; only the index URL is cited. Five of 29 listed articles were not captured.

---

## What are the current Claude models, IDs, context windows and prices as listed officially today?

### Takeaway
As of 14 November 2026 the "latest models" table lists Claude Fable 5.2 ($8/$40), Opus 5.5 ($4/$20), Sonnet 5.5 ($2/$10) and Haiku 5.5 (from $0.10/$0.50), all with 1M-token context, 128K max output and a June 2026 knowledge cutoff. Opus 5.5 is the documented default recommendation and the Claude Code default.

### Cited Findings

Latest models — [Models overview](https://platform.claude.com/docs/en/models/overview):

| | Fable 5.2 | Opus 5.5 | Sonnet 5.5 | Haiku 5.5 |
|---|---|---|---|---|
| Claude API ID | `claude-fable-5-2` | `claude-opus-5-5` | `claude-sonnet-5-5` | `claude-haiku-5-5` |
| Described as | "demanding reasoning and long-horizon agentic work" | "long-running agentic coding and knowledge work" | "best combination of speed and intelligence" | "high-volume, latency-sensitive tasks" |
| Price (input / output per MTok) | $8 / $40 | $4 / $20 | $2 / $10 | from $0.10 / $0.50 |
| Context window | 1M | 1M | 1M | 1M |
| Max output | 128K | 128K | 128K | 128K |
| Thinking | Adaptive (always on) | Adaptive (always on) | Adaptive | Adaptive |
| Default effort (API) | `high` | `medium` | `high` | `medium` |
| Knowledge cutoff | Jun 2026 | Jun 2026 | Jun 2026 | Jun 2026 |
| Retirement not sooner than | 9 Nov 2027 | 22 Sep 2027 | 28 Sep 2027 | 7 Oct 2027 |
| Bedrock ID | `global.anthropic.claude-fable-5-2` | `anthropic.claude-opus-5-5` | `anthropic.claude-sonnet-5-5` | `anthropic.claude-haiku-5-5` |

- "If you're unsure which model to use, start with Claude Opus 5.5 for most workloads. Use Claude Fable 5.2 for demanding reasoning and long-horizon agentic work, or when your evals on Claude Opus 5.5 at higher effort still fall short." — [Models overview](https://platform.claude.com/docs/en/models/overview)
- "Every Claude model ID is a pinned snapshot, including the dateless IDs used from the 4.6 generation on." — [Models overview](https://platform.claude.com/docs/en/models/overview)
- 1M tokens "is roughly 555k words ... on the current tokenizer (introduced with Claude Opus 4.7)"; the newer tokenizer "produces approximately 30% more tokens for the same text" — [Models overview](https://platform.claude.com/docs/en/models/overview); [Pricing](https://platform.claude.com/docs/en/about-claude/pricing)

Full price table (USD per MTok) — [Pricing](https://platform.claude.com/docs/en/about-claude/pricing); context/max output from [Models overview](https://platform.claude.com/docs/en/models/overview):

| Model | Input | 5m cache write | 1h cache write | Cache hit | Output | Context / max out |
|---|---|---|---|---|---|---|
| Fable 5.2; Mythos 5.2 (limited availability) | $8 | $10 | $16 | $0.20 | $40 | 1M / 128K |
| Fable 5.1; Mythos 5.1 (limited) | $10 | $12.50 | $20 | $0.25 | $50 | 1M / 128K |
| Fable 5; Mythos 5 (limited) | $10 | $12.50 | $20 | $1 | $50 | 1M / 128K |
| Opus 5.5 | $4 | $5 | $8 | $0.20 | $20 | 1M / 128K |
| Opus 5, 4.8, 4.7, 4.6 | $5 | $6.25 | $10 | $0.50 | $25 | 1M / 128K |
| Opus 4.5 | $5 | $6.25 | $10 | $0.50 | $25 | 200K / 64K |
| Sonnet 5.5 | $2 | $2.50 | $4 | $0.10 | $10 | 1M / 128K |
| Sonnet 5 | $2 | $2.50 | $4 | $0.20 | $10 | 1M / 128K |
| Sonnet 4.6 | $3 | $3.75 | $6 | $0.30 | $15 | 1M / 128K |
| Sonnet 4.5 (deprecated) | $3 | $3.75 | $6 | $0.30 | $15 | 200K / 64K |
| Haiku 5.5, prompts up to 100,000 tokens | $0.10 | $0.125 | $0.20 | $0.01 | $0.50 | 1M / 128K |
| Haiku 5.5, prompts over 100,000 tokens | $0.50 | $0.625 | $1 | $0.05 | $2.50 | 1M / 128K |
| Haiku 4.5 | $1 | $1.25 | $2 | $0.10 | $5 | 200K / 64K |

- Cache-hit multipliers: 0.025x on Fable/Mythos 5.2 and 5.1, 0.05x on Opus 5.5 and Sonnet 5.5, 0.1x elsewhere — [Pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- Batch API: "50 percent discount on both input and output tokens" (e.g. Opus 5.5 $2 / $10, Fable 5.2 $4 / $20) — [Pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- Long context: "Claude 4.6 and later models (except Claude Haiku 5.5) ... include the full 1M token context window at standard pricing" — [Pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- Fast mode: "up to 2.5x higher output tokens per second at premium pricing"; Fable 5.2 $16 / $80, Opus 5.5 $8 / $40, Opus 5 and 4.8 $10 / $50; "in research preview for Claude Opus 5 and deprecated for Claude Opus 4.8"; not available with Batch — [Pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- Data residency: `inference_geo: "us"` applies a 1.1x multiplier on Claude 4.6 and later — [Pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- Tool charges: web search "$10 USD per 1,000 searches"; web fetch no additional charge; code execution free when used with web search/fetch, otherwise 1,550 free hours per month then "$0.05 USD per hour, per container" — [Pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- Sonnet 5's $2/$10 introductory price "is now the standard price"; the planned increase to $3/$15 on 1 September 2026 "will not occur" — [Pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- Lifecycle: `claude-sonnet-4-5-20250929` Deprecated (30 Sep 2026), retiring 30 Nov 2026; `claude-mythos-preview` Deprecated (9 Jun 2026); `claude-opus-4-1-20250805` Retired 5 Aug 2026; `claude-opus-4-20250514` and `claude-sonnet-4-20250514` Retired 15 Jun 2026; `claude-3-haiku-20240307` Retired 20 Apr 2026; `claude-opus-4-5-20251101` Active, retirement "Not sooner than November 24, 2026"; `claude-haiku-4-5-20251001` Active, "Not sooner than October 15, 2026" — [Model deprecations](https://platform.claude.com/docs/en/about-claude/model-deprecations)
- `temperature`, `top_p`, `top_k` are "Removed in API version `2026-10-21`" (returns a 400 error) — [Model deprecations](https://platform.claude.com/docs/en/about-claude/model-deprecations)
- Claude Code aliases: `fable` = Fable 5.2; `opus` / `best` = Opus 5.5 on the Anthropic API; `sonnet` = Sonnet 5.5; `haiku`; `opusplan` = Opus in plan mode, Sonnet for execution; `sonnet[1m]` / `opus[1m]`. Default model is Opus 5.5 on all plans and most providers ("Microsoft Foundry defaults to Sonnet 4.5"); "No Fable model is a default on any plan" — [Model configuration](https://code.claude.com/docs/en/model-config.md) (summary of first 100k chars)
- Claude Code effort defaults: `medium` for Fable 5.2, Opus 5.5, Sonnet 5.5 and Haiku 5.5; `xhigh` for Opus 4.7; `high` for other models — [Model configuration](https://code.claude.com/docs/en/model-config.md) (summary); the API defaults differ for Fable 5.2 and Sonnet 5.5 (`high`) per [Models overview](https://platform.claude.com/docs/en/models/overview)

### Inferences
- Claude Code and the raw API apply different default effort levels to the same model (e.g. Fable 5.2 and Sonnet 5.5 are `high` on the API but reported as `medium` in Claude Code), so a harness that moves between `claude -p` and direct API calls should set effort explicitly.
- Haiku 5.5 is the only current model with length-tiered pricing (5x above 100,000 prompt tokens); agent designs that feed large contexts to Haiku subagents lose most of its price advantage.
- Mythos-line models share Fable pricing but are gated ("limited availability" via verification programmes), so the practical top tier for general users is Fable 5.2.

### Gaps
- Subscription plan prices (Pro, Max, Ultra, Team, Enterprise) are on https://claude.com/pricing, which was not fetched; only API prices are verified.
- Per-model overview pages (e.g. https://platform.claude.com/docs/en/models/fable-5-2/overview) and migration guides were not opened.
- Bedrock and Google Cloud prices are set by those providers and were not checked.
- The model-config page was truncated; the exact Bedrock/Vertex alias resolution table was not read.

---

## What changed in the docs/features during 2026 that a practitioner must know?

### Takeaway
2026 brought nine model launches (Opus 4.6 through Fable 5.2), the removal of manual extended thinking and sampling parameters, a new tokenizer (~30% more tokens), Managed Agents (beta since April), GA for Agent Skills / Files API / computer-use toolset in August, and in Claude Code the shift to auto mode by default, dynamic workflows, native AGENTS.md reading, mods, and the routines-to-scheduled-tasks rename.

### Cited Findings

Platform timeline — all from [Claude Platform release notes](https://platform.claude.com/docs/en/release-notes/overview) (entries from April 16 onward are from a summarised read; January to April 14 entries were read verbatim):

- **Jan 5**: Claude Opus 3 retired. **Jan 12**: `console.anthropic.com` redirects to `platform.claude.com`. **Jan 29**: structured outputs out of beta; `output_format` moved to `output_config.format`.
- **Feb 5**: Claude Opus 4.6 launched; adaptive thinking recommended, manual `budget_tokens` thinking "deprecated", no assistant prefill; effort parameter no longer needs a beta header; compaction API launched in beta; `inference_geo` data residency; 1M context beta for Opus 4.6.
- **Feb 7**: fast mode research preview (Opus 4.6). **Feb 17**: Claude Sonnet 4.6; code execution free with web search/fetch; web search, programmatic tool calling, code execution, web fetch, tool search and memory tool "no longer require a beta header". **Feb 19**: automatic prompt caching; Sonnet 3.7 and Haiku 3.5 retired.
- **Mar 13**: 1M context out of beta for Opus 4.6 and Sonnet 4.6 at standard pricing. **Mar 16**: `thinking.display: "omitted"`. **Mar 18**: Models API capability fields. **Mar 30**: 300k batch output beta (`output-300k-2026-03-24`).
- **Apr 7**: Claude Mythos Preview as gated research preview (Project Glasswing). **Apr 8**: "Claude Managed Agents in beta" (`managed-agents-2026-04-01`) and the `ant` CLI. **Apr 9**: advisor tool beta (`advisor-tool-2026-03-01`). **Apr 14**: Sonnet 4 and Opus 4 deprecation. **Apr 16**: Claude Opus 4.7 with `xhigh` effort, task budgets beta (`task-budgets-2026-03-13`), high-resolution images. **Apr 23**: memory for Managed Agents (beta). **Apr 29**: Claude API skill released. **Apr 30**: 1M context beta retired for Sonnet 4.5 and Sonnet 4.
- **May 6**: Managed Agents multiagent orchestration and Outcomes (beta); webhooks; Dreams research preview. **May 11**: Claude Platform on AWS launched. **May 19**: MCP tunnels research preview; self-hosted sandboxes. **May 28**: Claude Opus 4.8; mid-conversation system messages.
- **Jun 9**: Claude Fable 5 and Mythos 5 launched; tokenizer change (~30% more tokens); refusal `fallbacks` beta; 30-day retention. **Jun 15**: Sonnet 4 and Opus 4 retired. **Jun 26**: rate-limit tiers consolidated into Start, Build, Scale. **Jun 30**: Claude Sonnet 5 launched; "Manual extended thinking removed (400)".
- **Jul 24**: Claude Opus 5 launched; mid-conversation tool changes beta. **Aug 5**: Opus 4.1 retired. **Aug 7**: Managed Agents session budgets, session advisor, GitHub-loaded skills. **Aug 18**: Workbench renamed Playground. **Aug 19**: computer use toolset out of beta (`computer_toolset_20260801`), browser use tool launched, "Files API out of beta", "Agent Skills and Skills API out of beta". **Aug 20**: Python SDK v1.0.
- **Sep 1**: Fable 5.1 and Mythos 5.1; per-message effort beta. **Sep 10**: `auto` permission policy for Managed Agents. **Sep 14**: compaction on demand beta (`compact-2026-09-04`). **Sep 22**: Claude Opus 5.5 ($4/$20); inline tools beta. **Sep 23**: cache diagnostics out of beta. **Sep 28**: Claude Sonnet 5.5. **Sep 30**: Sonnet 4.5 deprecated (retires Nov 30, 2026).
- **Oct 7**: Claude Haiku 5.5 launched. **Oct 9**: dynamic workflows for Managed Agents (beta). **Oct 14**: OpenTelemetry export (beta). **Oct 21**: API version `2026-10-21`; new SDK majors (Python 2.0.0, TypeScript 1.0.0) under Apache 2.0. **Oct 22**: Claude Models on Google Cloud (Anthropic managed) launched. **Oct 28**: max request size raised from 32 MB to 128 MB.
- **Nov 9**: Claude Fable 5.2 and Mythos 5.2 launched; `computer_20251124` returns 400 except on Bedrock; fast mode launched with `speed: "fast"`. **Nov 12**: self-hosted Claude Managed Agents launched (access by request).

Claude Code changes — sourced from the feature pages (the changelog itself is too long to read in full):

- Auto mode is the starting mode for terminal and VS Code sessions from v2.1.283; earlier availability needed v2.1.228+ — [Permission modes](https://code.claude.com/docs/en/permission-modes.md) (summary)
- `claude -p` starts in Manual mode from v2.1.302 when nothing sets a mode — [Headless](https://code.claude.com/docs/en/headless.md)
- Native AGENTS.md reading from v2.1.277 — [Memory](https://code.claude.com/docs/en/memory.md)
- Cloud "routines" renamed to "scheduled tasks"; the old name persists in the `/fire` endpoint path and beta header — [Cloud scheduled tasks](https://code.claude.com/docs/en/routines.md)
- `--remote` is now "a deprecated alias for `--cloud`" — [Cloud sessions](https://code.claude.com/docs/en/claude-code-on-the-web.md)
- Custom commands merged into skills — [Skills](https://code.claude.com/docs/en/skills.md) (summary)
- "Ultra is the new name for the Max 20x plan, and Max is the new name for Max 5x." — [Feature availability](https://code.claude.com/docs/en/feature-availability.md)
- Google's "Vertex AI" is referred to as "Google Cloud's Agent Platform, formerly Vertex AI" — [Claude Code llms.txt](https://code.claude.com/docs/llms.txt)
- TypeScript SDK V2 session API is listed as "(removed)" — [Claude Code llms.txt](https://code.claude.com/docs/llms.txt)
- `teammateDefaultModel` removed in v2.1.234; cross-session messaging requires v2.1.224+ — [Agent teams](https://code.claude.com/docs/en/agent-teams.md); [Feature availability](https://code.claude.com/docs/en/feature-availability.md)
- Changelog, 6 to 13 Nov 2026 (v2.1.319 to 2.1.325): Code Mode added as "experimental opt-in" (2.1.323); Claude Fable 5.2 added as default Fable model (2.1.321); MCP tasks in the terminal (2.1.319); `permissions.denyInsteadOfPrompting` (2.1.319); MCP v1 client removed (2.1.323); `subagentStatusLine` removed (2.1.323); plugin `engines["claude-code"]` version range (2.1.323); scheduled tasks and `/loop` ask before running a skill that declares `allowed-tools` or hooks (2.1.325) — [Changelog](https://code.claude.com/docs/en/changelog.md) (summary of newest entries)
- Anthropic published a postmortem titled "An update on recent Claude Code quality reports" on 23 April 2026 — [Anthropic Engineering](https://www.anthropic.com/engineering)
- Usage Policy revised with an effective date of 12 November 2026 — [Usage Policy](https://www.anthropic.com/legal/aup)
- MCP specification's current schema revision is dated `2026-07-28`; the base protocol is described as "Stateless, self-contained requests" with "Per-request capability negotiation" — [MCP specification](https://modelcontextprotocol.io/specification/latest)

### Inferences
- Any harness code written against early-2026 APIs is likely broken in three ways: `thinking: {type: "enabled", budget_tokens}` is rejected on Sonnet 5 and later, `temperature`/`top_p`/`top_k` are rejected under API version `2026-10-21`, and assistant prefill is unsupported since Opus 4.6.
- Token budgets and cost estimates calibrated before June 2026 understate usage by roughly 30% on current models because of the tokenizer change, partly offset by lower list prices on Opus 5.5 and Sonnet 5.5.
- The August 2026 GA of Skills and the Files API, plus the removal of beta headers on memory, code execution and web tools in February, means the main still-beta pieces of the platform agent stack are Managed Agents, the MCP connector, context editing and compaction.
- Opus 4.5 and Haiku 4.5 are past or at their earliest permitted retirement dates (Nov 24 and Oct 15, 2026) yet still listed Active; pipelines pinned to them should plan migration.

### Gaps
- The Claude Code changelog is ~1.27 million characters; only the newest ~100k (versions 2.1.319 to 2.1.325) was read. Introduction dates for agent teams, dynamic workflows, mods, agent view, channels, `/goal`, advisor and self-hosted environments could not be established from the changelog.
- The Agent SDK changelogs on GitHub were not fetched, so SDK-specific breaking changes in 2026 are not catalogued.
- Platform release-note entries from 16 April onward come from a model-generated summary of the page, not a verbatim read; individual wording should be re-checked before quoting.
- What changed in the Usage Policy revision of 12 November 2026 versus the prior version was not determined.

---

## What does each competing vendor document that Claude Code does not have an equivalent for (and vice versa)?

### Takeaway
By late 2026 the vendors' documented feature sets have largely converged on the same primitives (AGENTS.md or equivalent, skills, subagents, hooks, MCP, sandboxing, cloud agents, scheduled runs). The clearest documented differences are spec-driven workflows as a first-class artefact (Kiro specs, GitHub Spec Kit), graph/durable-execution frameworks (LangGraph, Microsoft Agent Framework, Google ADK) and A2A interoperability on the competitor side; and, on Claude's side, a classifier-based auto permission mode, script-defined dynamic workflows scaling to 1,000 agents, agent teams, mods and plugin evals.

### Cited Findings

#### Open standards

| Standard | URL | What the page states | Verif. |
|---|---|---|---|
| Model Context Protocol spec | https://modelcontextprotocol.io/specification/latest | Authoritative requirements based on schema `2026-07-28`; JSON-RPC 2.0; hosts, clients, servers; server features Resources, Prompts, Tools; client feature Elicitation; utilities for configuration, progress, cancellation, errors; opt-in extensions Tasks, Skills over MCP, MCP Apps | P |
| MCP docs index | https://modelcontextprotocol.io/llms.txt | Index referenced by the spec page | not fetched |
| Agent Skills specification | https://agentskills.io/specification | SKILL.md format: required `name` (max 64 chars, lowercase/digits/hyphens, must match directory) and `description` (max 1024); optional `license`, `compatibility` (max 500), `metadata`, `allowed-tools` (Experimental); optional `scripts/`, `references/`, `assets/`; keep SKILL.md under 500 lines; validator `skills-ref validate` | P |
| AGENTS.md | https://agents.md/ | Open Markdown format for agent instructions; "Over 60,000 open-source projects"; stewarded by the Agentic AI Foundation under the Linux Foundation; nearest file wins; no required fields | P |
| A2A protocol | https://a2a-protocol.org/latest/ | "An open protocol enabling communication and interoperability between opaque agentic applications"; current spec A2A v1.0; Apache 2.0; Linux Foundation governance, now within the Agentic AI Foundation; SDKs for Python, Go, Java, JavaScript, C#/.NET, Rust | P |
| Agentic AI Foundation | https://aaif.io/ ; https://aaif.io/about | Neutral foundation under The Linux Foundation hosting MCP, goose, AGENTS.md, A2A, agentgateway; Platinum members AWS, Anthropic, Block, Bloomberg, Cloudflare, Google, Microsoft, OpenAI; Governing Board chaired by David Nalley (AWS); Technical Committee chaired by David Soria Parra (Anthropic); eight working groups | P |

- MCP "takes some inspiration from the Language Server Protocol"; tool annotations "should be considered untrusted, unless obtained from a trusted server"; "Hosts must obtain explicit user consent before invoking any tool" — [MCP specification](https://modelcontextprotocol.io/specification/latest)
- MCP extensions: Tasks ("Asynchronous execution of long-running operations, with polling, mid-flight input, and durable handles"), Skills over MCP (a working group), MCP Apps (inline UI) — [MCP specification](https://modelcontextprotocol.io/specification/latest)
- Agents named as AGENTS.md supporters: Codex, Jules, Factory, Aider, goose, opencode, Zed, Warp, VS Code, Devin, Junie, Amp, Cursor, RooCode, Gemini CLI, Kilo Code, Windsurf, GitHub Copilot's coding agent — [AGENTS.md](https://agents.md/) (summary). Claude Code is not in that list but documents its own AGENTS.md support — [Memory](https://code.claude.com/docs/en/memory.md)
- "MCP connects agents to tools, APIs, and data, while A2A connects them to other agents" — [A2A protocol](https://a2a-protocol.org/latest/) (summary)
- Claude Code's own statement on non-Claude workers: "In every approach the workers are Claude sessions. To involve a different tool, expose it to Claude as an MCP server." — [Run agents in parallel](https://code.claude.com/docs/en/agents.md)

#### Other vendors' official agentic-coding docs

| Vendor / product | URL | What the docs cover | Status words seen | Verif. |
|---|---|---|---|---|
| OpenAI Codex | https://learn.chatgpt.com/docs (redirected from https://developers.openai.com/codex, HTTP 308) | Surfaces: ChatGPT desktop/mobile/web, Codex CLI, IDE extension, Codex Cloud; developer options Codex SDK, App Server, GitHub Action, non-interactive mode; features AGENTS.md, skills and plugins, subagents, sandboxing, permission/approval modes, MCP, scheduled tasks (automations), hooks, memories, browser, computer use | "Beta" (GitLab integration), "Preview", a "Feature Maturity" page | P |
| OpenAI Agents SDK | https://openai.github.io/openai-agents-python/ | Python framework: agents, handoffs / agents-as-tools, guardrails, sessions, tracing, MCP tool calling, human-in-the-loop, sandbox agents, realtime and voice agents | none stated | P |
| Google Gemini CLI | https://geminicli.com/docs/ | Extensions, Agent Skills, checkpointing, headless mode, hooks, IDE integration, MCP servers, model routing, plan mode, subagents, remote subagents, rewind, sandboxing, telemetry, token caching, GEMINI.md, policy engine | flask marker on Auto Memory, Git worktrees, Model steering, Notifications, Plan mode, Subagents, Remote subagents | P |
| Google Jules | https://jules.google/docs/ | "experimental coding agent"; GitHub-connected; each task in a cloud VM; plan approval before changes; reads AGENTS.md; Jules Tools CLI, REST API, scheduled tasks | "experimental" | P |
| Google ADK | https://adk.dev/ (redirected from https://google.github.io/adk-docs/, HTTP 301) | Open-source agent framework; Python, TypeScript, Go, Java, Kotlin; LLM agents, workflow agents (sequential, parallel, loop), custom agents, graph-based workflows; MCP and OpenAPI tools; A2A; sessions, state, memory; evaluation with user simulation; deploy to Agent Runtime, Cloud Run, GKE | "ADK 2.0"; TypeScript 2.0 "generally available" | P |
| GitHub Copilot cloud agent | https://docs.github.com/en/copilot/concepts/agents/coding-agent/about-coding-agent | Background agent on GitHub.com / Mobile that researches, plans and opens PRs; runs in a cloud sandbox, a GitHub Actions-based environment or a remote custom environment; custom instructions, MCP servers, custom agents, skills, hooks; one branch and one PR per task; firewall allowlists | Product now called "Copilot cloud agent" / "Copilot in the cloud"; new experience "requires a paid plan starting October 28, 2026" | P |
| GitHub Spec Kit | https://github.com/github/spec-kit | Open-source toolkit for spec-driven development; commands `/speckit-constitution`, `/speckit-specify`, `/speckit-plan`, `/speckit-tasks`, `/speckit-implement`, `/speckit-converge`; install `uv tool install specify-cli`, `specify init <project> --integration copilot`; Python 3.11+; MIT | none stated | P |
| Cursor | https://cursor.com/docs ; index https://cursor.com/llms.txt | Agent overview, cloud agents and automations, CLI incl. headless, rules, MCP, hooks, skills, subagents, Bugbot, worktrees, plan mode, run modes (agent security), TypeScript and Python SDKs | none found on the pages read | P (landing + index) |
| Amazon Kiro | https://kiro.dev/docs/ | "One agent harness" across IDE, CLI (headless, CI), Web (multi-repo, opens PRs) and Crew (personal agent with scheduling); shared `.kiro/` config; Specs (requirements, design, tasks), Steering, Hooks, MCP, Powers, autonomous mode | "IDE 1.x", "Experimental" sections, "preview" (Enterprise Management) | P |
| LangGraph | https://docs.langchain.com/oss/python/langgraph/overview | "Low-level orchestration framework and runtime for long-running, stateful agents"; graphs of state, nodes, edges; durable execution, streaming, human-in-the-loop interrupts, persistence/checkpointing, short- and long-term memory; Deep Agents adds planning, subagents, filesystem tools; LangSmith Agent Server for deployment | none stated | P |
| Microsoft Agent Framework | https://learn.microsoft.com/en-us/agent-framework/overview/agent-framework-overview | .NET, Python, Go; Agents, "Harness Agent" (planning and todo tracking, context compaction, file access and memory, don't-ask-again tool approval, observability), Workflows (functional and graph-based), Integrations; "direct successor" to Semantic Kernel and AutoGen; MCP clients; supports Anthropic models; page dated 2026-10-23 | Go "in public preview"; .NET sample installs with `--prerelease` | P |

Cursor page URLs from its index — [Cursor llms.txt](https://cursor.com/llms.txt): agent overview https://cursor.com/docs/agent/overview.md ; cloud agent https://cursor.com/docs/cloud-agent.md ; automations https://cursor.com/docs/cloud-agent/automations.md ; CLI https://cursor.com/docs/cli/overview.md ; headless https://cursor.com/docs/cli/headless.md ; rules https://cursor.com/docs/rules.md ; MCP https://cursor.com/docs/mcp.md ; hooks https://cursor.com/docs/hooks.md ; skills https://cursor.com/docs/skills.md ; subagents https://cursor.com/docs/subagents.md ; Bugbot https://cursor.com/docs/bugbot.md ; worktrees https://cursor.com/docs/configuration/worktrees.md ; plan mode https://cursor.com/docs/agent/plan-mode.md ; run modes https://cursor.com/docs/agent/security/run-modes.md ; SDKs https://cursor.com/docs/sdk/typescript.md and https://cursor.com/docs/sdk/python.md ; Agent SDK https://cursor.com/docs/agent-sdk.md (index only).

Codex page paths from its docs landing page — [Codex docs](https://learn.chatgpt.com/docs): /codex/agent-configuration/agents-md ; /codex/skills-and-plugins ; /codex/build-plugins ; /codex/sandboxing ; /codex/permission-modes ; /codex/extend/mcp ; /codex/automations ; /codex/hooks ; /codex/customization/memories ; /codex/pricing ; /codex/security-administration (paths as listed on the landing page; individual pages not opened).

Further facts:
- Gemini CLI docs state it "has not been optimized for Gemini 4 Argon" and recommend Antigravity for that model; "Unpaid tier and Google One users were transitioned to Antigravity CLI on June 18, 2026" — [Gemini CLI docs](https://geminicli.com/docs/) (summary)
- Codex docs name GPT-6 in API links — [Codex docs](https://learn.chatgpt.com/docs) (summary)
- Copilot Actions-based sessions "are limited to one repository and a 59-minute maximum"; compute draws "on a monthly GitHub account allowance, separate from AI credits" — [About Copilot cloud agent](https://docs.github.com/en/copilot/concepts/agents/coding-agent/about-coding-agent) (summary)
- Microsoft Agent Framework: "If you can write a function to handle the task, do that instead of using an AI agent."; Microsoft ships an `agent-framework-builder-python` skill for "GitHub Copilot, Claude Code, Cursor, Codex, or another compatible coding agent" — [Agent Framework overview](https://learn.microsoft.com/en-us/agent-framework/overview/agent-framework-overview)

Claude-side features used for the comparison (all cited in the first section): classifier-reviewed `auto` mode; dynamic workflows with up to 1,000 agents per run; agent teams with mailbox messaging; mods; `claude plugin eval`; Remote Control; self-hosted environments; `/goal`; channels; advisor; Code Mode — [Claude Code llms.txt](https://code.claude.com/docs/llms.txt); [Dynamic workflows](https://code.claude.com/docs/en/workflows.md); [Permission modes](https://code.claude.com/docs/en/permission-modes.md)

### Inferences
Documented by competitors, with no equivalent found in the Claude Code docs index:
- **Spec artefacts as a product primitive.** Kiro's Specs (requirements, design, tasks) and GitHub Spec Kit's constitution / specify / plan / tasks / implement commands define a persistent spec pipeline. Claude Code documents plan mode and "Review against your spec" in best practices, but no page in its index defines a spec file format or spec workflow.
- **Graph-defined, durable agent runtimes.** LangGraph, ADK (graph-based workflows) and Microsoft Agent Framework (graph-based workflows with state management) expose explicit graphs with checkpointed state. Claude Code's dynamic workflows are plain JavaScript scripts with replay-based resume inside a session, and the docs state "No mid-run user input".
- **Agent-to-agent interoperability (A2A).** ADK documents A2A support; no Claude Code or Claude platform page in either index mentions A2A, and Claude Code's stated route for non-Claude workers is MCP.
- **Model-agnostic harnesses.** Microsoft Agent Framework, ADK, LangGraph and the OpenAI Agents SDK document multiple model providers; the Claude Agent SDK runs the Claude Code binary and is Claude-only.
- **Voice/realtime agents** (OpenAI Agents SDK) and **remote subagents** (Gemini CLI) appear as named features without a matching page in the Claude Code index (Claude Code has voice dictation for prompts only).
- **Multi-repo web agent and "Crew" personal agent** (Kiro) and **Bugbot** (Cursor) are productised differently; the nearest Claude equivalents are Projects (public beta) and managed Code Review (Team/Enterprise).

Documented by Claude Code, with no equivalent found on the competitor pages read (weak evidence, since only landing pages were read for most vendors):
- A classifier-model permission mode that is the default starting mode, with an admin-configurable trust policy.
- Script-authored orchestration at the scale of hundreds of agents with built-in adversarial cross-checking, usage-limit pausing and a size guideline.
- Agent teams with peer-to-peer mailboxes and a shared task list.
- Mods (UI panes, commands and tool-call rules written against a mods API) and a plugin eval runner with CI gating.
- Remote Control of a local session from mobile, and self-hosted runners for cloud sessions.
- An executor/advisor model pairing exposed both as an API tool and a Claude Code setting.

Convergence: AGENTS.md, skills (agentskills.io format), subagents, hooks, MCP, sandboxing, plan mode, cloud agents and scheduled runs now appear in the docs of Codex, Gemini CLI, Cursor, Copilot and Kiro as well as Claude Code. Portability of instructions and skills across tools is therefore plausible, while hooks, permissions and orchestration remain vendor-specific.

### Gaps
- For every competitor only the docs landing page or index was read; absence of a feature in these notes means "not seen on the page fetched", not "not offered". A feature-by-feature comparison needs the individual pages (Codex sandboxing/permission modes, Cursor run modes, Copilot hooks and custom agents, Kiro specs).
- No vendor page was checked for pricing or plan gating beyond what is quoted.
- Current version numbers were not shown for the OpenAI Agents SDK, LangGraph, Spec Kit or Microsoft Agent Framework on the pages fetched.
- Spec Kit: the fetched README summary listed hyphenated commands and did not mention `clarify` or `analyze`; older material uses `/speckit.clarify` and `/speckit.analyze`. Whether those were removed or simply not on the README was not determined.
- The A2A page fetched did not explain Agent Cards, tasks or transports; the A2A specification page itself was not opened.
- The AAIF founding date and Gold-tier members are not stated on the pages fetched.
- Google's Antigravity (referenced by the Gemini CLI docs as the successor path for some users) was not researched.

---

## Paid or inaccessible resources

Resources that could not be read in full because of login, access gating, redirects, size limits or because they were out of fetch budget. Nothing here was paywalled with a displayed price unless stated.

| Title | Publisher | URL | Price / access model shown | What it reportedly covers | Why it looked worth investigating | Outcome |
|---|---|---|---|---|---|---|
| Anthropic Academy courses (Claude Code 101, Claude Code in Action, Introduction to subagents, Introduction to agent skills, MCP Advanced Topics, Building with the Claude API, and 17 others) | Anthropic (hosted on Skilljar) | https://anthropic.skilljar.com/ | No prices shown; "a Skilljar account is required for course content" | Structured courses on Claude Code, subagents, skills, MCP, the API | Official training on exactly the agentic features catalogued here | **Login required**: catalogue read, course content not accessed |
| Claude Mythos 5.2 / 5.1 / 5 model access and docs | Anthropic | https://support.claude.com/en/articles/14604842 ; https://platform.claude.com/docs/en/models/mythos-5-2/overview | "limited availability"; only for organisations verified through programmes such as the Cyber Verification Program; token prices equal to Fable ($8 / $40 for 5.2) | Restricted-access sibling models of the Fable line | Appears in every model and pricing table; relevant to security-focused agent work | **Access-gated**; support article not fetched |
| Self-hosted Claude Managed Agents | Anthropic | https://platform.claude.com/docs/en/managed-agents/self-hosted | "access by request"; pricing: "contact your Anthropic account team" | Running the whole Managed Agents service on your own infrastructure (launched 12 Nov 2026) | Only ZDR-eligible Managed Agents option | **Gated / price not public**; page not fetched |
| Managed Agents research-preview features (MCP tunnels, dreaming) | Anthropic | https://claude.com/form/claude-managed-agents ; https://platform.claude.com/docs/en/managed-agents/dreams ; https://platform.claude.com/docs/en/agents-and-tools/mcp-tunnels/overview | "request access to the research preview" | Private-network MCP access and background memory consolidation for agents | Directly relevant to long-running autonomous agents | **Access by request**; pages not fetched |
| Claude subscription plan pricing (Pro, Max, Ultra, Team, Enterprise) | Anthropic | https://claude.com/pricing | Paid subscriptions; prices not captured | Plan prices and usage limits that gate cloud sessions, Remote Control, scheduled tasks, Code Review | Needed to cost a subscription-based agent setup | **Not fetched** |
| Enterprise-only APIs (Compliance API, Enterprise Analytics API) | Anthropic | https://platform.claude.com/docs/en/api/compliance ; https://platform.claude.com/docs/en/api/admin/analytics | Enterprise plan only | Audit and per-user usage/cost reporting for Claude Code | Governance of autonomous agents at org scale | **Not fetched**; plan-gated feature |
| Claude Help Center articles (Team plan, Enterprise plan, usage credits, Enterprise consumption guide) | Anthropic | https://support.claude.com/en/articles/9266767-what-is-the-team-plan ; https://support.claude.com/en/articles/14782391-claude-enterprise-consumption-guide ; https://support.claude.com/en/articles/12429409-extra-usage-for-paid-claude-plans | Free to read as far as known | Seat allowances, usage credits, budgeting guidance | Linked from the costs page as the planning reference for admins | **Not fetched** |
| Claude Code changelog (full) | Anthropic | https://code.claude.com/docs/en/changelog.md | Free | Every Claude Code release | Source of truth for when features shipped in 2026 | **Partially fetched**: ~1.27M characters, only the newest ~100k (v2.1.319 to 2.1.325) read |
| Platform docs index (tail) | Anthropic | https://platform.claude.com/llms.txt | Free | Remaining API reference entries | Completeness of the platform index | **Partially fetched**: last ~2k of 102k characters not read |
| Long Claude Code and platform pages truncated at 100k characters | Anthropic | https://code.claude.com/docs/en/hooks.md ; .../permission-modes.md ; .../sandboxing.md ; .../skills.md ; .../sub-agents.md ; .../model-config.md ; https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool ; .../build-with-claude/context-editing ; .../build-with-claude/structured-outputs ; .../build-with-claude/prompt-caching | Free | Reference detail beyond the first 100k characters (hooks is ~294k) | Core reference pages | **Partially fetched**; facts cited come from a summary of the first 100k characters |
| OpenAI Codex docs at the original address | OpenAI | https://developers.openai.com/codex | Free | Codex documentation | Primary competitor docs | **Redirected** (HTTP 308) to https://learn.chatgpt.com/docs, which was fetched; individual Codex pages and /codex/pricing not opened |
| Google ADK docs at the original address | Google | https://google.github.io/adk-docs/ | Free | Agent Development Kit docs | Competitor agent framework | **Redirected** (HTTP 301) to https://adk.dev/, which was fetched |
| Agentic AI Foundation home page | Linux Foundation / AAIF | https://aaif.io/ | Free | Foundation overview | Governance of MCP, AGENTS.md, A2A | **Fetched but uninformative** (no projects or members on the home page); https://aaif.io/about supplied the details. Founding date and Gold members still not found |
| Anthropic Engineering articles (individual) | Anthropic | https://www.anthropic.com/engineering | Free | 29 articles incl. "The components of agent memory", "Harness design for long-running application development", "How we built Claude Code auto mode" | Primary-source design rationale for the features above | **Index only**: 24 of 29 titles captured; no article body fetched; per-article URLs unverified |
| Agent SDK changelogs and demo repo | Anthropic | https://github.com/anthropics/claude-agent-sdk-typescript/blob/main/CHANGELOG.md ; https://github.com/anthropics/claude-agent-sdk-python/blob/main/CHANGELOG.md ; https://github.com/anthropics/claude-agent-sdk-demos | Free | SDK release history and example agents | Needed for SDK version and breaking-change history | **Not fetched** |
| MCP docs index, Tasks extension, per-section spec pages | MCP project (AAIF) | https://modelcontextprotocol.io/llms.txt ; https://modelcontextprotocol.io/extensions/tasks/overview.md ; https://modelcontextprotocol.io/specification/2026-07-28/basic.md | Free | Transports, authorization, tasks, changelog between revisions | Needed to state what changed in the 2026-07-28 revision | **Not fetched** |
| docs.claude.com | Anthropic | https://docs.claude.com | Free | Former docs host | The brief named it as an alternative host | **Not fetched**; release notes state it "will redirect" to platform.claude.com/docs (Nov 19, 2025 entry) |
| Legacy and model-specific prompting guides | Anthropic | https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-fable-5-2 ; .../prompting-claude-opus-5-5 ; .../prompting-claude-sonnet-5-5 ; .../prompting-claude-haiku-5-5 | Free | Per-model prompting guidance | Linked from the effort page as the model-specific references | **Not fetched** |
