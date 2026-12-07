# Workflow systems for coding agents: spec-driven toolkits, task decomposition, parallel orchestration (state as of 2026-11-15)

Method note: every repo page was fetched with WebFetch on 2026-11-15; WebFetch summarises pages with a small model, so exact wording of templates is paraphrased and some fields were reported as "not on page". Star counts are as shown on the fetched GitHub page that day. Items marked [secondary] come from search-result summaries and were not opened. Overlap with the earlier survey (Claude Code primitives, subagent frontmatter, `isolation: worktree`, `/batch`, agent teams being interactive-only) is deliberately not repeated; see research_notes/Claude autonomous development state of art/multi_agent_orchestration.md.

## 1. Spec-driven toolkits: artifacts, templates, validation, brownfield, traction

### Takeaway
Every leading toolkit converges on the same chain: constitution/steering (standing rules) -> spec (what/why, testable) -> plan/design (how) -> tasks (ordered, with parallel/dependency info) -> implement -> archive/verify. The distinguishing mechanisms are the cross-artifact checks (spec-kit analyze, clarify), delta specs for brownfield (OpenSpec), and EARS requirements (Kiro). Practitioner and empirical evidence says the process is expensive (2-3x tokens, ~2x time in one team) and the measured quality gain is small (+0.15 on a 5-point judged scale), so it should be sized to the task.

### Cited Findings

