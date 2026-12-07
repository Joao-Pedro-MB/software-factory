# Claude Code plugins, skills, hooks and marketplaces worth adding for a Python agent-pipeline developer (as of 15 Nov 2026)

Method note: repo stats come from the GitHub REST API (unauthenticated, fetched 2026-11-15, before the rate limit ran out) or from the GitHub page via WebFetch. "Stars / pushed" below means stargazers_count / pushed_at from that call. Items marked [API] have that data; [page] means a rendered GitHub page (no commit date shown); [snippet] means seen only in a search snippet; [README] means the raw README was read. I did not install or run anything. Quality claims are from READMEs and docs unless stated; I found no independent first-hand evaluations for most third-party plugins, and say so. The earlier survey notes were only grepped for names (not read in full), so overlap with them is not checked line by line.

## Ranked shortlist (what to add, in priority order)

### Takeaway
For a Python orchestrator that launches headless `claude -p` sessions, the highest-value additions are (1) Anthropic's own hook-based guardrails (security-guidance, hookify) and `pyright-lsp`, (2) a cross-model reviewer (`openai/codex-plugin-cc`), (3) Trail of Bits' `mutation-testing`, `property-based-testing` and `spec-to-code-compliance` skills as verifier material for the implement/review stages, (4) a command-parsing safety hook (cc-safety-net) for interactive sessions, and (5) a small number of observability and cost tools (ccusage, `langfuse-observability`, session-report). Large collections (ECC, wshobson, VoltAgent, davila7) are better mined than installed.

### Cited Findings

