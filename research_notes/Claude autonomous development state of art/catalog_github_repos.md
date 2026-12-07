# Catalog of GitHub repositories for agentic software development (state as of 14 November 2026)

**Method and reading notes (apply to every table below)**

- Every row was verified on 2026-11-14 against the live GitHub REST Search API (`api.github.com/search/repositories?q=repo:owner/name`, unauthenticated) or, for renames, by following the HTTP 301 from `github.com/<old>` to the new location. The `gh` CLI was not installed on this machine, so the API was called with `curl`. Nothing in the tables is listed from memory alone.
- Stars are approximate, as returned by the API on 2026-11-14 (rounded). "Last push" is the API `pushed_at` date (last git push to any branch), which is a proxy for last activity. "Created" is given where it helps judge how new a repo is.
- Licence is GitHub's detected SPDX id. "none" means GitHub detected no licence file (not necessarily "all rights reserved" in intent, but legally unlicensed until checked). "custom" means GitHub returned `NOASSERTION` (a non-standard or multi-licence file; read the LICENSE before reuse).
- "ARCHIVED" means the API returned `archived: true` (read-only).
- Star counts in 2026 are heavily inflated compared with earlier years (several repos created in 2026 show 100k to 450k stars). Treat stars as a rough attention signal, not as quality or adoption evidence. I could not audit star authenticity.
- The "Relation to Claude / Claude Code" column is taken from the repo's own description where it names Claude; where it is my own reading it is marked "(inference)".
- The source for each row is the repo URL itself (the API record for that URL).

## Which repos are the de facto references in each category and which are rising in 2026?

### Takeaway
Each category has one or two clear reference repos by both attention and continuous activity (anthropics/claude-code, openai/codex, anomalyco/opencode and OpenHands for harnesses; obra/superpowers and anthropics/skills for skills; github/spec-kit and Fission-AI/OpenSpec for spec-driven work; SWE-bench plus harbor-framework/harbor for evals; the modelcontextprotocol org for protocols). The 2026 risers are mostly skills collections, token-saving proxies, and desktop "fleet" managers for many parallel agents (stablyai/orca, pingdotgg/t3code, paperclipai/paperclip, multica-ai/multica), plus new vendor harnesses (deepseek-ai/deepseek-harness, xai-org/grok-build, earendil-works/pi).

### Cited Findings

#### 1. Coding agents and harnesses