**GitHub spec-kit**
- ~149.9k stars; commands now listed as `/speckit-constitution`, `/speckit-specify`, `/speckit-plan`, `/speckit-tasks`, `/speckit-implement`, `/speckit-converge`; clarify, checklists and analyze are covered in a walkthrough; an "existing projects" guide exists. — [github.com/github/spec-kit](https://github.com/github/spec-kit)
- spec.md template: header (feature, branch, date, status Draft); mandatory "User Scenarios & Testing" = prioritized stories P1,P2,P3, each with "Why this priority", an "Independent Test", and Given/When/Then scenarios; Edge Cases; mandatory Requirements (FR-001..., Key Entities); mandatory Success Criteria (SC-001..., measurable, technology-agnostic); Assumptions. Unresolved items are inline `[NEEDS CLARIFICATION: ...]`. Each story must be independently testable so that one story alone is an MVP. — [spec-template.md](https://raw.githubusercontent.com/github/spec-kit/main/templates/spec-template.md)
- tasks.md template: line format `- [ ] T001 [P?] [US1] Description with exact file path`. `[P]` = different files, no dependencies. Phases: 1 Setup; 2 Foundational (blocks all stories, ends with a checkpoint); 3+ one phase per user story in priority order (goal + independent test, tests first and expected to fail, then models -> services -> endpoints -> validation, checkpoint); final Polish. Stories depend on Foundational, not on each other. Strategies: MVP-first, incremental, parallel-team. Rules: avoid same-file conflicts and cross-story dependencies, commit per task, stop at checkpoints. — [tasks-template.md](https://raw.githubusercontent.com/github/spec-kit/main/templates/tasks-template.md)
- clarify: runs before plan; max 5 questions per session, asked one at a time; scans a fixed taxonomy (functional scope, domain/data model, UX flows and error/empty states, non-functional, integrations, edge cases, constraints, terminology, completion signals, placeholders/vague adjectives) marking each Clear/Partial/Missing; ranks by impact x uncertainty; each question carries "why it matters" and a recommended option (multiple choice 2-5 options or <=5-word answer); answers are written back into a `## Clarifications / ### Session YYYY-MM-DD` section AND into the relevant spec section, replacing contradicted text; a checklist is re-evaluated afterwards. — [clarify.md](https://raw.githubusercontent.com/github/spec-kit/main/templates/commands/clarify.md)
- analyze: strictly read-only, runs after tasks.md exists; six detection passes (duplication, ambiguity, underspecification, constitution alignment, coverage gaps requirement<->task, inconsistency/terminology drift); severities CRITICAL/HIGH/MEDIUM/LOW (a MUST violation of the constitution is automatically CRITICAL); max 50 findings; output has a findings table, a requirement->task coverage table, metrics (coverage %, counts), and next actions ("resolve CRITICAL before implementing"); deterministic IDs on rerun; remediation only on user approval; extension hooks via `.specify/extensions.yml`. — [analyze.md](https://raw.githubusercontent.com/github/spec-kit/main/templates/commands/analyze.md)
- Criticism from hands-on use: for a 3-5 point feature the workflow felt like overkill; it produced "a LOT of markdown files" that were repetitive and overlapped existing code; the agent duplicated existing classes the plan research had flagged; over-applied a constitution article; checklists give no guarantee of being respected. Kiro turned a small bug into 4 user stories with 16 acceptance criteria ("sledgehammer to crack a nut"). — [Böckeler, martinfowler.com](https://www.martinfowler.com/articles/exploring-gen-ai/sdd-3-tools.html)

**Kiro (AWS)**
- Specs produce `requirements.md` (user stories + acceptance criteria), `design.md` (architecture, sequence diagrams, data flow, error handling, testing strategy), `tasks.md`; bugfix specs produce `bugfix.md` recording current, expected and unchanged behaviour (the "unchanged" section is a regression guard). When running all tasks Kiro groups independent tasks into dependency-based waves that run concurrently. A Review button allows inline comments per document; "Quick Spec" skips gates. — [kiro.dev/docs/specs](https://kiro.dev/docs/specs/)
- EARS form: "WHEN [condition/event] THE SYSTEM SHALL [expected behavior]"; Requirements-First (Req -> Design -> Tasks) or Design-First order; an "Analyze Requirements" step exists. — [kiro.dev feature specs](https://kiro.dev/docs/specs/feature-specs/)
- Steering: `.kiro/steering/` (workspace) or `~/.kiro/steering/`; foundation files product.md, tech.md, structure.md; inclusion modes always / fileMatch / manual / auto (only CLI V3 supports all four); IDE has a "Generate Steering Docs" action. — [kiro.dev steering](https://kiro.dev/docs/steering/)

**OpenSpec (Fission-AI)**
- ~74.9k stars. Flow: optional explore -> propose (creates `proposal.md`, `specs/`, `design.md`, `tasks.md`) -> apply -> archive. "Built for brownfield not just greenfield." Expanded profile adds new/continue/ff (fast-forward)/verify/bulk-archive/onboard. — [github.com/Fission-AI/OpenSpec](https://github.com/Fission-AI/OpenSpec)
- Delta specs per change in `openspec/changes/<name>/specs/<domain>/spec.md` with ADDED / MODIFIED (full updated requirement, note the previous value) / REMOVED sections, requirements as WHEN/THEN scenarios; on archive ADDED are appended, MODIFIED replace, REMOVED delete in `openspec/specs/` (the source-of-truth current-behaviour spec), then the change folder moves to `changes/archive/<date>-...`. — [OpenSpec concepts.md](https://github.com/Fission-AI/OpenSpec/blob/main/docs/concepts.md)

**BMAD-METHOD**
- ~55.4k stars; v6.12 stable (bug fixes only), v7 in preview alpha with an ETA of mid-November 2026. Delivery loop "Clarify, Plan, Build and verify, Learn and adjust"; "right-sized process" (small changes go straight to implementation); has a guide for existing codebases and a `bmad-project-context` step; a Product Owner persona agent is named. The fetched pages did not confirm the older "Quick Flow / BMad Method / Enterprise" track names, PRD/epic/story-file artifacts, or an implementation-readiness gate (these exist in earlier versions from memory but were NOT verified here). — [github.com/bmad-code-org/BMAD-METHOD](https://github.com/bmad-code-org/BMAD-METHOD), [docs.bmad-method.org](https://docs.bmad-method.org/)

**Task Master (eyaltoledano)** ~28.4k stars; tasks with dependencies, `next` command, `expand_task`/`expand_all`, `analyze_project_complexity` + `complexity_report`, tags/workstreams, MCP tool sets (all = 36 tools ~21k tokens; standard 15; core 7); no release info on page. — [github.com/eyaltoledano/claude-task-master](https://github.com/eyaltoledano/claude-task-master)

**GSD ("get shit done")**: the original repo (~64.1k stars) is archived and read-only; development moved to GSD Core (~11.6k stars, 6,603 commits on `next`): `/gsd-new-project` (greenfield) and `/gsd-onboard` (existing codebase); STATE.md and CONTEXT.md survive sessions; plans execute in parallel waves; research/plan/execute run in fresh-context subagents ("clean 200k-token context"); Verify step diagnoses problems and generates fix plans before a phase is marked done. — [archived repo](https://github.com/gsd-build/get-shit-done), [open-gsd/gsd-core](https://github.com/open-gsd/gsd-core)

**Tessl and Agent OS**: Tessl's registry launched in beta Sept 2025 and by 2026 is repositioned as an agent-skills package registry (3,000+ skills by June 2026); its spec-as-source framework remains closed beta; Agent OS was reworked in Jan 2026 into a standards-injection layer. [secondary] — [codemyspec Tessl review](https://codemyspec.com/blog/tessl-review), [Agent OS review](https://codemyspec.com/blog/agent-os-review) (not opened; from search summary). Böckeler found Tessl's generated code non-deterministic from the same spec. — [martinfowler.com](https://www.martinfowler.com/articles/exploring-gen-ai/sdd-3-tools.html)

**Taxonomy**: spec-first / spec-anchored / spec-as-source (Böckeler) [secondary summary of the same article]. — [search result](https://www.martinfowler.com/articles/exploring-gen-ai/sdd-3-tools.html)

**Empirical evidence**
- Interviews (21), Reddit (154 records) and 266 repos: OpenSpec and Spec Kit = 85% of tool adoptions; most users report fewer reruns and longer unsupervised tasks but could not separate this from model improvement ("We couldn't prove it improved the code"); one team measured 2-3x tokens and ~2x time; failure modes: implementation drift, spec decay ("spec rot"), verification debt, specs larger than code; 77.6% of judged public specs contain implementation detail despite tool guidance; 81.5% of spec files have a single commit (i.e. mostly not maintained). Authors argue much of the benefit comes from stating goals before delegating. — [arXiv 2608.25202](https://arxiv.org/html/2608.25202) (read first 100k of 186k characters only)
- Controlled runs of a spec-kit-style multi-agent pipeline: 128 runs, 32 features, 5 repos, LLM-judged 1-5 score: Baseline 3.46, Full spec/plan/tasks 3.51, Full + discovery and validation hooks 3.66 (p<0.05 vs Full); validation hooks contributed more than discovery; human preference mostly ties (33 of 60 votes); test compatibility 99.7-100%; the hooks cost +13 min on a 24 min run. — [arXiv 2604.05278](https://arxiv.org/html/2604.05278v1)
- A gated workflow for Claude Code (approval per stage, reviewer subagent with stage-specific defect list, executor restricted to declared files, file-inventory check per block): 9 features, 288 of 581 tasks done; undeclared changes flagged in 11 of 247 block checks; "the weak point was the orchestrator". — [arXiv 2611.05094](https://arxiv.org/abs/2611.05094)

### Inferences
- The two cheapest-to-copy mechanisms with the best evidence are (a) a clarify pass with a fixed ambiguity taxonomy and capped question count, and (b) a read-only cross-artifact consistency/coverage check (every requirement maps to a task, every task to a requirement); the arXiv ablation points at post-phase validation, not extra artifacts, as the source of the gain.
- A single 8-issue cap with one PRD review is closer to "spec-first, light" than to spec-kit; adding more artifacts without sizing rules would reproduce the overhead complaints.
- Brownfield support in all toolkits is thin: OpenSpec's delta-spec model is the only mechanism that is structurally brownfield; spec-kit and Kiro only have onboarding guides.

### Gaps
- BMAD v6 track names, artifact templates and readiness check: pages fetched did not show them; not verified.
- Spec-kit `converge` command purpose, release versions and dates for all repos: not shown on fetched pages.
- Kiro hooks page, Kiro tasks.md exact format: not opened.
- Paper 2608.25202 second half (characters 100k-186k) not read.

## 2. Superpowers workflow (obra/superpowers)

### Takeaway
Superpowers' plan is not a ticket: it is a self-contained, test-first, no-placeholder document with interface contracts and a global-constraints block, and each task gets a fresh implementer plus two review gates. The part a simple issue file lacks is: verbatim spec constraints, "Review Focus" failure modes, exact files/interfaces/commands, a ledger, and reviewer verdicts that must both pass.

### Cited Findings
- ~317.9k stars. Seven stages: brainstorming (design; chat agreement for small, written doc for projects) -> using-git-worktrees (new branch, project setup, clean test baseline) -> writing-plans (2-5 minute tasks, exact file paths, complete code, verification steps) -> subagent-driven-development or executing-plans -> test-driven-development -> requesting-code-review (severity-ranked; Critical blocks) -> finishing-a-development-branch (verify tests, offer merge/PR/keep/discard, clean worktree). — [github.com/obra/superpowers](https://github.com/obra/superpowers)
- writing-plans: header = goal, 2-3 sentence architecture, tech stack, link to spec, **Global Constraints** (project-wide spec requirements copied verbatim, one per line) and **Review Focus** (five input classes/failure modes the spec implies but no task tests, each needing a test in its owning task). Per task: Files (create/modify with line ranges/test), **Interfaces** (what it consumes from earlier tasks and produces for later ones, with exact signatures), checkbox steps (write failing test, run to see failure, implement, run to see pass, commit). Placeholders ("TBD", "handle edge cases") are defects. Task = "smallest unit with its own test cycle that a reviewer could reasonably reject on its own". Mandatory self-review: spec coverage, step scan, type consistency across tasks, Review Focus tests, proportion (plan not several times longer than spec). Then the human reviews the plan; offers subagent-driven (thorough, costly) vs inline (cheaper), recommending one based on dependencies, task count and cost of a shipped mistake. — [writing-plans SKILL.md](https://raw.githubusercontent.com/obra/superpowers/main/skills/writing-plans/SKILL.md)
- subagent-driven-development: fresh implementer per task; statuses DONE / DONE_WITH_CONCERNS / NEEDS_CONTEXT / BLOCKED; controller answers questions before implementation; per-task reviewer returns two verdicts (spec compliance vs brief and global constraints; code quality), the implementer's self-review never replaces the gate; reviewers get a diff file from the recorded base commit; fix loop with round cap, controller rules on leftovers and records each ruling, findings never silently dropped; a per-plan **ledger** because conversation memory does not survive compaction (controllers without one re-dispatched finished tasks); pre-flight conflict scan; never work on main without consent; **implementation subagents are never run in parallel** (conflicts); implementers never spawn subagents; cheapest adequate model per role, architecture work and final whole-branch review on the strongest model, always set model explicitly; controller does not pause between tasks and stops only for irreversible/destructive/security/external-side-effect or broken plan. — [subagent-driven-development SKILL.md](https://raw.githubusercontent.com/obra/superpowers/main/skills/subagent-driven-development/SKILL.md) (reference files for fix loop and final review were not included in the fetch)

### Inferences
- Superpowers is itself strictly sequential for implementation, so it does not supply a parallel model; the factory's sequential loop is consistent with it. Its extra rigour is in task content and gating, which the factory can adopt without architectural change.
- "Global Constraints copied verbatim" and "Interfaces" blocks are the specific guard against drift between issue N and N+1 in a sequential loop with fresh sessions.

### Gaps
- Superpowers adoption beyond stars (active users, measured outcomes): no source found. Star count of 317.9k seems very high; taken as displayed.

## 3. Compound engineering (EveryInc)

### Takeaway
The loop is plan -> work -> review -> compound; the new step is writing each solved problem into `docs/solutions/` (YAML-frontmatter markdown) and promoting stable patterns to CLAUDE.md so that brainstorm/plan read them next time. Evidence is first-party and anecdotal.

### Cited Findings
- Plugin ~26.1k stars; commands `/ce-brainstorm` (Q&A producing requirements-only plan), `/ce-plan`, `/ce-work`, `/ce-code-review` (report-only, multi-agent), `/ce-compound`, plus `/ce-simplify-code`; learnings go to `docs/solutions/` (configurable `docs_root`); brainstorm/plan read them as grounding; in the demo a learning from one run was found 18 days later in unrelated work. — [github.com/EveryInc/compound-engineering-plugin](https://github.com/EveryInc/compound-engineering-plugin)
- Guide: 80% of time on plan + review, 20% on work + compound; `/review` runs 14 specialists in parallel (security-sentinel, performance-oracle, architecture-strategist, pattern-recognition-specialist, data-integrity-guardian, data-migration-expert, code-simplicity-reviewer, language reviewers, deployment-verification-agent, agent-native-reviewer, etc.); findings ranked P1/P2/P3; compound entries are categorized markdown with YAML frontmatter (metadata, tags, category); reusable patterns go to CLAUDE.md; claims "~95% garbage rate first attempt, ~50% second" and "an hour building a review agent saves ~10 hours/year" (self-reported). — [every.to guide](https://every.to/guides/compound-engineering)
- Independent evidence that context files alone do not help: LLM-generated AGENTS.md-style files lowered success by 0.5-2%, human-written gave ~4%, cost +20%+; they help for non-standard practices and when docs are otherwise absent. — [arXiv 2602.11988 via search summary](https://arxiv.org/abs/2602.11988) [secondary]

### Inferences
- A compound step is cheap to add to a pipeline (one more headless session after ship writing a dated, tagged solution note) but should record non-obvious, task-derived facts, not repository overviews, given the AGENTS.md study.

### Gaps
- Exact docs/solutions frontmatter field names and the plugin's current agent roster (the 14-agent list is from the guide, the plugin page says reviewer behavior is inside skills): not verified.

## 4. PRD -> vertical-slice tickets -> AFK loop (Pocock and Ralph)

### Takeaway
The mattpocock skills now implement: grill (resolve every branch of the design) -> spec -> to-tickets (tracer-bullet vertical slices with explicit blocking edges, quizzed with the human) -> implement-spec (task graph, worktree per ticket, merger subagent, integration branch). HITL/AFK is a run mode of the Ralph loop in the AIHero material, not a ticket label on the fetched pages.

### Cited Findings
- Repo ~324.8k stars; skills include grill-me/grilling, tdd (vertical slices), to-tickets, to-spec, triage state machine, implement, implement-spec. HITL/AFK and "ralph" words are not on the repo page. — [github.com/mattpocock/skills](https://github.com/mattpocock/skills)
- to-tickets: each slice cuts through every layer, is independently verifiable and fits one context window; each declares blocking edges; the human is quizzed on granularity/edges/merges/splits until approved; published in dependency order as local files `.scratch/<slug>/issues/01...` or tracker issues with native blocking links and a `ready-for-agent` label; wide refactors are the exception: expand-contract in batches, sharing an integration branch if batches cannot stay green alone; avoid file paths/code snippets in tickets (stale); never modify the parent issue. — [to-tickets SKILL.md](https://raw.githubusercontent.com/mattpocock/skills/main/skills/engineering/to-tickets/SKILL.md)
- implement-spec: reads the ticket graph, computes the "frontier" of ready tickets; creates an integration branch (optionally a draft PR after first merge); one fresh implementer per ticket in its own worktree+branch, which resets onto the integration branch if needed, builds with tdd, merges integration tip into its branch before reporting; implementers run in background; a **merger subagent** merges each finished branch into the integration branch; after each merge re-compute the frontier and start newly unblocked tickets; at the end run code-review on the integration branch, one fresh implementer fixes all findings, mark PR ready, clean worktrees. — [implement-spec SKILL.md](https://raw.githubusercontent.com/mattpocock/skills/main/skills/engineering/implement-spec/SKILL.md)
- Ralph/AFK tips: PRD items are JSON with category, description, verification steps and `passes`; agent chooses next task by its own priority; "bias small" for AFK because of context rot; HITL one iteration at a time (`ralph-once.sh`) to refine prompts and issue text, then AFK capped loop (5-10 iterations small, 30-50 large); progress.txt appended each iteration and deleted after the sprint; strongest feedback loop is blocking commits unless types/tests/lint pass ("Ralph can't declare victory if the tests are red"); sandbox AFK runs. — [aihero.dev tips](https://www.aihero.dev/tips-for-ai-coding-with-ralph-wiggum)

### Inferences
- The factory's "issue file with status, cap of 8" lacks: explicit blocking edges, a human/agent label, a vertical-slice rule and a granularity quiz step. Its sequential loop already corresponds to AFK mode; what is missing is the explicit HITL calibration (first run of a project stepwise).

### Gaps
- Whether HITL/AFK are formal issue labels in the current skills: not found; only the run-mode usage was sourced. Pocock's course pages were not opened.

## 5. Agent task trackers and what a dependency-aware queue enables

### Takeaway
Beads, Task Master and implement-spec all reduce to a DAG plus a "ready" query; the DAG gives you (a) correct ordering, (b) safe parallel frontier, (c) a place to file discovered work without losing it, (d) resumption after context loss.

### Cited Findings
- Beads: ~28.7k stars; `bd dep add`, `bd ready` (tasks with no open blockers; closing releases dependents); atomic `bd update --claim`/`bd ready --claim`; hash IDs (`bd-a1b2`, hierarchical `bd-a3f8.1.1`) to prevent merge collisions across agents/branches; Dolt storage (embedded default, server mode for concurrent writers), JSONL only an export; `bd init` writes AGENTS.md, `bd prime` emits workflow context, `bd remember` stores facts; JSON output. — [github.com/steveyegge/beads](https://github.com/steveyegge/beads)
- Four dependency types: blocks, related, parent-child, discovered-from (new work found during an issue; only `blocks` affects the ready queue); agents auto-file issues for discovered work; one third-party page marks the project alpha with a caveat about multiple workstreams. [secondary] — [search result list incl. pkg.go.dev](https://pkg.go.dev/github.com/steveyegge/beads@v0.24.3) (not opened)
- Task Master: `next` task, `expand` into subtasks, complexity analysis; see section 1. — [repo](https://github.com/eyaltoledano/claude-task-master)
- GitHub/Linear as queue: to-tickets uses native blocking links and a label for agent-ready; see section 4.

### Inferences
- For a file-based factory, a front-matter `blocked_by:` list plus a `discovered_from:` field and a "ready = all blockers done" selector is the minimal subset; a database is unnecessary at 8 issues.

### Gaps
- Linear-driven agent products (first-party docs) were not researched; no measured benefit of dependency-aware queues versus linear lists found.

## 6. Parallel execution, merge handling, cost

### Takeaway
Worktrees only isolate bytes during generation; conflicts and cost move to merge time. Working patterns: disjoint write-sets declared up front, a single integrator/merger, integration branch, frontier-based scheduling, and starting at 2 agents. Reported speedups are anecdotal; cost scales roughly linearly or worse. Parallelism fails on tasks that share a decision or hotspot.

### Cited Findings
- Anthropic C-compiler stress test: 16 agents, lock-file claiming in `current_tasks/` via git, agents pull/merge/push themselves ("merge conflicts are frequent, but Claude is smart enough to figure that out"); ~2,000 sessions over two weeks, ~2B input and 140M output tokens, just under $20,000; parallelism worked with many distinct failing tests, collapsed on the single Linux-kernel task (all 16 agents hit the same bug and overwrote each other) until a known-good-compiler oracle partitioned the work. — [anthropic.com/engineering/building-c-compiler](https://www.anthropic.com/engineering/building-c-compiler)
- Gas Town: ~18.8k stars; roles Mayor, Polecats (worker, persistent identity, ephemeral session), Witness (per-rig stuck-agent monitor), Refinery (per-rig merge queue, Bors-style batching with bisection, polecats never push to main), Deacon, Crew, Dogs; convoys bundle beads; hooks are worktree-based persistence; molecules = TOML workflow templates; claims 20-30 agents scale, 4-10 without coordination is chaos; scheduler caps polecat concurrency for rate limits. — [github.com/steveyegge/gastown](https://github.com/steveyegge/gastown)
- Critiques [secondary, blogs/forums, unverified]: ~$100 per 60-minute run; $2-5k/month; merge queue grew to 166 items when main stopped being gated; "a merge queue keeps main buildable, it does not keep main good"; Simon Willison post (4 Aug 2026) says Gas Town "effectively burned down" after a model-behaviour problem. — [search results](https://simonwillison.net/2026/Aug/4/steve-yegge/) (post not opened), [vanja.io](https://vanja.io/yegge-agent-city-four-claims/) (not opened)
- AgenticFlict dataset: 142K+ agent PRs from 59K+ repos; 107K+ simulated; 27.67% had merge conflicts, 336K+ conflict regions; no human baseline on the abstract page. — [arXiv 2604.03551](https://arxiv.org/abs/2604.03551)
- Claim Plane: each worker declares a ChangeIntent (base commit, typed resources, dependencies, committed/contingent ops) before writing; control plane admits compatible intents and serializes overlapping ones; leases/fencing tokens; evidence is a six-pair feasibility check only, no cost figures. — [arXiv 2607.21909](https://arxiv.org/abs/2607.21909)
- Small experiment: disjoint fan-out of 2 agents gave 1.97x tokens (103,570 vs 52,692; $0.0865 vs $0.048) with no wall-clock gain on a trivial task; same-line edits conflicted; semantic conflicts (field format changed in one file, assumed in another) merge with no markers; advice: write-set per agent before the round, start with two agents and scale after consecutive zero-conflict zero-rework rounds, one integrator, abort on out-of-write-set edits, freeze shared interfaces first, tasks depending on a shared decision should not be parallel. — [devdojo.academy](https://devdojo.academy/en/blog/parallel-coding-agents-what-breaks-at-merge)
- Tool landscape: vibe-kanban (~28.7k stars) README says "Vibe Kanban is sunsetting"; workspaces with branch/terminal/dev server, PRs merged on GitHub. — [github.com/BloopAI/vibe-kanban](https://github.com/BloopAI/vibe-kanban). Claude Squad ~8.8k stars, tmux + worktrees, no merge mechanics described. — [github.com/smtg-ai/claude-squad](https://github.com/smtg-ai/claude-squad). Conductor (Mac app, parallel worktrees, spec-based review), Cursor cloud agents (isolated VMs), Jules (plan approval then async PR): [secondary] — [search result list](https://www.morphllm.com/conductor-ai-coding); review time reported up ~91% on high-AI-usage teams (Faros figure, via secondary post); beyond 3-5 agents merge complexity dominates. — [search results incl. conductor.build/compare](https://conductor.build/compare) (not opened)
- Kiro runs independent tasks in dependency waves; GSD runs plans in waves; Superpowers forbids parallel implementers; Pocock's implement-spec runs worktree-per-ticket with a merger agent. — sources in sections 1, 2, 4.

### Inferences
- Safe parallelism for a file-based factory requires three things it lacks: a dependency field, per-issue declared file scope (to compute disjoint frontier batches), and one merge step on an integration branch followed by the full test suite. The expected benefit shows when the issue list has several independent vertical slices; with the 8-issue cap and typical linear dependencies (scaffold first, then features) it would give limited speedup but about 2x token cost per the one measured experiment.
- Parallelism is not worth it when issues touch shared files (routing, schema, package manifest), share an undecided interface, or when the review/verify gate rather than generation dominates wall-clock.

### Gaps
- No rigorous measurement of wall-clock speedup versus cost for realistic multi-issue features; only anecdotes (e.g. "5x with five agents" from a search summary, [mindstudio](https://www.mindstudio.ai/blog/parallel-agentic-development-git-worktrees), not opened).
- Codex cloud and Cursor background agent official docs were not opened. Stacked-PR practices for agents: nothing found.

## 7. Brownfield onboarding

### Takeaway
Tools offer onboarding commands (GSD `/gsd-onboard`, BMAD project-context, OpenSpec onboard and delta specs, Kiro steering generation) but evidence for their effect is thin, and the only controlled study found says generated context files do not improve and can slightly harm success.

### Cited Findings
- GSD Core `/gsd-onboard`; BMAD existing-codebase guide and `bmad-project-context`; OpenSpec brownfield-first with delta specs against `openspec/specs/`; Kiro "Generate Steering Docs" (product/tech/structure). — sources in section 1.
- AGENTS.md study: LLM-generated context files -0.5 to -2% success, developer-written +~4%, +20% cost; they duplicate existing docs; useful for non-standard conventions. — [arXiv 2602.11988](https://arxiv.org/abs/2602.11988) [via search summary]
- Böckeler: introducing two of the three tools into an existing codebase needed more work, hindering evaluation; spec-kit research flagged existing classes yet the agent duplicated them. — [martinfowler.com](https://www.martinfowler.com/articles/exploring-gen-ai/sdd-3-tools.html)
- Only 82% of public specs describe new features; brownfield was not studied separately. — [arXiv 2608.25202](https://arxiv.org/html/2608.25202)

### Inferences
- A minimal brownfield mode is: (1) detect build/test/lint commands and record only non-obvious conventions, (2) run the existing test suite for a baseline, (3) write characterization tests around the area to change, (4) express the request as a delta against current behaviour (OpenSpec style), (5) add a "reuse existing code" check in plan review.

### Gaps
- Characterization-test practices for agents, codebase maps (repo maps/indexing) and their measured effects: no source found in this session. Spec-kit "existing projects" guide not opened.

## 8. Human checkpoints and their AFK replacements

### Takeaway
Best practice puts the human at spec and plan approval and PR review; unattended variants replace approvals with automated review gates, caps and test-blocked commits.

### Cited Findings
- Spec-kit: clarify questions to the human, analyze remediation only on approval. Kiro: per-document review with comments between phases; Quick Spec skips gates. Superpowers: human approves design and reviews plan; execution then runs without pausing except for irreversible actions. to-tickets: human quizzed on granularity before publishing. Gated workflow paper: approval per stage plus reviewer subagent. Ralph: HITL to calibrate, AFK capped, commits blocked on red checks. Jules: plan approval then async PR. Sources: sections 1, 2, 4, 6 and [arXiv 2611.05094](https://arxiv.org/abs/2611.05094).
- Practitioners report reviewing specs only partially or delegating review to models; large agent changesets go unread. — [arXiv 2608.25202](https://arxiv.org/html/2608.25202)

### Inferences
- With no human step, the factory should compensate with: a second-model review of spec AND of plan/issues (not only PRD), the analyze-style coverage check as a hard gate, iteration/cost caps, and a final whole-branch review; optionally a single configurable "approve PRD" pause.

### Gaps
- No data on how often human approvals actually caught defects (the gated-workflow abstract does not report it).

## 9. Requirements-quality techniques and evidence

### Takeaway
Techniques are well specified in tooling (clarify taxonomy, EARS, Given/When/Then, independent-test per story, measurable success criteria, NEEDS CLARIFICATION markers, analyze ambiguity pass); direct evidence that they reduce rework is weak and mostly self-reported.

### Cited Findings
- Techniques: clarify taxonomy and 5-question cap ([clarify.md](https://raw.githubusercontent.com/github/spec-kit/main/templates/commands/clarify.md)); analyze ambiguity pass flagging "fast/secure" with no metric and unresolved TODO/??? ([analyze.md](https://raw.githubusercontent.com/github/spec-kit/main/templates/commands/analyze.md)); EARS ([Kiro](https://kiro.dev/docs/specs/feature-specs/)); Given/When/Then and measurable technology-agnostic success criteria ([spec-template.md](https://raw.githubusercontent.com/github/spec-kit/main/templates/spec-template.md)); grill/quiz steps ([mattpocock/skills](https://github.com/mattpocock/skills)); Superpowers "Review Focus" failure-mode tests ([SKILL.md](https://raw.githubusercontent.com/obra/superpowers/main/skills/writing-plans/SKILL.md)).
- Evidence: practitioners value agents that ask clarifying questions; benefits mostly reported not measured ([arXiv 2608.25202](https://arxiv.org/html/2608.25202)); validation hooks gave +0.15 judged quality ([arXiv 2604.05278](https://arxiv.org/html/2604.05278v1)); Böckeler: unclear where functional spec ends and technical detail begins, EARS output verbose ([martinfowler.com](https://www.martinfowler.com/articles/exploring-gen-ai/sdd-3-tools.html)).

### Inferences
- In an unattended pipeline the clarify pass should become an "assumptions" pass: the agent answers its own questions with a recommended default and logs each as an explicit assumption in the PRD, reviewed by the other model (spec-kit already pairs each question with a recommended answer).

### Gaps
- No controlled study isolating clarifying questions, EARS or Given/When/Then and measuring downstream rework.

## Practices a sequential, greenfield-only pipeline lacks (summary list for the gap analysis)
1. Clarify pass with capped taxonomy-driven questions and recorded assumptions (spec-kit).
2. Read-only analyze gate: requirement<->task coverage table, ambiguity/duplication/terminology passes, constitution (standing rules) alignment (spec-kit).
3. Issue sizing: vertical slice / tracer bullet, independently testable, fits one context window; explicit blocking edges; ready-frontier selection (Pocock, Beads, spec-kit foundational-then-stories).
4. Plan-level content beyond a status: global constraints verbatim, interfaces between tasks, Review Focus failure modes, exact files and verification commands, no-placeholder rule, plan self-review incl. proportion check (Superpowers).
5. Two-verdict per-task review (spec compliance, then quality), fix-loop round cap, ledger of rulings and progress (Superpowers).
6. Declared file scope per task and an inventory check for undeclared changes (gated workflow paper; devdojo write-sets).
7. Parallel frontier with worktree per issue, integration branch, single merger step and re-test, start at 2 agents (implement-spec; devdojo).
8. Discovered-work capture (`discovered-from`) so mid-run findings become issues rather than being lost (Beads).
9. Compound step writing tagged solution notes and promoting stable rules (Every).
10. Delta-spec/change-proposal mode and baseline-test/characterization step for existing repos (OpenSpec, GSD onboard).
11. HITL calibration run before AFK, hard iteration caps and test-blocked commits (AIHero).
12. Process sizing: skip heavy artifacts for small tasks (Böckeler; arXiv 2604.05278 latency).

## Sources that could not be opened or were only seen as search snippets
- Not opened (snippet only): mindstudio, developertoolkit.ai, morphllm, conductor.build/compare, simonwillison.net/2026/Aug/4/steve-yegge, vanja.io, codemyspec reviews, tessl.io pages, pkg.go.dev beads pages, ICLR/arXiv 2602.11988 (summary via search).
- Fetched but incomplete: arXiv 2608.25202 (first 100k of 186k chars), WebFetch summaries of GitHub pages (no release versions/dates shown for any repo).
- Not attempted: Claude Code official worktree/workflow docs (covered earlier), OpenAI Codex docs, Cursor docs, Jules docs, Linear agent docs, Armin Ronacher / Geoffrey Huntley posts, Simon Willison on spec-driven development.