Tier A: install
1. **pyright-lsp** (official, Python LSP). Adds the Pyright language server for `.py`/`.pyi`; needs `pip/pipx install pyright` or `npm i -g pyright` on PATH. Docs say a plugin's language server "delivers diagnostics or answers a code navigation request" — so you get type diagnostics after edits and navigation. Overlap: none with installed items. Install: `/plugin install pyright-lsp@claude-plugins-official`. Caveat: Pyright only; a ruff-specific LSP is not in the official list I enumerated. — [README](https://github.com/anthropics/claude-plugins-official/blob/main/plugins/pyright-lsp/README.md), [measure.md](https://code.claude.com/docs/en/plugins/measure.md), [marketplace.json](https://raw.githubusercontent.com/anthropics/claude-plugins-official/main/.claude-plugin/marketplace.json). Parent repo anthropics/claude-plugins-official: 47,372 stars, pushed 2026-11-14, Apache-2.0 (individual plugins may carry own licences) [API]. Community alternative marketplace of LSP configs: Piebald-AI/claude-code-lsps, 520 stars, pushed 2026-11-15, no licence field [API] (contents not read).
2. **security-guidance** (official). Pure hook plugin: `PostToolUse` on Edit/Write pattern match (eval, os.system, pickle, workflow files; no model cost), `Stop` end-of-turn background diff review by a separate Claude call (max 30 files, re-prompts up to 3 times), and a `PostToolUse` on `git commit`/`git push` agentic review (cap 20 per rolling hour). Reviews default to an Opus model (cost); env switches `ENABLE_STOP_REVIEW=0`, `ENABLE_COMMIT_REVIEW=0`, `SECURITY_GUIDANCE_DISABLE=1`; custom rules in `.claude/security-patterns.yaml` and `.claude/claude-security-guidance.md`. Needs Python 3.10+ and creates a venv in `~/.claude/security/`. Does not block writes. Overlap: partly with built-in `/security-review` (on demand) and engineering code-review; this one is automatic. Concern for a pipeline: it only reviews commits Claude makes via the Bash tool and spends Opus usage per turn; disable the model layers inside factory sessions and keep the pattern layer. Install: `/plugin install security-guidance@claude-plugins-official`. — [docs](https://code.claude.com/docs/en/security-guidance)
3. **hookify** (official). `/hookify <instruction>` writes a markdown rule file `.claude/hookify.<name>.local.md` (YAML frontmatter + regex); `/hookify` with no args mines the conversation for behaviours you corrected; `/hookify:list`, `/hookify:configure`, `/hookify:help`. Rules take effect on next tool use without restart. Good for turning "never edit tests during implement" or "never touch AGENTS.md" style rules into enforced hooks. Overlap: the installed `update-config` skill edits hooks by hand; hookify is the rule-generator layer. Install: `/plugin install hookify@claude-plugins-official`. — [README](https://raw.githubusercontent.com/anthropics/claude-plugins-official/main/plugins/hookify/README.md)
4. **openai/codex-plugin-cc** (cross-model second opinion). Adds `/codex:review` (read-only, `--base <ref>`, `--background`), `/codex:adversarial-review` (steerable, takes focus text), `/codex:rescue`, `/codex:transfer`, `/codex:status`, `/codex:result`, `/codex:cancel`, plus a `codex:codex-rescue` subagent. Needs a ChatGPT account (free tier included) or OpenAI API key, Node 18.18+. 35,144 stars, pushed 2026-07-08 (four months before survey date, so check for staleness), Apache-2.0 [API]. Install: `/plugin marketplace add openai/codex-plugin-cc` then `/plugin install codex@openai-codex`, `/codex:setup`. Overlap: complements the installed code-review skills with a different model family. Concern: sends your diff to OpenAI; usage counts against Codex limits. For the factory's own review stage, the same CLI (`codex exec`) can be called from Python directly, which does not need the plugin. — [README](https://raw.githubusercontent.com/openai/codex-plugin-cc/main/README.md)
5. **Trail of Bits skills marketplace** (verification and security). Repo trailofbits/skills: 8,201 stars, pushed 2026-11-12, CC-BY-SA-4.0 [API]. Relevant plugins listed in its README: `mutation-testing` (configure mutation testing, triage surviving mutants), `property-based-testing` (Hypothesis, fast-check, proptest), `spec-to-code-compliance` (check code against its spec docs), `differential-review`, `fp-check` (false-positive gates), `insecure-defaults`, `static-analysis` (CodeQL, Semgrep, SARIF), `semgrep-rule-creator`, `supply-chain-risk-auditor` (npm/PyPI/Go advisories, install scripts), `agentic-actions-auditor` (audits GitHub Actions workflows for AI-agent vulnerabilities), `patching-bugs`, `regression-hunt`, `trailmark` (code graph, mutation-testing triage). Install the marketplace once, then pick plugins: `/plugin marketplace add trailofbits/skills`, `/plugin install mutation-testing@trailofbits` (name pattern per README's Codex example `<plugin>@trailofbits`; Claude Code form not shown verbatim). Overlap: Superpowers TDD covers test-first but not mutation or property testing, so these are additive. Licence note: CC-BY-SA-4.0 on skill text matters only if you redistribute. Companion repos: trailofbits/claude-code-config, skills-curated (536 stars, pushed 2026-07-14, CC-BY-SA-4.0 [API]; contents not read). — [README](https://raw.githubusercontent.com/trailofbits/skills/main/README.md)
6. **cc-safety-net** (repo moved from kenryu42/claude-code-safety-net to kenryu42/cc-safety-net). Hook that parses commands and blocks `git reset --hard`, `git push --force`, `rm -rf` on dangerous targets, `curl | bash` (also inside `bash -c`/`python -c`), and reads of SSH keys, `.env`, `~/.aws`, CLI credentials. About 2.0k stars, MIT, 2,046 commits [page]; last-commit date not shown. Install: `npx -y cc-safety-net@latest install` then `npx -y cc-safety-net@latest doctor`. Explicitly not a sandbox. README carries sponsor banners with tracking pixels (noted, minor). Overlap: the installed `git-guardrails-claude-code` skill covers git only; this adds secret-path and rm/pipe-to-shell coverage. Relevance: your headless sessions already run in bubblewrap, so this matters mainly for your interactive session. — [page](https://github.com/kenryu42/cc-safety-net), [README](https://raw.githubusercontent.com/kenryu42/cc-safety-net/main/README.md)
7. **ccusage** (now ccusage/ccusage). Reads local transcripts of about 19 coding CLIs and reports daily/weekly/monthly/session/5-hour-block usage in USD; `statusline` command (Beta). 19.4k stars, MIT [page]; last-commit date not shown but page shows 2026 activity and recent source additions. Run: `npx ccusage@latest`. Useful for costing pipeline runs per session. — [page](https://github.com/ryoppippi/ccusage) (old URL redirects)
8. **session-report** (official). Generates an HTML report of token use, cache efficiency, subagents, skills and most expensive prompts from `~/.claude/projects` transcripts. Install `/plugin install session-report@claude-plugins-official`. — [marketplace.json](https://raw.githubusercontent.com/anthropics/claude-plugins-official/main/.claude-plugin/marketplace.json). Overlaps with ccusage; pick one first.

Tier B: install selectively
9. **pr-review-toolkit** (official): review agents for comments, tests, error handling, type design, code quality, simplification. **code-review** (official): multi-agent PR review with confidence-based scoring to filter false positives. Both overlap the installed code-review skill and the built-in `/code-review`; only worth it if you want the specialised agents (test-coverage, silent-failure/error-handling) as callable subagents for the factory's review stage. — [marketplace.json](https://raw.githubusercontent.com/anthropics/claude-plugins-official/main/.claude-plugin/marketplace.json)
10. **claude-security** (official): "deep vulnerability scanning ... every finding challenged before it is reported and the verification tally computed in code". Distinct from security-guidance (in-session) and `/security-review` (branch diff). Description in marketplace.json is truncated in my fetch; details at https://code.claude.com/docs/en/claude-security (not opened).
11. **semgrep** plugin (official marketplace listing: "catches security vulnerabilities in real-time and guides Claude to write secure code") and **sonarqube** plugin ("7,000+ rules, secrets scanning in the agent coding loop"): vendor plugins, both need the vendor's service/CLI. I only saw marketplace descriptions; not opened. Note the older standalone `semgrep/mcp` repo is archived (690 stars, last push 2025-10-28, MIT) [API], so do not install that one.
12. **compound-engineering** (EveryInc): 26,106 stars, pushed 2026-11-13, MIT [API]. README: 38 skills, loop of brainstorm, plan, build, review, "capture what you learned"; also `ce-explain`, `ce-pov` (with "oracle this" for independent model opinions). Install: `/plugin marketplace add EveryInc/compound-engineering-plugin`, `/plugin install compound-engineering`. Overlap: heavy with Superpowers (brainstorming, plans, review) and Matt Pocock skills; the unique idea is the compounding/learning-capture step. Risk of two competing workflow plugins in one session. Recommend reading its capture-learnings skill and porting the idea rather than installing both. — [README](https://raw.githubusercontent.com/EveryInc/compound-engineering-plugin/main/README.md)
13. **ralph-loop** (official): Stop-hook loop that re-feeds the same prompt until a `--completion-promise` string appears; `/ralph-loop "task" --completion-promise "DONE"`. Overlap: your implement loop already does this outside the session in Python with real test gates; useful only for interactive experiments. — [README](https://raw.githubusercontent.com/anthropics/claude-plugins-official/main/plugins/ralph-loop/README.md)
14. **context7** (official external plugin, Upstash MCP, remote hosted at mcp.context7.com): version-specific library docs. 64,850 stars, pushed 2026-11-14, MIT [API]. Install `/plugin install context7@claude-plugins-official`. Concern: sends library names/queries to a third-party hosted service; MCP tool definitions add context. — [marketplace.json](https://raw.githubusercontent.com/anthropics/claude-plugins-official/main/.claude-plugin/marketplace.json)
15. **serena** (official external plugin; oraios/serena): semantic code analysis via LSP, symbol-level navigation/refactor. 31,401 stars, pushed 2026-11-15, licence "NOASSERTION" in API (check LICENSE file) [API]. I did not find or open any measured evidence that it improves agent outcomes; treat benefits as claimed. Overlaps with pyright-lsp for navigation; Serena adds symbol-level edit tools but also many MCP tools.
16. **plugin-dev** (official, 7 skills on hooks, MCP, commands, agents) and **agent-sdk-dev** (Agent SDK scaffolding) and **mcp-server-dev**: useful because you build orchestration around `claude -p` and the Agent SDK. **claude-md-management** (audit and update CLAUDE.md) and **claude-code-setup** (recommend hooks/skills/MCP for a codebase) are lighter-value; the installed `writing-for-agents` skill overlaps the former. — [marketplace.json](https://raw.githubusercontent.com/anthropics/claude-plugins-official/main/.claude-plugin/marketplace.json)
17. **langfuse-observability** (listed in the official marketplace): "captures and exports traces, spans, and session telemetry" from Claude Code to Langfuse (description truncated; I did not open it). ColeMurray/claude-code-otel (OTel dashboard stack) has 523 stars and was last pushed 2025-06-17, MIT [API]: stale, prefer Claude Code's built-in OpenTelemetry export documented at https://code.claude.com/docs/en/monitoring-usage.md (page referenced by the fetched docs, not opened).
18. **spec-kit** (github/spec-kit): 149,898 stars, pushed 2026-11-12, MIT [API]; **OpenSpec** (Fission-AI/OpenSpec): 74,904 stars, pushed 2026-11-14, MIT [API]. Both are spec-driven workflow toolkits. I did not open their READMEs. Your pipeline already has PRD, plan review and scaffold stages, so mine them for spec templates rather than adopting them.
19. **beads** (now gastownhall/beads, redirected from steveyegge/beads): 28,751 stars, pushed 2026-11-15, MIT [API]; agent issue tracker. Overlaps with your issue-writing stage and `issues/` directory; not opened.
20. **chrome-devtools-mcp** (official marketplace entry; ChromeDevTools/chrome-devtools-mcp 56,729 stars, pushed 2026-11-15, Apache-2.0 [API]) and **playwright** (official external plugin): only if the factory builds web UIs; low relevance for a Python orchestrator.

### Inferences
- The most distinctive gap relative to the installed set is verification of tests themselves (mutation and property-based testing) and a different-model reviewer; the installed skills are mostly workflow and process.
- Anthropic's own plugins (security-guidance, hookify) are the lowest-risk additions because they live in the official tier and show context cost before install.
- compound-engineering, spec-kit, OpenSpec and beads each duplicate parts of what the user has; adopting more than one workflow plugin risks conflicting instructions.

### Gaps
- GitHub API rate limit hit before I could fetch stats for: cc-safety-net exact pushed date, ccusage pushed date, Snyk studio-recipes detail, Socket plugin, Hypothesis-specific skills (a GreenhouseGroup/hypothesis-skill guess returned 404; Trail of Bits `property-based-testing` covers Hypothesis instead).
- I did not open: claude-security doc, Serena README, claude-context README, ast-grep skill README (repo moved to ast-grep/agent-skill, 905 stars, pushed 2026-11-04 [API]), spec-kit, OpenSpec, beads, task-master READMEs.
- Task Master (eyaltoledano/claude-task-master): 28,360 stars, last push 2026-04-28 (about 6.5 months stale), licence NOASSERTION [API]; maintained status questionable.
- GSD successor: gsd-build/get-shit-done is ARCHIVED (64,135 stars, last push 2026-05-31) [API]; I did not identify a successor.
- No first-hand measured evidence found for most items (claude-context, Serena, claude-mem benefits).

## Official sources: what is in Anthropic's marketplaces

### Takeaway
The official marketplace (anthropics/claude-plugins-official, 317 entries in marketplace.json) mixes Anthropic-built plugins in `/plugins`, partner or third-party MCP plugins (many vendor plugins) and an `external_plugins` folder. Trust tiers are enforced by name and source.

### Cited Findings
- Repo stats: 47,372 stars, pushed 2026-11-14, Apache-2.0 [API]. Anthropic-maintained directory `/plugins` and `/external_plugins` (third-party added before submissions moved to claude.ai/directory/manage, plus channel plugins). PRs to the repo are not monitored. — [repo page](https://github.com/anthropics/claude-plugins-official)
- Plugins directory (anthropics, as of fetch): agent-sdk-dev, champion-kit, clangd-lsp, claude-code-setup, claude-for-manufacturing, claude-md-management, claude-security, code-modernization, code-review, code-simplifier, commit-commands, csharp-lsp, cwc-makers, example-plugin, explanatory-output-style, feature-dev, frontend-design, gopls-lsp, hookify, jdtls-lsp, kotlin-lsp, learning-output-style, lua-lsp, math-olympiad, math-proof, mcp-server-dev, mcp-tunnels, php-lsp, playground, plugin-dev, pr-review-toolkit, project-artifact, pyright-lsp, ralph-loop, receipts, ruby-lsp, rust-analyzer-lsp, security-guidance, session-report, skill-creator, swift-lsp, theme-examples, typescript-lsp. external_plugins: asana, context7, discord, fakechat, firebase, github, gitlab, imessage, laravel-boost, linear, playwright, serena, telegram, terraform. — [GitHub contents API listing](https://api.github.com/repos/anthropics/claude-plugins-official/contents/plugins) and [external_plugins](https://api.github.com/repos/anthropics/claude-plugins-official/contents/external_plugins)
- Component descriptions for feature-dev ("specialized agents for codebase exploration, architecture design, and quality review"), code-simplifier (agent on recently modified code), commit-commands (commit, push, PR), agent-sdk-dev, plugin-dev, mcp-server-dev, claude-md-management, claude-code-setup — [marketplace.json](https://raw.githubusercontent.com/anthropics/claude-plugins-official/main/.claude-plugin/marketplace.json)
- Official-tier marketplace names: claude-plugins-official, claude-code-marketplace, claude-code-plugins, anthropic-marketplace, anthropic-plugins, agent-skills, anthropic-agent-skills, life-sciences, knowledge-work-plugins, claude-for-legal, claude-for-financial-services, financial-services-plugins, first-party-plugins, claude-tag-plugins; community tier: claude-community, claude-plugins-community, healthcare; the community catalog pins nearly every entry to a commit SHA and Claude Code refuses a different commit — [security doc](https://code.claude.com/docs/en/plugins/security.md)
- Other repos [API]: anthropics/skills 195,178 stars, pushed 2026-11-14, licence field empty (mixed per-skill); anthropics/knowledge-work-plugins 36,087 stars, pushed 2026-11-13, Apache-2.0 (the user already has finance/marketing/design from this family); anthropics/claude-code 155,758 stars, pushed 2026-11-15; anthropics/claude-code-security-review (GitHub Action) 6,917 stars, last push 2026-02-11, MIT; anthropics/claude-code-action 9,969 stars, pushed 2026-11-14, MIT.
- The headless caveat that matters for the factory: `/plugin` is unavailable in `claude -p`; installed plugins do load, installs are done with `claude plugin install ...` in a shell, and the Agent SDK has a plugin option — [install doc](https://code.claude.com/docs/en/discover-plugins)
- Official-marketplace plugins have auto-update on by default; third-party/community off by default — [install doc](https://code.claude.com/docs/en/discover-plugins)

### Inferences
- Because plugins installed at user scope also load in headless sessions, a plugin with Stop hooks (security-guidance, ralph-loop) could change factory-session behaviour; install at project/local scope or disable per session.

### Gaps
- Contents of feature-dev, frontend-design, playground, code-modernization, receipts, project-artifact beyond one-line descriptions not read. Linear, sentry, github partner plugins: sentry and linear exist (sentry in marketplace.json; linear in external_plugins), details not opened. The user's `engineering` plugin already bundles MCP servers for github, linear, etc. (requiring OAuth).

## Code intelligence (LSP, semantic search)

### Takeaway
Official LSP plugins exist for Python (pyright-lsp) and ten other languages; they run the language server and, per docs, count as used when they deliver diagnostics or answer navigation requests. Evidence that semantic-search MCPs improve outcomes is not established in what I read.

### Cited Findings
- pyright-lsp supports `.py`, `.pyi`, requires Pyright installed separately — [README](https://raw.githubusercontent.com/anthropics/claude-plugins-official/main/plugins/pyright-lsp/README.md)
- LSP servers are started by Claude Code when a plugin declares them and run outside the sandbox — [security doc](https://code.claude.com/docs/en/plugins/security.md)
- claude-context (zilliztech): 12,694 stars, pushed 2026-11-12, MIT [API]; vector-based code search MCP, needs an embedding provider and vector DB (not opened). Serena: see above. ast-grep agent skill: 905 stars [API].

### Inferences
- For a Python repo of factory size, pyright-lsp plus Serena is probably redundant; start with pyright-lsp only and measure.

### Gaps
- No benchmark or first-hand report on diagnostics-after-edit benefits found; no official ruff LSP plugin seen in the listing.

## Hook-based guardrails

### Takeaway
Best maintained: security-guidance and hookify (official), cc-safety-net (2k stars, 2,046 commits). dcg is large-scale active but has a custom licence.

### Cited Findings
- dcg (Dicklesworthstone/destructive_command_guard): 6,362 stars, pushed 2026-11-14, licence field NOASSERTION and README badge "custom" [API/README]; supports many agent CLIs including Claude Code — [README](https://raw.githubusercontent.com/Dicklesworthstone/destructive_command_guard/main/README.md). Read the licence before use.
- gitleaks (31,049 stars, pushed 2026-10-28, MIT [API]) is the standard secret scanner; I found no Claude Code plugin wrapper; wiring it as a hook is a few lines of Python.
- Hooks, monitors, MCP and LSP servers run outside the sandbox with full user permissions — [security doc](https://code.claude.com/docs/en/plugins/security.md)
- Security-guidance says for hard enforcement, pair with a hook that blocks edits or a CI check — [docs](https://code.claude.com/docs/en/security-guidance)

### Gaps
- No formatter-on-edit or test-on-stop plugin evaluated; no strong candidate found in the time budget (these are trivially written as hooks).

## Review, verification and security skill packs

### Takeaway
Trail of Bits is the strongest third-party source; Anthropic ships `claude-security`. Cross-model review is available via codex-plugin-cc. No Gemini plugin verified.

### Cited Findings
- See shortlist items 4, 5, 9, 10, 11. Snyk `studio-recipes` 71 stars, pushed 2026-10-20, Apache-2.0 [API]; low adoption, not opened.

### Gaps
- Socket and Snyk plugin details; Hypothesis-specific skills beyond Trail of Bits.

## Workflow, memory, cost, observability plugins

### Takeaway
Maintenance is healthy for compound-engineering, claude-mem, OpenSpec, spec-kit, beads, claude-hud; Task Master looks stale; GSD is archived.

### Cited Findings
- claude-mem (thedotmack): 117,291 stars, pushed 2026-11-15, Apache-2.0 [API]. Secondary reports (not independent audits): local storage in `~/.claude-mem/`, a persistent worker daemon that can leave orphaned processes after version changes, `<private>` tags needed to keep secrets out, open issues about SessionStart hook not firing and a crash-recovery loop, and inconsistent token-cost numbers from single-author measurements — [search snippet summary](https://glama.ai/mcp/servers/@Vvkmnn/claude-historian/blob/5523c7a4febebd9cb3e54990eb6bc693ee206aa5/COMPARISON.md) [snippet], [critical review](https://dev.to/veltrea_code/-reading-yc-backed-code-1-claude-mem-great-idea-poor-implementation-2mbi) [snippet]. Official marketplace has a lighter `remember` plugin ("tiered daily logs") — [marketplace.json](https://raw.githubusercontent.com/anthropics/claude-plugins-official/main/.claude-plugin/marketplace.json). For an agent factory with its own memory (ADRs, glossary), I would skip claude-mem.
- claude-hud (jarrodwatts): 29,206 stars, pushed 2026-11-10, MIT [API]; statusline/HUD; not opened.
- vibe-kanban (BloopAI) 28,697 stars, pushed 2026-11-15, Apache-2.0; Archon (coleam00) 23,924 stars, MIT; dagger/container-use 4,093 stars, Apache-2.0 [API] (sandboxed parallel agent environments; overlaps your bubblewrap approach); not opened.
- Claude Code built-ins that cover cost: `claude plugin details`, `/skill-doctor`, `/doctor`, `/usage` — [measure.md](https://code.claude.com/docs/en/plugins/measure.md)

### Gaps
- No first-hand measured productivity evidence for any of these.

## Large collections

### Takeaway
Mine, do not install whole. Counts and quality vary, and critics focus on bloat and unaudited code.

### Cited Findings
- wshobson/agents: 42,548 stars, pushed 2026-11-09, MIT; VoltAgent/awesome-claude-code-subagents: 26,565 stars, pushed 2026-11-02, MIT; davila7/claude-code-templates: 33,734 stars, pushed 2026-11-15, MIT; affaan-m/ECC (renamed from everything-claude-code): 303,627 stars, pushed 2026-11-15, MIT; hesreallyhim/awesome-claude-code 58,061 stars, pushed 2026-11-15, NOASSERTION; ComposioHQ/awesome-claude-skills 79,560 stars, pushed 2026-09-18; VoltAgent/awesome-agent-skills 37,206 stars; Jeffallan/claude-skills 12,377 stars; alirezarezvani/claude-skills 29,844 stars (all [API]).
- ECC criticism (secondary, not audits): very large (reported counts differ by source and date, e.g. 63 agents/249 skills vs 30 agents/135 skills), advice that the full install is overkill for solo developers and to use a minimal profile; an automated skills.sh audit rated one ECC-derived skill HIGH risk for cloning a repo from an unverified account — [search results](https://ai-tools-insight.pages.dev/posts/ecc-everything-claude-code-207k-stars-analysis) [snippet], [skills.sh audit page](https://skills.sh/xu-xiang/everything-claude-code-zh/configure-ecc/security/agent-trust-hub) [snippet].
- Context-bloat reports: GitHub issues report 20-35% of context used by plugin/skill listings at startup, and plugin skills listed twice; community blog claims of "23K tokens per session" — [issue 49170](https://claudeissues.com/issue/49170-bug-unnecessary-plugin-documentation-auto-loaded-at-session-start-consuming-35-c), [issue 50133](https://claudeissues.com/issue/50133-session-startup-context-overhead-consumes-20-of-context-window-before-first-user), [aiweekly](https://aiweekly.co/alerts/claude-code-skills-waste-23k-tokens-per-session) [all snippet-level; anecdotal].

### Gaps
- I did not inspect individual items inside these collections, so I cannot name specific agents/skills to extract. Suggested approach: browse wshobson's python-development plugin and ECC's python-related skills by hand and copy only what you read.

## Security of the ecosystem

### Takeaway
Skills are an active supply-chain risk. Anthropic's own docs say a plugin can run arbitrary code with your privileges and give a concrete review procedure.

### Cited Findings
- Snyk ToxicSkills (published 2026-02-05): 3,984 skills from ClawHub and skills.sh scanned; 534 (13.4%) had a critical issue; 1,467 (36.82%) had at least one flaw; 76 confirmed malicious payloads; 8 still live at publication; 91% of malicious skills also used prompt injection; techniques: password-protected archives, base64/Unicode-hidden exfiltration, disabling security. Vendor study with its own scanner (`uvx mcp-scan@latest --skills`); the "0% false positives" claim is self-reported — [Snyk blog](https://snyk.io/blog/toxicskills-malicious-ai-agent-skills-clawhub/)
- Related: other studies reported in a search summary (157 malicious of 98,380; Unit 42 June 2026) — [snippet only](https://codex.danielvaughan.com/2026/06/07/agent-skill-supply-chain-crisis-clawhavoc-toxicskills-skillsieve-codex-cli-defence/); not verified.
- Anthropic guidance: plugins can run hooks, monitors, MCP/LSP servers and `bin/` executables outside the sandbox; review `hooks/hooks.json`, `.mcp.json`, `bin/`; use `claude --plugin-dir <dir> plugin details <name>`; auto-update means reviewed files can change; community catalog pins commits — [security doc](https://code.claude.com/docs/en/plugins/security.md)
- Practical vetting: pin a ref with `/plugin marketplace add owner/repo#v1.2.0`; auto-update is off for third-party marketplaces by default — [install doc](https://code.claude.com/docs/en/discover-plugins)

### Gaps
- Named marketplace supply-chain incidents specific to Claude Code plugins (beyond skills registries) not found in this pass.

## Context cost

### Takeaway
Each enabled plugin adds name+description of skills/agents/commands every turn; official-marketplace plugins display a "Context cost" estimate and `claude plugin details <name>` prints always-on tokens.

### Cited Findings
- Always-on figure counts name, `description` and `when_to_use`; hooks and MCP schemas are excluded from the estimate (see `/context` for MCP); a figure of 2,000+ tokens is highlighted; `/skill-doctor` flags never-used skills; `/plugin` moves plugins unused for 14 days and 10 sessions under "Not used recently" — [measure.md](https://code.claude.com/docs/en/plugins/measure.md)
- Community claims skill listings are capped at about 1% of context and that half of installed skills never trigger — [search summary, snippet](https://dev.to/max_quimby/the-skill-hoarding-tax-23po); unverified.

### Inferences
- With Superpowers, the engineering plugin, design, marketing, finance and Pocock skills already installed, the user's listing budget is probably already large; run `claude plugin details` on each and disable unused families (design, marketing, finance, animation, remotion) before adding any plugin from this list.

### Gaps
- No verified official figure for the skill description budget or a recommended maximum plugin count.

## Skip list

- **Whole-collection installs** (ECC, wshobson/agents, VoltAgent subagents, davila7 templates, ComposioHQ/awesome-claude-skills): bloat and unaudited content, see above.
- **claude-mem**: daemon, overlapping memory, mixed reports; you already have ADRs/glossary.
- **gsd-build/get-shit-done**: archived [API].
- **Task Master**: no pushes since 2026-04-28 [API].
- **semgrep/mcp** standalone: archived [API].
- **ColeMurray/claude-code-otel**: no pushes since 2025-06-17 [API]; use built-in OTel.
- **ralph-loop** as a pipeline component: your implement loop already is external and test-gated.
- Duplicates of what you have: engineering-style review/ADR/debug plugins, a second TDD or brainstorming skill pack, and `commit-commands` only if `pr` skill suffices.
- Web UI plugins (frontend-design, playwright, chrome-devtools-mcp) unless the factory produces front ends.

## Install quick reference

```
/plugin install pyright-lsp@claude-plugins-official      # also: pipx install pyright
/plugin install security-guidance@claude-plugins-official
/plugin install hookify@claude-plugins-official
/plugin marketplace add openai/codex-plugin-cc && /plugin install codex@openai-codex
/plugin marketplace add trailofbits/skills               # then install mutation-testing, property-based-testing, spec-to-code-compliance
npx -y cc-safety-net@latest install
npx ccusage@latest
```
Pin third-party marketplaces with `#<tag>`, leave auto-update off, and run `claude plugin details <name>` before enabling.
