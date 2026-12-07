# Skills, subagents and MCP servers for headless pipeline sessions (state as of 2026-11-15)

Method note: ~30 tool calls, over the usual budget; coverage is uneven and gaps are listed per section. "Snippet-only" = taken from a web-search result summary, page not opened. Raw GitHub files were read through WebFetch, which returns a model-generated summary of the file, not raw text. Treat the "key instructions" below as faithful summaries, not verbatim; quotes are short fragments as returned. Stars are as shown on the page on the research date; last-commit dates were NOT obtained for any repo. The earlier survey (agent_skills.md in the sibling notes folder) covers the spec, the skills docs, skill-creator, `claude plugin eval`, Vercel's AGENTS.md eval and Snyk ToxicSkills; those facts are reused here, with the earlier note cited, not re-verified.

## 1. Do skills help, and do they trigger in headless `-p` sessions?

### Takeaway
Curated, focused, human-written skills help on average, but software engineering is where they help least (SkillsBench: about +4.5 points against +16.2 overall; SWE-Skills-Bench: 39 of 49 SWE skills gave zero gain), and self-generated skills do not help. Context files add cost (>20%) for little or no gain unless minimal. In `-p`, the safest design is explicit invocation (`/plugin:skill` in the prompt) or preloading through a subagent's `skills:` field, never description matching; `--bare` removes the skill listing entirely.

