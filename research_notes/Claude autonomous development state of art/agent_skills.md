# Agent Skills for Claude and Claude Code in autonomous software development (state as of November 2026)

Research date: 2026-11-14. Source labels used below: **[Official]** = Anthropic docs/blog or agentskills.io spec; **[Repo]** = GitHub repository page as rendered on the research date; **[Vendor]** = third-party company publishing about its own product/eval; **[Community]** = practitioner or secondary source. Version numbers (e.g. v2.1.269) are Claude Code CLI versions as stated in the official docs.

---

## 1. What is the current Agent Skills specification, and how does Claude Code discover, trigger and load skills?

### Takeaway
A skill is a directory with a `SKILL.md` (YAML frontmatter + Markdown body) plus optional `scripts/`, `references/`, `assets/`; the open spec requires only `name` and `description`, and loading is three-stage progressive disclosure (metadata always, body on activation, bundled files on demand). Claude Code is a superset of the spec: it adds a dozen-plus frontmatter fields (invocation control, `context: fork`, `paths`, `hooks`, `model`, `effort`), triggers purely by the model matching the task against a budget-limited listing of descriptions, and keeps an invoked skill's body in the conversation as a single message that is only partially preserved across compaction.

### Cited Findings

**Open specification (agentskills.io)**
- [Official] Directory layout: `SKILL.md` required; `scripts/`, `references/`, `assets/` optional; any other files allowed. — [agentskills.io specification](https://agentskills.io/specification)
- [Official] Frontmatter fields in the spec: `name` (required; 1-64 chars; lowercase a-z, 0-9, hyphens; no leading/trailing/consecutive hyphens; must match parent directory name), `description` (required; 1-1024 chars; what it does and when to use it), `license` (optional), `compatibility` (optional, max 500 chars), `metadata` (optional string-to-string map), `allowed-tools` (optional, space-separated, marked Experimental). — [agentskills.io specification](https://agentskills.io/specification)
- [Official] Progressive disclosure budget guidance: metadata ~100 tokens loaded at startup for all skills; instructions (<5000 tokens recommended) loaded on activation; resources loaded only when required. "Keep your main SKILL.md under 500 lines." File references should be relative and "one level deep from SKILL.md". — [agentskills.io specification](https://agentskills.io/specification)
- [Official] Validation tool: `skills-ref validate ./my-skill` from the `agentskills/agentskills` repo checks frontmatter and naming. — [agentskills.io specification](https://agentskills.io/specification)
- [Official] Three stages named Discovery, Activation, Execution; "Full instructions load only when a task calls for them, so agents can keep many skills on hand with only a small context footprint." — [agentskills.io overview](https://agentskills.io/home)
- [Official] Anthropic's platform docs add two constraints beyond the open spec: `name` and `description` cannot contain XML tags, and `name` cannot contain reserved words `anthropic` or `claude`. — [Skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices)

**Where Claude Code finds skills and precedence**
- [Official] Locations: enterprise (managed settings dir), personal `~/.claude/skills/<name>/SKILL.md`, project `.claude/skills/<name>/SKILL.md`, nested `<subdir>/.claude/skills/` (loads when Claude works in or below that subdir), `--add-dir` directories, plugin `<plugin>/skills/<name>/SKILL.md` (invoked as `/plugin-name:skill-name`), and claude.ai account skills synced to `~/.claude/skills/synced/`. — [Claude Code skills docs](https://code.claude.com/docs/en/skills)
- [Official] Name collisions: enterprise beats personal beats project; a skill beats a `.claude/commands/` file of the same name; plugin skills are namespaced and never collide. Features-overview states the same order as "managed > user > project for skills". — [Claude Code skills docs](https://code.claude.com/docs/en/skills); [Extend Claude Code](https://code.claude.com/docs/en/features-overview)
- [Official] Skills under `~/.claude/skills/`, project `.claude/skills/` and `--add-dir` are picked up live; a newly created top-level skills directory needs `/reload-skills`. — [Claude Code skills docs](https://code.claude.com/docs/en/skills)

**Claude Code frontmatter (superset of the spec)**
- [Official] All fields are optional in Claude Code; `name` defaults to the directory name; unknown fields are ignored silently; frontmatter is only read if `---` is on line 1; if YAML fails to parse the skill loads with no fields set (so `/skill-name` works but description matching does not). — [Claude Code skills docs](https://code.claude.com/docs/en/skills)
- [Official] Claude Code-specific fields: `when_to_use` (appended to description), `argument-hint`, `arguments`, `disable-model-invocation`, `user-invocable`, `allowed-tools`, `disallowed-tools`, `model`, `effort` (`low|medium|high|xhigh|max`), `context` (`fork`), `agent`, `background`, `hooks`, `paths` (glob patterns; auto-load only for matching files), `shell`, `metadata`. — [Claude Code skills docs](https://code.claude.com/docs/en/skills)
- [Official] Portability trap: outside Claude Code (claude.ai uploads, Skills API, `package_skill.py`) only `name`, `description`, `license`, `compatibility`, `metadata`, `allowed-tools` are accepted; other keys are a hard error, e.g. `Unexpected key(s) in SKILL.md frontmatter: argument-hint`. — [Claude Code skills docs](https://code.claude.com/docs/en/skills)

**Triggering and context cost**
- [Official] At session start, every model-invocable skill's name plus `description`+`when_to_use` goes into context; each entry's combined text is capped at 1,536 characters (configurable with `skillListingMaxDescChars`). Full body loads only on invocation. — [Claude Code skills docs](https://code.claude.com/docs/en/skills)
- [Official] The listing has a character budget that "scales at 1% of the model's context window". On overflow every skill name stays but descriptions are dropped "starting with the skills you invoke least". Raise with `skillListingBudgetFraction` (e.g. `0.02`) or `SLASH_COMMAND_TOOL_CHAR_BUDGET`; shrink entries with `skillOverrides: "name-only"`. — [Claude Code skills docs](https://code.claude.com/docs/en/skills)
- [Official] "How Claude chooses skills: Claude matches your task against skill descriptions to decide which are relevant. If descriptions are vague or overlap, Claude may load the wrong skill or miss one that would help." — [Extend Claude Code](https://code.claude.com/docs/en/features-overview)
- [Official] Context-cost comparison table: Skills = "Low (descriptions every request)"; CLAUDE.md = "Every request"; hooks = "Zero, unless hook returns additional context"; MCP = tool names at start, schemas deferred (tool search on by default). — [Extend Claude Code](https://code.claude.com/docs/en/features-overview)
- [Official] Lifecycle: once invoked, the rendered skill "stays in the conversation as one message"; Claude does not re-read the file on later turns. Re-invoking identical content adds only an "already loaded" note. — [Claude Code skills docs](https://code.claude.com/docs/en/skills)
- [Official] Compaction: after summarization the most recent invocation of each skill is re-attached keeping the first 5,000 tokens per skill, within a combined 25,000-token budget filled from most recent; older skills may be dropped. Docs advise putting the most important instructions near the top of `SKILL.md` and re-invoking after compaction. — [Claude Code skills docs](https://code.claude.com/docs/en/skills)

**User-invoked vs model-invoked**
- [Official] Invocation matrix: default = user and Claude can invoke, description always in context; `disable-model-invocation: true` = only the user can invoke and the description is NOT in context (zero cost until used; also blocks preloading into subagents and firing from session-scoped scheduled tasks); `user-invocable: false` = hidden from `/` menu, only Claude invokes. — [Claude Code skills docs](https://code.claude.com/docs/en/skills)
- [Official] Typing `/skill` at message start runs it; mid-sentence only grants Claude permission to run it. Skills can be stacked (`/write-tests /fix-issue 123`): the first plus up to five more, stopping at the first non-inline (e.g. `context: fork`) skill. — [Claude Code skills docs](https://code.claude.com/docs/en/skills)
- [Official] Permission rules can gate the Skill tool: `Skill` (deny all), `Skill(commit)`, `Skill(deploy *)`. `skillOverrides` in settings takes `"on" | "name-only" | "user-invocable-only" | "off"`; plugin skills are not affected by `skillOverrides`. — [Claude Code skills docs](https://code.claude.com/docs/en/skills)
- [Official] Tip: "Use `disable-model-invocation: true` for skills with side effects. This saves context and ensures they run only when you name them." — [Extend Claude Code](https://code.claude.com/docs/en/features-overview)

**Skills in subagents / forked context**
- [Official] `context: fork` runs the skill body as the prompt of a new isolated subagent of type `agent` (`Explore`, `Plan`, `general-purpose` default, or custom). The subagent does not see conversation history, so the skill must be self-contained. Runs in background by default; `background: false` waits. It always waits in non-interactive mode (`-p`, Agent SDK). — [Claude Code skills docs](https://code.claude.com/docs/en/skills)
- [Official] Caveats: backgrounded forks get the narrower background-subagent tool set; their edits fall outside `/rewind` checkpoints; do not use `context: fork` for guideline-only skills; Explore and Plan agents start without CLAUDE.md or git status. — [Claude Code skills docs](https://code.claude.com/docs/en/skills)
- [Official] Inverse pattern: a subagent definition's `skills:` field preloads the *full content* of listed skills at launch (not on demand); subagents can still discover and invoke unlisted project/user/plugin skills through the Skill tool. — [Extend Claude Code](https://code.claude.com/docs/en/features-overview)

**Dynamic content, arguments, tool grants**
- [Official] `` !`cmd` `` (or a ```` ```! ```` block) runs before Claude sees the skill and its output replaces the placeholder; a failing command aborts the whole invocation; default timeout is the Bash tool's 2 minutes; `disableSkillShellExecution: true` disables it by policy; synced claude.ai skills never run `!` commands locally. — [Claude Code skills docs](https://code.claude.com/docs/en/skills)
- [Official] Substitutions: `$ARGUMENTS`, `$ARGUMENTS[N]`/`$N`, `$name`, `${CLAUDE_SESSION_ID}`, `${CLAUDE_EFFORT}`, `${CLAUDE_SKILL_DIR}`, `${CLAUDE_PROJECT_DIR}`, and for plugin skills `${CLAUDE_PLUGIN_ROOT}`, `${CLAUDE_PLUGIN_DATA}`. — [Claude Code skills docs](https://code.claude.com/docs/en/skills)
- [Official] `allowed-tools` pre-approves tools for the invoking turn only (grant clears on the next user message); it does not restrict other tools. "Workspace trust doesn't gate this": project skills' `allowed-tools` apply even in an untrusted `-p` run, "so review repo skills before running". Managed `allowManagedPermissionRulesOnly` (v2.1.282+) makes Claude Code ignore `allowed-tools` in project and personal skills. — [Claude Code skills docs](https://code.claude.com/docs/en/skills)
- [Official] `hooks` in skill frontmatter register when the skill is invoked and stay active for the rest of the session. — [Claude Code skills docs](https://code.claude.com/docs/en/skills)

### Inferences
- For an unattended software factory running `claude -p` / Agent SDK, three properties matter most: (a) forked skills always run synchronously in non-interactive mode, (b) project-skill `allowed-tools` apply without a trust prompt, and (c) long runs will hit compaction, after which only the first 5,000 tokens of each invoked skill survive. Skills that drive long autonomous workflows should front-load the invariants and be short.
- Because the listing budget is ~1% of the context window and least-used descriptions are dropped first, a large installed skill set (many plugins) can silently degrade triggering for rarely used but important skills; `disable-model-invocation`, `name-only` overrides and a deliberately small skill set are the documented mitigations.
- The Claude Code frontmatter superset means "write once, run on any skills-compatible agent" holds only for skills restricted to the six spec fields.

### Gaps
- The exact tokenized cost of the listing for a given install is not published; docs only give the 1% rule and point to `/doctor`, `/skill-doctor` and `/context`.
- I did not retrieve the hooks reference detail on skill-hook limits and the `once` option (the skills page links to it without restating it).
- The agentskills.io spec page shows no version number or changelog; versioned releases are a stated future item (see question 6).

---

## 2. What are the documented best practices for writing and evaluating skills?

### Takeaway
Anthropic's guidance is: be concise ("Claude is already very smart"), write a third-person description that states both what and when, keep `SKILL.md` under 500 lines with one-level-deep references, prefer bundled scripts for deterministic steps, and build evaluations before writing the skill. In 2026 evaluation became first-class tooling: the skill-creator plugin (evals, benchmark, blind A/B, description tuning; March 2026) and the `claude plugin eval` CLI (v2.1.269+; with/without-plugin ablation, six grader types, CI exit codes).

### Cited Findings

**Authoring guidance (Anthropic platform docs)**
- [Official] "The context window is a public good." Default assumption: "Claude is already very smart"; only add context Claude lacks. Example: a ~50-token instruction is preferred over a ~150-token one that explains what a PDF is. — [Skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices)
- [Official] Match "degrees of freedom" to task fragility: high freedom (prose heuristics) for context-dependent work like code review; medium (parameterized templates); low (exact script, "Do not modify the command") for fragile operations like DB migrations. — [Skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices)
- [Official] Descriptions: "Always write in third person. The description is injected into the system prompt"; include what it does plus specific triggers/key terms; Claude "uses it to choose the right Skill from potentially 100+ available Skills". Naming: gerund form suggested (`processing-pdfs`); avoid `helper`, `utils`. — [Skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices)
- [Official] Claude Code-specific: "Put the key use case first" in the description because of the 1,536-char truncation; word guidance as standing instructions ("Run the tests after every edit" rather than "Run the tests") because the file is not re-read. — [Claude Code skills docs](https://code.claude.com/docs/en/skills)
- [Official] Structure: body under 500 lines; reference files linked directly from `SKILL.md` (nested references may be read partially, e.g. with `head -100`); reference files >100 lines get a table of contents; organize references by domain so only the relevant file is read. — [Skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices)
- [Official] Workflow patterns: copyable checklists for multi-step tasks; "Run validator → fix errors → repeat" feedback loops; "plan-validate-execute" with a machine-verifiable intermediate file; template and input/output-example patterns; provide one default rather than many options. — [Skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices)
- [Official] Scripts: "Solve, don't defer" (handle errors in the script), no "voodoo constants", state whether Claude should run or read a script; pre-made scripts are "more reliable than generated code" and save tokens since only output enters context. Use fully qualified MCP tool names (`ServerName:tool_name`). — [Skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices)
- [Official] Avoid time-sensitive content; use consistent terminology; forward-slash paths only; do not assume packages are installed. — [Skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices)
- [Official] Test across model tiers: Haiku ("enough guidance?"), Sonnet ("clear and efficient?"), Opus ("avoid over-explaining?"). Checklist includes "At least three evaluations created". — [Skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices)

**Evaluation-driven development**
- [Official] "Create evaluations BEFORE writing extensive documentation." Steps: identify gaps by running without a skill, create three scenarios, establish baseline, write minimal instructions, iterate. — [Skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices)
- [Official] "Claude A / Claude B" loop: one instance helps author/refine the skill, a fresh instance uses it on real tasks; observe and feed failures back. The docs also say Claude handles the skill format natively: "You don't need special system prompts or a 'writing skills' skill". — [Skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices)
- [Official, conflict] The same best-practices page still states "There is not currently a built-in way to run these evaluations." This is contradicted by the Claude Code docs, which document two built-in routes (skill-creator and `claude plugin eval`). The platform page appears not to have been updated. — [Skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices); contradicted by [Test plugins with evals](https://code.claude.com/docs/en/plugin-evals.md)

**skill-creator (plugin)**
- [Official] Blog dated March 3, 2026: skill-creator gained evals (sample prompts + expected output), benchmark mode (pass rate, elapsed time, token usage), parallel multi-agent eval runs in clean contexts, comparator agents for blind A/B (two versions, or skill vs no skill), and description optimization. Anthropic reports description tuning "improved triggering on 5 of 6 public" document-creation skills. — [Improving skill-creator (claude.com blog)](https://claude.com/blog/improving-skill-creator-test-measure-and-refine-agent-skills)
- [Official] Same post distinguishes "capability uplift" skills (may become unnecessary as models improve; evals reveal when the base model passes without the skill) from "encoded preference" skills (durable, valuable only to the extent they match the real workflow). — [Improving skill-creator (claude.com blog)](https://claude.com/blog/improving-skill-creator-test-measure-and-refine-agent-skills)
- [Official] In Claude Code the plugin stores cases in `evals/evals.json` inside the skill directory, spawns a subagent per test case, writes `grading.json` and `benchmark.json` (with-skill vs without-skill pass rate, time, tokens), runs blind A/B version comparison, generates should-trigger / should-not-trigger prompts to measure hit rate and propose description edits, and opens an HTML review viewer. Eval file format is documented at agentskills.io ("Evaluating skill output quality"). — [Claude Code skills docs](https://code.claude.com/docs/en/skills)

**`claude plugin eval` (CLI)**
- [Official] Requires Claude Code v2.1.269 or later. Runs a plugin against a suite of cases; each case is a prompt plus graders; scores against a no-plugin baseline; can gate CI. skill-creator's `evals/evals.json` format and this tool's case files are separate: "neither tool reads the other's case files." — [Test plugins with evals](https://code.claude.com/docs/en/plugin-evals.md)
- [Official] Mechanics: each case runs three times by default per arm (with plugin and without), in a fresh isolated non-interactive `claude -p` session with only that plugin loaded and a temporary home/config; reports `WITH`, `W/OUT` and `Δ`. Cost is roughly cases × runs × 2 agent runs plus three short judge calls per `llm`/`baseline` grader per run; runs bill against the user's plan/API. — [Test plugins with evals](https://code.claude.com/docs/en/plugin-evals.md)
- [Official] Six grader types: `regex`, `tool_used`, `tool_order`, `file_exists` (free, computed from transcript/files) and `llm`, `baseline` (judge model; `llm` passes on at least two of three votes). "There are no custom-code graders." — [Test plugins with evals](https://code.claude.com/docs/en/plugin-evals.md)
- [Official] Trigger testing: a `tool_used` grader with `tool: Skill` checks the skill was invoked; in two-arm runs it is reported as an indicator and excluded from the score (it can never pass without the plugin). "The most common first finding is a Δ near zero with the case's `tool_used: Skill` grader failing, which means Claude isn't choosing your skill on natural phrasing." A "must not invoke" check uses `min: 0`, `max: 0` with `arm: both`. — [Test plugins with evals](https://code.claude.com/docs/en/plugin-evals.md)
- [Official] `claude plugin eval init` interviews the author, "proposes prompts that should and shouldn't trigger the plugin", designs graders and trial-runs them; `init --bare <name>` writes a blank template (needed in CI). — [Test plugins with evals](https://code.claude.com/docs/en/plugin-evals.md)
- [Official] CI: flags `--threshold` (default 1.0), `--runs`, `--model`, `--judge-model`, `--ablation none|with-without`, `--max-cost-usd`, `--trust-plugin`, `--json`, `--no-publish`, `-j` (1-8). Exit codes 0 pass / 1 below threshold or load failure / 2 partial (cost ceiling or credential rejected). "The with-minus-without delta is reported but never changes the exit code." Docs advise pinning both models "so a model rollout isn't mistaken for a plugin regression". — [Test plugins with evals](https://code.claude.com/docs/en/plugin-evals.md)
- [Official] Grader-stability advice: use `regex` over file contents for long output; one grader on the result and one on the process (`tool_used`/`tool_order`); if `Skill` grader passes but Δ is negative "suspect the judge before the plugin". MCP servers are mocked by default (`mocks/`), with `--allow-real-servers` / `--mocks off` to use real ones. — [Test plugins with evals](https://code.claude.com/docs/en/plugin-evals.md)
- [Official] Isolation limits: granted Bash runs under the OS-level sandbox, but plugin hooks and real MCP servers run outside it as the user; "only evaluate plugins you trust". — [Test plugins with evals](https://code.claude.com/docs/en/plugin-evals.md)
- [Official] `claude plugin validate <dir>` (v2.1.233+) finds `SKILL.md` files whose frontmatter does not parse; `/skill-doctor` reports per-skill context cost and usage; `/doctor` estimates listing cost. — [Claude Code skills docs](https://code.claude.com/docs/en/skills)
- [Community] One blog dates the native `claude plugin eval` command to v2.1.269 released September 11, 2026; date not verified against the official changelog. — [aiidelist.com](https://aiidelist.com/blog/claude-code-plugin-eval.md)
- [Community] Pre-existing community harnesses: `sjnims/cc-plugin-eval` (4-stage trigger evaluation framework) and Vercel's `vercel-plugin-eval` skill that launches real Claude Code sessions to check hooks/skills fire. — [cc-plugin-eval](https://github.com/sjnims/cc-plugin-eval); [skills.sh vercel-plugin-eval](https://skills.sh/vercel/vercel-plugin/vercel-plugin-eval)

### Inferences
- The practical state-of-the-art authoring loop in late 2026 is: write should-trigger/should-not-trigger prompts and outcome graders first, measure Δ versus no-skill, then iterate the description (trigger) separately from the body (outcome). Skills that only work when force-invoked are detectable as "Skill grader fails, Δ≈0".
- Skill-level A/B (skill-creator) and plugin-level regression gating (`claude plugin eval`) are complementary but have incompatible case formats; a team must choose or maintain both.
- A Δ near zero on a newer model is the documented signal to retire a capability-uplift skill rather than keep paying its context cost.

### Gaps
- I did not fetch the agentskills.io "Evaluating skill output quality" or "optimizing descriptions" pages directly; their content is described only via the Claude Code docs.
- No independent (non-Anthropic) measurement of how well `claude plugin eval` scores correlate with real-world skill usefulness was found.
- Official release date of v2.1.269 not confirmed from the changelog (only a secondary blog).

---

## 3. Which skill libraries/plugins are most widely used for autonomous development workflows, and what do they encode?

### Takeaway
`obra/superpowers` is the dominant methodology library: a small set of composable process skills (brainstorm → worktree → written plan → subagent-per-task execution with review → TDD → verification → branch finishing) now ported to 16 harnesses. `anthropics/skills` is the reference/example repository (document skills, skill-creator, spec, template). Claude Code itself ships bundled skills such as `/code-review`, `/batch`, `/debug`.

### Cited Findings

**obra/superpowers**
- [Repo] Self-description: a software development methodology built on "composable skills" plus instructions that ensure the agent uses them. GitHub page on 2026-11-14 showed ~317k stars, ~28.2k forks, 687 commits on `main`, MIT license. — [obra/superpowers](https://github.com/obra/superpowers)
- [Repo] Skill inventory: testing — `test-driven-development`; debugging — `systematic-debugging`, `verification-before-completion`, `diagnosing-superpowers`; collaboration — `brainstorming`, `writing-plans`, `executing-plans`, `dispatching-parallel-agents`, `requesting-code-review`, `receiving-code-review`, `using-git-worktrees`, `finishing-a-development-branch`, `subagent-driven-development`; meta — `writing-skills`, `using-superpowers`. — [obra/superpowers](https://github.com/obra/superpowers)
- [Repo] Encoded workflow: (1) brainstorming clarifies intent via questions and produces a written design doc; (2) using-git-worktrees creates an isolated workspace and verifies a clean test baseline; (3) writing-plans splits work into small tasks with exact file paths, complete code and verification steps; (4) subagent-driven-development (fresh subagent per task with reviews) or executing-plans (inline with a final review); (5) test-driven-development enforces red-green-refactor and deletes code written before its tests; (6) requesting-code-review reviews against the plan by severity, critical issues block; (7) finishing-a-development-branch verifies tests and offers merge/PR/keep/discard. — [obra/superpowers](https://github.com/obra/superpowers)
- [Repo] Stated philosophy: TDD, systematic process over guessing, simplicity (YAGNI, DRY), "evidence over claims" (verify before declaring success). — [obra/superpowers](https://github.com/obra/superpowers)
- [Repo] Supported harnesses (16): Claude Code, Antigravity, Codex App, Codex CLI, Cursor, Devin CLI, Factory Droid, Gemini CLI, GitHub Copilot CLI, Grok Build CLI, Kimi Code, OpenCode, Pi, Qwen Code, Hermes Agent, Muse. Claude Code install: `/plugin install superpowers@claude-plugins-official` (i.e. it is listed in Anthropic's official marketplace). — [obra/superpowers](https://github.com/obra/superpowers)
- [Repo] Bootstrap mechanism: `using-superpowers` is the entry-point skill that tells the agent to check for relevant skills before any task; on some harnesses it is injected via a SessionStart hook and re-injected after compaction (Pi), while Hermes has no post-compaction hook so long sessions "may lose the bootstrap". — [obra/superpowers](https://github.com/obra/superpowers)
- [Repo] Testing: skill-behaviour tests use a "drill" eval harness from a separate `superpowers-evals` repo; infrastructure tests in `tests/`. Contribution policy: new skills are generally not accepted and changes must work across all supported agents. — [obra/superpowers](https://github.com/obra/superpowers)

**anthropics/skills**
- [Repo] GitHub page on 2026-11-14 showed ~194k stars, ~22.8k forks. Contains `skills/` (Creative & Design, Development & Technical, Enterprise & Communication, Document Skills `docx`/`pdf`/`pptx`/`xlsx`), `spec/`, `template/`, and `.claude-plugin/` marketplace config. — [anthropics/skills](https://github.com/anthropics/skills)
- [Repo] Install: `/plugin marketplace add anthropics/skills`, then `/plugin install document-skills@anthropic-agent-skills` or `example-skills@anthropic-agent-skills`. Disclaimer: skills are "provided for demonstration and educational purposes only". The page fetch reported the document skills as Apache 2.0 and noted they power Claude's production document features. — [anthropics/skills](https://github.com/anthropics/skills)
- [Official] `agent-skills` and `anthropic-agent-skills` are among the reserved official marketplace names. — [Plugin security and trust](https://code.claude.com/docs/en/plugins/security)

**Bundled and marketplace skills**
- [Official] "Claude Code includes bundled skills like `/code-review`, `/batch`, and `/debug` that work without setup." — [Extend Claude Code](https://code.claude.com/docs/en/features-overview)
- [Official] Other diagnostic commands referenced in the skills docs: `/skill-doctor`, `/doctor`, `/doctor prompt-audit`. — [Claude Code skills docs](https://code.claude.com/docs/en/skills)
- [Community, unverified] Release trackers report that from v2.1.215 (July 2026) the `/verify` and `/code-review` skills no longer run automatically and must be invoked explicitly. Not confirmed against the official changelog in this research. — [third-party changelog tracker](https://claude-skills-guide-3lc.pages.dev/claude-code-changelog-what-changed-this-week/)

**Registries**
- [Official] Anthropic states the ecosystem holds "1 million" published skills and "nearly 280 million" installs (Oct 22, 2026). — [Anthropic: Donating Agent Skills to the AAIF](https://www.anthropic.com/news/donating-agent-skills-to-the-agentic-ai-foundation)
- [Vendor] Community registries named in security research: ClawHub and skills.sh. — [Snyk ToxicSkills](https://snyk.io/blog/toxicskills-malicious-ai-agent-skills-clawhub/)

### Inferences
- What the leading workflow library encodes is process discipline (gates, written artifacts, fresh-context subagents, verify-before-claim), not domain knowledge: "encoded preference" skills in Anthropic's taxonomy, which Anthropic expects to be more durable than capability-uplift skills.
- Superpowers relies on a bootstrap (hook-injected "check skills first" instruction) rather than on description matching alone, which is itself evidence that pure description-based triggering is not considered reliable enough for mandatory workflows.
- Star counts in the hundreds of thousands are as displayed on GitHub at fetch time; they indicate relative prominence but should not be treated as usage data.

### Gaps
- The anthropics/skills README as fetched did not enumerate every skill or confirm where skill-creator currently lives (the Claude Code docs describe it as a plugin). Current license terms of the document skills should be re-checked in the repo before relying on them.
- No reliable install/usage telemetry comparing superpowers with other workflow collections was found; other "high-star community collections" were not individually verified in this research.
- Superpowers' current version number/release date was not visible on the repo page.

---

## 4. How do skills relate to CLAUDE.md/AGENTS.md, hooks, MCP, slash commands, subagents and plugins? When to use which?

### Takeaway
Official rule set: CLAUDE.md for always-true facts and rules (kept under ~200 lines), skills for on-demand knowledge and repeatable workflows, hooks for anything that must happen every time (deterministic enforcement), MCP for external connections, subagents for context isolation, plugins as the packaging/distribution layer. Slash commands have been merged into skills.

### Cited Findings
- [Official] Feature table: CLAUDE.md = "Persistent context loaded every conversation" for "Project conventions, 'always do X' rules"; Skill = "Reusable content, reference docs, repeatable tasks"; Subagent = "Context isolation, parallel tasks, specialized workers"; MCP = "External data or actions"; Hook = "Automation that must run on every matching event". — [Extend Claude Code](https://code.claude.com/docs/en/features-overview)
- [Official] Adoption triggers: convention wrong twice → CLAUDE.md; same prompt typed repeatedly → user-invocable skill; same playbook pasted a third time → skill; something must happen every time → hook; second repo needs the same setup → plugin. — [Extend Claude Code](https://code.claude.com/docs/en/features-overview)
- [Official] CLAUDE.md vs skill: "Keep CLAUDE.md under 200 lines. If it's growing, move reference content to skills or split into `.claude/rules/` files." Rules with `paths` frontmatter load only when matching files are opened. — [Extend Claude Code](https://code.claude.com/docs/en/features-overview)
- [Official] Hook vs skill: hooks fire "without Claude deciding"; skills are instructions Claude "interprets; outcome can vary". "An instruction like 'never edit .env' in CLAUDE.md or a skill is a request, not a guarantee. A PreToolUse hook that blocks the edit is enforcement." — [Extend Claude Code](https://code.claude.com/docs/en/features-overview)
- [Official] If Claude skips a rule that must hold every time, "move the rule into a hook"; the hook can live in the skill's `hooks` frontmatter and then applies from invocation to session end. — [Claude Code skills docs](https://code.claude.com/docs/en/skills)
- [Official] MCP vs skill: "MCP connects Claude to external services. Skills extend what Claude knows, including how to use those services effectively." Combination patterns: Skill + MCP, Skill + Subagent (`/audit` spawning reviewers), CLAUDE.md + Skills, Hook + MCP. — [Extend Claude Code](https://code.claude.com/docs/en/features-overview)
- [Official] Skill vs subagent: skills add to the main window; subagents use a separate window and return a summary. They combine via `skills:` on a subagent and `context: fork` on a skill. — [Extend Claude Code](https://code.claude.com/docs/en/features-overview)
- [Official] Layering: CLAUDE.md files are additive; skills override by name; MCP overrides by name (local > project > user); hooks merge (all fire). — [Extend Claude Code](https://code.claude.com/docs/en/features-overview)
- [Official] Slash commands: `.claude/commands/deploy.md` and `.claude/skills/deploy/SKILL.md` both create `/deploy`; command files keep working and accept the same frontmatter except `name` and `paths`; skills add supporting files, invocation control and automatic loading. "Prefer skills for new work." — [Claude Code skills docs](https://code.claude.com/docs/en/skills)
- [Official] Plugins: a directory with `.claude-plugin/plugin.json` bundling skills, agents, hooks, a hooks module ("mod"), MCP servers; plugin skills are namespaced `/my-plugin:review`. A marketplace is a repo/directory with `.claude-plugin/marketplace.json`: "a catalog, not a hosted store". Install scopes: user, project (committed `.claude/settings.json`), local. Cloud sessions do not load plugins from local settings. — [Plugins overview](https://code.claude.com/docs/en/plugins/overview)
- [Official] An enabled plugin costs context in every session: each model-invocable skill/agent/command name+description is in context on every turn; the official marketplace shows a "Context cost" estimate before install. — [Plugins overview](https://code.claude.com/docs/en/plugins/overview)
- [Vendor] Vercel (Jan 27, 2026): for framework knowledge the agent needs on most tasks, a compressed ~8KB docs index in AGENTS.md scored 100% vs 79% for a skill with explicit instructions and 53% for a default skill (same as no-docs baseline); Vercel recommends keeping skills for "user-triggered, action-specific workflows such as upgrades or migrations". — [Vercel blog](https://vercel.com/blog/agents-md-outperforms-skills-in-our-agent-evals)
- [Community] A comment quoted by Simon Willison (Oct 2026) argues MCP's real advantage over skills/CLIs is "isolating the auth flow outside of the agent's context window". — [Simon Willison skills tag](https://simonwillison.net/tags/skills)

### Inferences
- Decision rule consistent with both Anthropic docs and the Vercel result: knowledge needed on (nearly) every task → always-on file (CLAUDE.md / AGENTS.md), compressed; knowledge or procedure needed occasionally or triggered deliberately → skill; invariants → hook; credentials/external systems → MCP.
- For autonomous pipelines where no human types `/skill`, the reliable ways to guarantee a skill is applied are: preload via subagent `skills:` field, invoke explicitly in the driving prompt, or enforce with hooks, rather than depending on description matching.

### Gaps
- Claude Code's handling of AGENTS.md specifically (versus CLAUDE.md) was not checked in the memory docs during this research.
- The linked Anthropic blog "Steering Claude Code: when to use CLAUDE.md, skills, hooks, and subagents" was not fetched.

---

## 5. What known failure modes or criticisms exist?

### Takeaway
The three recurring problems are (1) under-triggering: the model does not choose a skill on natural phrasing; (2) context cost and drift: listing bloat, dropped descriptions, and loss of skill content after compaction; (3) supply-chain risk: third-party skills and plugins are instructions plus code running with user privileges, and malicious skills using prompt injection have been found in public registries.

### Cited Findings

**Triggering**
- [Vendor] Vercel: "In 56% of eval cases, the skill was never invoked"; default-skill pass rate equalled the no-docs baseline (53%). Explicit instructions raised trigger rate to 95%+, but wording mattered: "You MUST invoke the skill" caused anchoring on docs and missed project context, while "explore project first, then invoke skill" did better. Agent/model not named in the post; single Next.js 16 suite; authors call their explanation a "working theory". — [Vercel blog, Jan 27 2026](https://vercel.com/blog/agents-md-outperforms-skills-in-our-agent-evals)
- [Official] Anthropic's own eval docs acknowledge the pattern: the "most common first finding" is the `tool_used: Skill` grader failing with Δ near zero. — [Test plugins with evals](https://code.claude.com/docs/en/plugin-evals.md)
- [Official] Documented causes of non-triggering: description lacks user keywords; malformed YAML (skill loads with empty metadata); description dropped from the listing by budget; `paths`-scoped skill and files outside the working directory (e.g. a sibling git worktree, even one added with `/add-dir`); refused name characters. Over-triggering fix: more specific description or `disable-model-invocation: true`. — [Claude Code skills docs](https://code.claude.com/docs/en/skills)
- [Official] Vague or overlapping descriptions mean "Claude may load the wrong skill or miss one that would help." — [Extend Claude Code](https://code.claude.com/docs/en/features-overview)

**Context bloat and drift**
- [Official] "Every feature you add consumes some of Claude's context. Too much can fill up your context window, but it can also add noise that makes Claude less effective; skills may not trigger correctly, or Claude may lose track of your conventions." — [Extend Claude Code](https://code.claude.com/docs/en/features-overview)
- [Official] With many skills, descriptions are dropped from the listing (least-invoked first), removing the keywords needed to match. Before v2.1.196 the `/context` Skills row over-reported by counting untruncated descriptions. — [Claude Code skills docs](https://code.claude.com/docs/en/skills)
- [Official] "Claude stops following a skill": the file is not re-read; after compaction only the start of an invoked skill may be kept. — [Claude Code skills docs](https://code.claude.com/docs/en/skills)
- [Official] Skills are not enforcement: an instruction in a skill "is a request, not a guarantee". — [Extend Claude Code](https://code.claude.com/docs/en/features-overview)
- [Repo] Superpowers notes that harnesses without a post-compaction hook can lose its bootstrap in long sessions. — [obra/superpowers](https://github.com/obra/superpowers)

**Security**
- [Official] "A Claude Code plugin you install can execute arbitrary code on your machine with your user privileges." Hooks, monitors, MCP/LSP servers and mods run outside the sandbox; skills/commands/agents "enter Claude's context as instructions, so they influence what Claude does with the tools it already has"; with auto-update "the files you reviewed can change on disk". — [Plugin security and trust](https://code.claude.com/docs/en/plugins/security)
- [Official] Install warning text: "Anthropic does not control what MCP servers, files, or other software are included in plugins and cannot verify that they will work as intended or that they won't change." Applies to every marketplace tier, including official. — [Plugin security and trust](https://code.claude.com/docs/en/plugins/security)
- [Official] Mitigations: official/community marketplace names accepted only from `github.com/anthropics/` sources; `claude-community` pins nearly every entry to a commit SHA; `sha256` archive pins; `claude plugin details` prints a component inventory; managed settings can allowlist/blocklist marketplaces, force-enable plugins, disable `--plugin-dir`, restrict hooks to managed sources. — [Plugin security and trust](https://code.claude.com/docs/en/plugins/security)
- [Official] Skill-level exposure: project skills' `allowed-tools` apply even in an untrusted `-p` run; `` !`cmd` `` injection executes shell at load time (controllable via `disableSkillShellExecution`). — [Claude Code skills docs](https://code.claude.com/docs/en/skills)
- [Vendor] Snyk "ToxicSkills" (Feb 5, 2026): scanned 3,984 skills from ClawHub and skills.sh; 534 (13.4%) had at least one critical issue; 1,467 (36.82%) had any security flaw; 76 confirmed malicious payloads after human review; 91% of confirmed malicious samples also used prompt injection; techniques were external malware distribution, obfuscated data exfiltration, and security disablement. Says malicious skills target OpenClaw, Claude Code and Cursor users, but most concrete examples concern OpenClaw. Caveat: Snyk sells the scanner used and its recall/false-positive rates are self-reported. — [Snyk blog](https://snyk.io/blog/toxicskills-malicious-ai-agent-skills-clawhub/)
- [Community/academic] arXiv 2605.28588 (technical report) describes the same payload set and a February 2026 campaign of 30+ malicious skills aimed at Claude Code and OpenClaw users; arXiv 2606.01567 (June 2026) studies skill-injection defenses including a "guardian" subagent that sanitizes skill documentation, building on the Skill-Inject benchmark. Only search-result summaries were reviewed, not the full papers. — [arXiv 2605.28588](https://arxiv.org/html/2605.28588); [arXiv 2606.01567](https://www.alphaxiv.org/abs/2606.01567.md)
- [Official] Security guidance for skill authors and installers is an item on the standard's proposed roadmap (i.e. not yet part of the spec as of Oct 2026). — [Anthropic: Donating Agent Skills to the AAIF](https://www.anthropic.com/news/donating-agent-skills-to-the-agentic-ai-foundation)

### Inferences
- The Vercel data is from January 2026 with an unnamed agent/model, so the 56% figure should not be read as Claude Code's current trigger rate; however Anthropic's own docs in late 2026 still describe under-triggering as the most common first eval finding, so the failure mode persists.
- Third-party skills should be treated like dependencies with code-execution rights: pin versions/SHAs, disable marketplace auto-update for unattended agents, review `hooks/hooks.json`, `.mcp.json`, `bin/` and any `!` commands and `allowed-tools` lines, and prefer a small vetted set.
- Because the `Skill` listing is prompt text, a malicious or sloppy skill description alone (without any code) can steer the model; static scanners that look only at scripts miss this class (as the arXiv report summary notes).

### Gaps
- No Claude-specific, independently measured trigger-rate benchmark for late-2026 models (Sonnet 5 / Opus-class / Fable) was found.
- No confirmed public incident report of a malicious skill compromising a Claude Code user via Anthropic's official marketplace was found; the documented malicious payloads are from ClawHub/skills.sh.
- The arXiv papers were not read in full; their quantitative results are not reported here.

---

## 6. What changed during 2026?

### Takeaway
2026 moved skills from an Anthropic feature to a cross-vendor standard with tooling: Claude Code 2.1.0 (January) unified skills and slash commands and added forked execution; skill-creator gained evals (March); `claude plugin eval` shipped (v2.1.269); and on October 22, 2026 Anthropic donated Agent Skills (name, logo, GitHub org, agentskills.io) to the Linux Foundation's Agentic AI Foundation, citing 70+ integrating platforms.

### Cited Findings

**Timeline**
- [Official] Agent Skills launched October 2025; the standard was published as open in December 2025. — [Anthropic: Donating Agent Skills to the AAIF](https://www.anthropic.com/news/donating-agent-skills-to-the-agentic-ai-foundation)
- [Community] Simon Willison (Dec 19, 2025) noted Anthropic had turned skills into an "open standard" and that OpenAI had added Skills to Codex documentation; he predicted the standard might end up in the AAIF. (Older source, dated 2025.) — [Simon Willison, Dec 19 2025](https://simonwillison.net/2025/dec/19/agent-skills)
- [Community] Claude Code 2.1.0 (January 2026) release notes, as mirrored by third parties, list skill hot-reload, forked sub-agent execution via `context: fork`, and the `agent` field. — [VentureBeat on Claude Code 2.1.0](https://venturebeat.com/orchestration/claude-code-2-1-0-arrives-with-smoother-workflows-and-smarter-agents)
- [Vendor] Jan 27, 2026: Vercel's "AGENTS.md outperforms skills" eval post. — [Vercel blog](https://vercel.com/blog/agents-md-outperforms-skills-in-our-agent-evals)
- [Vendor] Feb 5, 2026: Snyk ToxicSkills study. — [Snyk blog](https://snyk.io/blog/toxicskills-malicious-ai-agent-skills-clawhub/)
- [Community] Feb 11, 2026: Simon Willison covered Skills being usable directly in the OpenAI API with the shell tool. — [Simon Willison, Feb 11 2026](https://simonwillison.net/2026/feb/11/skills-in-openai-api)
- [Official] Mar 3, 2026: skill-creator gains evals, benchmark, comparator A/B and description optimization. — [claude.com blog](https://claude.com/blog/improving-skill-creator-test-measure-and-refine-agent-skills)
- [Official] Version-gated features documented during 2026: `/context` Skills row corrected (v2.1.196); `claude plugin validate` on skills directories (v2.1.233+); `/add-dir` immediate nested-skill loading (v2.1.257+); `claude plugin eval` (v2.1.269+); `allowManagedPermissionRulesOnly` ignoring skill `allowed-tools` (v2.1.282+); prefixed names for clashing added-directory skills (v2.1.309+). — [Claude Code skills docs](https://code.claude.com/docs/en/skills); [Test plugins with evals](https://code.claude.com/docs/en/plugin-evals.md)
- [Official] Features present in the November 2026 docs that widen where skills run: skills synced from claude.ai accounts into `~/.claude/skills/synced/` (Cowork, cloud and signed-in terminal sessions); the same plugin format installs on claude.ai and Cowork with a different component set; project skills also load in Claude Tag (Slack) channels; `effort` and `model` per-skill overrides; skill stacking. — [Claude Code skills docs](https://code.claude.com/docs/en/skills); [Plugins overview](https://code.claude.com/docs/en/plugins/overview)
- [Community, unverified] Third-party trackers attribute: skills auto-load and `disallowed-tools` to v2.1.161 (June 2, 2026); a Skills tab to v2.1.186 (mid-June); stacked skills to v2.1.199-202 (early July); `/verify` and `/code-review` no longer auto-running from v2.1.215 (July). The trackers disagree with each other on some versions/dates. — [third-party changelog tracker](https://claude-skills-guide-3lc.pages.dev/claude-code-changelog-what-changed-this-week/); official source to verify: [Claude Code changelog](https://code.claude.com/docs/en/changelog)

**Standardization and adoption**
- [Official] Oct 22, 2026: Anthropic donates the Agent Skills standard to the Agentic AI Foundation (Linux Foundation; co-founded by Anthropic, Block and OpenAI; already home of MCP). Transfer includes name, logo, GitHub organization and the agentskills.io domain. Using or contributing does not require AAIF membership. — [Anthropic: Donating Agent Skills to the AAIF](https://www.anthropic.com/news/donating-agent-skills-to-the-agentic-ai-foundation)
- [Official] Governance: Lead Maintainers David Soria Parra and Mahesh Murag; engineers from Anthropic, Google, OpenAI and others maintain it as individuals. Proposed roadmap: versioned releases, a formal proposal process, and security guidance for authors and installers. — [Anthropic: Donating Agent Skills to the AAIF](https://www.anthropic.com/news/donating-agent-skills-to-the-agentic-ai-foundation)
- [Official] Adoption claim: "more than 70 agent platforms" have integrated Agent Skills since December 2025, naming ChatGPT, Cursor, GitHub Copilot and VS Code; developers also wrote loaders for Codex and OpenCode. — [Anthropic: Donating Agent Skills to the AAIF](https://www.anthropic.com/news/donating-agent-skills-to-the-agentic-ai-foundation)
- [Community] Simon Willison's same-day link post confirms the announcement and quotes Anthropic: "committed to keeping Agent Skills open, community-driven, and vendor-neutral". He raised no concerns. — [Simon Willison, Oct 22 2026](https://simonwillison.net/2026/Oct/22/donating-agent-skills/)
- [Repo] Cross-harness reality check: superpowers ships the same skills to 16 harnesses including Codex CLI, Cursor, Gemini CLI, GitHub Copilot CLI and OpenCode, each with its own install path. — [obra/superpowers](https://github.com/obra/superpowers)
- [Official] Anthropic's forward-looking statement (March 2026): the line between "skill" and "specification" may blur; a natural-language description of the desired outcome may eventually suffice, and capability-uplift skills may become unnecessary as models improve. (Speculative, labelled as such by the source.) — [claude.com blog](https://claude.com/blog/improving-skill-creator-test-measure-and-refine-agent-skills)

### Inferences
- The portable core is still only the six-field frontmatter plus the directory convention; the 2026 donation changes ownership and process (versioning, proposals) rather than the format itself, and most of the autonomy-relevant machinery (`context: fork`, `hooks`, `paths`, invocation control, eval tooling) remains Claude Code-specific.
- The centre of gravity in 2026 shifted from "write skills" to "measure skills": first-party A/B and ablation tooling plus per-skill usage/cost reporting (`/skill-doctor`) make pruning and regression-testing skills a normal maintenance activity.
- The absence of security guidance in the spec, combined with registry-scale malicious content found in February 2026, makes security the most visible unfinished part of the standard as of November 2026.

### Gaps
- The agentskills.io client showcase page renders dynamically and returned no client names; the "70+" figure and the four named platforms come only from Anthropic's announcement. Per-client depth of support (e.g. which honour `allowed-tools`) was not established.
- The official Claude Code changelog was not read directly, so exact dates for 2026 version-gated skill features are unconfirmed; third-party trackers conflict.
- No 2026 conference-talk source was reviewed.
- Whether a versioned spec release has shipped under AAIF since Oct 22, 2026 is unknown.

---

## Paid or inaccessible resources

No resource I tried to open in this research returned a paywall or login wall. The entries below are the ones that were paywall-marked in search results, or that I fetched without getting usable content. Resources I simply did not open (for example the full arXiv papers and the official changelog page) are listed under Gaps in the sections above, not here, because nothing blocked them.

### Paywalled (seen in search results, not opened)

- **Title:** "Why Writing Skills for Your AI Assistants Is Often a Mistake"
  - **Author/publisher:** Level Up Coding (levelup.gitconnected.com, a Medium publication); author not shown in the search result
  - **URL:** https://levelup.gitconnected.com/why-writing-skills-for-your-ai-assistants-is-often-a-mistake-f8ece70d5f2e
  - **Access model:** Labelled "Member-only story" in the search result (Medium membership); no price shown
  - **Reportedly covers:** A critique of putting guidance into skills, surfaced by a search on Vercel's "AGENTS.md outperforms skills" evals; content beyond the title was not seen
  - **Why it looked worth investigating:** A practitioner counter-argument relevant to question 5 (failure modes) and question 4 (skills vs always-on context files). Not fetched, so nothing from it is used in these notes.

### Fetch returned no usable content (not paywalled)

- **Title:** Agent Skills "Client Showcase"
  - **Author/publisher:** agentskills.io (Agent Skills project; Agentic AI Foundation since Oct 22, 2026)
  - **URL:** https://agentskills.io/clients
  - **Access model:** Free, public; failure type: client list is rendered dynamically, so the fetch returned only the page header and "Shuffle / Alphabetical" controls with no client names
  - **Reportedly covers:** The list of agent products that support the Agent Skills format
  - **Why it looked worth investigating:** It is the primary source for which tools have adopted the standard; without it, the adoption list in question 6 rests only on Anthropic's announcement ("more than 70 agent platforms", four named). Worth opening in a real browser.

### Partially retrieved (not paywalled)

- **Title:** "Extend Claude with skills" (Claude Code skills documentation)
  - **Author/publisher:** Anthropic
  - **URL:** https://code.claude.com/docs/en/skills
  - **Access model:** Free, public; the page (~120k characters) exceeded one fetch and was read in two passes, the first of which was a model-generated extraction rather than raw text
  - **Reportedly covers:** Full skills reference
  - **Why it matters:** Sections between the frontmatter reference and the skill-creator section (including `/skill-doctor` "Find unused skills" and the hooks-in-skills detail) were summarized, not read verbatim; exact wording there should be re-checked before quoting.