| Repo | Maintainer | Stars (approx.) | Last push | Licence | What it is and why it matters | Relation to Claude / Claude Code |
|---|---|---|---|---|---|---|
| [anthropics/claude-code](https://github.com/anthropics/claude-code) | Anthropic | 155.6k | 2026-11-14 | none | Claude Code itself: "agentic coding tool that lives in your terminal". Public repo is the issue tracker, changelog, plugins and examples. | The reference product. |
| [anthropics/claude-code-action](https://github.com/anthropics/claude-code-action) | Anthropic | 9.9k | 2026-11-13 | MIT | GitHub Action that runs Claude Code on PRs and issues. | Official CI integration. |
| [anthropics/claude-code-base-action](https://github.com/anthropics/claude-code-base-action) | Anthropic | 1.05k | 2026-11-13 | MIT | Mirror of the `base-action` folder of claude-code-action. | Official; lower-level building block. |
| [anthropics/claude-code-security-review](https://github.com/anthropics/claude-code-security-review) | Anthropic | 6.9k | 2026-02-11 | MIT | Security-review GitHub Action using Claude. No push since Feb 2026. | Official; looks dormant. |
| [anthropics/claude-agent-sdk-python](https://github.com/anthropics/claude-agent-sdk-python) | Anthropic | 8.5k | 2026-11-14 | MIT | Python SDK exposing the Claude Code agent loop. Old URL `anthropics/claude-code-sdk-python` redirects here. | Official SDK (renamed from Claude Code SDK). |
| [anthropics/claude-agent-sdk-typescript](https://github.com/anthropics/claude-agent-sdk-typescript) | Anthropic | 1.9k | 2026-11-13 | none | TypeScript counterpart of the Agent SDK. | Official SDK. |
| [anthropics/claude-agent-sdk-demos](https://github.com/anthropics/claude-agent-sdk-demos) | Anthropic | 2.8k | 2026-08-27 | none | Demo apps for the Agent SDK. | Official examples. |
| [anthropics/sandbox-runtime](https://github.com/anthropics/sandbox-runtime) | Anthropic | 7.1k | 2026-11-13 | Apache-2.0 | OS-level filesystem and network sandbox for arbitrary processes. Old URL `anthropic-experimental/sandbox-runtime` redirects here. | Official; the sandbox used around Claude Code (inference from origin). |
| [agentclientprotocol/claude-agent-acp](https://github.com/agentclientprotocol/claude-agent-acp) | ACP project | 2.8k | 2026-11-13 | Apache-2.0 | "Use Claude Agent SDK from any ACP client". Old URL `zed-industries/claude-code-acp` redirects here. | Bridge from Claude to ACP editors such as Zed. |
| [openai/codex](https://github.com/openai/codex) | OpenAI | 135.2k | 2026-11-14 | Apache-2.0 | Codex CLI, OpenAI's terminal coding agent. | Main direct competitor to Claude Code. |
| [openai/codex-action](https://github.com/openai/codex-action) | OpenAI | 1.3k | 2026-11-13 | Apache-2.0 | GitHub Action for Codex. | Counterpart of claude-code-action. |
| [anomalyco/opencode](https://github.com/anomalyco/opencode) | Anomaly (ex SST) | 226.7k | 2026-11-14 | MIT | "The open source coding agent." Old URL `sst/opencode` redirects here. | Model-agnostic alternative harness; many Claude Code plugins also target it. |
| [opencode-ai/opencode](https://github.com/opencode-ai/opencode) | original authors | 13.9k | 2025-09-18 | MIT | ARCHIVED. The earlier Go "opencode", continued as Crush. | Superseded. |
| [charmbracelet/crush](https://github.com/charmbracelet/crush) | Charm | 29.1k | 2026-11-14 | custom | Terminal coding agent, successor of the archived opencode-ai/opencode. | Model-agnostic alternative. |
| [OpenHands/OpenHands](https://github.com/OpenHands/OpenHands) | OpenHands (ex All-Hands-AI) | 93.4k | 2026-11-14 | MIT | Open autonomous software-engineering agent platform. Old URL `All-Hands-AI/OpenHands` redirects here. | Model-agnostic. |
| [OpenHands/software-agent-sdk](https://github.com/OpenHands/software-agent-sdk) | OpenHands | 1.4k | 2026-11-14 | MIT | "Clean, modular SDK for building AI agents with OpenHands V1." | Open counterpart to the Claude Agent SDK (inference). |
| [Aider-AI/aider](https://github.com/Aider-AI/aider) | Aider | 50.1k | 2026-05-22 | Apache-2.0 | Terminal pair programmer, long the open-source reference. No push for about six months. | Model-agnostic. Activity has stalled. |
| [cline/cline](https://github.com/cline/cline) | Cline | 71.6k | 2026-11-13 | Apache-2.0 | "Autonomous coding agent as an SDK, IDE extension, or CLI." | Model-agnostic; began as "Claude Dev" (inference from history). |
| [RooCodeInc/Roo-Code](https://github.com/RooCodeInc/Roo-Code) | Roo Code Inc | 24.2k | 2026-05-15 | Apache-2.0 | ARCHIVED on 2026-05-15. Cline fork with multi-mode agents. | Shut down. Secondary sources say the README points to Cline and a community fork, Zoo Code ([morphllm.com](https://www.morphllm.com/roo-code)). |
| [Kilo-Org/kilocode](https://github.com/Kilo-Org/kilocode) | Kilo | 28.0k | 2026-11-14 | MIT | "All-in-one agentic engineering platform"; positions itself as a Roo migration path. | Model-agnostic. |
| [aaif-goose/goose](https://github.com/aaif-goose/goose) | Agentic AI Foundation (ex Block) | 56.6k | 2026-11-14 | Apache-2.0 | Extensible open agent. Old URL `block/goose` redirects here. | Model-agnostic, MCP-native. |
| [google-gemini/gemini-cli](https://github.com/google-gemini/gemini-cli) | Google | 108.8k | 2026-11-14 | Apache-2.0 | Gemini terminal agent. | Competitor. |
| [QwenLM/qwen-code](https://github.com/QwenLM/qwen-code) | Alibaba Qwen | 30.1k | 2026-11-14 | Apache-2.0 | Terminal coding agent for Qwen models. | Competitor. |
| [deepseek-ai/deepseek-harness](https://github.com/deepseek-ai/deepseek-harness) | DeepSeek | 280.6k | 2026-11-13 | MIT | Created 2026-08-13. "DeepSeek Harness: Everything is a Plugin." Large plugin ecosystem (awesome-dsh-plugin 24.6k). | Competitor; fastest-rising harness of H2 2026 by stars. |
| [xai-org/grok-build](https://github.com/xai-org/grok-build) | xAI | 27.8k | 2026-09-29 | Apache-2.0 | Created 2026-07-14. Coding agent harness and TUI. | Competitor. |
| [MoonshotAI/kimi-code](https://github.com/MoonshotAI/kimi-code) | Moonshot AI | 8.2k | 2026-11-14 | MIT | Created 2026-05-22. Replaces the archived [MoonshotAI/kimi-cli](https://github.com/MoonshotAI/kimi-cli) (11.4k, ARCHIVED). | Competitor. |
| [mistralai/mistral-vibe](https://github.com/mistralai/mistral-vibe) | Mistral | 5.4k | 2026-11-10 | Apache-2.0 | Minimal CLI coding agent. | Competitor. |
| [github/copilot-cli](https://github.com/github/copilot-cli) | GitHub | 11.4k | 2026-11-13 | custom | Copilot coding agent in the terminal. | Competitor. |
| [earendil-works/pi](https://github.com/earendil-works/pi) | Earendil Works | 121.9k | 2026-11-13 | MIT | Minimal agent toolkit and coding CLI. Old URL `badlogic/pi-mono` redirects here. HN launch thread got 608 points per a secondary source ([developersdigest.tech](https://www.developersdigest.tech/blog/pi-deep-dive-agent-toolkit-architecture)). | Minimal-harness alternative; many skills repos list Pi as a target. |
| [can1357/oh-my-pi](https://github.com/can1357/oh-my-pi) | Stencil Labs | 39.0k | 2026-11-14 | MIT | Pi-based coding agent "with the IDE wired in". | Alternative harness. |
| [SWE-agent/SWE-agent](https://github.com/SWE-agent/SWE-agent) | Princeton/Stanford group | 20.8k | 2026-11-09 | MIT | Research agent that fixes GitHub issues. | Model-agnostic research baseline. |
| [SWE-agent/mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent) | same | 9.6k | 2026-11-09 | MIT | "The 100 line AI agent"; description claims >74% on SWE-bench Verified. Standard minimal baseline harness. | Model-agnostic. |
| [continuedev/continue](https://github.com/continuedev/continue) | Continue | 36.5k | 2026-11-13 | Apache-2.0 | Open-source coding agent for IDE and CLI. | Model-agnostic. |
| [openinterpreter/openinterpreter](https://github.com/openinterpreter/openinterpreter) | Open Interpreter | 68.9k | 2026-11-14 | Apache-2.0 | Now described as "a coding agent for open models". | Not Claude-focused. |
| [tailcallhq/forgecode](https://github.com/tailcallhq/forgecode) | Tailcall | 7.6k | 2026-11-13 | Apache-2.0 | Terminal pair programmer. Old URL `antinomyhq/forge` redirects here. | Lists Claude among models. |
| [langchain-ai/open-swe](https://github.com/langchain-ai/open-swe) | LangChain | 11.2k | 2026-11-14 | MIT | Open asynchronous coding agent. | Model-agnostic. |
| [letta-ai/letta-code](https://github.com/letta-ai/letta-code) | Letta | 3.8k | 2026-11-14 | Apache-2.0 | Memory-first coding agent. | Alternative. |
| [zed-industries/zed](https://github.com/zed-industries/zed) | Zed | 95.0k | 2026-11-14 | custom | Editor; origin of the Agent Client Protocol. | Hosts Claude Code through ACP. |
| [warpdotdev/warp](https://github.com/warpdotdev/warp) | Warp | 66.0k | 2026-11-14 | AGPL-3.0 | "Agentic development environment, born out of the terminal." | Runs third-party agents (inference). |
| [openclaw/openclaw](https://github.com/openclaw/openclaw) | OpenClaw | 394.4k | 2026-11-14 | MIT | Personal general-purpose agent, not a coding agent as such; most-starred agent repo observed. | Adjacent. |
| [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent) | Nous Research | 263.2k | 2026-11-14 | MIT | Self-improving general agent, tagged `claude-code` topic. | Adjacent. |
| [musistudio/claude-code-router](https://github.com/musistudio/claude-code-router) | musistudio | 38.1k | 2026-10-10 | MIT | Routes Claude Code requests to other models. | Built for Claude Code. |
| [farion1231/cc-switch](https://github.com/farion1231/cc-switch) | farion1231 | 154.3k | 2026-11-13 | MIT | Desktop provider/config switcher for Claude Code, Codex, OpenCode, DeepSeek Harness. | Built around Claude Code. |
| [winfunc/opcode](https://github.com/winfunc/opcode) | winfunc | 22.4k | 2026-11-06 | AGPL-3.0 | GUI and toolkit for Claude Code. Old URL `getAsterisk/claudia` redirects here. | Built for Claude Code. |
| [siteboon/claudecodeui](https://github.com/siteboon/claudecodeui) | Siteboon | 14.6k | 2026-11-13 | AGPL-3.0 | Web and mobile UI ("CloudCLI") for Claude Code and others. | Built for Claude Code. |
| [ccusage/ccusage](https://github.com/ccusage/ccusage) | ccusage | 19.4k | 2026-11-14 | custom | Usage and cost reporting. Old URL `ryoppippi/ccusage` redirects here. | Built for Claude Code. |
| [rtk-ai/rtk](https://github.com/rtk-ai/rtk) | rtk-ai | 86.5k | 2026-11-13 | Apache-2.0 | Created 2026-01. CLI proxy that claims 60 to 90% fewer tokens on common dev commands. | Commonly paired with Claude Code (`claude-code` topic). |

Historical or dead repos in this category, kept for reference: [AntonOsika/gpt-engineer](https://github.com/AntonOsika/gpt-engineer) (55.0k, ARCHIVED, last push 2025-05-14, "Precursor to lovable.dev"; old URL `gpt-engineer-org/gpt-engineer` redirects); [Pythagora-io/gpt-pilot](https://github.com/Pythagora-io/gpt-pilot) (33.6k, last push 2026-06-18); [stitionai/devika](https://github.com/stitionai/devika) (19.5k, last push 2025-09-25); [smol-ai/developer](https://github.com/smol-ai/developer) (12.2k, last push 2024-04-07); [plandex-ai/plandex](https://github.com/plandex-ai/plandex) (15.9k, last push 2025-10-03); [cursor/cursor](https://github.com/cursor/cursor) (33.3k, last push 2026-05-12, no licence, not the product source).

#### 2. Skills, plugins, subagent and prompt collections

| Repo | Maintainer | Stars (approx.) | Last push | Licence | What it is and why it matters | Relation to Claude / Claude Code |
|---|---|---|---|---|---|---|
| [anthropics/skills](https://github.com/anthropics/skills) | Anthropic | 194.2k | 2026-11-06 | none | "Public repository for Agent Skills"; the official reference skills. | Official. |
| [agentskills/agentskills](https://github.com/agentskills/agentskills) | Agent Skills project | 27.3k | 2026-11-04 | Apache-2.0 | Specification and docs for the Agent Skills format. | The open spec that came out of Claude Skills. |
| [anthropics/claude-plugins-official](https://github.com/anthropics/claude-plugins-official) | Anthropic | 47.2k | 2026-11-14 | Apache-2.0 | "Official, Anthropic-managed directory of high quality Claude Code Plugins." | Official plugin marketplace. |
| [anthropics/knowledge-work-plugins](https://github.com/anthropics/knowledge-work-plugins) | Anthropic | 35.7k | 2026-11-13 | Apache-2.0 | Plugins for knowledge workers in Claude Cowork. | Official. |
| [anthropics/financial-services](https://github.com/anthropics/financial-services) | Anthropic | 41.3k | 2026-11-12 | Apache-2.0 | Financial-services plugins. Old URL `anthropics/financial-services-plugins` redirects here. | Official. |
| [anthropics/life-sciences](https://github.com/anthropics/life-sciences) | Anthropic | 0.65k | 2026-11-09 | none | Claude Code marketplace for Claude for Life Sciences. | Official. |
| [obra/superpowers](https://github.com/obra/superpowers) | Jesse Vincent | 317.3k | 2026-11-03 | MIT | "Agentic skills framework & software development methodology" (brainstorm, plan, TDD, subagent-driven development). | Built for Claude Code first; the de facto community methodology plugin. |
| [obra/superpowers-marketplace](https://github.com/obra/superpowers-marketplace) | Jesse Vincent | 1.3k | 2026-11-03 | MIT | Curated Claude Code plugin marketplace. | Built for Claude Code. |
| [mattpocock/skills](https://github.com/mattpocock/skills) | Matt Pocock | 323.9k | 2026-11-13 | MIT | Created 2026-02. "Skills for Real Engineers. Straight from my .agents directory." | Agent-neutral skills, used with Claude Code. |
| [affaan-m/ECC](https://github.com/affaan-m/ECC) | Affaan M. | 302.5k | 2026-11-09 | MIT | Created 2026-01. Skills, memory, security, "research-first development". Old URL `affaan-m/everything-claude-code` redirects here. | Started as "everything-claude-code"; now multi-harness. |
| [multica-ai/andrej-karpathy-skills](https://github.com/multica-ai/andrej-karpathy-skills) | Multica (ex forrestchang) | 232.9k | 2026-04-20 | none | A single CLAUDE.md derived from Karpathy's notes on LLM coding pitfalls. Old URL `forrestchang/andrej-karpathy-skills` redirects. No push since April 2026. | Built for Claude Code. |
| [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail) | Dietrich Gebert | 190.4k | 2026-10-29 | MIT | Created 2026-06. Skill that pushes the agent to write less code ("laziest senior dev"). | `claude-code` topic. |
| [nextlevelbuilder/ui-ux-pro-max-skill](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) | nextlevelbuilder | 149.1k | 2026-11-10 | MIT | UI/UX design-intelligence skill. | Skill for Claude Code and others. |
| [garrytan/gstack](https://github.com/garrytan/gstack) | Garry Tan | 141.5k | 2026-11-14 | MIT | Created 2026-03. "Garry Tan's exact Claude Code setup: 23 opinionated tools" acting as CEO, designer, eng manager, QA. | Built for Claude Code. |
| [JuliusBrussee/caveman](https://github.com/JuliusBrussee/caveman) | Julius Brussee | 119.7k | 2026-11-13 | Apache-2.0 | Created 2026-04. Skill plus proxy that claims 65% token cut by terse style. | Skill for coding agents. |
| [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills) | Addy Osmani | 117.2k | 2026-11-01 | MIT | Created 2026-02. "Production-grade engineering skills for AI coding agents." | `claude-code` topic. |
| [thedotmack/claude-mem](https://github.com/thedotmack/claude-mem) | thedotmack | 116.9k | 2026-11-13 | Apache-2.0 | Persistent cross-session memory by capturing and compressing sessions. | Built for Claude Code, now "every agent". |
| [Leonxlnx/taste-skill](https://github.com/Leonxlnx/taste-skill) | Leonxlnx | 115.1k | 2026-11-08 | MIT | Created 2026-02. Design-taste skills with browser check. | `claude-code` topic. |
| [cloudflare/security-audit-skill](https://github.com/cloudflare/security-audit-skill) | Cloudflare | 72.0k | 2026-09-14 | MIT | Created 2026-06. Multi-phase security audit skill with independently verified findings. | Agent-neutral skill. |
| [ComposioHQ/awesome-claude-skills](https://github.com/ComposioHQ/awesome-claude-skills) | Composio | 79.4k | 2026-09-18 | none | Curated list of Claude Skills. | Claude-specific list. |
| [travisvn/awesome-claude-skills](https://github.com/travisvn/awesome-claude-skills) | travisvn | 15.8k | 2026-04-28 | none | Curated Claude Skills list. Stale since April 2026. | Claude-specific list. |
| [VoltAgent/awesome-agent-skills](https://github.com/VoltAgent/awesome-agent-skills) | VoltAgent | 37.2k | 2026-11-05 | MIT | "1000+ agent skills from official dev teams and the community." | Lists Claude Code first. |
| [VoltAgent/awesome-claude-code-subagents](https://github.com/VoltAgent/awesome-claude-code-subagents) | VoltAgent | 26.5k | 2026-11-02 | MIT | 100+ specialised Claude Code subagents. | Built for Claude Code. |
| [wshobson/agents](https://github.com/wshobson/agents) | Seth Hobson | 42.5k | 2026-11-09 | MIT | Plugins, agents, skills and commands "written once in Markdown" and adapted to many harnesses. | Began as Claude Code subagents. Its sibling [wshobson/commands](https://github.com/wshobson/commands) (2.6k) is ARCHIVED and points here. |
| [sickn33/agentic-awesome-skills](https://github.com/sickn33/agentic-awesome-skills) | sickn33 | 49.7k | 2026-11-13 | MIT | "2,955+ reusable AI agent skills". Old URL `sickn33/antigravity-awesome-skills` redirects here. | Lists Claude Code first. |
| [K-Dense-AI/scientific-agent-skills](https://github.com/K-Dense-AI/scientific-agent-skills) | K-Dense | 57.1k | 2026-11-09 | MIT | Science skills library. Old URL `K-Dense-AI/claude-scientific-skills` redirects here. | Began Claude-specific. |
| [alirezarezvani/claude-skills](https://github.com/alirezarezvani/claude-skills) | Alireza Rezvani | 29.8k | 2026-11-12 | MIT | 410 skills, 120+ agents. | Built for Claude Code. |
| [vercel-labs/skills](https://github.com/vercel-labs/skills) | Vercel | 39.3k | 2026-11-12 | MIT | `npx skills`, "the open agent skills tool" (installer/registry). | Agent-neutral; installs into Claude Code. |
| [vercel-labs/agent-skills](https://github.com/vercel-labs/agent-skills) | Vercel | 34.0k | 2026-11-12 | none | Vercel's official skills collection. | Agent-neutral. |
| [openai/skills](https://github.com/openai/skills) | OpenAI | 28.7k | 2026-10-28 | none | "Skills Catalog for Codex". Shows the skills format crossed vendors. | Codex counterpart of anthropics/skills. |
| [google-gemini/gemini-skills](https://github.com/google-gemini/gemini-skills) | Google | 4.5k | 2026-11-12 | Apache-2.0 | Skills for the Gemini API and SDK. | Counterpart. |
| [numman-ali/openskills](https://github.com/numman-ali/openskills) | Numman Ali | 10.8k | 2026-01-18 | custom | Universal skills loader. No push since Jan 2026. | Likely superseded by `npx skills` (inference). |
| [davila7/claude-code-templates](https://github.com/davila7/claude-code-templates) | davila7 | 33.5k | 2026-11-14 | MIT | Registry and CLI for Claude Code agents, commands, skills, hooks, MCPs. | Built for Claude Code. |
| [SuperClaude-Org/SuperClaude_Framework](https://github.com/SuperClaude-Org/SuperClaude_Framework) | SuperClaude | 23.9k | 2026-09-27 | MIT | Commands and personas framework. | Built for Claude Code. |
| [EveryInc/compound-engineering-plugin](https://github.com/EveryInc/compound-engineering-plugin) | Every | 26.1k | 2026-11-13 | MIT | Official "Compound Engineering" plugin. | Built for Claude Code, also Codex and Cursor. |
| [Yeachan-Heo/oh-my-claudecode](https://github.com/Yeachan-Heo/oh-my-claudecode) | Yeachan Heo | 40.8k | 2026-11-13 | MIT | "Teams-first multi-agent orchestration for Claude Code". | Built for Claude Code. |
| [code-yeongyu/oh-my-openagent](https://github.com/code-yeongyu/oh-my-openagent) | code-yeongyu | 70.9k | 2026-11-13 | custom | Opinionated agent pack. Old URL `code-yeongyu/oh-my-opencode` redirects here. | For opencode; Claude Code compatible (inference). |
| [muratcankoylan/Agent-Skills-for-Context-Engineering](https://github.com/muratcankoylan/Agent-Skills-for-Context-Engineering) | Murat Can Koylan | 18.3k | 2026-10-12 | MIT | Skills for context engineering and multi-agent design. | Skill pack. |
| [jeremylongshore/tons-of-skills-marketplace](https://github.com/jeremylongshore/tons-of-skills-marketplace) | Jeremy Longshore | 2.9k | 2026-11-14 | MIT | Skills platform. Old URL `jeremylongshore/claude-code-plugins-plus-skills` redirects here. | Began Claude-specific. |
| [ccplugins/awesome-claude-code-plugins](https://github.com/ccplugins/awesome-claude-code-plugins) | ccplugins | 1.0k | 2026-08-12 | Apache-2.0 | Curated plugin list. | Claude Code. |
| [contains-studio/agents](https://github.com/contains-studio/agents) | Contains Studio | 12.4k | 2025-07-28 | none | Early subagent set. One-day repo (created and last pushed 2025-07-28). | Claude Code; abandoned. |
| [disler/claude-code-hooks-mastery](https://github.com/disler/claude-code-hooks-mastery) | IndyDevDan | 4.0k | 2026-03-04 | none | Worked examples of Claude Code hooks. | Claude Code. |
| [Piebald-AI/claude-code-system-prompts](https://github.com/Piebald-AI/claude-code-system-prompts) | Piebald | 13.2k | 2026-11-13 | MIT | Extracted Claude Code system prompt parts, tool descriptions and subagent prompts, tracked per release. | Documents Claude Code internals (third party). |
| [x1xhlol/system-prompts-and-models-of-ai-tools](https://github.com/x1xhlol/system-prompts-and-models-of-ai-tools) | x1xhlol | 144.7k | 2026-10-12 | GPL-3.0 | Collected system prompts of many coding tools. | Includes Claude Code. |
| [PatrickJS/awesome-cursorrules](https://github.com/PatrickJS/awesome-cursorrules) | PatrickJS | 41.2k | 2026-05-30 | CC0-1.0 | Cursor rules collection. | Cursor, not Claude. |
| [github/awesome-copilot](https://github.com/github/awesome-copilot) | GitHub | 41.1k | 2026-11-13 | MIT | Instructions, agents and skills for Copilot. | Copilot counterpart. |
| [upstash/context7](https://github.com/upstash/context7) | Upstash | 64.8k | 2026-11-13 | MIT | Up-to-date library docs for agents (MCP). | Commonly added to Claude Code. |
| [oraios/serena](https://github.com/oraios/serena) | Oraios | 31.4k | 2026-11-09 | custom | Semantic code retrieval and editing MCP toolkit. | Commonly added to Claude Code. |
| [zilliztech/claude-context](https://github.com/zilliztech/claude-context) | Zilliz | 12.7k | 2026-11-12 | MIT | Code search MCP. | Built for Claude Code. |
| [Graphify-Labs/graphify](https://github.com/Graphify-Labs/graphify) | Graphify Labs | 147.3k | 2026-11-12 | Apache-2.0 | Created 2026-04. Turns a codebase into a queryable knowledge graph via a `/graphify` skill. | Skill for Claude Code. |
| [OthmanAdi/planning-with-files](https://github.com/OthmanAdi/planning-with-files) | OthmanAdi | 28.0k | 2026-11-11 | MIT | File-based persistent planning for long tasks. | Skill. |

#### 3. Orchestration and multi-agent frameworks

General agent frameworks:

| Repo | Maintainer | Stars (approx.) | Last push | Licence | What it is and why it matters | Relation to Claude / Claude Code |
|---|---|---|---|---|---|---|
| [langchain-ai/langgraph](https://github.com/langchain-ai/langgraph) | LangChain | 44.9k | 2026-11-14 | MIT | Graph-based stateful agent runtime. | Model-agnostic. |
| [langchain-ai/deepagents](https://github.com/langchain-ai/deepagents) | LangChain | 31.3k | 2026-11-14 | MIT | "The batteries-included agent harness" (planning, subagents, filesystem). | Modelled on Claude Code's design (inference). |
| [langchain-ai/langchain](https://github.com/langchain-ai/langchain) | LangChain | 149.5k | 2026-11-14 | MIT | "The agent engineering platform." | Model-agnostic. |
| [crewAIInc/crewAI](https://github.com/crewAIInc/crewAI) | CrewAI | 60.9k | 2026-11-13 | MIT | Role-playing multi-agent crews. | Model-agnostic. |
| [microsoft/autogen](https://github.com/microsoft/autogen) | Microsoft | 61.8k | 2026-11-12 | CC-BY-4.0 | Multi-agent programming framework. | Model-agnostic. |
| [ag2ai/ag2](https://github.com/ag2ai/ag2) | AG2 | 5.1k | 2026-11-13 | Apache-2.0 | "AG2 (formerly AutoGen)", the community fork. | Model-agnostic. |
| [microsoft/agent-framework](https://github.com/microsoft/agent-framework) | Microsoft | 14.7k | 2026-11-14 | MIT | Python and .NET framework for agents and multi-agent workflows. | Model-agnostic. |
| [microsoft/semantic-kernel](https://github.com/microsoft/semantic-kernel) | Microsoft | 28.8k | 2026-11-13 | MIT | LLM orchestration SDK. | Model-agnostic. |
| [openai/openai-agents-python](https://github.com/openai/openai-agents-python) | OpenAI | 30.7k | 2026-11-14 | MIT | Lightweight multi-agent framework. ([openai-agents-js](https://github.com/openai/openai-agents-js): 4.0k, MIT.) | OpenAI counterpart of the Claude Agent SDK. |
| [openai/swarm](https://github.com/openai/swarm) | OpenAI | 22.1k | 2026-04-15 | MIT | "Educational framework"; predecessor of the Agents SDK. | Superseded. |
| [pydantic/pydantic-ai](https://github.com/pydantic/pydantic-ai) | Pydantic | 21.2k | 2026-11-14 | MIT | Typed Python agent framework. | Model-agnostic. |
| [mastra-ai/mastra](https://github.com/mastra-ai/mastra) | Mastra | 29.5k | 2026-11-14 | custom | TypeScript agent framework. | Model-agnostic. |
| [google/adk-python](https://github.com/google/adk-python) | Google | 22.2k | 2026-11-13 | Apache-2.0 | Agent Development Kit. ([adk-go](https://github.com/google/adk-go): 9.0k.) | Model-agnostic. |
| [agno-agi/agno](https://github.com/agno-agi/agno) | Agno | 43.2k | 2026-11-14 | Apache-2.0 | Agent platform. | Model-agnostic. |
| [huggingface/smolagents](https://github.com/huggingface/smolagents) | Hugging Face | 30.4k | 2026-11-10 | Apache-2.0 | Minimal code-writing agents library. | Model-agnostic. |
| [strands-agents/harness-sdk](https://github.com/strands-agents/harness-sdk) | Strands (AWS) | 9.2k | 2026-11-13 | Apache-2.0 | Agent harness SDK. Old URL `strands-agents/sdk-python` redirects here. | Model-agnostic. |
| [vercel/ai](https://github.com/vercel/ai) | Vercel | 27.9k | 2026-11-14 | custom | AI SDK for TypeScript. | Model-agnostic. |
| [cloudflare/agents](https://github.com/cloudflare/agents) | Cloudflare | 6.0k | 2026-11-14 | MIT | Agents on Cloudflare. | Model-agnostic. |
| [VoltAgent/voltagent](https://github.com/VoltAgent/voltagent) | VoltAgent | 11.0k | 2026-11-06 | MIT | TypeScript agent platform. | Model-agnostic. |
| [camel-ai/camel](https://github.com/camel-ai/camel) | CAMEL-AI | 18.0k | 2026-11-09 | Apache-2.0 | Multi-agent research framework. | Model-agnostic. |
| [letta-ai/letta](https://github.com/letta-ai/letta) | Letta | 25.4k | 2026-10-18 | Apache-2.0 | Stateful agents with memory. | Model-agnostic. |
| [bytedance/deer-flow](https://github.com/bytedance/deer-flow) | ByteDance | 85.3k | 2026-11-14 | MIT | "Long-horizon SuperAgent harness" with sandboxes, memory, skills, subagents. | Model-agnostic. |
| [FoundationAgents/MetaGPT](https://github.com/FoundationAgents/MetaGPT) | FoundationAgents | 71.3k | 2026-01-21 | MIT | "First AI Software Company" multi-agent framework. No push since Jan 2026. | Historical reference. |
| [OpenBMB/ChatDev](https://github.com/OpenBMB/ChatDev) | OpenBMB | 34.7k | 2026-11-06 | Apache-2.0 | "ChatDev 2.0", multi-agent software company simulation. | Research. |
| [lastmile-ai/mcp-agent](https://github.com/lastmile-ai/mcp-agent) | LastMile | 8.6k | 2026-01-25 | Apache-2.0 | Agent patterns over MCP. Quiet since Jan 2026. | Implements Anthropic's "building effective agents" patterns (inference). |

Coding-agent swarms, fleet managers and worktree/parallel-session tools:

| Repo | Maintainer | Stars (approx.) | Last push | Licence | What it is and why it matters | Relation to Claude / Claude Code |
|---|---|---|---|---|---|---|
| [ruvnet/ruflo](https://github.com/ruvnet/ruflo) | ruvnet | 81.7k | 2026-11-13 | MIT | Swarm orchestration. Old URL `ruvnet/claude-flow` redirects here (renamed). | Began as claude-flow, built on Claude Code. |
| [gastownhall/gastown](https://github.com/gastownhall/gastown) | Gas Town Hall (ex steveyegge) | 18.8k | 2026-11-14 | MIT | "Gas Town, multi-agent workspace manager". Old URL `steveyegge/gastown` redirects. | Built around Claude Code sessions (inference); roundups say it supports other agents too ([superset.sh](https://superset.sh/compare/gastown-alternative)). |
| [gastownhall/beads](https://github.com/gastownhall/beads) | same | 28.7k | 2026-11-14 | MIT | "A memory upgrade for your coding agent" (issue-graph task memory). Old URL `steveyegge/beads` redirects. | Commonly paired with Claude Code. |
| [gastownhall/gascity](https://github.com/gastownhall/gascity) | same | 1.5k | 2026-11-14 | MIT | Created 2026-02. "Orchestration-builder SDK for multi-agent coding workflows." | Successor layer to Gas Town. |
| [stablyai/orca](https://github.com/stablyai/orca) | Stably | 124.5k | 2026-11-14 | MIT | Created 2026-03. Run a fleet of coding agents with your own subscription on desktop, mobile, remote. | Names Claude Code first. |
| [paperclipai/paperclip](https://github.com/paperclipai/paperclip) | Paperclip | 113.7k | 2026-11-14 | MIT | Created 2026-03. "Open-source app everyone uses to manage agents at work." | `claude-code` topic. |
| [pingdotgg/t3code](https://github.com/pingdotgg/t3code) | Ping (Theo) | 59.7k | 2026-11-14 | MIT | Created 2026-02. Control Claude Code, Codex and more from any computer or phone. | Wraps Claude Code. |
| [multica-ai/multica](https://github.com/multica-ai/multica) | Multica | 56.1k | 2026-11-14 | custom | Created 2026-01. Humans and agents as one team, self-hostable. | Multi-agent. |
| [herdrdev/herdr](https://github.com/herdrdev/herdr) | Herdr | 50.9k | 2026-11-07 | Apache-2.0 | Created 2026-03. "The runtime your coding agents live on." | `claude-code` topic. |
| [openai/symphony](https://github.com/openai/symphony) | OpenAI | 28.0k | 2026-09-15 | Apache-2.0 | Created 2026-02. Turns project work into isolated autonomous implementation runs. A secondary source calls it an engineering preview and Codex-only ([rywalker.com](https://rywalker.com/research/autonomous-agentic-engineering-tools), [superset.sh](https://superset.sh/compare/gastown-alternative)). | Not Claude. |
| [BloopAI/vibe-kanban](https://github.com/BloopAI/vibe-kanban) | Bloop | 28.7k | 2026-11-12 | Apache-2.0 | Kanban board that drives coding agents. | Names Claude Code first. |
| [manaflow-ai/cmux](https://github.com/manaflow-ai/cmux) | Manaflow | 28.8k | 2026-11-14 | custom | Ghostty-based macOS terminal for many coding agents. | Agent-neutral. |
| [getpaseo/paseo](https://github.com/getpaseo/paseo) | Paseo | 24.0k | 2026-11-14 | custom | Orchestrate agents from desktop and mobile. | Agent-neutral. |
| [ParadevAI/Paradev](https://github.com/ParadevAI/Paradev) | Paradev | 16.3k | 2026-11-14 | MIT | "Open-source Codex App and Conductor alternative". Old URL `superset-sh/superset` redirects here (renamed). | Agent-neutral. |
| [OrchestratorInc/agent-orchestrator](https://github.com/OrchestratorInc/agent-orchestrator) | Orchestrator Inc | 14.6k | 2026-11-14 | Apache-2.0 | Plan, run and supervise fleets of agents to merged PR. Both `ComposioHQ/agent-orchestrator` and `Untrivial-ai/agent-orchestrator` redirect here (moved twice). | Agent-neutral. |
| [AndyMik90/Aperant](https://github.com/AndyMik90/Aperant) | AndyMik90 | 14.6k | 2026-06-14 | AGPL-3.0 | Autonomous multi-session coding. Old URL `AndyMik90/Auto-Claude` redirects here. Quiet since June 2026. | Began as Auto-Claude. |
| [max-sixty/worktrunk](https://github.com/max-sixty/worktrunk) | max-sixty | 12.5k | 2026-11-13 | custom | Git worktree CLI "designed for parallel AI agent workflows". | Commonly paired with Claude Code. |
| [smtg-ai/claude-squad](https://github.com/smtg-ai/claude-squad) | smtg-ai | 8.8k | 2026-11-13 | AGPL-3.0 | tmux manager for multiple terminal agents. | Built for Claude Code. |
| [automazeio/ccpm](https://github.com/automazeio/ccpm) | Automaze | 8.4k | 2026-11-04 | MIT | Project management via GitHub Issues and worktrees for parallel agents. | Began as Claude Code PM. |
| [generalaction/emdash](https://github.com/generalaction/emdash) | General Action | 6.2k | 2026-11-10 | Apache-2.0 | "Open-source agentic development environment", parallel agents. | Agent-neutral. |
| [dagger/container-use](https://github.com/dagger/container-use) | Dagger | 4.1k | 2026-09-21 | Apache-2.0 | Containerised dev environments per agent. | Agent-neutral. |
| [nimbalyst/nimbalyst](https://github.com/nimbalyst/nimbalyst) | Nimbalyst | 2.1k | 2026-11-14 | MIT | Visual workspace for parallel agents. Replaces [stravu/crystal](https://github.com/stravu/crystal) (3.1k, last push 2026-02-26, "Crystal is now Nimbalyst"). | Names Claude Code first. |
| [coder/xum](https://github.com/coder/xum) | Coder | 2.1k | 2026-11-13 | AGPL-3.0 | Desktop app for isolated parallel agentic development. Old URL `coder/mux` redirects here. | Agent-neutral. |
| [kbwo/ccmanager](https://github.com/kbwo/ccmanager) | kbwo | 1.3k | 2026-10-27 | MIT | Session manager for many CLIs. | Began for Claude Code. |
| [johannesjo/parallel-code](https://github.com/johannesjo/parallel-code) | johannesjo | 1.1k | 2026-11-13 | MIT | Claude Code, Codex and Gemini side by side, each in a worktree. | Names Claude Code first. |
| [jonwiggins/optio](https://github.com/jonwiggins/optio) | Jon Wiggins | 1.1k | 2026-11-13 | MIT | Created 2026-03. Workflow orchestration for agent swarms (Kubernetes-based per [rywalker.com](https://rywalker.com/research/autonomous-agentic-engineering-tools)). | Agent-neutral. |
| [dsifry/metaswarm](https://github.com/dsifry/metaswarm) | Dave Sifry | 0.43k | 2026-11-12 | MIT | Self-improving multi-agent framework, 18 agents, TDD enforcement. | For Claude Code, Gemini CLI, Codex. |
| [Dicklesworthstone/mcp_agent_mail_rust](https://github.com/Dicklesworthstone/mcp_agent_mail_rust) | Jeffrey Emanuel | 0.25k | 2026-11-14 | custom | Agent-to-agent mail and file reservations over MCP. Replaces the deprecated Python [mcp_agent_mail](https://github.com/Dicklesworthstone/mcp_agent_mail) (2.2k). | Used with Claude Code swarms. |
| [Dicklesworthstone/claude_code_agent_farm](https://github.com/Dicklesworthstone/claude_code_agent_farm) | Jeffrey Emanuel | 0.92k | 2026-09-21 | custom | Runs 20+ Claude Code agents in parallel. | Built for Claude Code. |

Superseded or dead in this group: [jayminwest/overstory](https://github.com/jayminwest/overstory) (1.3k, ARCHIVED 2026-05; a secondary source says its README points to "Warren" as successor, [rywalker.com](https://rywalker.com/research/autonomous-agentic-engineering-tools)); [coder/agentapi](https://github.com/coder/agentapi) (1.5k, ARCHIVED); [sudocode-ai/sudocode](https://github.com/sudocode-ai/sudocode) (0.3k, last push 2026-03).

#### 4. Software-factory and spec-driven tooling

| Repo | Maintainer | Stars (approx.) | Last push | Licence | What it is and why it matters | Relation to Claude / Claude Code |
|---|---|---|---|---|---|---|
| [strongdm/attractor](https://github.com/strongdm/attractor) | StrongDM | 1.3k | 2026-03-17 | Apache-2.0 | Created 2026-02. Natural-language spec (NLSpec) of "a non-interactive Coding Agent sufficient for use in a Software Factory". Contains specs, not code; agents are meant to implement it. No push since March 2026. | Agent-neutral spec. |
| [strongdm/cxdb](https://github.com/strongdm/cxdb) | StrongDM | 0.53k | 2026-08-28 | Apache-2.0 | Context database from the StrongDM factory. | Agent-neutral. |
| [fabro-sh/fabro](https://github.com/fabro-sh/fabro) | Bryan Helmkamp | 1.8k | 2026-11-13 | MIT | Created 2026-03. "The open source dark software factory for expert engineers" (Rust). Listed first among 19 community Attractor implementations on [factory.strongdm.ai](https://factory.strongdm.ai/products/attractor). The most active Attractor implementation observed. | Agent-neutral. |
| [danshapiro/kilroy](https://github.com/danshapiro/kilroy) | Dan Shapiro | 0.22k | 2026-04-27 | MIT | Go implementation of Attractor. Quiet since April 2026. | Agent-neutral. |
| [brynary/attractor](https://github.com/brynary/attractor) | Bryan Helmkamp | 24 | 2026-03-18 | Apache-2.0 | ARCHIVED. TypeScript implementation; author moved on to Fabro (inference from same author). | Superseded by Fabro. |
| Small Attractor implementations (all verified to exist): [samueljklee/attractor](https://github.com/samueljklee/attractor) (26 stars, Python), [anishkny/attractor](https://github.com/anishkny/attractor) (10, Python), [point-labs-dev/arc](https://github.com/point-labs-dev/arc) (6, TypeScript), [az9713/attractor-software-factory](https://github.com/az9713/attractor-software-factory) (3, Python), [jaytaylor/attractor-php](https://github.com/jaytaylor/attractor-php) (0), [coreydaley/attractor](https://github.com/coreydaley/attractor) (0, ARCHIVED), [obra/attractor](https://github.com/obra/attractor) (3, fork of the spec), [smartcomputer-ai/lightspeed](https://github.com/smartcomputer-ai/lightspeed) (was `smartcomputer-ai/forge`; 275 stars, Apache-2.0, pushed 2026-11-13, the one small port still active) | various | under 30 each except lightspeed | Feb to Jun 2026 (lightspeed Nov 2026) | mixed | Hobby-scale ports. None has traction. | Agent-neutral. |
| [the-open-engine/zeroshot](https://github.com/the-open-engine/zeroshot) | the-open-engine | 2.2k | 2026-11-14 | MIT | "Multi-agent graph orchestration engine for building your own software factory" with enforced QA workflow. | Agent-neutral. |
| [Runfusion/Fusion](https://github.com/Runfusion/Fusion) | Runfusion | 1.3k | 2026-11-08 | MIT | Created 2026-04. "Your Software Factory", multi-node agents running 24/7. | Not checked. |
| [disler/super-simple-software-factory](https://github.com/disler/super-simple-software-factory) | IndyDevDan | 1.0k | 2026-08-04 | MIT | Created 2026-08. Deterministic Python owns the graph, coding agents do the nodes, packaged as one skill. | Skill for coding agents. |
| [tobihagemann/turbo](https://github.com/tobihagemann/turbo) | Tobias Hagemann | 0.42k | 2026-11-12 | MIT | "Human-gated agentic software factory for Claude Code and Codex". | Built for Claude Code. |
| [github/spec-kit](https://github.com/github/spec-kit) | GitHub | 149.7k | 2026-11-12 | MIT | Spec-driven development toolkit; the reference SDD repo. | Supports Claude Code among agents. |
| [Fission-AI/OpenSpec](https://github.com/Fission-AI/OpenSpec) | Fission AI | 74.8k | 2026-11-14 | MIT | Spec-driven development for AI coding assistants. | Agent-neutral. |
| [bmad-code-org/BMAD-METHOD](https://github.com/bmad-code-org/BMAD-METHOD) | BMad Code | 55.4k | 2026-11-13 | custom | "Breakthrough Method for Agile AI-Driven Development" (role agents, PRD to stories). | Agent-neutral, common with Claude Code. |
| [gsd-build/get-shit-done](https://github.com/gsd-build/get-shit-done) | TÂCHES | 64.1k | 2026-05-31 | MIT | ARCHIVED. Meta-prompting and spec-driven system for Claude Code. Its follow-up [gsd-build/gsd-2](https://github.com/gsd-build/gsd-2) (7.7k) is also ARCHIVED (last push 2026-05-22). Old URL `glittercowboy/get-shit-done` redirects. | Built for Claude Code; dead. |
| [eyaltoledano/claude-task-master](https://github.com/eyaltoledano/claude-task-master) | Eyal Toledano | 28.4k | 2026-04-28 | custom | Task Master: PRD to task graph for coding agents. No push since April 2026. | Named for Claude; stalled. |
| [coleam00/Archon](https://github.com/coleam00/Archon) | Cole Medin | 23.9k | 2026-11-13 | MIT | "First open-source harness builder for AI coding. Make AI coding deterministic and repeatable." | Agent-neutral. |
| [coleam00/context-engineering-intro](https://github.com/coleam00/context-engineering-intro) | Cole Medin | 13.9k | 2026-03-16 | MIT | Context-engineering template (PRP workflow). | Built around Claude Code. |
| [Wirasm/prp](https://github.com/Wirasm/prp) | Wirasm | 2.3k | 2026-10-02 | MIT | Product Requirement Prompts. Old URL `Wirasm/PRPs-agentic-eng` redirects here. | Claude Code. |
| [humanlayer/humanlayer](https://github.com/humanlayer/humanlayer) | HumanLayer | 12.9k | 2026-11-14 | Apache-2.0 | "Best way to get AI coding agents to solve hard problems in complex codebases" (research, plan, implement workflow). | Built on Claude Code (inference). |
| [buildermethods/agent-os](https://github.com/buildermethods/agent-os) | Builder Methods | 5.6k | 2026-10-07 | MIT | Standards injection and spec writing for SDD. | Agent-neutral. |
| [kirodotdev/Kiro](https://github.com/kirodotdev/Kiro) | AWS Kiro | 4.5k | 2026-11-05 | none | Public repo of the Kiro spec-driven IDE (issues/docs; no licence detected). | Competitor IDE. |
| [gotalab/cc-sdd](https://github.com/gotalab/cc-sdd) | gotalab | 3.8k | 2026-10-22 | MIT | Kiro-style SDD harness with skills. | Began for Claude Code. |
| [Pimzino/spec-workflow-mcp](https://github.com/Pimzino/spec-workflow-mcp) | Pimzino | 4.3k | 2026-07-03 | GPL-3.0 | SDD workflow as an MCP server with dashboard. Replaces [Pimzino/claude-code-spec-workflow](https://github.com/Pimzino/claude-code-spec-workflow) (3.9k, last push 2025-09). | Claude Code. |
| [gemini-cli-extensions/conductor](https://github.com/gemini-cli-extensions/conductor) | Google | 3.8k | 2026-09-01 | Apache-2.0 | SDD plugin "for AI coding agents (Antigravity, Claude Code)". | Supports Claude Code. |
| [spec-kitty/spec-kitty](https://github.com/spec-kitty/spec-kitty) | spec-kitty | 1.7k | 2026-11-13 | MIT | SDD with organisational governance. | Agent-neutral. |
| [github/gh-aw](https://github.com/github/gh-aw) | GitHub | 5.6k | 2026-11-14 | MIT | GitHub Agentic Workflows (agents as Actions workflows written in Markdown). | Supports Claude (inference). |
| [microsoft/amplifier](https://github.com/microsoft/amplifier) | Microsoft | 3.1k | 2026-11-13 | MIT | Microsoft's agentic dev environment research project. | Began on Claude Code (inference). |
| [snarktank/ralph](https://github.com/snarktank/ralph) | snarktank | 22.2k | 2026-02-02 | MIT | Most-starred Ralph loop: repeat a fresh-context agent until all PRD items pass. No push since Feb 2026. | Claude Code and Amp. |
| [frankbria/ralph-claude-code](https://github.com/frankbria/ralph-claude-code) | Frank Bria | 9.7k | 2026-11-14 | MIT | Ralph loop "with intelligent exit detection". Most active Ralph repo. | Built for Claude Code. |
| [mikeyobrien/ralph-orchestrator](https://github.com/mikeyobrien/ralph-orchestrator) | Mikey O'Brien | 3.2k | 2026-11-13 | MIT | Event-driven Ralph orchestrator. | Multi-agent incl. Claude. |
| [ghuntley/how-to-ralph-wiggum](https://github.com/ghuntley/how-to-ralph-wiggum) | Geoffrey Huntley | 1.8k | 2026-01-11 | none | The technique's originator's guide. | Technique origin. |
| Other Ralph repos: [michaelshimeles/ralphy](https://github.com/michaelshimeles/ralphy) (3.0k, last push 2026-02), [subsy/ralph-tui](https://github.com/subsy/ralph-tui) (2.5k), [Th0rgal/open-ralph-wiggum](https://github.com/Th0rgal/open-ralph-wiggum) (1.9k), [umputun/ralphex](https://github.com/umputun/ralphex) (1.5k, active), [AnandChowdhary/continuous-claude](https://github.com/AnandChowdhary/continuous-claude) (1.4k, "Ralph loop with PRs"), [ClaytonFarr/ralph-playbook](https://github.com/ClaytonFarr/ralph-playbook) (1.0k), [snwfdhmp/awesome-ralph](https://github.com/snwfdhmp/awesome-ralph) (0.9k), [vercel-labs/ralph-loop-agent](https://github.com/vercel-labs/ralph-loop-agent) (0.8k), [iannuttall/ralph](https://github.com/iannuttall/ralph) (0.95k, ARCHIVED) | various | see cell | mostly Jan 2026 creation | mostly MIT | The Ralph wave was created in Jan 2026; most single-script variants stopped moving by Feb to June 2026. | Mostly Claude Code. |
| [snarktank/ai-dev-tasks](https://github.com/snarktank/ai-dev-tasks) | snarktank | 7.8k | 2025-11-05 | Apache-2.0 | PRD and task-list prompt files. No push in a year. | Agent-neutral; dormant. |

#### 5. Benchmarks and evals

| Repo | Maintainer | Stars (approx.) | Last push | Licence | What it is and why it matters | Relation to Claude / Claude Code |
|---|---|---|---|---|---|---|
| [SWE-bench/SWE-bench](https://github.com/SWE-bench/SWE-bench) | SWE-bench team | 6.2k | 2026-09-18 | MIT | The reference benchmark for resolving real GitHub issues. | Standard yardstick for Claude models. |
| [SWE-bench/experiments](https://github.com/SWE-bench/experiments) | same | 0.29k | 2026-09-03 | none | Submitted predictions, logs and trajectories. | Data. |
| [SWE-bench/SWE-smith](https://github.com/SWE-bench/SWE-smith) | same | 0.83k | 2026-11-09 | MIT | Synthetic task generation for training SWE agents. | Research. |
| [scaleapi/SWE-bench_Pro-os](https://github.com/scaleapi/SWE-bench_Pro-os) | Scale AI | 0.56k | 2026-09-22 | MIT | SWE-Bench Pro, long-horizon tasks. Paper: 1,865 problems from 41 repos ([arXiv 2509.16941](https://arxiv.org/html/2509.16941v2)). | Yardstick. |
| [microsoft/SWE-bench-Live](https://github.com/microsoft/SWE-bench-Live) | Microsoft | 0.26k | 2026-11-08 | MIT | Continuously refreshed SWE-bench to limit contamination. | Yardstick. |
| [multi-swe-bench/multi-swe-bench](https://github.com/multi-swe-bench/multi-swe-bench) | ByteDance group | 0.36k | 2025-12-18 | Apache-2.0 | Multilingual issue resolving. Quiet for 11 months. | Yardstick. |
| [amazon-science/SWE-PolyBench](https://github.com/amazon-science/SWE-PolyBench) | Amazon | 89 | 2026-08-14 | MIT | Multi-language repo-level benchmark. | Yardstick. |
| [harbor-framework/harbor](https://github.com/harbor-framework/harbor) | Harbor (ex Laude Institute) | 7.0k | 2026-11-14 | Apache-2.0 | "Framework for evaluating and improving agents"; the harness behind Terminal-Bench 2. Old URL `laude-institute/harbor` redirects. The most active eval-harness repo observed. | Runs Claude Code as an agent under test (inference). |
| [harbor-framework/terminal-bench](https://github.com/harbor-framework/terminal-bench) | same | 1.05k | 2026-11-14 | Apache-2.0 | Created 2026-01. Current Terminal-Bench ("Measuring and evolving with the frontier of agent work"). | Yardstick for terminal agents. |
| [harbor-framework/terminal-bench-1](https://github.com/harbor-framework/terminal-bench-1) | same | 2.6k | 2026-07-11 | Apache-2.0 | The original Terminal-Bench. Old URL `laude-institute/terminal-bench` redirects here. | Superseded by the row above. |
| [UKGovernmentBEIS/inspect_ai](https://github.com/UKGovernmentBEIS/inspect_ai) | UK AI Security Institute | 3.2k | 2026-11-14 | MIT | Inspect, the standard open eval framework. | Used by METR and Anthropic-adjacent safety work. |
| [UKGovernmentBEIS/inspect_evals](https://github.com/UKGovernmentBEIS/inspect_evals) | same | 0.74k | 2026-11-13 | MIT | Community eval collection for Inspect. | Yardstick. |
| [METR/hawk](https://github.com/METR/hawk) | METR | 0.11k | 2026-11-14 | MIT | Created 2026-03. "Run Inspect AI evals in the cloud"; METR's current platform ([metr.org](https://metr.org/measuring-autonomous-ai-capabilities/)). | Evaluates frontier models incl. Claude. |
| [METR/vivaria](https://github.com/METR/vivaria) | METR | 0.14k | 2026-10-07 | MIT | ARCHIVED. METR's former eval platform; METR moved to Inspect ([vivaria.metr.org](https://vivaria.metr.org/)). | Superseded by Inspect and Hawk. |
| [METR/task-standard](https://github.com/METR/task-standard) | METR | 0.20k | 2026-10-07 | MIT | ARCHIVED. Also archived: [METR/public-tasks](https://github.com/METR/public-tasks), [METR/RE-Bench](https://github.com/METR/RE-Bench), [METR/inspect-action](https://github.com/METR/inspect-action), [METR/inspect-tasks-public](https://github.com/METR/inspect-tasks-public). | Superseded. |
| [METR/eval-analysis-public](https://github.com/METR/eval-analysis-public) | METR | 0.35k | 2026-03-06 | none | Analysis pipeline for METR's time-horizon results. | Data on Claude models. |
| [openai/frontier-evals](https://github.com/openai/frontier-evals) | OpenAI | 1.3k | 2026-10-12 | MIT | OpenAI frontier evals. Old URL `openai/preparedness` redirects here. [openai/SWELancer-Benchmark](https://github.com/openai/SWELancer-Benchmark) (1.4k) is ARCHIVED. | Yardstick. |
| [openai/mle-bench](https://github.com/openai/mle-bench) | OpenAI | 1.8k | 2026-04-24 | custom | ML-engineering agent benchmark. | Yardstick. |
| [openai/evals](https://github.com/openai/evals) | OpenAI | 19.7k | 2026-04-14 | custom | Older eval framework and registry. | Legacy. |
| [sierra-research/tau2-bench](https://github.com/sierra-research/tau2-bench) | Sierra | 2.4k | 2026-11-10 | MIT | Tool-agent-user interaction benchmark. Replaces [tau-bench](https://github.com/sierra-research/tau-bench) (1.5k, last push 2026-03). | Yardstick. |
| [xlang-ai/OSWorld](https://github.com/xlang-ai/OSWorld) | XLANG | 3.3k | 2026-11-12 | Apache-2.0 | Computer-use benchmark. | Yardstick for computer use. |
| [meridianlabs-ai/inspect_petri](https://github.com/meridianlabs-ai/inspect_petri) | Meridian Labs | 1.4k | 2026-11-13 | MIT | Alignment auditing agent on Inspect. Old URL `safety-research/petri` redirects here. | Originated from Anthropic-affiliated safety research (inference). |
| [safety-research/bloom](https://github.com/safety-research/bloom) | safety-research | 1.4k | 2026-05-07 | MIT | Behaviour evaluation generator. | Same origin (inference). |
| [OpenHands/benchmarks](https://github.com/OpenHands/benchmarks) | OpenHands | 0.13k | 2026-11-09 | MIT | Evaluation harness for OpenHands V1. | Model-agnostic. |
| [promptfoo/promptfoo](https://github.com/promptfoo/promptfoo) | Promptfoo | 27.2k | 2026-11-14 | MIT | Prompt, agent and RAG testing and red teaming. | Model-agnostic. |
| [confident-ai/deepeval](https://github.com/confident-ai/deepeval) | Confident AI | 19.5k | 2026-11-12 | Apache-2.0 | LLM evaluation framework. | Model-agnostic. |
| [SWE-Gym/SWE-Gym](https://github.com/SWE-Gym/SWE-Gym) | SWE-Gym | 0.76k | 2026-11-01 | Apache-2.0 | Training environment for SWE agents. | Research. |

Smaller or stale, verified: [Aider-AI/polyglot-benchmark](https://github.com/Aider-AI/polyglot-benchmark) (0.23k, single push 2024-12-22); [LiveCodeBench/LiveCodeBench](https://github.com/LiveCodeBench/LiveCodeBench) (0.97k, last push 2025-07); [bigcode-project/bigcodebench](https://github.com/bigcode-project/bigcodebench) (0.52k, ARCHIVED); [TheAgentCompany/TheAgentCompany](https://github.com/TheAgentCompany/TheAgentCompany) (0.82k, last push 2025-11); [commit-0/commit0](https://github.com/commit-0/commit0) (0.19k); [logic-star-ai/swt-bench](https://github.com/logic-star-ai/swt-bench) (92); [SWE-bench/sb-cli](https://github.com/SWE-bench/sb-cli) (84); [augmentcode/augment-swebench-agent](https://github.com/augmentcode/augment-swebench-agent) (0.88k); [AutoCodeRoverSG/auto-code-rover](https://github.com/AutoCodeRoverSG/auto-code-rover) (3.1k); [aorwall/moatless-tools](https://github.com/aorwall/moatless-tools) (0.65k, last push 2025-09).

#### 6. Protocols and infrastructure

| Repo | Maintainer | Stars (approx.) | Last push | Licence | What it is and why it matters | Relation to Claude / Claude Code |
|---|---|---|---|---|---|---|
| [modelcontextprotocol/modelcontextprotocol](https://github.com/modelcontextprotocol/modelcontextprotocol) | MCP project | 9.7k | 2026-11-14 | custom | MCP specification and docs. | Protocol created by Anthropic; native in Claude Code. |
| [modelcontextprotocol/servers](https://github.com/modelcontextprotocol/servers) | MCP project | 92.0k | 2026-11-12 | custom | Reference servers. | Same. |
| [modelcontextprotocol/python-sdk](https://github.com/modelcontextprotocol/python-sdk) | MCP project | 24.9k | 2026-11-05 | MIT | Official Python SDK. Other official SDKs verified: [typescript-sdk](https://github.com/modelcontextprotocol/typescript-sdk) (13.8k), [go-sdk](https://github.com/modelcontextprotocol/go-sdk) (5.3k, with Google), [csharp-sdk](https://github.com/modelcontextprotocol/csharp-sdk) (4.6k, with Microsoft), [rust-sdk](https://github.com/modelcontextprotocol/rust-sdk) (4.1k), [java-sdk](https://github.com/modelcontextprotocol/java-sdk) (3.8k, with Spring AI). | Same. |
| [modelcontextprotocol/inspector](https://github.com/modelcontextprotocol/inspector) | MCP project | 11.3k | 2026-11-12 | custom | Testing tool for MCP servers. | Same. |
| [modelcontextprotocol/registry](https://github.com/modelcontextprotocol/registry) | MCP project | 7.5k | 2026-11-13 | custom | Community registry service for MCP servers. | Same. |
| [modelcontextprotocol/ext-apps](https://github.com/modelcontextprotocol/ext-apps) | MCP project | 3.1k | 2026-11-10 | custom | MCP Apps: UI embedded in chat, served by MCP servers. | Same. |
| [PrefectHQ/fastmcp](https://github.com/PrefectHQ/fastmcp) | Prefect | 28.4k | 2026-11-14 | Apache-2.0 | Pythonic MCP server/client framework. Old URL `jlowin/fastmcp` redirects here. | MCP ecosystem. |
| [github/github-mcp-server](https://github.com/github/github-mcp-server) | GitHub | 34.4k | 2026-11-13 | MIT | Official GitHub MCP server. | Commonly added to Claude Code. |
| [microsoft/playwright-mcp](https://github.com/microsoft/playwright-mcp) | Microsoft | 39.6k | 2026-11-13 | Apache-2.0 | Browser automation MCP server. | Commonly added to Claude Code. |
| [ChromeDevTools/chrome-devtools-mcp](https://github.com/ChromeDevTools/chrome-devtools-mcp) | Google Chrome | 55.5k | 2026-11-13 | Apache-2.0 | "Chrome DevTools for coding agents". | Commonly added to Claude Code. |
| [vercel-labs/agent-browser](https://github.com/vercel-labs/agent-browser) | Vercel | 50.8k | 2026-11-14 | Apache-2.0 | Created 2026-01. Browser automation CLI for agents (CLI instead of MCP). | Agent-neutral. |
| [awslabs/mcp](https://github.com/awslabs/mcp) | AWS | 9.9k | 2026-11-13 | Apache-2.0 | AWS MCP servers. Also [microsoft/mcp](https://github.com/microsoft/mcp) (3.9k). | MCP ecosystem. |
| [mcp-use/mcp-use](https://github.com/mcp-use/mcp-use) | mcp-use | 11.0k | 2026-11-13 | MIT | Full-stack MCP framework. | MCP ecosystem. |
| [IBM/mcp-context-forge](https://github.com/IBM/mcp-context-forge) | IBM | 4.8k | 2026-11-13 | Apache-2.0 | Gateway/registry in front of MCP, A2A and REST. | MCP ecosystem. |
| [agentgateway/agentgateway](https://github.com/agentgateway/agentgateway) | agentgateway | 6.2k | 2026-11-14 | Apache-2.0 | Proxy for agents and MCP servers. | MCP ecosystem. |
| [docker/mcp-gateway](https://github.com/docker/mcp-gateway) | Docker | 1.6k | 2026-10-26 | MIT | `docker mcp` CLI plugin and gateway. | MCP ecosystem. |
| [a2aproject/A2A](https://github.com/a2aproject/A2A) | A2A project (Linux Foundation) | 26.5k | 2026-11-13 | Apache-2.0 | Agent2Agent protocol. ([a2a-python](https://github.com/a2aproject/a2a-python): 2.2k.) | Complementary to MCP. |
| [agentsmd/agents.md](https://github.com/agentsmd/agents.md) | agents.md project | 25.5k | 2026-09-10 | MIT | AGENTS.md format. Old URL `openai/agents.md` redirects here. | Cross-agent counterpart of CLAUDE.md. |
| [agentclientprotocol/agent-client-protocol](https://github.com/agentclientprotocol/agent-client-protocol) | ACP project | 4.6k | 2026-11-13 | Apache-2.0 | "A protocol for connecting any editor to any agent." | Claude reachable via claude-agent-acp. |
| [ag-ui-protocol/ag-ui](https://github.com/ag-ui-protocol/ag-ui) | AG-UI | 17.2k | 2026-11-13 | MIT | Agent-to-frontend protocol. | Agent-neutral. |
| [e2b-dev/E2B](https://github.com/e2b-dev/E2B) | E2B | 14.9k | 2026-11-13 | Apache-2.0 | Cloud sandboxes for agents. Runtime: [e2b-dev/runtime](https://github.com/e2b-dev/runtime) (1.8k; old URL `e2b-dev/infra` redirects). Also [code-interpreter](https://github.com/e2b-dev/code-interpreter) (2.4k), [desktop](https://github.com/e2b-dev/desktop) (1.6k). | Agent-neutral sandbox. |
| [daytonaio/daytona](https://github.com/daytonaio/daytona) | Daytona | 71.3k | 2026-07-24 | none detected | ARCHIVED. README: "As of June 2026, Daytona's core development has moved to a private codebase. This repository will receive no further updates." Vendor post: [daytona.io](https://www.daytona.io/dotfiles/updates/daytona-is-going-closed-source). Community fork: [nightona-co/nightona](https://github.com/nightona-co/nightona) (26 stars, AGPL-3.0, last push 2026-09-28). | Went closed source. |
| [opensandbox-group/OpenSandbox](https://github.com/opensandbox-group/OpenSandbox) | OpenSandbox (ex Alibaba) | 17.3k | 2026-11-13 | Apache-2.0 | Sandbox runtime for agents. Old URL `alibaba/OpenSandbox` redirects here. | Agent-neutral. |
| [superradcompany/microsandbox](https://github.com/superradcompany/microsandbox) | Super Rad Co | 9.1k | 2026-11-13 | Apache-2.0 | Local-first microVM runtime. Old URL `zerocore-ai/microsandbox` redirects here. | Agent-neutral. |
| [kubernetes-sigs/agent-sandbox](https://github.com/kubernetes-sigs/agent-sandbox) | Kubernetes SIG | 4.6k | 2026-11-13 | Apache-2.0 | Kubernetes primitive for isolated stateful agent workloads. | Agent-neutral. |
| [cloudflare/sandbox-sdk](https://github.com/cloudflare/sandbox-sdk) | Cloudflare | 1.2k | 2026-11-10 | custom | Sandboxed code on Cloudflare. | Agent-neutral. |
| [trailofbits/claude-code-devcontainer](https://github.com/trailofbits/claude-code-devcontainer) | Trail of Bits | 0.98k | 2026-11-09 | Apache-2.0 | Devcontainer for running Claude Code in bypass mode safely. | Built for Claude Code. |
| [langfuse/langfuse](https://github.com/langfuse/langfuse) | Langfuse | 37.4k | 2026-11-13 | custom | Open LLM engineering platform: tracing, evals, prompt management. | Model-agnostic. |
| [Arize-ai/phoenix](https://github.com/Arize-ai/phoenix) | Arize | 12.3k | 2026-11-13 | custom | AI observability and evaluation. | Model-agnostic. |
| [comet-ml/opik](https://github.com/comet-ml/opik) | Comet | 23.4k | 2026-11-14 | Apache-2.0 | Tracing and evaluation. | Model-agnostic. |
| [mlflow/mlflow](https://github.com/mlflow/mlflow) | MLflow | 28.8k | 2026-11-14 | Apache-2.0 | Now "AI engineering platform for agents, LLMs, and ML models". | Model-agnostic. |
| [traceloop/openllmetry](https://github.com/traceloop/openllmetry) | Traceloop | 7.5k | 2026-11-09 | Apache-2.0 | OpenTelemetry instrumentation for LLM apps. | Model-agnostic. |
| [Helicone/helicone](https://github.com/Helicone/helicone) | Helicone | 6.3k | 2026-11-12 | Apache-2.0 | LLM observability. Also [AgentOps-AI/agentops](https://github.com/AgentOps-AI/agentops) (6.0k, last push 2026-06), [wandb/weave](https://github.com/wandb/weave) (1.1k). | Model-agnostic. |
| [BerriAI/litellm](https://github.com/BerriAI/litellm) | BerriAI | 63.2k | 2026-11-14 | custom | AI gateway to 100+ model APIs. | Often used to route Claude Code (inference). |
| [mem0ai/mem0](https://github.com/mem0ai/mem0) | Mem0 | 68.9k | 2026-11-06 | Apache-2.0 | Memory layer for agents. | Model-agnostic. |
| [browser-use/browser-use](https://github.com/browser-use/browser-use) | Browser Use | 121.0k | 2026-11-13 | MIT | Browser agents library. Also [browserbase/stagehand](https://github.com/browserbase/stagehand) (26.0k, MIT). | Model-agnostic. |
| [ComposioHQ/composio](https://github.com/ComposioHQ/composio) | Composio | 31.1k | 2026-11-14 | MIT | 1000+ toolkits with auth for agents. | Model-agnostic. |
| [entireio/cli](https://github.com/entireio/cli) | Entire | 5.3k | 2026-11-13 | MIT | Created 2026-01. Captures agent sessions alongside git commits. | Hooks into Claude Code (inference). |

#### 7. Curated "awesome" lists and learning repos

| Repo | Maintainer | Stars (approx.) | Last push | Licence | What it is and why it matters | Relation to Claude / Claude Code |
|---|---|---|---|---|---|---|
| [anthropics/claude-cookbooks](https://github.com/anthropics/claude-cookbooks) | Anthropic | 54.6k | 2026-11-04 | MIT | Notebooks and recipes. Old URL `anthropics/anthropic-cookbook` redirects here. | Official. |
| [anthropics/courses](https://github.com/anthropics/courses) | Anthropic | 23.0k | 2026-08-28 | custom | ARCHIVED (last push 2026-08-28). Anthropic's educational courses. | Official; frozen. |
| [anthropics/prompt-eng-interactive-tutorial](https://github.com/anthropics/prompt-eng-interactive-tutorial) | Anthropic | 39.3k | 2026-08-28 | none | Interactive prompt engineering tutorial. | Official. |
| [anthropics/claude-quickstarts](https://github.com/anthropics/claude-quickstarts) | Anthropic | 20.9k | 2026-11-06 | MIT | Deployable starter apps on the Claude API. | Official. |
| [anthropics/claude-code-monitoring-guide](https://github.com/anthropics/claude-code-monitoring-guide) | Anthropic | 0.39k | 2025-07-29 | none | Telemetry/ROI guide. Single push in July 2025. | Official; stale. |
| [hesreallyhim/awesome-claude-code](https://github.com/hesreallyhim/awesome-claude-code) | hesreallyhim | 58.0k | 2026-11-14 | custom | The main curated Claude Code list. | Claude Code. |
| [shanraisshan/claude-code-best-practice](https://github.com/shanraisshan/claude-code-best-practice) | shanraisshan | 69.0k | 2026-11-14 | MIT | "From vibe coding to agentic engineering" practice guide. | Claude Code. |
| [luongnv89/claude-howto](https://github.com/luongnv89/claude-howto) | luongnv89 | 47.2k | 2026-11-13 | MIT | Visual example-driven guide with templates. | Claude Code. |
| [shareAI-lab/learn-claude-code](https://github.com/shareAI-lab/learn-claude-code) | shareAI-lab | 80.4k | 2026-10-27 | MIT | Builds a nano Claude Code-like harness from scratch. | Teaches Claude Code's architecture. |
| [ykdojo/claude-code-tips](https://github.com/ykdojo/claude-code-tips) | ykdojo | 10.3k | 2026-09-25 | custom | 45+ tips. | Claude Code. |
| [FlorianBruniaux/claude-code-ultimate-guide](https://github.com/FlorianBruniaux/claude-code-ultimate-guide) | Florian Bruniaux | 6.4k | 2026-11-13 | CC-BY-SA-4.0 | Long-form guide with quizzes. | Claude Code. |
| [zebbern/claude-code-guide](https://github.com/zebbern/claude-code-guide) | zebbern | 4.7k | 2026-11-14 | MIT | Setup, commands, workflows. | Claude Code. |
| [Windy3f3f3f3f/how-claude-code-works](https://github.com/Windy3f3f3f3f/how-claude-code-works) | Windy3f3f3f3f | 3.8k | 2026-08-17 | MIT | Deep dive into Claude Code internals. | Claude Code (third party analysis). |
| [humanlayer/12-factor-agents](https://github.com/humanlayer/12-factor-agents) | HumanLayer | 27.2k | 2025-09-21 | custom | Principles for production LLM agents. No push in 14 months but still widely cited. | Agent-neutral. |
| [ai-boost/awesome-harness-engineering](https://github.com/ai-boost/awesome-harness-engineering) | ai-boost | 5.2k | 2026-11-13 | custom | Created 2026-03. Harness-engineering list. Also [walkinglabs/awesome-harness-engineering](https://github.com/walkinglabs/awesome-harness-engineering) (4.7k). | Agent-neutral. |
| [RyanAlberts/best-of-Agent-Harnesses](https://github.com/RyanAlberts/best-of-Agent-Harnesses) | Ryan Alberts | 1.5k | 2026-11-08 | CC-BY-SA-4.0 | "Ranked list of 187 AI agent harnesses", rescored weekly. | Agent-neutral. |
| [bradAGI/awesome-cli-coding-agents](https://github.com/bradAGI/awesome-cli-coding-agents) | bradAGI | 1.5k | 2026-11-09 | none | Directory of terminal coding agents and orchestrating harnesses. | Agent-neutral. |
| [punkpeye/awesome-mcp-servers](https://github.com/punkpeye/awesome-mcp-servers) | punkpeye | 97.7k | 2026-11-06 | MIT | Main MCP server list. [wong2/awesome-mcp-servers](https://github.com/wong2/awesome-mcp-servers) (4.4k, last push 2026-07); [appcypher/awesome-mcp-servers](https://github.com/appcypher/awesome-mcp-servers) (5.8k, ARCHIVED). | MCP. |
| [Shubhamsaboo/awesome-llm-apps](https://github.com/Shubhamsaboo/awesome-llm-apps) | Shubham Saboo | 144.6k | 2026-11-11 | Apache-2.0 | 100+ agent, skill and RAG apps. | Model-agnostic. |
| [microsoft/ai-agents-for-beginners](https://github.com/microsoft/ai-agents-for-beginners) | Microsoft | 79.6k | 2026-11-07 | MIT | 18-lesson course. Also [microsoft/mcp-for-beginners](https://github.com/microsoft/mcp-for-beginners) (17.6k). | Model-agnostic. |
| [huggingface/agents-course](https://github.com/huggingface/agents-course) | Hugging Face | 34.9k | 2026-11-10 | Apache-2.0 | Agents course. | Model-agnostic. |
| [datawhalechina/hello-agents](https://github.com/datawhalechina/hello-agents) | Datawhale | 87.0k | 2026-11-13 | custom | Chinese-language "build agents from scratch" tutorial. | Model-agnostic. |
| [bojieli/ai-agent-book](https://github.com/bojieli/ai-agent-book) | Bojie Li | 57.9k | 2026-10-08 | Apache-2.0 | Open book (Chinese) on agent design and engineering, with PDF and code. | Model-agnostic. |
| [NirDiamant/GenAI_Agents](https://github.com/NirDiamant/GenAI_Agents) | Nir Diamant | 25.0k | 2026-11-02 | custom | 50+ agent tutorials. Also [agents-towards-production](https://github.com/NirDiamant/agents-towards-production) (21.9k). | Model-agnostic. |
| [openai/openai-cookbook](https://github.com/openai/openai-cookbook) | OpenAI | 77.1k | 2026-11-13 | MIT | OpenAI's cookbook. | Counterpart. |
| [dair-ai/Prompt-Engineering-Guide](https://github.com/dair-ai/Prompt-Engineering-Guide) | DAIR.AI | 80.0k | 2026-03-11 | MIT | Prompt and context engineering guide. | Model-agnostic. |
| [e2b-dev/awesome-ai-agents](https://github.com/e2b-dev/awesome-ai-agents) | E2B | 30.9k | 2026-08-21 | custom | List of autonomous agents. Others: [kyrolabs/awesome-agents](https://github.com/kyrolabs/awesome-agents) (3.0k), [jamesmurdza/awesome-ai-devtools](https://github.com/jamesmurdza/awesome-ai-devtools) (4.0k), [ashishpatel26/500-AI-Agents-Projects](https://github.com/ashishpatel26/500-AI-Agents-Projects) (39.8k), [sourcegraph/awesome-code-ai](https://github.com/sourcegraph/awesome-code-ai) (1.7k, ARCHIVED). | Model-agnostic. |
| [jasontang-ai/Context-Engineering](https://github.com/jasontang-ai/Context-Engineering) | jasontang-ai | 9.3k | 2026-02-27 | MIT | Context engineering handbook. Old URL `davidkimai/Context-Engineering` redirects here. | Model-agnostic. |
| [karpathy/autoresearch](https://github.com/karpathy/autoresearch) | Andrej Karpathy | 100.0k | 2026-03-26 | none | Agents running research on nanochat training automatically; widely cited autonomy example. | Not Claude-specific. |

#### De facto references and risers, summarised from the tables

- Harness references by stars and daily activity: anomalyco/opencode (226.7k), anthropics/claude-code (155.6k), openai/codex (135.2k), google-gemini/gemini-cli (108.8k), OpenHands/OpenHands (93.4k), cline/cline (71.6k) — all pushed 2026-11-13 or 11-14 ([opencode](https://github.com/anomalyco/opencode), [claude-code](https://github.com/anthropics/claude-code), [codex](https://github.com/openai/codex), [gemini-cli](https://github.com/google-gemini/gemini-cli), [OpenHands](https://github.com/OpenHands/OpenHands), [cline](https://github.com/cline/cline)).
- Rising harnesses created or re-homed in 2026: deepseek-ai/deepseek-harness (created 2026-08-13, 280.6k), earendil-works/pi (121.9k), xai-org/grok-build (created 2026-07-14, 27.8k), MoonshotAI/kimi-code (created 2026-05-22) ([deepseek-harness](https://github.com/deepseek-ai/deepseek-harness), [pi](https://github.com/earendil-works/pi), [grok-build](https://github.com/xai-org/grok-build), [kimi-code](https://github.com/MoonshotAI/kimi-code)).
- Skills references: obra/superpowers (317.3k) and anthropics/skills (194.2k); 2026 risers created this year with over 100k stars include mattpocock/skills, affaan-m/ECC, DietrichGebert/ponytail, garrytan/gstack, JuliusBrussee/caveman, addyosmani/agent-skills, Leonxlnx/taste-skill, Graphify-Labs/graphify ([superpowers](https://github.com/obra/superpowers), [skills](https://github.com/anthropics/skills), [mattpocock/skills](https://github.com/mattpocock/skills), [ECC](https://github.com/affaan-m/ECC), [ponytail](https://github.com/DietrichGebert/ponytail), [gstack](https://github.com/garrytan/gstack)).
- Fleet-manager risers, all created in 2026: stablyai/orca (124.5k), paperclipai/paperclip (113.7k), pingdotgg/t3code (59.7k), multica-ai/multica (56.1k), herdrdev/herdr (50.9k), openai/symphony (28.0k) ([orca](https://github.com/stablyai/orca), [paperclip](https://github.com/paperclipai/paperclip), [t3code](https://github.com/pingdotgg/t3code), [multica](https://github.com/multica-ai/multica), [herdr](https://github.com/herdrdev/herdr), [symphony](https://github.com/openai/symphony)).
- Spec-driven references: github/spec-kit (149.7k) and Fission-AI/OpenSpec (74.8k), both active this week; BMAD-METHOD (55.4k) third ([spec-kit](https://github.com/github/spec-kit), [OpenSpec](https://github.com/Fission-AI/OpenSpec), [BMAD](https://github.com/bmad-code-org/BMAD-METHOD)).
- Software-factory repos are small: strongdm/attractor has 1.3k stars and no push since 2026-03-17; the largest implementation, fabro-sh/fabro, has 1.8k; StrongDM lists 19 community implementations ([attractor](https://github.com/strongdm/attractor), [fabro](https://github.com/fabro-sh/fabro), [factory.strongdm.ai](https://factory.strongdm.ai/products/attractor)).
- Eval references: SWE-bench/SWE-bench (6.2k) and UKGovernmentBEIS/inspect_ai (3.2k); the riser is harbor-framework/harbor (7.0k, created 2025-08, pushed daily), which now has more stars than SWE-bench itself ([SWE-bench](https://github.com/SWE-bench/SWE-bench), [inspect_ai](https://github.com/UKGovernmentBEIS/inspect_ai), [harbor](https://github.com/harbor-framework/harbor)).
- Token-efficiency tools are a distinct 2026 riser group: rtk-ai/rtk (86.5k), headroomlabs-ai/headroom (79.6k, created 2026-01), JuliusBrussee/caveman (119.7k) ([rtk](https://github.com/rtk-ai/rtk), [headroom](https://github.com/headroomlabs-ai/headroom), [caveman](https://github.com/JuliusBrussee/caveman)).

### Inferences
- Attention in 2026 moved from frameworks (LangGraph 44.9k, CrewAI 60.9k, AutoGen 61.8k, all older) to harness add-ons: skills packs and fleet managers created in 2026 out-star every general agent framework except LangChain.
- The software-factory idea (Attractor-style graph pipelines) is still a niche by GitHub attention: two orders of magnitude fewer stars than spec-driven kits. Spec-kit and OpenSpec are the mainstream path; Attractor implementations are experimental.
- Evals infrastructure consolidated on two harnesses: Inspect (METR archived its own stack in favour of it) and Harbor (Terminal-Bench moved under it).
- Very high star counts on repos under a year old (several above 200k) suggest star counts are no longer comparable across years; push recency and renames are better health signals.

### Gaps
- I could not verify star authenticity or real usage (downloads, installs). GitHub stars were the only popularity metric collected.
- GitHub Trending pages and topic pages were not scraped; discovery used the Search API (topic and keyword queries sorted by stars), so mid-sized rising repos outside the queried topics may be missing.
- No Hacker News threads were read directly; HN evidence is from secondary summaries only.
- "Relation to Claude" entries marked "(inference)" were not confirmed against each README.
- Several 2026 high-star repos with thin descriptions were not investigated and are left out of the tables: [morluto/rea](https://github.com/morluto/rea) (457.9k, "reverse engineer anything with agents"), [google-research/harness2](https://github.com/google-research/harness2) (23.7k, no description), [andrewyng/openworker](https://github.com/andrewyng/openworker) (19.1k, no description), [google/elephant-goldfish-model](https://github.com/google/elephant-goldfish-model) (18.7k, "plugin for designing and reviewing software with agents"), [deepseek-ai/dsh-superagent-prototype](https://github.com/deepseek-ai/dsh-superagent-prototype) (23.0k), [langchain-ai/openwiki](https://github.com/langchain-ai/openwiki) (17.9k), [codewhale-hq/Codewhale](https://github.com/codewhale-hq/Codewhale) (41.2k), [1jehuang/jcode](https://github.com/1jehuang/jcode) (21.8k), [JetBrains/thinkrail](https://github.com/JetBrains/thinkrail) (8.2k). They exist (returned by the API) and may deserve a follow-up.

## Which ones are specifically built for or commonly paired with Claude Code?

### Takeaway
Anthropic's own repos (claude-code, claude-code-action, the Agent SDKs, skills, claude-plugins-official, sandbox-runtime) form the core; around them sits a large third-party layer that names Claude Code in its description. A clear 2026 pattern is that repos which started Claude-only have renamed themselves to be harness-neutral.

### Cited Findings
- Official Anthropic repos verified active in November 2026: [claude-code](https://github.com/anthropics/claude-code), [claude-code-action](https://github.com/anthropics/claude-code-action), [claude-agent-sdk-python](https://github.com/anthropics/claude-agent-sdk-python), [claude-agent-sdk-typescript](https://github.com/anthropics/claude-agent-sdk-typescript), [skills](https://github.com/anthropics/skills), [claude-plugins-official](https://github.com/anthropics/claude-plugins-official), [knowledge-work-plugins](https://github.com/anthropics/knowledge-work-plugins), [financial-services](https://github.com/anthropics/financial-services), [sandbox-runtime](https://github.com/anthropics/sandbox-runtime), [claude-cookbooks](https://github.com/anthropics/claude-cookbooks), [claude-quickstarts](https://github.com/anthropics/claude-quickstarts).
- Third-party repos whose own description says they are for Claude Code: [garrytan/gstack](https://github.com/garrytan/gstack) ("Garry Tan's exact Claude Code setup"), [Yeachan-Heo/oh-my-claudecode](https://github.com/Yeachan-Heo/oh-my-claudecode), [VoltAgent/awesome-claude-code-subagents](https://github.com/VoltAgent/awesome-claude-code-subagents), [davila7/claude-code-templates](https://github.com/davila7/claude-code-templates), [SuperClaude-Org/SuperClaude_Framework](https://github.com/SuperClaude-Org/SuperClaude_Framework), [alirezarezvani/claude-skills](https://github.com/alirezarezvani/claude-skills), [zilliztech/claude-context](https://github.com/zilliztech/claude-context), [frankbria/ralph-claude-code](https://github.com/frankbria/ralph-claude-code), [AnandChowdhary/continuous-claude](https://github.com/AnandChowdhary/continuous-claude), [winfunc/opcode](https://github.com/winfunc/opcode), [siteboon/claudecodeui](https://github.com/siteboon/claudecodeui), [musistudio/claude-code-router](https://github.com/musistudio/claude-code-router), [trailofbits/claude-code-devcontainer](https://github.com/trailofbits/claude-code-devcontainer), [Dicklesworthstone/claude_code_agent_farm](https://github.com/Dicklesworthstone/claude_code_agent_farm), [tobihagemann/turbo](https://github.com/tobihagemann/turbo), [multica-ai/andrej-karpathy-skills](https://github.com/multica-ai/andrej-karpathy-skills) (a single CLAUDE.md), [obra/superpowers-marketplace](https://github.com/obra/superpowers-marketplace).
- Repos that name Claude Code first in a multi-agent list: [stablyai/orca](https://github.com/stablyai/orca), [pingdotgg/t3code](https://github.com/pingdotgg/t3code), [BloopAI/vibe-kanban](https://github.com/BloopAI/vibe-kanban), [smtg-ai/claude-squad](https://github.com/smtg-ai/claude-squad), [johannesjo/parallel-code](https://github.com/johannesjo/parallel-code), [nimbalyst/nimbalyst](https://github.com/nimbalyst/nimbalyst), [wshobson/agents](https://github.com/wshobson/agents), [VoltAgent/awesome-agent-skills](https://github.com/VoltAgent/awesome-agent-skills), [sickn33/agentic-awesome-skills](https://github.com/sickn33/agentic-awesome-skills), [EveryInc/compound-engineering-plugin](https://github.com/EveryInc/compound-engineering-plugin).
- Renames away from Claude-specific names (old URL redirects verified): everything-claude-code to [affaan-m/ECC](https://github.com/affaan-m/ECC); claude-flow to [ruvnet/ruflo](https://github.com/ruvnet/ruflo); Auto-Claude to [AndyMik90/Aperant](https://github.com/AndyMik90/Aperant); claude-scientific-skills to [K-Dense-AI/scientific-agent-skills](https://github.com/K-Dense-AI/scientific-agent-skills); claude-code-plugins-plus-skills to [jeremylongshore/tons-of-skills-marketplace](https://github.com/jeremylongshore/tons-of-skills-marketplace); claudia to [winfunc/opcode](https://github.com/winfunc/opcode); claude-code-acp to [agentclientprotocol/claude-agent-acp](https://github.com/agentclientprotocol/claude-agent-acp); claude-code-sdk-python to [anthropics/claude-agent-sdk-python](https://github.com/anthropics/claude-agent-sdk-python).
- Claude Code gained built-in worktree support (`--worktree`) in v2.1.49, February 2026, according to secondary blog sources ([heyuan110.com](https://www.heyuan110.com/posts/ai/2026-02-22-claude-code-february-updates/)); this was not checked against Anthropic's changelog.
- The Agent Skills format is now a cross-vendor spec with its own repo, and OpenAI and Google publish skills catalogs ([agentskills/agentskills](https://github.com/agentskills/agentskills), [openai/skills](https://github.com/openai/skills), [google-gemini/gemini-skills](https://github.com/google-gemini/gemini-skills)).

### Inferences
- Claude Code is the default first target for community tooling, but most successful add-ons now ship for Codex, opencode, Pi and others too. Skills written for Claude Code are increasingly portable.
- Built-in worktrees, plugins and skills in Claude Code reduce the need for early wrappers (claude-squad style tmux managers, slash-command collections); the surviving third-party value is in fleet UIs, methodology packs and token savers.

### Gaps
- No usage data shows which of these are actually "commonly paired" in practice; the grouping relies on repo descriptions, topics and stars.
- The Claude Code changelog was not read, so which third-party features have been absorbed natively is not confirmed.

## Which are abandoned, renamed or superseded?

### Takeaway
A large share of 2025's well-known repos changed owner or name in 2026 (GitHub redirects still work), and several high-profile ones are archived: Roo Code, get-shit-done, Daytona's open repo, gpt-engineer, METR's Vivaria stack, anthropics/courses and Kimi CLI.

### Cited Findings

Archived (API `archived: true` on 2026-11-14):
- [RooCodeInc/Roo-Code](https://github.com/RooCodeInc/Roo-Code), last push 2026-05-15; shutdown reported for that date ([morphllm.com](https://www.morphllm.com/roo-code)).
- [gsd-build/get-shit-done](https://github.com/gsd-build/get-shit-done) (64.1k, last push 2026-05-31) and [gsd-build/gsd-2](https://github.com/gsd-build/gsd-2) (last push 2026-05-22).
- [daytonaio/daytona](https://github.com/daytonaio/daytona) (71.3k): README says core development moved to a private codebase in June 2026; vendor announcement at [daytona.io](https://www.daytona.io/dotfiles/updates/daytona-is-going-closed-source).
- [AntonOsika/gpt-engineer](https://github.com/AntonOsika/gpt-engineer), [opencode-ai/opencode](https://github.com/opencode-ai/opencode), [MoonshotAI/kimi-cli](https://github.com/MoonshotAI/kimi-cli), [wshobson/commands](https://github.com/wshobson/commands), [coder/agentapi](https://github.com/coder/agentapi), [jayminwest/overstory](https://github.com/jayminwest/overstory), [brynary/attractor](https://github.com/brynary/attractor), [iannuttall/ralph](https://github.com/iannuttall/ralph).
- [anthropics/courses](https://github.com/anthropics/courses) (last push 2026-08-28).
- METR: [vivaria](https://github.com/METR/vivaria), [task-standard](https://github.com/METR/task-standard), [public-tasks](https://github.com/METR/public-tasks), [RE-Bench](https://github.com/METR/RE-Bench), [inspect-action](https://github.com/METR/inspect-action), [inspect-tasks-public](https://github.com/METR/inspect-tasks-public). METR states it now uses Inspect and its Hawk platform ([metr.org](https://metr.org/measuring-autonomous-ai-capabilities/)).
- [openai/SWELancer-Benchmark](https://github.com/openai/SWELancer-Benchmark), [bigcode-project/bigcodebench](https://github.com/bigcode-project/bigcodebench), [sourcegraph/awesome-code-ai](https://github.com/sourcegraph/awesome-code-ai), [appcypher/awesome-mcp-servers](https://github.com/appcypher/awesome-mcp-servers).

Renamed or moved (old URL returns HTTP 301 to the new one, checked 2026-11-14):

| Old | New |
|---|---|
| sst/opencode | [anomalyco/opencode](https://github.com/anomalyco/opencode) |
| All-Hands-AI/OpenHands | [OpenHands/OpenHands](https://github.com/OpenHands/OpenHands) |
| block/goose | [aaif-goose/goose](https://github.com/aaif-goose/goose) |
| badlogic/pi-mono | [earendil-works/pi](https://github.com/earendil-works/pi) |
| antinomyhq/forge | [tailcallhq/forgecode](https://github.com/tailcallhq/forgecode) |
| steveyegge/gastown, steveyegge/beads | [gastownhall/gastown](https://github.com/gastownhall/gastown), [gastownhall/beads](https://github.com/gastownhall/beads) |
| ruvnet/claude-flow | [ruvnet/ruflo](https://github.com/ruvnet/ruflo) |
| superset-sh/superset | [ParadevAI/Paradev](https://github.com/ParadevAI/Paradev) |
| ComposioHQ/agent-orchestrator, Untrivial-ai/agent-orchestrator | [OrchestratorInc/agent-orchestrator](https://github.com/OrchestratorInc/agent-orchestrator) |
| AndyMik90/Auto-Claude | [AndyMik90/Aperant](https://github.com/AndyMik90/Aperant) |
| coder/mux | [coder/xum](https://github.com/coder/xum) |
| code-yeongyu/oh-my-opencode | [code-yeongyu/oh-my-openagent](https://github.com/code-yeongyu/oh-my-openagent) |
| affaan-m/everything-claude-code | [affaan-m/ECC](https://github.com/affaan-m/ECC) |
| forrestchang/andrej-karpathy-skills | [multica-ai/andrej-karpathy-skills](https://github.com/multica-ai/andrej-karpathy-skills) |
| glittercowboy/get-shit-done | [gsd-build/get-shit-done](https://github.com/gsd-build/get-shit-done) (then archived) |
| sickn33/antigravity-awesome-skills | [sickn33/agentic-awesome-skills](https://github.com/sickn33/agentic-awesome-skills) |
| K-Dense-AI/claude-scientific-skills | [K-Dense-AI/scientific-agent-skills](https://github.com/K-Dense-AI/scientific-agent-skills) |
| jeremylongshore/claude-code-plugins-plus-skills | [jeremylongshore/tons-of-skills-marketplace](https://github.com/jeremylongshore/tons-of-skills-marketplace) |
| getAsterisk/claudia | [winfunc/opcode](https://github.com/winfunc/opcode) |
| ryoppippi/ccusage | [ccusage/ccusage](https://github.com/ccusage/ccusage) |
| anthropics/claude-code-sdk-python | [anthropics/claude-agent-sdk-python](https://github.com/anthropics/claude-agent-sdk-python) |
| anthropics/anthropic-cookbook | [anthropics/claude-cookbooks](https://github.com/anthropics/claude-cookbooks) |
| anthropic-experimental/sandbox-runtime | [anthropics/sandbox-runtime](https://github.com/anthropics/sandbox-runtime) |
| anthropics/financial-services-plugins | [anthropics/financial-services](https://github.com/anthropics/financial-services) |
| zed-industries/claude-code-acp | [agentclientprotocol/claude-agent-acp](https://github.com/agentclientprotocol/claude-agent-acp) |
| laude-institute/harbor | [harbor-framework/harbor](https://github.com/harbor-framework/harbor) |
| laude-institute/terminal-bench | [harbor-framework/terminal-bench-1](https://github.com/harbor-framework/terminal-bench-1) (current benchmark is [harbor-framework/terminal-bench](https://github.com/harbor-framework/terminal-bench)) |
| openai/preparedness | [openai/frontier-evals](https://github.com/openai/frontier-evals) |
| safety-research/petri | [meridianlabs-ai/inspect_petri](https://github.com/meridianlabs-ai/inspect_petri) |
| openai/agents.md | [agentsmd/agents.md](https://github.com/agentsmd/agents.md) |
| jlowin/fastmcp | [PrefectHQ/fastmcp](https://github.com/PrefectHQ/fastmcp) |
| strands-agents/sdk-python | [strands-agents/harness-sdk](https://github.com/strands-agents/harness-sdk) |
| e2b-dev/infra | [e2b-dev/runtime](https://github.com/e2b-dev/runtime) |
| alibaba/OpenSandbox | [opensandbox-group/OpenSandbox](https://github.com/opensandbox-group/OpenSandbox) |
| zerocore-ai/microsandbox | [superradcompany/microsandbox](https://github.com/superradcompany/microsandbox) |
| Wirasm/PRPs-agentic-eng | [Wirasm/prp](https://github.com/Wirasm/prp) |
| davidkimai/Context-Engineering | [jasontang-ai/Context-Engineering](https://github.com/jasontang-ai/Context-Engineering) |
| smartcomputer-ai/forge | [smartcomputer-ai/lightspeed](https://github.com/smartcomputer-ai/lightspeed) |
| gpt-engineer-org/gpt-engineer | [AntonOsika/gpt-engineer](https://github.com/AntonOsika/gpt-engineer) |

Superseded by a named successor (per the repo's own description):
- stravu/crystal: "Crystal is now Nimbalyst" → [nimbalyst/nimbalyst](https://github.com/nimbalyst/nimbalyst).
- Dicklesworthstone/mcp_agent_mail: "Deprecated: superseded by mcp_agent_mail_rust" → [mcp_agent_mail_rust](https://github.com/Dicklesworthstone/mcp_agent_mail_rust).
- MoonshotAI/kimi-cli: "Please use Kimi Code CLI" → [MoonshotAI/kimi-code](https://github.com/MoonshotAI/kimi-code).
- wshobson/commands: "replaced by the plugin marketplace at wshobson/agents" → [wshobson/agents](https://github.com/wshobson/agents).
- ag2ai/ag2 describes itself as "AG2 (formerly AutoGen)", while [microsoft/autogen](https://github.com/microsoft/autogen) is still pushed (2026-11-12) alongside [microsoft/agent-framework](https://github.com/microsoft/agent-framework).
- openai/swarm calls itself "educational"; [openai/openai-agents-python](https://github.com/openai/openai-agents-python) is the maintained framework.

Not archived but stale (no push for roughly five months or more as of 2026-11-14): [Aider-AI/aider](https://github.com/Aider-AI/aider) (2026-05-22), [eyaltoledano/claude-task-master](https://github.com/eyaltoledano/claude-task-master) (2026-04-28), [strongdm/attractor](https://github.com/strongdm/attractor) (2026-03-17), [snarktank/ralph](https://github.com/snarktank/ralph) (2026-02-02), [FoundationAgents/MetaGPT](https://github.com/FoundationAgents/MetaGPT) (2026-01-21), [numman-ali/openskills](https://github.com/numman-ali/openskills) (2026-01-18), [lastmile-ai/mcp-agent](https://github.com/lastmile-ai/mcp-agent) (2026-01-25), [plandex-ai/plandex](https://github.com/plandex-ai/plandex) (2025-10-03), [stitionai/devika](https://github.com/stitionai/devika) (2025-09-25), [humanlayer/12-factor-agents](https://github.com/humanlayer/12-factor-agents) (2025-09-21), [contains-studio/agents](https://github.com/contains-studio/agents) (2025-07-28), [smol-ai/developer](https://github.com/smol-ai/developer) (2024-04-07), [multi-swe-bench](https://github.com/multi-swe-bench/multi-swe-bench) (2025-12-18), [travisvn/awesome-claude-skills](https://github.com/travisvn/awesome-claude-skills) (2026-04-28), [AndyMik90/Aperant](https://github.com/AndyMik90/Aperant) (2026-06-14).

### Inferences
- Renames cluster into three motives: project moved to a foundation or company org (goose, opencode, OpenHands, Gas Town, harbor, fastmcp); project dropped "claude" from its name to go multi-harness (ECC, ruflo, Aperant, scientific-agent-skills); project changed owner or brand (superset to Paradev, agent-orchestrator moved twice).
- A spec with no push for eight months (strongdm/attractor) may be considered finished by its authors rather than abandoned, since it is a specification; activity moved to implementations such as Fabro. This was not confirmed with StrongDM.
- Aider's six-month silence, with Roo Code and get-shit-done archived, shows the first generation of independent open harnesses and Claude Code meta-frameworks is thinning as vendor harnesses absorb their features.

### Gaps
- Reasons for most archivals and renames were not researched (only Roo Code, Daytona and METR have a cited explanation).
- "Stale" is judged only by `pushed_at`; a repo may be stable or developed elsewhere.
- Candidates that returned HTTP 404 or were not found, so could not be verified and are NOT in the catalog: `sourcegraph/amp` and `ampcode/amp` (Amp appears to have no public source repo), `parruda/swarm` and `parruda/claude-swarm`, `DeepCreative/dark-factory` (listed on StrongDM's page but 404), `openai/gdpval`, `SWE-rebench/SWE-rebench`, `nebius/SWE-rebench`, `sierra-research/tau3-bench`, `anthropics/claude-agent-sdk-go`, `daytona/daytona` (the new org named in Daytona's README has no repo by that name).
- Zoo Code (reported community continuation of Roo Code) is verified at [Zoo-Code-Org/Zoo-Code](https://github.com/Zoo-Code-Org/Zoo-Code) (2.1k stars, Apache-2.0, pushed 2026-11-14). Stars and activity were not captured for `TheFellow/fkyeah`, `jhugman/attractor-pi-dev` and `mikeyobrien/rho` (HTTP 200 only).
- "Warren" (named successor to Overstory), "Firstmate" and "Tembo" were mentioned by secondary sources but their repos were not located or checked.
- Conflict: one secondary source says agent-orchestrator's canonical home is Untrivial-ai ([rywalker.com](https://rywalker.com/research/autonomous-agentic-engineering-tools)); GitHub on 2026-11-14 redirects that URL to OrchestratorInc. The live redirect is used here.

## Paid or inaccessible resources

No paywalled page was hit during this research. The items below are resources that could not be accessed, were not fetched, or are closed/commercial, listed so they are not lost.

| Title | Author / publisher | URL | Price or access model | What it reportedly covers | Why it looked worth investigating | Label |
|---|---|---|---|---|---|---|
| GitHub CLI and authenticated GitHub API | GitHub | https://cli.github.com | Free, but `gh` was not installed and no token was available | Authenticated repo metadata, GraphQL, trending | Would allow exact activity data (releases, commits, contributors) beyond the 10 requests/minute unauthenticated search limit | Tool unavailable |
| "Coding agent harness comparison 2026: Claude Code, Codex, Amp, OpenCode, Gemini CLI, Pi" | Tech Stackups (Medium) | https://medium.com/tech-stackups/coding-agent-harness-comparison-2026-claude-code-codex-amp-opencode-gemini-cli-pi-command-ba441d499bc3 | Medium; may be member-only (not confirmed, page not fetched) | Side-by-side harness comparison | Direct comparison of the main harnesses in this catalog; a free copy appears at https://techstackups.com/comparisons/coding-agent-harness-comparison-2026/ | Not fetched; possible login wall |
| Amp | Amp (ex Sourcegraph) | https://github.com/sourcegraph/amp and https://github.com/ampcode/amp | Commercial product; both repo URLs return 404 | Coding agent frequently named next to Claude Code and Codex | Often cited as a top harness; no public repo to catalog | Fetch failure (404) / closed source |
| Daytona (current product) | Daytona | https://github.com/daytona (org named in README); https://www.daytona.io | Core is closed source since June 2026; pricing not checked | Agent sandbox infrastructure | Was the leading open sandbox by stars (71.3k); new org contents not verified (`daytona/daytona` is 404) | Closed source / partly inaccessible |
| Dark Factory | DeepCreative | https://github.com/DeepCreative/dark-factory | Unknown; URL returns 404 (private or deleted) | Python Attractor implementation listed by StrongDM | One of 19 implementations on StrongDM's page | Fetch failure (404) |
| Cursor | Anysphere | https://github.com/cursor/cursor | Commercial, closed source; repo has no licence and is not the product source | Agentic IDE | Major competitor; nothing open to catalog | Closed source |
| Devin, Factory (Droid), Tembo, Cosine/Genie | Cognition, Factory, Tembo, Cosine | Listed at https://rywalker.com/research/autonomous-agentic-engineering-tools | Commercial managed platforms; prices not checked | Managed autonomous coding platforms | Named as the managed-platform tier above open orchestrators; the source page's author discloses he is Tembo's CEO | Paid products, not investigated |
| Conductor | Conductor | no public repo found | Commercial desktop app (not checked) | Parallel Claude Code session manager | Paradev describes itself as an "open-source Codex App and Conductor alternative" | Closed source, not investigated |
| OpenAI GDPval repo | OpenAI | https://github.com/openai/gdpval | URL returns 404 | Economic-value task evaluation | Possible eval to list; no public repo at this path | Fetch failure (404) |
| SWE-rebench | Nebius | https://github.com/SWE-rebench/SWE-rebench and https://github.com/nebius/SWE-rebench | Both 404; correct repo path unknown | Continuously refreshed SWE benchmark | Would belong in the benchmarks table | Fetch failure (404) |
| SWE-bench Pro and Terminal-Bench leaderboards | Scale AI; Harbor/Laude | https://labs.scale.com and https://tbench.ai | Free, not fetched | Current standardised scores | Would give the scores behind the benchmark repos; only secondary summaries were seen | Not fetched |