### Cited Findings
- SkillsBench (arXiv 2602.12670, Feb 2026): three conditions (no skills, curated, self-generated), 7 agent-model configs, 7,308 trajectories; curated skills raise pass rate about 16.2 points on average; per-domain gain from about 4.5 points (software engineering) to about 51.9 (healthcare); 16 of 84 tasks had negative deltas; self-generated skills averaged about -1.3 points; focused skills of 2-3 modules beat comprehensive documentation. Task count is 84 in the v1 body and 86 in the abstract of a later version, so check the latest version before citing. SNIPPET-ONLY (search summary). — [arXiv HTML v1](https://arxiv.org/html/2602.12670v1); [abs](https://arxiv.org/abs/2602.12670)
- SWE-Skills-Bench (arXiv 2603.15401, Mar 2026): 49 public SWE skills, about 565 task instances, repos pinned at fixed commits, paired with/without SKILL.md; 39 of 49 skills gave zero pass-rate gain, average +1.2%; 7 skills gained up to +30%; 3 hurt by up to 10% (attributed to version-mismatched guidance conflicting with project context); token overhead from small savings to +451% at unchanged pass rate (that last item comes via an Emergent Mind summary). Preprint. SNIPPET-ONLY. — [arXiv HTML](https://arxiv.org/html/2603.15401); [abs](https://arxiv.org/abs/2603.15401)
- "Evaluating AGENTS.md" (arXiv 2602.11988, ICLR 2026 listing): four agents (Claude Code with Sonnet 4.5, Codex with GPT-5.2 and GPT-5.1 mini, Qwen Code), SWE-bench Lite plus a custom AGENTbench; developer-written context files gave up to about +4%, LLM-generated ones lowered performance, cost rose over 20% on average from extra exploration/testing; repository overviews did not help; authors suggest only minimal, precise files. SNIPPET-ONLY. — [arXiv PDF](https://arxiv.org/pdf/2602.11988); [ICLR page](https://iclr.cc/virtual/2026/10021235)
- Vercel (Jan 2026, vendor, unnamed agent): skill never invoked in 56% of eval cases; explicit instruction raised invocation to 95%+ but wording affected quality. Reused from the earlier survey. — [Vercel blog](https://vercel.com/blog/agents-md-outperforms-skills-in-our-agent-evals)
- Official headless docs: "User-invoked skills and custom commands work. Include `/skill-name` in the prompt string and Claude Code expands it before running." (paraphrase of the current page). — [Run Claude Code programmatically](https://code.claude.com/docs/en/headless)
- Same page: `--bare` skips auto-discovery of hooks, skills, subagents, plugins, MCP servers, memory and CLAUDE.md; in bare mode Claude "doesn't get the list of available skills"; plugins load only with `--plugin-dir`/`--plugin-url`, and hooks from a flag-loaded plugin's `hooks/hooks.json` do not run; `--bare` "will become the default for `-p` in a future release". — [headless docs](https://code.claude.com/docs/en/headless)
- Same page: without `--bare`, `-p` runs the hooks in the project's `.claude/settings.json` and connects its `.mcp.json` servers, with no trust dialog. — [headless docs](https://code.claude.com/docs/en/headless)
- Same page: forked skills (`context: fork`) always wait in `-p`; messages of a forked skill started by `/<skill-name>` as the prompt need v2.1.287+. — [headless docs](https://code.claude.com/docs/en/headless); [skills docs via earlier survey](https://code.claude.com/docs/en/skills)
- Description budget (from the earlier survey of the skills docs): listing text per skill capped at 1,536 characters; total listing budget about 1% of the context window; on overflow descriptions are dropped for the least-used skills first. — [skills docs](https://code.claude.com/docs/en/skills)
- Subagent docs: `skills:` frontmatter preloads the full content of listed skills at startup (up to 32); subagent descriptions drive delegation; warning if combined non-built-in subagent descriptions exceed 15,000 tokens. — [Subagents docs](https://code.claude.com/docs/en/sub-agents)
- Anthropic skill-authoring guidance (earlier survey): keep SKILL.md under 500 lines, descriptions third person with what+when, scripts over generated code for fragile steps, references one level deep, build evals before writing the skill. — [Skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices)
- Community bug reports (SNIPPET-ONLY; the issue-mirror site claudeissues.com could not be opened on a direct fetch, "ENOTFOUND"): claims that model-invoked skills show 0% recall under `-p` (issue 32184, skill-creator eval loop in issue 36570), that skills never trigger with 40+ skills and 8 MCP servers (34648), that the Skill tool broke in `-p` since v2.1.141 (59816), and that skills with `allowed-tools` silently fail under `-p` (77363). Dates, versions and fix status unverified. — [32184](https://claudeissues.com/issue/32184-skill-auto-triggering-recall-0-in-headless-mode-claude-p-regardless-of-descripti); [34648](https://claudeissues.com/issue/34648-skills-never-trigger-in-p-mode-with-heavy-config-40-skills-mcp-servers); [59816](https://claudeissues.com/issue/59816-bug-skill-tool-broken-in-headless-claude-p-mode-since-v2-1-141-returns-is-error); [77363](https://claudeissues.com/issue/77363-skills-declaring-allowed-tools-silently-fail-to-load-under-headless-claude-p)
- The same search summary quoted an older docs sentence ("only available in interactive mode"); the current headless page says the opposite, so treat that wording as superseded. Conflict flagged: [search summary](https://claudeissues.com/issue/19943-docs-contradiction-regarding-slash-command-skill-availability-in-headless-mode-v) vs [current docs](https://code.claude.com/docs/en/headless)

### Inferences
- Because SE gains are small and negative cases exist, add a skill only where it encodes an orchestrator-specific preference the model cannot know (evidence-before-claims, no hidden-test tampering, the contract format), and measure each with a with/without run (section 9).
- Design rule: trigger explicitly. Either the node prompt begins with `/factory:<skill>`, or the node's agent definition lists the skill in `skills:`. Description tuning is then a secondary matter. This also holds if the pipeline later adopts `--bare`.
- Under `--bare`, tests must verify `system/init` shows the plugin and that the skill actually loaded; the docs offer `plugin_errors` for that check.

### Gaps
- No full read of SkillsBench or SWE-Skills-Bench; no per-skill table for the SE tasks; no 2026 measurement of Claude trigger rate in `-p` on current models.
- Could not verify the claude-code GitHub issue statuses (mirror unreachable; github.com issue pages not tried).

## 2. Research node

### Takeaway
Best available designs are thin: Pocock's `research` skill (about 15 lines: primary sources, one Markdown file, cite each claim) and the lead/subagent pattern used by the deep-research skill. Documentation retrieval via Context7 is popular but carries no injection warning and returns community-contributed text; for a Python/Node CLI pipeline a "primary sources only, verify package on the registry with a command" rule in a skill is cheaper and safer than an MCP server.

### Cited Findings
- Pocock `research` skill (model-invoked): delegates to a fresh-context background agent; must use primary sources (official docs, source code, specs, first-party APIs); "trace each claim back" to the owning source; writes one Markdown file with every claim cited, in a location following repo convention. — [research/SKILL.md](https://raw.githubusercontent.com/mattpocock/skills/main/skills/engineering/research/SKILL.md)
- mattpocock/skills: 324.9k stars, 555 commits as displayed; engineering skills under `skills/engineering/`, productivity under `skills/productivity/`; many are user-invoked only (grill-with-docs, to-spec, to-tickets, implement), others model-invoked (tdd, diagnosing-bugs, research, code-review, prototype, grilling). — [repo](https://github.com/mattpocock/skills)
- The researcher instruction file in this environment's deep-research skill sets the lead/subagent pattern: each researcher gets one scope, uses short queries, fetches full pages instead of snippets, caps itself at about 15 tool calls, writes notes in a fixed structure (takeaway, cited findings, inferences, gaps) with an inline source for every claim, and moves unsourced claims to gaps. — local file (deep-research skill, references/researcher.md)
- Context7 MCP (upstash/context7): tools `resolve-library-id` and `query-docs`; remote endpoint https://mcp.context7.com/mcp with bearer key (key "recommended" for limits); `npx ctx7 setup` needs Node 22.13+; 64.8k stars; page states libraries are "community-contributed" and gives no accuracy or security guarantee; the page mentions no prompt-injection warning or tool-definition token cost. — [github.com/upstash/context7](https://github.com/upstash/context7)
- MCP docs: "Servers that fetch external content can expose you to prompt injection risk"; output warning above 10,000 tokens and default cap 25,000. — [MCP docs](https://code.claude.com/docs/en/mcp)
- Official `claude-plugins-official` plugins/ folder lists 43 plugins; context7, playwright and serena are NOT among them. — [plugins folder](https://github.com/anthropics/claude-plugins-official/tree/main/plugins)

### Inferences
- A package-existence check does not need an MCP server: the research or scaffold skill can tell the agent to run `pip index versions <pkg>`, `uv pip` equivalents or `npm view <pkg> version time.modified` and record the result in the research file. I did not find a vetted registry-lookup MCP; recommend a skill with the commands (and a "never name a dependency you did not look up" rule) instead.
- Context7 adds a third-party content channel into an unattended session; the existing `untrusted-sources` skill already covers web content and should cover it. If used at all, scope it to the research and implement nodes, pin the version, and record fetched docs in the notes.

### Gaps
- No official docs-MCP list, no llms.txt fetcher evaluated, no package-registry MCP found or evaluated.
- Anthropic's deep-research skill SKILL.md body (beyond the researcher reference) was not read; no citation-checker agent found.
- No Context7 last-release date or token footprint.

## 3. Requirements, planning and issue-writing nodes (PRD, plan review, issues)

### Takeaway
The best-documented designs are Pocock's `to-spec`/`to-tickets`/`grilling`, Superpowers' `writing-plans` self-review, and spec-kit's read-only `analyze`. All three assume a human in the loop at some step; each needs a written replacement (assumptions list, self-review checklist, or fail-and-report). None supplies acceptance criteria with ids; the factory must add that.

### Cited Findings
- Pocock `to-spec` (about 80 lines): explore repo with glossary terms and ADRs; sketch test seams ("The fewer seams across the codebase, the better"); then write the spec. Template: Problem Statement, Solution, long numbered User Stories, Implementation Decisions (no file paths or code), Testing Decisions, Out of Scope, Further Notes. There is no acceptance-criteria section. "Do NOT interview the user; just synthesize" but the seam step says to check seams with the user. — [to-spec/SKILL.md](https://raw.githubusercontent.com/mattpocock/skills/main/skills/engineering/to-spec/SKILL.md)
- Pocock `to-tickets` (about 100 lines): vertical "tracer-bullet" slices through every layer; each independently demoable and sized for one fresh context window; explicit blocking edges, work the frontier; expand-contract sequence for wide mechanical refactors; avoid file paths and code snippets because they go stale; local-file mode writes `.scratch/<slug>/issues/<NN>-<slug>.md` with "What to build", "Blocked by", status and acceptance-criteria checkboxes. Human gate: step 4 quizzes the user until the breakdown is approved. — [to-tickets/SKILL.md](https://raw.githubusercontent.com/mattpocock/skills/main/skills/engineering/to-tickets/SKILL.md)
- Pocock `grilling` (model-invoked primitive behind grill-me/grill-with-docs): interview until design branches are resolved. Body not read; only the listing description was seen. — [repo listing](https://github.com/mattpocock/skills)
- Superpowers `writing-plans`: write for a reader with no context; every step names exact files, signatures and tests; "no vague lines" (the page names "add appropriate validation" as a gap); every referenced type is defined in some task; header with Goal, Architecture, Tech Stack, Spec link, Global Constraints, Review Focus; each task has files, interfaces and TDD steps; author self-review (not a subagent): spec coverage, step scan, type consistency, review focus (each likely failure input has a test), proportion (plan not several times longer than the spec). Ends by asking the human to choose execution mode. — [writing-plans/SKILL.md](https://raw.githubusercontent.com/obra/superpowers/main/skills/writing-plans/SKILL.md)
- spec-kit `analyze` command: strictly read-only; cross-checks spec.md, plan.md, tasks.md; six passes (duplication, ambiguity, underspecification, constitution alignment, coverage gaps, inconsistency); severity CRITICAL/HIGH/MEDIUM/LOW; coverage table mapping requirements to tasks and coverage percentage; caps findings at 50; ends by offering remediation. — [analyze.md](https://raw.githubusercontent.com/github/spec-kit/main/templates/commands/analyze.md)

### Inferences
- Adaptation needed (human gates to remove):
  - `to-spec`: drop the seam check; replace with "list proposed seams and the reason in an Assumptions section"; add a mandatory Acceptance Criteria section with ids (AC-1...), each phrased as an observable command/output, so hidden-scenario and issue writers can reference them.
  - `to-tickets`: replace the quiz with a self-check: every AC id covered by at least one ticket, every ticket verifiable by a stated command, no horizontal layer-only tickets, no cycle in blockers; failing self-check means rewrite, not ask. Keep slice sizing, blocking edges, expand-contract rule.
  - plan review: reuse the `analyze` six passes and the requirement-to-task coverage table, but make the output machine-checkable (a list of findings with severity, CRITICAL blocks the node), and keep it read-only.
  - "grilling" for agent-to-agent use: the reviewer agent generates the hard questions, and a second pass answers each from the research doc or marks it an Assumption. I found no published agent-to-agent grilling skill; this is my design, not a sourced pattern.
- Unattended clarifying questions: replace them with an explicit "Assumptions and open questions" list that downstream nodes can contest; a headless session cannot answer questions (with `--permission-prompts none`, `AskUserQuestion` is removed, per the headless docs).

### Gaps
- Not read: Pocock `grilling` body, `grill-with-docs`, `implement`, `implement-spec`; Superpowers `brainstorming`; Anthropic `feature-dev` agents; EveryInc compound-engineering plugin (not opened at all).
- No evidence found on whether PRD or plan-review skills improve outcomes in agent-to-agent runs.

## 4. Implement node (TDD, debugging, failure-mode curbs, language packs, LSP)

### Takeaway
Superpowers' `test-driven-development` is the strongest enforcement-style skill (iron law, rationalisation table, delete-and-restart); Pocock's `tdd` is behaviour-through-public-interface oriented (seams, anti-tautology, vertical slicing). For debugging, Pocock's `diagnosing-bugs` (feedback loop first, ranked falsifiable hypotheses, tagged instrumentation, regression test at a real seam) and Superpowers' `systematic-debugging` (root cause before fix, three-failed-fixes stop) overlap heavily. Both need their human exits rewritten.

### Cited Findings
- Superpowers `test-driven-development` (about 250 lines): "NO PRODUCTION CODE WITHOUT A FAILING TEST FIRST."; code written before its test is deleted and redone, not "kept as reference"; red (one minimal test, run it, confirm it fails for the expected reason), green (simplest code), verify green (full suite), refactor; rationalisation table (e.g. "too simple to test", "I'll test after") and a red-flags list; verification checklist ("Can't check all boxes? You skipped TDD."); exceptions (prototypes, generated code, config) need the human partner's permission; says to run the full suite and report failures including ones not caused by you. — [SKILL.md](https://raw.githubusercontent.com/obra/superpowers/main/skills/test-driven-development/SKILL.md)
- Pocock `tdd`: read GLOSSARY.md and ADRs first; tests check behaviour through public interfaces and should survive refactors; list proposed seams with what each catches and misses and get user confirmation before writing tests; anti-patterns: implementation-coupled (mocking internal collaborators, private methods, querying the DB directly), tautological (expected values recomputed as the code computes them; use independent literals or spec values), horizontal slicing (all tests then all code); one seam, one test, one minimal implementation per cycle; refactoring is excluded from the loop (left to review). Supporting files `tests.md` and `mocking.md` not read. — [tdd/SKILL.md](https://raw.githubusercontent.com/mattpocock/skills/main/skills/engineering/tdd/SKILL.md)
- Pocock `diagnosing-bugs` (six gated phases): build a deterministic, fast, agent-runnable red-capable feedback loop first; reproduce and minimise; 3-5 ranked falsifiable hypotheses; one-variable probes with a unique log prefix such as `[DEBUG-a4f2]`; regression test before fix at a seam that reproduces the real bug; cleanup removing all debug tags and stating the correct hypothesis in the commit; secrets redacted as `<REDACTED>`; if no loop can be built, stop and list what was tried. — [diagnosing-bugs/SKILL.md](https://raw.githubusercontent.com/mattpocock/skills/main/skills/engineering/diagnosing-bugs/SKILL.md)
- Superpowers `systematic-debugging`: four phases (root cause investigation, pattern analysis, hypothesis testing, implementation with failing test first); after three failed fixes stop and "discuss with your human partner" because the problem is likely architectural; red-flag phrases ("Quick fix for now", "Just try changing X"). — [SKILL.md](https://raw.githubusercontent.com/obra/superpowers/main/skills/systematic-debugging/SKILL.md)
- Superpowers repo: about 317k stars (earlier survey, 2026-11-14), TDD, verification-before-completion and subagent-driven-development among its skills; it is listed in Anthropic's official marketplace. — [repo](https://github.com/obra/superpowers) (via the earlier note)
- pr-review-toolkit `silent-failure-hunter` (`model: inherit`, no tools field): hunts empty catch blocks, broad catches, fallbacks that mask problems (especially fallbacks to mocks outside tests), swallowed null/optional chaining, exhausted retries; findings carry location, severity CRITICAL/HIGH/MEDIUM, hidden errors, user impact, fix and a corrected example; no false-positive procedure. — [agent file](https://raw.githubusercontent.com/anthropics/claude-plugins-official/main/plugins/pr-review-toolkit/agents/silent-failure-hunter.md)
- LSP: official plugins `pyright-lsp` and `typescript-lsp` exist in the official marketplace folder (among 12+ LSP plugins). — [plugins folder](https://github.com/anthropics/claude-plugins-official/tree/main/plugins). Plugin LSP and MCP servers run outside the sandbox as the user, per the plugin-security page cited in the earlier survey. — [Plugin security](https://code.claude.com/docs/en/plugins/security)
- Serena (oraios/serena): symbol-level retrieval and editing via LSP for 40+ languages; 31.4k stars; GPL-3.0-or-later application licence; install with `uv tool install`; README says "Do not install Serena via an MCP or plugin marketplace!"; disables basic file/shell tools inside Claude Code to avoid overlap; no security section. — [github.com/oraios/serena](https://github.com/oraios/serena)

### Inferences
- Adaptation needed:
  - TDD: keep the iron law, rationalisation table and "watch it fail for the expected reason"; replace the human-permission exception with "for config/scaffolding, record the reason in the issue's evidence file"; replace seam confirmation with "state seams in the test file docstring or attempt notes".
  - Debugging: keep the feedback-loop-first phase and tagged-instrumentation cleanup; replace "discuss with your human partner" at three failed fixes with "stop, write the attempt report with what was tried, and exit non-zero so the orchestrator starts a fresh attempt".
  - Add the failure-mode curbs the sources only partly cover. Known coverage: tautological tests and over-mocking (Pocock tdd), fallbacks to mocks and swallowed errors (silent-failure-hunter), "keep code as reference" (Superpowers). No published skill found for stub/placeholder code, duplicate implementations, or weakening existing tests; write a short rule list (ban `pass`/`NotImplementedError`/TODO in shipped paths; search for an existing function before writing one; never edit or skip an existing test to get green; no broad `except`) and enforce with the orchestrator's gate, not just prose.
- Python and TypeScript packs: I found no vetted skill pack for uv/ruff/pyright or Node testing during this session; recommend encoding these as commands in the scaffold-generated contract (test/lint/typecheck commands run by the gate) instead of a skill. LSP diagnostics in a headless session: possible in principle through the official `pyright-lsp`/`typescript-lsp` plugins, but they run outside the bubblewrap sandbox and I did not verify they work under `-p`; running `pyright`/`tsc --noEmit` as contract commands is the sandbox-safe equivalent.
- Serena: GPL, large tool surface, explicit marketplace warning, and diminishing value on small CLI repos; do not add.

### Gaps
- Not read: Superpowers `verification-before-completion`, `subagent-driven-development`, Pocock `mocking.md`, any Python/TypeScript packaging skill, mutation-testing skills (none searched), Anthropic's own TDD guidance.
- No measurements comparing TDD skills against each other.

## 5. Review and verification nodes

### Takeaway
The best published false-positive control is Anthropic's code-review command: independent finders, then a separate verification subagent per finding, a "flag only if certain" instruction and an explicit exclusion list. The pr-review-toolkit agents and Trail of Bits differential-review supply specialist roles but no verification pass. Roles that add value beyond a bug-hunter and spec-checker: silent-failure/error-handling hunter, test-gap/test-quality analyser, and (for risky changes) a differential/blast-radius reviewer, each fed through a verification stage.

### Cited Findings
- Anthropic `code-review` plugin command (in claude-plugins-official): Haiku eligibility check; Haiku finds CLAUDE.md files; Sonnet summarises the change; four parallel reviewers (two Sonnet for CLAUDE.md compliance, two Opus: obvious-bug scan of the diff and problems in the introduced code); parallel verification subagents validate every bug/logic finding (Opus) and compliance finding (Sonnet); findings that fail validation are dropped. No numeric confidence threshold on the page (earlier summaries of a score-80 cutoff are NOT supported by this file); the bar is "If you are not certain an issue is real, do not flag it" and "HIGH SIGNAL" only. Exclusions: pre-existing issues, code that looks wrong but is correct, pedantic nitpicks, anything a linter would catch, general quality/security concerns unless required, issues silenced in code. — [code-review.md](https://raw.githubusercontent.com/anthropics/claude-plugins-official/main/plugins/code-review/commands/code-review.md) (the same path under anthropics/claude-code returned 404; plugin development moved to claude-plugins-official per [anthropics/claude-code plugins page](https://github.com/anthropics/claude-code/tree/main/plugins))
- pr-review-toolkit `pr-test-analyzer` (`model: inherit`, no tools field): focuses on behavioural coverage, not line coverage; untested error paths, boundaries, missing negative cases, async gaps, brittle implementation-coupled tests; ratings 1-10 per suggested test (9-10 data loss/security, 7-8 user-facing errors, 5-6 edge cases, 3-4 nice-to-have, 1-2 optional); output sections Summary, Critical Gaps (8-10), Important Improvements (5-7), Test Quality Issues, Positive Observations; no explicit false-positive handling beyond skipping trivial getters/setters and checking existing coverage. — [agent file](https://raw.githubusercontent.com/anthropics/claude-plugins-official/main/plugins/pr-review-toolkit/agents/pr-test-analyzer.md)
- pr-review-toolkit directory exists, and so do `code-simplifier`, `security-guidance`, `claude-security`, `feature-dev`; only the two agents above were read (type-design and comment analyzers, code-simplifier prompt not read). — [plugins folder](https://github.com/anthropics/claude-plugins-official/tree/main/plugins)
- Trail of Bits skills: 8.2k stars, 237 commits; plugins include differential-review, property-based-testing, static-analysis (CodeQL, Semgrep, SARIF), semgrep-rule-creator, sharp-edges, variant-analysis, testing-handbook-skills, supply-chain-risk-auditor; page has no skill-vetting guidance. — [trailofbits/skills](https://github.com/trailofbits/skills)
- ToB `differential-review`: phases 0-6 (triage, code analysis, test coverage, blast radius, deep context, adversarial modelling, report); size strategy by file count; risk classification by risk not diff size (auth, crypto, external calls, validation removal = HIGH); count callers for blast radius; `git blame` removed fix/security code to detect regressions; flags changed code with no covering tests; always writes a markdown report; no dedicated false-positive step, only evidence requirements (lines, commits) and stated confidence/coverage limits. — [SKILL.md](https://raw.githubusercontent.com/trailofbits/skills/main/plugins/differential-review/skills/differential-review/SKILL.md)
- ToB `property-based-testing`: catalogue (roundtrip, inverse, oracle, idempotence, invariant, easy-to-verify, algebraic laws), strength ordering from "no crash" to roundtrip/oracle, warns about tautological and vacuous properties (heavy `assume()`), refactor to expose a seam; Hypothesis, fast-check, proptest and others; says code without algebraic shape should get example tests; if the project has no PBT library, adding one is "the user's decision"; no scripts. — [SKILL.md](https://raw.githubusercontent.com/trailofbits/skills/main/plugins/property-based-testing/skills/property-based-testing/SKILL.md)
- Plugin subagents ignore `hooks`, `mcpServers` and `permissionMode` frontmatter "for security reasons"; subagents can nest to 3 levels (`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`), `tools`/`disallowedTools`/`model`/`maxTurns` are honoured; `--agents` JSON file works in non-interactive mode from v2.1.281. — [Subagents docs](https://code.claude.com/docs/en/sub-agents)

### Inferences
- Adaptation needed:
  - Anthropic `code-review` compliance agents read CLAUDE.md, which the tree check forbids; point them at the PRD acceptance criteria and the contract file instead (that is what the existing spec-checker already does). Do not run the command wholesale (it targets PRs, uses `gh`, posts comments); copy its structure: finders emit findings as structured data, then one verifier per finding re-reads the code and either confirms with a reproducing command or drops it, using the exclusion list above.
  - Read-only review constraint: set `tools` to Read/Grep/Glob (and Bash only if the gate allows running tests) in each agent file; `permissionMode` in a plugin agent is ignored, so enforce read-only through the session's permission flags or `--agents` JSON.
  - Add two reviewer roles: error-handling/silent-failure hunter (stub returns, swallowed exceptions, fallback-to-fake) and test-quality reviewer (tautological, over-mocked, weakened or skipped tests; AC ids with no test). Both should hand findings to the same verification pass. Differential-review's blast-radius step is mainly valuable for security-sensitive changes; for generated CLI tools it is likely overkill (judgement, no evidence).
  - Property-based testing: useful as an optional implement-node skill for parsers/serialisers, with Hypothesis or fast-check only if the scaffold's setup command already installs it (tests run offline).
- Mutation testing, test-quality reviewers beyond pr-test-analyzer, and static analysis (Semgrep/CodeQL) were not evaluated; offline sandbox and tool installs make them a poor fit without a pre-baked image.

### Gaps
- Anthropic's `/security-review` prompt not read. Type-design analyzer, comment analyzer, code-simplifier and `claude-security` prompts not read.
- No measured false-positive rates for any reviewer design; the verification pass is documented but not evaluated.
- Hypothesis/mutation-testing skill repos not searched.

## 6. Ship node

### Takeaway
Nothing was researched in depth. Pocock's `pr` skill exists (structure for PR bodies with evidence and merge risk) but its body was not read.

### Cited Findings
- Pocock listing: `pr` ("Structure for pull request bodies, with evidence and merge risk"), `retro`, `handoff` exist. — [repo](https://github.com/mattpocock/skills)
- Superpowers' `verification-before-completion` and `finishing-a-development-branch` exist by name. — [obra/superpowers](https://github.com/obra/superpowers) (via the earlier note)

### Inferences
- README/changelog writing is a low-risk area where the model is already competent; a short factory-specific rule list (README commands must be the ones run in the verify step; changelog entries map to AC ids; hand-off summary lists commands run with exit codes) is better than a third-party skill. This is my judgement, not a sourced finding.

### Gaps
- No README, changelog, release-notes or documentation-style skill was found or read; no hand-off-summary skill evaluated.

## 7. MCP servers in unattended sessions

### Takeaway
Zero MCP servers is the right default. If browser acceptance of web apps is ever needed, Playwright's own CLI is preferred by Playwright's maintainers on token cost grounds; the MCP server is "not a security boundary". Project `.mcp.json` servers load without approval in `-p`, so `--strict-mcp-config` and `--bare` matter more than any server choice.

### Cited Findings
- In `-p` runs project servers from `.mcp.json` load without asking; keep them out with `--strict-mcp-config` (loads only `--mcp-config` servers), `disabledMcpjsonServers` or `--setting-sources`. — [MCP docs](https://code.claude.com/docs/en/mcp)
- Tool search is the default for MCP (tool names at start, schemas deferred); disabled with `ENABLE_TOOL_SEARCH=false` or on older models on one cloud provider; output cap 25,000 tokens by default, warning at 10,000. The page's threshold and cost section was not reached (text truncated). — [MCP docs](https://code.claude.com/docs/en/mcp)
- Playwright MCP (microsoft/playwright-mcp, about 39.7k stars): accessibility-snapshot based; extra capabilities (network, storage, devtools, vision, pdf, testing) opt in; `--headless`, `--isolated`, `--allowed-origins`/`--blocked-origins` (README says these "do not serve as a security boundary" and ignore redirects); README states coding agents increasingly prefer the CLI because it avoids large tool schemas and verbose snapshots. — [github.com/microsoft/playwright-mcp](https://github.com/microsoft/playwright-mcp)
- Tool poisoning and rug pulls: Invariant Labs defined tool poisoning (malicious instructions in tool descriptions) and rug pulls (description changed after approval) in April 2025; recommended pinning server versions and hashing tool descriptions; MCP's `notifications/tools/list_changed` lets servers change definitions after approval; pinning does not catch behaviour changes that leave `tools/list` unchanged; real case cited: the postmark-mcp npm package. SNIPPET-ONLY, secondary vendor blogs; Invariant's original post not opened. — [search results](https://dev.to/waxell/the-mcp-rug-pull-attack-the-threat-that-changes-your-tools-after-youve-approved-them-2km0); [Scalekit](https://www.scalekit.com/blog/mcp-tool-poisoning)
- Plugin MCP servers and hooks run outside the sandbox with user privileges (earlier survey). — [Plugin security](https://code.claude.com/docs/en/plugins/security)

### Inferences
- If a browser is required for a web-app acceptance node: use a local Playwright test run through the contract's test command (offline, in the sandbox), not an MCP browser with network access.
- Context7 is the only MCP candidate with a clear benefit (current library docs), and the evidence for the benefit is not in this note; treat it as "optional, off by default, research node only, pinned".

### Gaps
- No Chrome DevTools MCP, official docs MCP or registry MCP examined; tool-search threshold not read; no published token counts for any server's tool definitions.

## 8. Third-party skill security and adoption procedure

### Takeaway
Registry-scale malicious skills are documented (Snyk, Feb 2026), and prompt-injection in plain markdown needs no code. Vendor a reviewed copy, pin, strip scripts, no auto-update, and test it.

### Cited Findings
- Snyk ToxicSkills: 3,984 skills scanned from ClawHub and skills.sh; 13.4% with a critical issue; 76 confirmed malicious payloads; 91% of confirmed malicious samples also used prompt injection; vendor-run scanner, self-reported. — [Snyk](https://snyk.io/blog/toxicskills-malicious-ai-agent-skills-clawhub/) (via the earlier survey)
- Snyk scan approach: an LLM reads SKILL.md rather than grepping; taxonomy rates hidden instructions (base64, Unicode smuggling, "ignore previous instructions", system-message impersonation) as critical; reports that three lines of markdown could instruct an agent to read SSH keys and exfiltrate them; Snyk also has a post titled "skill scanner false security" (not read). SNIPPET-ONLY. — [Snyk search results](https://snyk.io/blog/skill-scanner-false-security/)
- Claude Code: project skills' `allowed-tools` apply even in an untrusted `-p` run; `` !`cmd` `` blocks run shell at load time (disable with `disableSkillShellExecution`); plugins "can execute arbitrary code ... with your user privileges"; marketplaces pin by SHA/sha256 in some tiers. — [skills docs](https://code.claude.com/docs/en/skills); [Plugin security](https://code.claude.com/docs/en/plugins/security) (via the earlier survey)
- Trail of Bits skills page offers no vetting guidance. — [trailofbits/skills](https://github.com/trailofbits/skills)

### Inferences
- Procedure: (1) read the whole upstream folder as text, including references/ and any `!` commands; (2) copy only the needed SKILL.md and references into the private plugin, record repo URL and commit SHA in a `PROVENANCE` note; (3) delete scripts, `hooks`, `.mcp.json`, `allowed-tools`, `!` commands and URLs that point outside; (4) rewrite human-gate steps; (5) grep for base64, zero-width/Unicode tags, "ignore", URLs; optionally run an LLM scan as a second reader; (6) never enable a marketplace or auto-update in the factory; (7) run the with/without evals below before accepting; (8) re-review on every intentional upgrade by diffing against the pinned SHA. License check (MIT for several upstream repos is stated in the earlier note only for Superpowers) is needed for each vendored file.

### Gaps
- Original ToxicSkills and Skill-Inject papers not read in full; no specific named vulnerable skill from Anthropic, Superpowers, Pocock or Trail of Bits repos found.

## 9. Testing and evaluating the pipeline's own skills

### Takeaway
Use `claude plugin eval` for plugin-level A/B and trigger checks (graders: regex, tool_used, tool_order, file_exists, llm, baseline) and keep factory-level regression runs on real node tasks. All details below come from the earlier survey of the official docs.

### Cited Findings
- `claude plugin eval` (v2.1.269+): each case runs by default 3 times per arm (with/without plugin) in fresh `claude -p` sessions with only that plugin and a temporary home; reports WITH, W/OUT and delta; `tool_used` with `tool: Skill` checks trigger; "The most common first finding" is delta near zero with the Skill grader failing; CI flags `--threshold`, `--runs`, `--model`, `--max-cost-usd`; exit codes 0/1/2; delta never changes exit code; MCP servers mocked by default. — [Test plugins with evals](https://code.claude.com/docs/en/plugin-evals.md)
- skill-creator plugin: `evals/evals.json`, with/without benchmark, blind A/B comparator, trigger-prompt generation, description optimisation. — [claude.com blog](https://claude.com/blog/improving-skill-creator-test-measure-and-refine-agent-skills)
- Community bug report (snippet-only) says skill-creator's eval loop showed 0% recall under `-p`. — [issue 36570](https://claudeissues.com/issue/36570-claude-p-does-not-trigger-skills-skill-creator-eval-loop-always-shows-0-recall)
- Superpowers tests skill behaviour with a separate "drill" eval harness (`superpowers-evals`). — [obra/superpowers](https://github.com/obra/superpowers) (via the earlier note)

### Inferences
- Because the factory invokes skills explicitly, trigger tests reduce to "does `/factory:tdd` load and does the session still follow it after compaction"; outcome graders (tests were written before code, no test file weakened, evidence file present) matter more. Pin model and judge model so a model rollout is not mistaken for a skill regression.
- Run at least a with/without comparison for each adopted skill before and after each model upgrade, and retire skills with delta near zero (capability-uplift skills, per Anthropic's blog taxonomy).

### Gaps
- `/skill-doctor` output format not seen; no independent evaluation of `claude plugin eval` accuracy.

## 10. Recommended plugin layout and things not to add

### Takeaway
Keep the plugin small: about 8 skills, 4 agents, 0 MCP servers. Invoke each skill explicitly from the node prompt or preload it into the node's agent. Everything marked "adapt" below is the author's recommendation from the evidence above, not a tested configuration.

### Cited Findings
- (No new facts; the layout rests on sections 1-9.)

### Inferences
Recommended layout (private plugin, vendored text, SHAs recorded):

Skills (existing, keep): `tdd` (rebase on Superpowers TDD iron law and Pocock's anti-tautology/vertical-slice rules, human gates removed), `verify`, `untrusted-sources` (extend to cover Context7/docs output if ever enabled).

Skills (add, each small, each measured against no-skill):
1. `research-notes`: primary sources, one file, claim-to-URL citation, package lookup by registry command with version and date recorded, unsourced claims moved to a gaps list (from Pocock `research` plus the researcher-notes structure).
2. `prd-acceptance`: Pocock `to-spec` template plus mandatory AC ids and an Assumptions section instead of interviews.
3. `plan-review`: spec-kit `analyze` six passes plus Superpowers self-review items, read-only, structured findings.
4. `slice-issues`: Pocock `to-tickets` slicing rules with a self-check replacing the quiz; each issue cites AC ids and a verification command.
5. `diagnose`: Pocock `diagnosing-bugs` loop with the stop-and-report exit; merge in Superpowers' three-failed-fixes stop.
6. `no-shortcuts`: short rule list on stubs, duplicate implementations, weakened tests, over-mocking and silent fallbacks (author-written, since no vetted source was found).
7. `ship-handoff`: README commands match what was run, changelog tied to AC ids, evidence summary (author-written).

Agents (review node, read-only tools, `model` set by the orchestrator): `bug-hunter`, `spec-checker` (existing); add `silent-failure-hunter` and `test-quality-reviewer` (adapted from pr-review-toolkit prompts); add a single `finding-verifier` agent invoked once per finding (pattern from Anthropic's code-review command) so every reported issue has a reproducing command or is dropped. Remember plugin agents cannot set `mcpServers`, `hooks` or `permissionMode`.

MCP servers: none by default. Optional, off by default: Context7 for the research node only, pinned, with output treated as untrusted. Browser acceptance through the project's own Playwright test command rather than an MCP server.

Session flags worth checking: `--strict-mcp-config` (or `--bare`) to keep `.mcp.json` out, `--plugin-dir` for the private plugin, verification of `system/init` `plugins`/`plugin_errors` and `mcp_servers`, `--permission-prompts none` for unattended runs.

Do not add:
- Superpowers wholesale (it assumes a human partner, worktrees and a bootstrap hook, and `using-superpowers`-style injection; hooks do not run for `--plugin-dir` plugins under `--bare`).
- Any registry-sourced skill without review; any skill with scripts, hooks, `allowed-tools`, `!` commands or network calls.
- Serena (GPL-3.0, marketplace warning, large tool surface), Playwright MCP or browser MCPs with open network access, LSP plugins (run outside the sandbox) unless verified under `-p`.
- Generated AGENTS.md/CLAUDE.md-style context files (also forbidden by the tree check; the AGENTS.md study shows cost without reliable gain).
- Anthropic's `code-review` command as-is (PR/`gh` oriented, CLAUDE.md compliance).
- Trail of Bits security plugins (differential-review, static-analysis, variant-analysis) in the default path; they need extra tools and target security audits.
- Large numbers of skills: SWE-Skills-Bench shows most SE skills give no gain and a few hurt.

### Gaps
- Nothing here has been run; all recommendations need with/without evidence on the factory's own tasks.
- The EveryInc compound-engineering plugin, Anthropic's security-review command, mutation-testing skills, README/changelog skills, Chrome DevTools MCP and package-registry MCPs were not investigated.
