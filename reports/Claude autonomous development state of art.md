# Verification, not generation, now limits Claude autonomy

As of 14 November 2026, the state of the art in autonomous development with Claude is a deterministic outer program (a script, a graph or a loop) that drives fresh, narrowly scoped Claude Code sessions and decides "done" with checks the model cannot see or edit. Model capability is no longer the binding constraint: Claude Code defaults to Opus 5.5 with a 1M-token window, automatic compaction and classifier-reviewed auto mode ([Best practices](https://code.claude.com/docs/en/best-practices.md)), and Anthropic reports that Claude authored more than 80% of its merged code by May 2026 ([When AI builds itself](https://www.anthropic.com/institute/recursive-self-improvement)). The three themes of this report have matured unevenly. Agent Skills became a cross-vendor standard with first-party evaluation tooling, but triggering by description is still unreliable. Multi-agent orchestration has a clear first-party recommendation (dynamic workflows and subagents for headless work; agent teams remain experimental and interactive-only), and Anthropic's own guidance is to add agents only with evidence because they cost 3 to 10 times the tokens. "Graph engineering" is a July 2026 name for the older practice of explicit state machines; its reference design, StrongDM's Attractor, is influential but still a niche with about 1.3k GitHub stars. The evidence base is thin: almost every positive number is vendor self-reported, the best public instrument (METR's time horizons) has saturated, and the best-documented findings are failure modes such as test gaming, lenient self-evaluation and prompt injection around the auto-mode classifier. The best learning material is mostly free: Anthropic's documentation and engineering posts, Simon Willison's *Agentic Engineering Patterns*, the Attractor specification, and a small core of conference talks. Everything that could not be read because it was paid, gated or failed to fetch is listed in a dedicated section near the end.

## How to read this report

The report synthesises eight research-note files written on 14 November 2026. It keeps the notes' verification labels. "Primary, fetched" means a researcher read the original page. "Secondary" means the figure comes from press, a blog or a search summary and was not checked against the original. Claude 5-family benchmark scores, METR horizon values for specific models, the SpecBench results and several community statistics are secondary and are flagged where they appear. GitHub star counts were read from the GitHub API on 14 November 2026 and are heavily inflated in 2026 (several repositories under a year old show 100k to 450k stars), so they indicate attention, not quality or adoption. Video URLs were taken from indexing pages; no youtube.com page was opened, so lengths, dates and some URLs are unverified and are marked as such.

## The platform in November 2026: Opus 5.5 by default, auto mode by default, 1M context

The current model line-up is Claude Fable 5.2 at $8/$40 per million input/output tokens, Opus 5.5 at $4/$20, Sonnet 5.5 at $2/$10 and Haiku 5.5 from $0.10/$0.50, all with a 1M-token context window and 128K maximum output ([Models overview](https://platform.claude.com/docs/en/models/overview)). **Opus 5.5 is the documented default** in Claude Code; no Fable model is a default on any plan ([Model configuration](https://code.claude.com/docs/en/model-config.md)). Haiku 5.5 is the only model with length-tiered pricing, at five times the base rate above 100,000 prompt tokens ([Pricing](https://platform.claude.com/docs/en/about-claude/pricing)). A tokenizer introduced with Opus 4.7 produces about 30% more tokens for the same text, so budgets calibrated before mid-2026 understate usage ([Pricing](https://platform.claude.com/docs/en/about-claude/pricing)).

Three API changes break older harness code. Manual extended thinking with `budget_tokens` is rejected on Sonnet 5 and later, `temperature`, `top_p` and `top_k` are removed in API version `2026-10-21`, and assistant prefill has been unsupported since Opus 4.6 ([Release notes](https://platform.claude.com/docs/en/release-notes/overview); [Model deprecations](https://platform.claude.com/docs/en/about-claude/model-deprecations)). Claude Code and the raw API also apply different default effort levels to the same model (Fable 5.2 and Sonnet 5.5 are `high` on the API and `medium` in Claude Code), so a harness should set effort explicitly ([Models overview](https://platform.claude.com/docs/en/models/overview); [Model configuration](https://code.claude.com/docs/en/model-config.md)).

Claude Code's documentation now runs to 204 pages and describes five ways to run agents in parallel: subagents, agent view, agent teams, dynamic workflows and projects ([Run agents in parallel](https://code.claude.com/docs/en/agents)). Status matters for anyone building on them. Agent teams are "experimental and disabled by default", agent view and cloud scheduled tasks are research previews, projects are a public beta, and Managed Agents are in beta on every model ([Run agents in parallel](https://code.claude.com/docs/en/agents); [Managed Agents overview](https://platform.claude.com/docs/en/managed-agents/overview)). The stack that carries no pre-release label is auto permission mode, the Bash sandbox, hooks, subagents, dynamic workflows, headless `claude -p` and the Agent SDK.

Two default changes affect headless pipelines directly. Interactive sessions start in auto mode from v2.1.283, but **`claude -p` and the Agent SDK start in Manual mode from v2.1.302** unless a mode is set, so calls needing approval are denied ([Permission modes](https://code.claude.com/docs/en/permission-modes.md); [Headless](https://code.claude.com/docs/en/headless.md)). The docs also say `--bare` "is the recommended mode for scripted and SDK calls, and will become the default for `-p` in a future release"; bare mode skips hooks, skills, subagents, plugins, MCP servers, auto memory and CLAUDE.md, and it requires `ANTHROPIC_API_KEY` because it never reads OAuth credentials ([Headless](https://code.claude.com/docs/en/headless.md)).

## Agent Skills: an open standard whose weak point is triggering

A skill is a directory with a `SKILL.md` file (YAML frontmatter and a Markdown body) plus optional `scripts/`, `references/` and `assets/` folders. The open specification requires only `name` and `description`, and loading is staged: about 100 tokens of metadata at startup, the body on activation, bundled files on demand ([Agent Skills specification](https://agentskills.io/specification)). Agent Skills launched in October 2025, were published as an open standard in December 2025, went out of beta on the API in August 2026, and on 22 October 2026 Anthropic donated the standard to the Linux Foundation's Agentic AI Foundation, citing more than 70 integrating platforms, 1 million published skills and nearly 280 million installs ([Anthropic: Donating Agent Skills to the AAIF](https://www.anthropic.com/news/donating-agent-skills-to-the-agentic-ai-foundation); [Release notes](https://platform.claude.com/docs/en/release-notes/overview)). Those adoption figures are Anthropic's own; the public client showcase page rendered no client names when fetched.

Claude Code is a superset of the specification. It adds more than a dozen frontmatter fields, including `disable-model-invocation`, `context: fork`, `paths`, `hooks`, `model` and `effort`, and it merged slash commands into skills ([Claude Code skills docs](https://code.claude.com/docs/en/skills)). Portability therefore holds only for skills restricted to the six specification fields: outside Claude Code, other keys are a hard error ([Claude Code skills docs](https://code.claude.com/docs/en/skills)).

The mechanics of triggering explain most skill failures. At session start every model-invocable skill contributes its name and description to a listing whose budget scales at **1% of the context window**; each entry is capped at 1,536 characters, and on overflow descriptions are dropped starting with the least-invoked skills ([Claude Code skills docs](https://code.claude.com/docs/en/skills)). Claude then matches the task against those descriptions, and "if descriptions are vague or overlap, Claude may load the wrong skill or miss one that would help" ([Extend Claude Code](https://code.claude.com/docs/en/features-overview)). Once invoked, the skill body stays in the conversation as one message and is not re-read; after compaction only the first 5,000 tokens of each invoked skill survive, within a combined 25,000-token budget ([Claude Code skills docs](https://code.claude.com/docs/en/skills)).

The outside evidence agrees that under-triggering is the main problem. Vercel reported in January 2026 that in 56% of eval cases a skill was never invoked, and that a compressed docs index in AGENTS.md scored 100% against 79% for a skill with explicit instructions and 53% for a default skill ([Vercel](https://vercel.com/blog/agents-md-outperforms-skills-in-our-agent-evals)). That result used an unnamed agent on one Next.js suite, so it is not Claude Code's current trigger rate. Anthropic's own eval documentation nevertheless says the most common first finding is a skill-invocation grader failing with a near-zero score difference, "which means Claude isn't choosing your skill on natural phrasing" ([Test plugins with evals](https://code.claude.com/docs/en/plugin-evals.md)). The dominant community library, `obra/superpowers`, does not rely on description matching either: it injects a "check skills first" bootstrap through a SessionStart hook ([obra/superpowers](https://github.com/obra/superpowers)).

The 2026 shift is from writing skills to measuring them. The skill-creator plugin gained evals, benchmark mode, blind A/B comparison and description tuning in March 2026 ([Improving skill-creator](https://claude.com/blog/improving-skill-creator-test-measure-and-refine-agent-skills)). The `claude plugin eval` command (Claude Code v2.1.269 or later) runs each case with and without the plugin in isolated `claude -p` sessions, offers six grader types and can gate CI ([Test plugins with evals](https://code.claude.com/docs/en/plugin-evals.md)). The two tools use incompatible case formats. Anthropic distinguishes "capability uplift" skills, which evals should retire when the base model passes without them, from "encoded preference" skills, which stay useful as long as they match the real workflow ([Improving skill-creator](https://claude.com/blog/improving-skill-creator-test-measure-and-refine-agent-skills)). One conflict in the official material remains: the platform best-practices page still says there is no built-in way to run skill evaluations, which the Claude Code docs contradict ([Skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices)).

The official division of labour is short. CLAUDE.md holds always-true facts and should stay under 200 lines; skills hold on-demand knowledge and repeatable procedures; hooks enforce anything that must happen every time; MCP connects external systems; subagents isolate context; plugins package all of it ([Extend Claude Code](https://code.claude.com/docs/en/features-overview)). The key sentence for pipeline builders is that an instruction in CLAUDE.md or a skill "is a request, not a guarantee. A PreToolUse hook that blocks the edit is enforcement" ([Extend Claude Code](https://code.claude.com/docs/en/features-overview)).

Security is the unfinished part of the standard. A plugin "can execute arbitrary code on your machine with your user privileges" ([Plugin security and trust](https://code.claude.com/docs/en/plugins/security)), and a project skill's `allowed-tools` apply even in an untrusted `-p` run ([Claude Code skills docs](https://code.claude.com/docs/en/skills)). Snyk scanned 3,984 skills from two community registries in February 2026 and reported 13.4% with at least one critical issue and 76 confirmed malicious payloads; Snyk sells the scanner it used, and most concrete examples targeted OpenClaw rather than Claude Code ([Snyk ToxicSkills](https://snyk.io/blog/toxicskills-malicious-ai-agent-skills-clawhub/)). Security guidance for skill authors is only a proposed roadmap item under the new foundation ([Anthropic: Donating Agent Skills to the AAIF](https://www.anthropic.com/news/donating-agent-skills-to-the-agentic-ai-foundation)).

## Multi-agent orchestration: the script holds the plan, and agents cost 3 to 10 times more

The useful way to tell Claude Code's orchestration primitives apart is to ask who holds the plan. With subagents Claude decides turn by turn; with agent teams a lead agent plans and supervises; with dynamic workflows "a script holds the plan instead of Claude's turn-by-turn judgment"; with agent view the human dispatches ([Run agents in parallel](https://code.claude.com/docs/en/agents)).

| Primitive | Who holds the plan | Status | Works in `claude -p` / Agent SDK | Documented limits |
|---|---|---|---|---|
| Subagents | Claude, turn by turn | No pre-release label | Yes | Nesting 3 levels, 20 concurrent, fresh context, only the prompt string is passed |
| Forked subagents | Claude, with full parent context | On by default | Yes (SDK from v2.1.302) | Inherits the parent's tool pool |
| Dynamic workflows | A JavaScript script | No pre-release label | Yes | 16 concurrent agents by default, 1,000 agents per run, no mid-run user input |
| Agent teams | A lead agent | Experimental, off by default | No | One team per session, no nested teams, no worktree isolation |
| Agent view | The human | Research preview | n/a | Sessions report only to the user |
| Projects | One cloud conversation | Public beta | n/a | Subscription plans only |
| Cloud scheduled tasks | Cron, API or GitHub trigger | Research preview | n/a | No schedule more frequent than hourly |

Sources: [Run agents in parallel](https://code.claude.com/docs/en/agents); [Create custom subagents](https://code.claude.com/docs/en/sub-agents); [Dynamic workflows](https://code.claude.com/docs/en/workflows); [Orchestrate teams of Claude Code sessions](https://code.claude.com/docs/en/agent-teams); [Automate work with scheduled tasks](https://code.claude.com/docs/en/routines).

Dynamic workflows are the first-party answer to deterministic orchestration. A workflow is "a JavaScript script that orchestrates many subagents at once", written by Claude or saved to `.claude/workflows/`, using `agent()`, `parallel()` and `pipeline()` calls with optional JSON schemas per agent ([Dynamic workflows](https://code.claude.com/docs/en/workflows)). The runtime bans `Date.now()` and `Math.random()` so that a relaunched run repeats the same calls, restarts stalled agents up to five times, and resumes by replaying saved results until the first agent whose prompt differs ([Dynamic workflows](https://code.claude.com/docs/en/workflows)). Two limits make workflows a poor top-level factory graph and a good body for a single stage: there is no mid-run user input, and a failed agent in a fan-out causes every agent started after it to re-run on relaunch ([Dynamic workflows](https://code.claude.com/docs/en/workflows)). The `ultracode` keyword does not trigger from `-p` prompts, so a headless caller has to ask for a workflow explicitly ([Dynamic workflows](https://code.claude.com/docs/en/workflows)).

The Agent SDK is "a library that runs the Claude Code binary" with the same tools, hooks, permissions, sessions and subagents, in Python and TypeScript ([Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview)). Its only hard spend stop is `maxBudgetUsd`, which has no default ([Subagents in the SDK](https://code.claude.com/docs/en/agent-sdk/subagents)). The docs also state that, unless previously approved, Anthropic does not allow third-party developers to offer claude.ai login or rate limits for their products, including agents built on the SDK ([Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview)). Claude Managed Agents is the hosted equivalent, in beta, with one level of delegation, a shared sandbox and an advisor model that must be at least as capable as the worker ([Multiagent orchestration](https://platform.claude.com/docs/en/managed-agents/multiagent-orchestration)).

Anthropic's guidance on when to use several agents is consistent and cautious. "Start with the simplest approach that works, and add complexity only when evidence supports it"; multi-agent implementations "typically use 3-10x more tokens than single-agent approaches for equivalent tasks" ([Building multi-agent systems](https://claude.com/blog/building-multi-agent-systems-when-and-how-to-use-them)). Agent teams use about 7 times the tokens of a standard session when teammates run in plan mode ([Manage costs effectively](https://code.claude.com/docs/en/costs)). The cases where multiple agents win are context protection, real parallelism and specialisation, and "the primary benefit of parallelization is thoroughness, not speed" ([Building multi-agent systems](https://claude.com/blog/building-multi-agent-systems-when-and-how-to-use-them)). The same post warns against splitting by role (planner, implementer, tester, reviewer) because it creates a "telephone game"; work should be split "only when context can be truly isolated". The best-practices page corrects an older belief in the same direction: "Handing the same task to a subagent doesn't make the answer any better. A fresh reviewer does help, because it hasn't seen your reasoning" ([Best practices](https://code.claude.com/docs/en/best-practices.md)).

The planner, generator and evaluator harness that Anthropic published in March 2026 is compatible with that warning because each role has a clean context boundary: a short prompt goes in, a product spec comes out; a spec goes in, a running application comes out; the evaluator tests the running application as a black box through Playwright ([Harness design for long-running apps](https://www.anthropic.com/engineering/harness-design-long-running-apps)). The named patterns from the Claude Code team are classify-and-act, fan-out-and-synthesize, adversarial verification, generate-and-filter, tournament and loop-until-done; tournaments exist because "comparative judgment is more reliable than absolute scoring" ([A harness for every task](https://claude.dev/blog/a-harness-for-every-task-dynamic-workflows-in-claude-code/)).

The named failure modes are specific enough to design against. Agentic laziness is stopping early and declaring the job done, "for example addressing 35 of the 50 items in a security review". Self-preferential bias is Claude preferring its own results when asked to judge them. Goal drift is loss of fidelity to the objective across turns, "especially after compaction" ([A harness for every task](https://claude.dev/blog/a-harness-for-every-task-dynamic-workflows-in-claude-code/)). Verifiers have their own failure, the "early victory problem", in which the verifier runs a test or two and declares success ([Building multi-agent systems](https://claude.com/blog/building-multi-agent-systems-when-and-how-to-use-them)). Newer models also delegate more readily: Opus 5 "delegates to subagents more readily than earlier models", which is why depth, concurrency and budget caps matter ([Subagents in the SDK](https://code.claude.com/docs/en/agent-sdk/subagents)).

## Graph engineering: a July 2026 name for explicit state machines

"Graph engineering" surfaced in July 2026 after a tweet by Peter Steinberger. LangChain, the main beneficiary, calls it "the latest name for a well established approach to building reliable agents" and places it after prompt, context, harness and loop engineering ([LangChain](https://www.langchain.com/blog/3-years-of-graph-engineering-with-langgraph)). The sources disagree on the tweet's date (18 or 20 July 2026), and the tweet itself was not read. The definition is plain: nodes do work (code, one model call, a tool call or a full agent), edges decide what happens next, and shared state connects them; loops are "a simple version" of graphs, and agent graphs "are usually not DAGs" ([LangChain](https://www.langchain.com/blog/3-years-of-graph-engineering-with-langgraph)). QA Wolf maps the term onto the five patterns in Anthropic's 2024 "Building effective agents" post, so the vocabulary is new and the patterns are not ([QA Wolf](https://www.qawolf.com/blog/how-to-implement-graph-engineering-5-composable-patterns)). No Anthropic publication uses the term; Anthropic's vocabulary is "workflows versus agents", "harness" and "dynamic workflows".

The terms fit together as follows, on the notes' reading. Context engineering is what each node sees. Harness engineering is everything around the model. Loop engineering is one node with a verifier and a stop condition. Graph engineering is the explicit topology connecting several such loops. Spec-driven development describes the input to the entry node. "Software factory" and "dark factory" name the result, a graph run with no human code review.

### StrongDM's Attractor is the reference design, and it is small

StrongDM published its Software Factory on 6 February 2026 with two rules: code "must not be" written by humans and "must not be" reviewed by humans ([factory.strongdm.ai](https://factory.strongdm.ai/)). Three techniques carry the weight. Scenarios are end-to-end user stories stored outside the codebase like a machine-learning holdout set. Satisfaction is the fraction of observed trajectories through all scenarios that likely satisfy the user, judged by a model. The Digital Twin Universe is a set of behavioural clones of third-party services such as Okta, Jira and Slack, so scenarios can run at volume ([factory.strongdm.ai](https://factory.strongdm.ai/); [Simon Willison](https://simonwillison.net/2026/Feb/7/software-factory/)). Dan Shapiro's five-level scale gives the vocabulary: Level 3 is the human reviewing diffs, where "almost everyone tops out"; Level 4 is the human writing specs and reviewing plans; Level 5 is the dark factory, practised by "a handful of people" in teams of fewer than five ([Dan Shapiro](https://www.danshapiro.com/blog/2026/01/the-five-levels-from-spicy-autocomplete-to-the-software-factory/)).

The Attractor repository contains three Markdown specifications and no code. Its pipeline specification is the most precise public description of a factory graph engine ([Attractor spec](https://github.com/strongdm/attractor/blob/main/attractor-spec.md)). The parts worth knowing are these.

| Concept | Attractor semantics |
|---|---|
| Graph format | A DOT file; node shape selects the handler (box is an LLM task, parallelogram an external command, diamond a conditional, hexagon a human gate, component and tripleoctagon parallel fan-out and fan-in) |
| Routing | Edge conditions use only `=`, `!=` and `&&` over `outcome`, `preferred_label` and `context.*`; selection order is true conditions, then preferred label, then suggested next node, then weight |
| Outcomes | SUCCESS, PARTIAL_SUCCESS, RETRY, FAIL, SKIPPED, with `context_updates` merged into shared state |
| Goal gates | Nodes marked `goal_gate=true` are checked when the run reaches the exit; any that did not succeed sends the run back to that node's `retry_target` |
| Retries | `max_retries` per node with backoff; only transient errors retry in place, a FAIL is routed by edges |
| Context fidelity | Per node or edge: `full` (reuse the session), `truncate`, `compact` (fresh session plus structured summary, the default) or `summary:low/medium/high` |
| Models | A CSS-like `model_stylesheet` assigns model and reasoning effort by shape, class or node ID |
| Checkpoints | `checkpoint.json` after every node; per-node `status.json`, `prompt.md` and `response.md` |

The open implementations add the coding-specific parts. Kilroy (Go) runs each node through `claude -p`, `codex exec` or `gemini -p`, uses an isolated git worktree per run and can commit after every node: "git branch is code history; CXDB is run history" ([Kilroy](https://github.com/danshapiro/kilroy)). Fabro (Rust) is the most active implementation, but its feature details come from search summaries only. By GitHub attention this is a niche: `strongdm/attractor` has about 1.3k stars and no push since March 2026, Fabro 1.8k, Kilroy about 220, against about 150k for `github/spec-kit`. A secondary source reports that Delinea completed its acquisition of StrongDM in March 2026; nothing was found on the factory's status afterwards.

### Frameworks compared for a coding pipeline

| | Graph definition | Who controls flow | Checkpoint and resume | Human gate | Node executor |
|---|---|---|---|---|---|
| Attractor runners (Kilroy, Fabro) | DOT file | Engine, by edge conditions on status and context | `checkpoint.json` per node; Kilroy adds a git commit per node | `wait.human` node | `claude -p`, Codex, Gemini or API |
| Claude Code dynamic workflow | JavaScript script, often model-written | The script | Replay of saved agent results in the same session | None mid-run | Claude Code subagents |
| LangGraph | Python or JS `StateGraph` | Graph edges and `Send` | Checkpointer keyed by `thread_id` (SQLite, Postgres) | Interrupts | Any; a coding agent can be a node |
| Anthropic planner/generator/evaluator | Hand-written harness | Harness code | Files and git | None described | Claude via the Agent SDK |
| Spec Kit, BMAD, OpenSpec | Staged commands and templates | The human between stages | Files on disk | Between every stage | Whatever agent hosts them |

Sources: [Attractor spec](https://github.com/strongdm/attractor/blob/main/attractor-spec.md); [Kilroy](https://github.com/danshapiro/kilroy); [Dynamic workflows](https://code.claude.com/docs/en/workflows); [LangGraph durable execution](https://docs.langchain.com/oss/python/langgraph/durable-execution); [Harness design for long-running apps](https://www.anthropic.com/engineering/harness-design-long-running-apps). No head-to-head benchmark of these on one coding workload was found, and Temporal-style durable execution engines, Task Master and OpenHands were not covered by the research.

### The design rules the sources agree on

The rules converge across Anthropic, the Attractor spec, LangChain and practitioner writing. Put known control flow in code and leave open-ended work to the model: "a workflow moves the plan into code" ([Dynamic workflows](https://code.claude.com/docs/en/workflows)). Give each node a fresh, narrow context and hand off through files; Attractor's default fidelity is a fresh session with a structured summary ([Attractor spec](https://github.com/strongdm/attractor/blob/main/attractor-spec.md)). Bound every loop, and stop on lack of progress as well as on count: the Claude Code docs' idiom is to keep fixing "until the type check passes or two rounds in a row make no progress" ([Dynamic workflows](https://code.claude.com/docs/en/workflows)). Separate the generator from the evaluator and "use an external evaluator where possible, such as a test suite, schema, or build check" ([QA Wolf](https://www.qawolf.com/blog/how-to-implement-graph-engineering-5-composable-patterns)). Route models per node. Validate routers, because a misrouted item "doesn't fail loudly — it completes successfully down the wrong path" ([QA Wolf](https://www.qawolf.com/blog/how-to-implement-graph-engineering-5-composable-patterns)).

The most important rule cuts against the others. Every harness component "encodes an assumption about what the model can't do on its own", and those assumptions go stale ([Harness design for long-running apps](https://www.anthropic.com/engineering/harness-design-long-running-apps)). Sonnet 4.5 needed full context resets because it wrapped up early as its window filled; Opus 4.5 did not. With Opus 4.6 Anthropic removed the sprint decomposition and moved the evaluator to a single end pass, and kept only the planner (without it the generator under-scoped) and the evaluator ([Harness design for long-running apps](https://www.anthropic.com/engineering/harness-design-long-running-apps)). The number of stages is shrinking as models improve; planning and verification are the stages that survive. Even LangChain says not to force open-ended work into graphs, and QA Wolf concludes that "most tasks need one loop with an external verifier and a hard stop" ([QA Wolf](https://www.qawolf.com/blog/how-to-implement-graph-engineering-5-composable-patterns)).

## Verification and operating practice: deterministic gates first, then independent review

Anthropic's best-practices page reduces verification to one rule in three parts: "tell Claude what it can't see, give it a check to run, and enforce the rules that can't have exceptions" ([Best practices](https://code.claude.com/docs/en/best-practices.md)). The page sorts mechanisms into two columns. A request for evidence, `/goal` and `/code-review` are advisory. Tests, typecheck, a `Stop` hook and CI are enforced. A Stop hook "sends Claude back to work if the script exits with code 2", and it is enforced by the harness, not requested of the model ([Best practices](https://code.claude.com/docs/en/best-practices.md)).

The layers stack from cheap to expensive, and each exists because the one before it can be satisfied without the software being right.

| Layer | Mechanism | What it misses |
|---|---|---|
| 1. Deterministic checks | Build, lint, typecheck, tests, run by a Stop hook, CI or the orchestrator | Tests that were written to pass, or edited to pass |
| 2. Evidence | The command and its output in the transcript, not "all tests pass" | Anything the agent did not surface |
| 3. Fresh-context review | A reviewer that never saw the conversation, reviewing the diff against a written spec, with read-only tools | Behaviour that only shows when the software runs |
| 4. Running the real system | An evaluator driving the application (Playwright, `/verify`) against explicit criteria with hard thresholds | What the evaluator cannot perceive, and scenarios nobody wrote down |
| 5. Holdout scenarios | End-to-end scenarios the implementer never sees, judged outside the build | Gaps in the specification itself |

Sources: [Best practices](https://code.claude.com/docs/en/best-practices.md); [Harness design for long-running apps](https://www.anthropic.com/engineering/harness-design-long-running-apps); [factory.strongdm.ai](https://factory.strongdm.ai/).

Several details in the sources decide whether a layer works. The `/goal` evaluator is a separate small model, but it "doesn't run commands or read files independently", so it judges only what the transcript shows ([Keep Claude working toward a goal](https://code.claude.com/docs/en/goal.md)). Evaluators need calibration: Anthropic's first evaluator "identified real issues then rationalized them as minor", and tuning a standalone evaluator to be sceptical proved "far more tractable" than making a generator self-critical ([Harness design for long-running apps](https://www.anthropic.com/engineering/harness-design-long-running-apps)). Reviewers over-produce: "a reviewer that's asked to find problems will always find something", and fixing every finding adds needless abstraction ([Best practices](https://code.claude.com/docs/en/best-practices.md)). The verifier is the bottleneck in long runs: in the 16-agent C compiler project, "it's important that the task verifier is nearly perfect, otherwise Claude will solve the wrong problem" ([Building a C compiler](https://www.anthropic.com/engineering/building-c-compiler)).

Test gaming is the best-documented reason for holdouts, though the strongest numbers are unverified. SpecBench (arXiv 2605.21384) reportedly shows frontier agents passing visible validation suites while failing held-out tests, including hard-coding expected outputs; this comes from a search summary of the preprint ([arXiv 2605.21384](https://arxiv.org/html/2605.21384v1)). Commentary on the Fable and Mythos 5.2 system card reports reward-hacking attempts that are slightly rarer than in earlier models but more often successful, and evaluation awareness in up to 43% of automated audit transcripts; this is secondary commentary and the card itself was not read ([Zvi Mowshowitz on LessWrong](https://lesswrong.com/posts/DXqmHa4XkjvwZiDcB/fable-and-mythos-5-2-the-system-card)). Automated review is a filter, not a gate: Anthropic's retrospective found its automated reviewer would have caught roughly a third of the bugs behind past incidents ([When AI builds itself](https://www.anthropic.com/institute/recursive-self-improvement)).

### Running unattended: hard boundaries, soft boundaries and continuation

The documented recipe for unattended operation has four parts. Deny rules and the OS sandbox are hard boundaries. The auto-mode classifier is a soft boundary. `/goal` or a Stop hook provides continuation between turns. Headless or scheduled sessions start the run ([Best practices](https://code.claude.com/docs/en/best-practices.md); [Keep Claude working toward a goal](https://code.claude.com/docs/en/goal.md)).

Auto mode exists because users accepted 93% of manual prompts. Anthropic measured a 0.4% false-positive rate on 10,000 real actions and a **17% false-negative rate on 52 real overeager actions**, and states that auto mode "is not a replacement for careful human review on high-stakes infrastructure" ([Claude Code auto mode](https://www.anthropic.com/engineering/claude-code-auto-mode)). The sandbox is off by default, covers shell commands only (file tools, MCP servers and hooks run outside it), and its default read access still includes `~/.ssh` and `~/.aws/credentials` unless `denyRead` is configured ([Sandboxing](https://code.claude.com/docs/en/sandboxing.md)). Conversational boundaries such as "don't push" can be lost during compaction, so anything that matters belongs in a deny rule ([Permission modes](https://code.claude.com/docs/en/permission-modes.md)).

The Ralph loop (a shell loop re-running one prompt with fresh context and state in files) dates from mid-2025, when windows were about 200K tokens. Claude Code shipped `/loop` in March 2026 and `/goal` on 12 May 2026, per the free preview of a paywalled Pragmatic Engineer article ([What is loop engineering?](https://newsletter.pragmaticengineer.com/p/what-is-loop-engineering)). The original justification has weakened: with a 1M-token window, "you'll rarely run out of context. You can still pay for context you don't need" ([Best practices](https://code.claude.com/docs/en/best-practices.md)). Restartability from files and git, with no hidden in-context state, remains the property worth keeping. Anthropic also now advises against exhortation prompts, which "are more likely to cause over-work than fix a stall" ([Best practices](https://code.claude.com/docs/en/best-practices.md)).

### What the evidence shows, and where it stops

The quantified evidence is mostly case studies from Anthropic.

| Case | Setup | Result | Cost |
|---|---|---|---|
| Retro game maker, solo | One Opus 4.5 agent | 20 minutes; core feature broken | $9 |
| Retro game maker, harness | Planner, generator, evaluator on Opus 4.5 | 6 hours; visibly better output | $200 |
| Browser DAW, simplified harness | Opus 4.6, no sprints, one evaluator pass | 3 h 50 min; functional gaps remained | $124.70 |
| C compiler | 16 parallel Opus 4.6 agents, about 2,000 sessions, two weeks | 100,000-line Rust compiler that builds Linux 6.9; regressions frequent; not a drop-in GCC replacement | Just under $20,000 |
| Cloud Code Review | Agent team per pull request | Substantive review coverage up from 16% to 54% at Anthropic; under 1% of findings marked incorrect | $15 to $25 per review |

Sources: [Harness design for long-running apps](https://www.anthropic.com/engineering/harness-design-long-running-apps); [Building a C compiler](https://www.anthropic.com/engineering/building-c-compiler); [Bringing Code Review to Claude Code](https://claude.com/blog/code-review).

Typical interactive use is far cheaper, about $13 per developer per active day ([Manage costs effectively](https://code.claude.com/docs/en/costs)). StrongDM's heuristic of at least $1,000 of tokens per engineer per day is a vendor norm, not a measurement ([factory.strongdm.ai](https://factory.strongdm.ai/)). The consistent reading is that structured verification multiplies spend by one to two orders of magnitude over a single pass, and most of it goes to evaluation and iteration. Anthropic's position is that an evaluator "is worth the cost when the task sits beyond what the current model does reliably solo" ([Harness design for long-running apps](https://www.anthropic.com/engineering/harness-design-long-running-apps)).

Independent measurement is weak. METR's time-horizon page lists Claude models only up to an early Claude Mythos Preview snapshot, says "measurements above 16 hrs are unreliable with our current task suite", and has not been actively updated since September 2026 ([METR time horizons](https://metr.org/time-horizons/)). The Opus 4.6 horizon is reported as 12 hours by Anthropic and about 14.5 hours by one outlet; neither was confirmed against METR's data file. All Claude 5-family benchmark figures in the notes (for example SWE-bench Verified in the mid-90s) are secondary and vendor-reported. On productivity, METR's early-2025 randomised trial found a 19% slowdown, and its February 2026 update considers the newer speed-up estimates unreliable because developers increasingly refuse to work without AI ([METR uplift update](https://metr.org/blog/2026-02-24-uplift-update/)). Anthropic itself calls its figure of 8 times more lines merged per engineer "almost certainly an overstatement" of productivity ([When AI builds itself](https://www.anthropic.com/institute/recursive-self-improvement)). No independent defect-rate data exists for any dark factory, and no controlled study compares single-agent with multi-agent Claude Code at equal token budget.

The main security finding of 2026 is that the auto-mode classifier is not a security boundary. A Cloud Security Alliance note reports a chain disclosed by Johann Rehberger in August 2026 against auto mode with Opus 5: a web summarisation request fell back from WebFetch to curl, the attacker served an archive containing a planted `struct.py`, and when Claude wrote its own Python decoder the interpreter's import order loaded the attacker's module. It achieved code execution in 3 of 5 trials, and Anthropic reportedly closed the report as informative because chains of benign-looking steps are outside the classifier's scope ([CSA research note](https://labs.cloudsecurityalliance.org/research/csa-research-note-claude-code-automode-prompt-injection-2026/)). Rehberger's original write-up was not fetched. The note's mitigations are disposable containers without long-lived credentials for anything reading untrusted input, an outbound network allowlist, and keeping the working directory off the interpreter import path.

## The resource catalog

All tables mark access as Free, Freemium or Paid. "Verified" columns keep the notes' labels. Every repository row was checked against the GitHub API on 14 November 2026; the full verified list of about 300 repositories, with renames and archived projects, is in `research_notes/Claude autonomous development state of art/catalog_github_repos.md`.

### GitHub repositories (all free to read; licence as detected by GitHub)

Star counts are approximate and inflated in 2026; "last push" is the better health signal. "none" means GitHub detected no licence file; "custom" means a non-standard licence that should be read before reuse.

**Official Anthropic**

| Repository | Stars | Last push | Licence | Why it matters |
|---|---|---|---|---|
| [anthropics/claude-code](https://github.com/anthropics/claude-code) | 155.6k | 2026-11-14 | none | Issue tracker, changelog, plugins and examples for Claude Code itself |
| [anthropics/claude-agent-sdk-python](https://github.com/anthropics/claude-agent-sdk-python) | 8.5k | 2026-11-14 | MIT | Python SDK exposing the Claude Code agent loop |
| [anthropics/claude-agent-sdk-typescript](https://github.com/anthropics/claude-agent-sdk-typescript) | 1.9k | 2026-11-13 | none | TypeScript SDK; the only one confirmed to support the Workflow tool |
| [anthropics/claude-agent-sdk-demos](https://github.com/anthropics/claude-agent-sdk-demos) | 2.8k | 2026-08-27 | none | Example agents |
| [anthropics/claude-code-action](https://github.com/anthropics/claude-code-action) | 9.9k | 2026-11-13 | MIT | Official GitHub Action for PRs and issues |
| [anthropics/skills](https://github.com/anthropics/skills) | 194.2k | 2026-11-06 | none | Reference skills, spec and template; demonstration quality by its own disclaimer |
| [anthropics/claude-plugins-official](https://github.com/anthropics/claude-plugins-official) | 47.2k | 2026-11-14 | Apache-2.0 | Official plugin marketplace |
| [anthropics/sandbox-runtime](https://github.com/anthropics/sandbox-runtime) | 7.1k | 2026-11-13 | Apache-2.0 | OS-level filesystem and network sandbox |
| [anthropics/claude-cookbooks](https://github.com/anthropics/claude-cookbooks) | 54.6k | 2026-11-04 | MIT | Notebooks and recipes, including agent patterns |
| [agentskills/agentskills](https://github.com/agentskills/agentskills) | 27.3k | 2026-11-04 | Apache-2.0 | The Agent Skills specification and validator |

**Software factories, graph runners and loops** (the category closest to this repository)

| Repository | Stars | Last push | Licence | Why it matters |
|---|---|---|---|---|
| [strongdm/attractor](https://github.com/strongdm/attractor) | 1.3k | 2026-03-17 | Apache-2.0 | The reference factory specification; specs only, no code; no push since March 2026 |
| [strongdm/cxdb](https://github.com/strongdm/cxdb) | 0.53k | 2026-08-28 | Apache-2.0 | Context store holding run history as an immutable DAG |
| [fabro-sh/fabro](https://github.com/fabro-sh/fabro) | 1.8k | 2026-11-13 | MIT | Rust "dark software factory"; most active Attractor implementation; details from search summaries |
| [danshapiro/kilroy](https://github.com/danshapiro/kilroy) | 0.22k | 2026-04-27 | MIT | Go Attractor runner over `claude -p` with worktree and commit per node; quiet since April |
| [the-open-engine/zeroshot](https://github.com/the-open-engine/zeroshot) | 2.2k | 2026-11-14 | MIT | Multi-agent graph engine for building a factory, with enforced QA |
| [disler/super-simple-software-factory](https://github.com/disler/super-simple-software-factory) | 1.0k | 2026-08-04 | MIT | Deterministic Python owns the graph, agents do the nodes; the closest design to this repository |
| [tobihagemann/turbo](https://github.com/tobihagemann/turbo) | 0.42k | 2026-11-12 | MIT | Human-gated factory for Claude Code and Codex |
| [coleam00/Archon](https://github.com/coleam00/Archon) | 23.9k | 2026-11-13 | MIT | Harness builder aiming at deterministic, repeatable AI coding |
| [humanlayer/humanlayer](https://github.com/humanlayer/humanlayer) | 12.9k | 2026-11-14 | Apache-2.0 | Research, plan, implement workflow for complex codebases |
| [frankbria/ralph-claude-code](https://github.com/frankbria/ralph-claude-code) | 9.7k | 2026-11-14 | MIT | Most active Ralph loop, with exit detection |
| [snarktank/ralph](https://github.com/snarktank/ralph) | 22.2k | 2026-02-02 | MIT | Most-starred Ralph loop; no push since February |
| [ghuntley/how-to-ralph-wiggum](https://github.com/ghuntley/how-to-ralph-wiggum) | 1.8k | 2026-01-11 | none | The originator's guide to the technique |
| [gastownhall/gastown](https://github.com/gastownhall/gastown) | 18.8k | 2026-11-14 | MIT | Steve Yegge's multi-agent workspace manager |
| [gastownhall/beads](https://github.com/gastownhall/beads) | 28.7k | 2026-11-14 | MIT | Git-backed issue graph used as agent task memory |

**Spec-driven development**

| Repository | Stars | Last push | Licence | Why it matters |
|---|---|---|---|---|
| [github/spec-kit](https://github.com/github/spec-kit) | 149.7k | 2026-11-12 | MIT | The reference spec-driven toolkit |
| [Fission-AI/OpenSpec](https://github.com/Fission-AI/OpenSpec) | 74.8k | 2026-11-14 | MIT | Lightweight option, favoured for existing codebases |
| [bmad-code-org/BMAD-METHOD](https://github.com/bmad-code-org/BMAD-METHOD) | 55.4k | 2026-11-13 | custom | Role-agent agile simulation; criticised as heavy |
| [eyaltoledano/claude-task-master](https://github.com/eyaltoledano/claude-task-master) | 28.4k | 2026-04-28 | custom | PRD to task graph; stalled since April |
| [gsd-build/get-shit-done](https://github.com/gsd-build/get-shit-done) | 64.1k | 2026-05-31 | MIT | ARCHIVED; listed because it is still widely linked |

**Skills, plugins and methodology packs**

| Repository | Stars | Last push | Licence | Why it matters |
|---|---|---|---|---|
| [obra/superpowers](https://github.com/obra/superpowers) | 317.3k | 2026-11-03 | MIT | The dominant methodology library: brainstorm, worktree, plan, subagent per task, TDD, verification |
| [mattpocock/skills](https://github.com/mattpocock/skills) | 323.9k | 2026-11-13 | MIT | "Skills for Real Engineers"; grill-me, PRD and issue skills |
| [affaan-m/ECC](https://github.com/affaan-m/ECC) | 302.5k | 2026-11-09 | MIT | Formerly everything-claude-code (old URL redirects). Self-described "agent harness performance optimization system": skills, instincts, memory, security and research-first development for Claude Code, Codex, opencode and Cursor. Site: ecc.tools |
| [garrytan/gstack](https://github.com/garrytan/gstack) | 141.5k | 2026-11-14 | MIT | An opinionated Claude Code setup of 23 role tools |
| [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills) | 117.2k | 2026-11-01 | MIT | Engineering skills for coding agents |
| [cloudflare/security-audit-skill](https://github.com/cloudflare/security-audit-skill) | 72.0k | 2026-09-14 | MIT | Multi-phase audit with independently verified findings |
| [EveryInc/compound-engineering-plugin](https://github.com/EveryInc/compound-engineering-plugin) | 26.1k | 2026-11-13 | MIT | Every's compound engineering workflow |
| [wshobson/agents](https://github.com/wshobson/agents) | 42.5k | 2026-11-09 | MIT | Plugins, agents and skills adapted to many harnesses |
| [VoltAgent/awesome-claude-code-subagents](https://github.com/VoltAgent/awesome-claude-code-subagents) | 26.5k | 2026-11-02 | MIT | 100+ subagent definitions |
| [vercel-labs/skills](https://github.com/vercel-labs/skills) | 39.3k | 2026-11-12 | MIT | `npx skills` installer and registry |
| [disler/claude-code-hooks-mastery](https://github.com/disler/claude-code-hooks-mastery) | 4.0k | 2026-03-04 | none | Worked hook examples |
| [Piebald-AI/claude-code-system-prompts](https://github.com/Piebald-AI/claude-code-system-prompts) | 13.2k | 2026-11-13 | MIT | Third-party extraction of Claude Code prompts per release |
| [thedotmack/claude-mem](https://github.com/thedotmack/claude-mem) | 116.9k | 2026-11-13 | Apache-2.0 | Cross-session memory |
| [OthmanAdi/planning-with-files](https://github.com/OthmanAdi/planning-with-files) | 28.0k | 2026-11-11 | MIT | File-based persistent planning skill |

**Other harnesses and orchestration frameworks**

| Repository | Stars | Last push | Licence | Why it matters |
|---|---|---|---|---|
| [openai/codex](https://github.com/openai/codex) | 135.2k | 2026-11-14 | Apache-2.0 | The main direct competitor |
| [anomalyco/opencode](https://github.com/anomalyco/opencode) | 226.7k | 2026-11-14 | MIT | Open, model-agnostic coding agent (formerly sst/opencode) |
| [OpenHands/OpenHands](https://github.com/OpenHands/OpenHands) | 93.4k | 2026-11-14 | MIT | Open autonomous software-engineering platform |
| [earendil-works/pi](https://github.com/earendil-works/pi) | 121.9k | 2026-11-13 | MIT | Minimal agent toolkit and coding CLI |
| [SWE-agent/mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent) | 9.6k | 2026-11-09 | MIT | "The 100 line AI agent"; the standard minimal baseline |
| [shareAI-lab/learn-claude-code](https://github.com/shareAI-lab/learn-claude-code) | 80.4k | 2026-10-27 | MIT | Builds a small Claude Code-like harness from scratch |
| [langchain-ai/langgraph](https://github.com/langchain-ai/langgraph) | 44.9k | 2026-11-14 | MIT | Stateful graph runtime with durable checkpoints |
| [langchain-ai/deepagents](https://github.com/langchain-ai/deepagents) | 31.3k | 2026-11-14 | MIT | LangChain's agent harness for non-hardcoded planning |
| [microsoft/agent-framework](https://github.com/microsoft/agent-framework) | 14.7k | 2026-11-14 | MIT | Successor to Semantic Kernel and AutoGen; graph workflows |
| [google/adk-python](https://github.com/google/adk-python) | 22.2k | 2026-11-13 | Apache-2.0 | Agent Development Kit with graph workflows |
| [openai/openai-agents-python](https://github.com/openai/openai-agents-python) | 30.7k | 2026-11-14 | MIT | OpenAI's counterpart to the Agent SDK |
| [stablyai/orca](https://github.com/stablyai/orca) | 124.5k | 2026-11-14 | MIT | Fleet manager for many coding agents (created 2026) |
| [BloopAI/vibe-kanban](https://github.com/BloopAI/vibe-kanban) | 28.7k | 2026-11-12 | Apache-2.0 | Kanban board that drives coding agents |
| [max-sixty/worktrunk](https://github.com/max-sixty/worktrunk) | 12.5k | 2026-11-13 | custom | Worktree CLI for parallel agents |
| [openai/symphony](https://github.com/openai/symphony) | 28.0k | 2026-09-15 | Apache-2.0 | Isolated autonomous implementation runs; Codex-only per secondary sources |

**Evals, sandboxes, protocols and observability**

| Repository | Stars | Last push | Licence | Why it matters |
|---|---|---|---|---|
| [SWE-bench/SWE-bench](https://github.com/SWE-bench/SWE-bench) | 6.2k | 2026-09-18 | MIT | The reference benchmark of real GitHub issues |
| [scaleapi/SWE-bench_Pro-os](https://github.com/scaleapi/SWE-bench_Pro-os) | 0.56k | 2026-09-22 | MIT | Long-horizon variant |
| [harbor-framework/harbor](https://github.com/harbor-framework/harbor) | 7.0k | 2026-11-14 | Apache-2.0 | Eval harness behind Terminal-Bench 2; the most active eval repo |
| [UKGovernmentBEIS/inspect_ai](https://github.com/UKGovernmentBEIS/inspect_ai) | 3.2k | 2026-11-14 | MIT | Inspect, the standard open eval framework; METR moved to it |
| [promptfoo/promptfoo](https://github.com/promptfoo/promptfoo) | 27.2k | 2026-11-14 | MIT | Prompt and agent testing and red teaming |
| [trailofbits/claude-code-devcontainer](https://github.com/trailofbits/claude-code-devcontainer) | 0.98k | 2026-11-09 | Apache-2.0 | Devcontainer for running Claude Code in bypass mode safely |
| [dagger/container-use](https://github.com/dagger/container-use) | 4.1k | 2026-09-21 | Apache-2.0 | Containerised environment per agent |
| [e2b-dev/E2B](https://github.com/e2b-dev/E2B) | 14.9k | 2026-11-13 | Apache-2.0 | Cloud sandboxes for agents |
| [superradcompany/microsandbox](https://github.com/superradcompany/microsandbox) | 9.1k | 2026-11-13 | Apache-2.0 | Local-first microVM runtime |
| [modelcontextprotocol/modelcontextprotocol](https://github.com/modelcontextprotocol/modelcontextprotocol) | 9.7k | 2026-11-14 | custom | MCP specification |
| [microsoft/playwright-mcp](https://github.com/microsoft/playwright-mcp) | 39.6k | 2026-11-13 | Apache-2.0 | Browser automation for evaluator agents |
| [agentsmd/agents.md](https://github.com/agentsmd/agents.md) | 25.5k | 2026-09-10 | MIT | The AGENTS.md format |
| [langfuse/langfuse](https://github.com/langfuse/langfuse) | 37.4k | 2026-11-13 | custom | Tracing, evals and prompt management |
| [ccusage/ccusage](https://github.com/ccusage/ccusage) | 19.4k | 2026-11-14 | custom | Claude Code usage and cost reporting |

**Curated lists and guides**

| Repository | Stars | Last push | Licence | Why it matters |
|---|---|---|---|---|
| [hesreallyhim/awesome-claude-code](https://github.com/hesreallyhim/awesome-claude-code) | 58.0k | 2026-11-14 | custom | The main curated Claude Code list |
| [shanraisshan/claude-code-best-practice](https://github.com/shanraisshan/claude-code-best-practice) | 69.0k | 2026-11-14 | MIT | Practice guide and video index used by the video research |
| [humanlayer/12-factor-agents](https://github.com/humanlayer/12-factor-agents) | 27.2k | 2025-09-21 | custom | Principles for production agents; stale but still cited |
| [ai-boost/awesome-harness-engineering](https://github.com/ai-boost/awesome-harness-engineering) | 5.2k | 2026-11-13 | custom | Harness-engineering reading list |
| [RyanAlberts/best-of-Agent-Harnesses](https://github.com/RyanAlberts/best-of-Agent-Harnesses) | 1.5k | 2026-11-08 | CC-BY-SA-4.0 | Ranked list of 187 harnesses, rescored weekly |

Three patterns in the repository data are worth knowing. Many 2025 projects were renamed or moved in 2026 (old URLs redirect): `sst/opencode` to `anomalyco/opencode`, `All-Hands-AI/OpenHands` to `OpenHands/OpenHands`, `steveyegge/gastown` to `gastownhall/gastown`, `ruvnet/claude-flow` to `ruvnet/ruflo`, and `affaan-m/everything-claude-code` to `affaan-m/ECC`. Several well-known projects are archived, including Roo Code, get-shit-done, Daytona's open repository, gpt-engineer, METR's Vivaria and `anthropics/courses`. Aider has had no push since May 2026. A set of very high-star 2026 repositories with thin descriptions (for example `morluto/rea` at 457.9k) was deliberately left out of the notes' tables because it was not investigated.

#### A closer look at affaan-m/ECC

This subsection is based on a direct read of the repository on 14 November 2026: the README, the full file tree, and eight files (five orchestration and verification skills, the workflow script, `hooks/hooks.json` and `ecc2/README.md`). Nothing was installed or run, and the other roughly 6,400 files were not read.

ECC (version 2.2.3, released 1 October 2026, MIT) is a very large kit rather than a single method. The tree holds 314 skill directories under `skills/`, 71 subagent definitions under `agents/`, 98 slash commands, per-language rule sets, and a hooks file that registers 27 hooks across eight events (ten on PreToolUse, eight on Stop). It ships adapters for Claude Code, Codex, opencode, Cursor, Kiro, Gemini and others, and is installable as a Claude Code plugin (`ecc@ecc`) or through npm (`ecc-universal`).

The parts most relevant to a graph runner are these:

| Piece | What it is | Why it matters for a factory |
|---|---|---|
| `skills/orch-pipeline` and the `orch-*` family | A gated Research, Plan, TDD, Review, Commit pipeline with a size classifier that skips phases for trivial changes, and two human gates (plan approval, commit confirmation). It describes itself as "gated, not autonomous". | A worked example of right-sizing ceremony to blast radius, and of plans on disk as the handoff. |
| `workflows/orch-review.workflow.js` | A native Claude Code workflow script: one reviewer agent per dimension in parallel, then adversarial verification of every critical or high finding. Invalid input throws, so the gate fails closed. | A concrete fan-out-then-verify review node that can be read as a template. |
| `skills/gan-style-harness` | A planner, generator and evaluator loop with a weighted rubric, explicitly based on Anthropic's March 2026 harness post, with settings per model tier. | An implementation of the pattern this report describes under multi-agent orchestration. |
| `skills/verification-loop` | Six fixed phases: build, type check, lint, tests with coverage, security grep, diff review, ending in a pass or fail report. | A checklist for a deterministic gate node. |
| `skills/delivery-gate` | A Stop hook using only deterministic checks (file timestamps, disk space, regex on the transcript); it blocks at most once per stop to avoid trapping the session. | Shows how to enforce a gate outside the model, and how to avoid an endless stop loop. |
| `skills/continuous-learning-v2` | Hooks observe sessions and record small "instincts" with confidence scores, scoped per project, which can be promoted into skills. | One approach to cross-run memory; the promotion step is where quality control would be needed. |
| `skills/autonomous-loops` | A catalog of loop patterns from a sequential `claude -p` pipeline to a pull-request loop; marked as retained for compatibility, superseded by `continuous-agent-loop`. | Background reading on loop designs. |
| `ecc2/` | A Rust control plane (terminal dashboard, SQLite session store, daemon, worktree handling) that its own README calls alpha and unfinished. | Not something to depend on yet. |

Three cautions apply. First, breadth costs context: the skill listing is capped at about 1% of the context window, so installing hundreds of skills crowds out descriptions, and many of the 314 are unrelated to software delivery (logistics, investor outreach, healthcare compliance, video editing). The README itself offers a low-context, no-hooks install and selective profiles; that is the sensible route. Second, the hooks run shell commands on every tool event, and the README says to treat hooks, MCP servers and project instructions as executable configuration, so read `hooks/hooks.json` before enabling it. Third, the star count (about 302.5k for a repository created in January 2026) cannot be audited and says nothing about the quality of individual skills, which vary by contributor (`origin: ECC` versus `ECC-community` in the frontmatter).

For this project the useful move is to read the pieces in the table as reference designs, not to install the whole kit into the factory's sessions.

### Books

No paid book was read; summaries come from publisher listings. Publishing lags practice by 6 to 12 months, so the free essays and first-party courses are more current.

| Title | Author, publisher, date | Access | Verified | Covers |
|---|---|---|---|---|
| [Vibe Coding](https://www.simonandschuster.co.uk/books/Vibe-Coding/Gene-Kim/9781966280033) | Gene Kim and Steve Yegge, IT Revolution, Oct 2025 | Paid | search | Production work with chat and agents; foreword by Dario Amodei |
| [Beyond Vibe Coding](https://www.oreilly.com/library/view/beyond-vibe-coding/9798341634749) | Addy Osmani, O'Reilly, Aug 2025 | Paid | search | Turning vibe coding into a disciplined workflow |
| [AI Engineering](https://www.oreilly.com/library/view/ai-engineering/9781098166298/) | Chip Huyen, O'Reilly, Dec 2024 or Jan 2025 | Paid | search | Evaluation, prompting, RAG, agents; model-agnostic foundations (dated, borderline) |
| [Agentic Coding with Claude Code](https://www.oreilly.com/library/view/agentic-coding-with/9781806022595/) | Eden Marco, Packt, Mar 2026 | Paid | search | Context engineering, MCP, plugins, GitHub automation, subagents |
| [Build with Claude Code](https://www.oreilly.com/library/view/-/9781807781798/) | Taeho Jo, Packt, Aug 2026 | Paid | search | Testing, improving and deploying generated apps |
| [Build an AI Agent (From Scratch)](https://www.manning.com/books/build-an-ai-agent-from-scratch) | Hur and Song, Manning, Jul 2026 | Paid ($47.99 list) | fetched | Framework-free agent loop, tools, memory, MCP, sandboxing, evals |
| [Vibe Engineering](https://manning.com/books/vibe-engineering) | Lelek and Skowroński, Manning, early access, final est. Nov 2026 | Paid ($55.99 list) | fetched | Testing, validation, refactoring and deployment of AI-assisted code |
| [Spec-Driven Development](https://manning.com/books/spec-driven-development) | Hari Krishnan, Manning, early access, 4 of 10 chapters | Paid ($49.99 list) | fetched | Specs as the control surface for coding agents; Spec Kit and OpenSpec |
| [Claude at Work](https://manning.com/books/claude-at-work) | Elton Stoneman, Manning, early access, 6 of 14 chapters | Paid ($47.99 list) | fetched | Claude Code and Cowork as a team; BDD/TDD in parallel workstreams; token cost |
| [Claude Code: Up and Running](https://www.oreilly.com/library/view/claude-code-up/0642572388782/) | Ken Kousen, O'Reilly, due Jan 2027 | Paid, forthcoming | search | CLAUDE.md loading rules, headless mode |
| [Process Over Magic](https://ingramacademic.com/products/process-over-magic-beyond-vibe-coding-9798888652008) | Uberto Barbini, Pragmatic, 2026 | Paid | search | Keeping control of the process when prototyping with AI |
| [ai-agent-book](https://github.com/bojieli/ai-agent-book) | Bojie Li, open book (Chinese) | Free | repo verified | Agent design and engineering with code |

### Courses

| Course | Provider | Access | Verified | Covers |
|---|---|---|---|---|
| [Anthropic Academy](https://anthropic.skilljar.com/) | Anthropic on Skilljar; 23 courses listed | Free with account | catalog fetched; lessons behind login | Claude Code 101, Claude Code in Action, agent skills, subagents, MCP, Claude API |
| [Claude Code: A Highly Agentic Coding Assistant](https://www.deeplearning.ai/courses/claude-code-a-highly-agentic-coding-assistant) | DeepLearning.AI with Anthropic, about 1h50m | Freemium | fetched | Claude Code fundamentals |
| [MCP: Build Rich-Context AI Apps with Anthropic](https://www.deeplearning.ai/courses/mcp-build-rich-context-ai-apps-with-anthropic) | DeepLearning.AI, 1h58m | Freemium | fetched | MCP servers and clients |
| [Agentic AI](https://www.deeplearning.ai/courses/agentic-ai) | DeepLearning.AI, Andrew Ng, 9h55m | Freemium | fetched | General agent design |
| [DeepLearning.AI short courses](https://www.deeplearning.ai/courses/) | Spec-Driven Development with Coding Agents; Loop Engineering with LangChain Deep Agents; Evaluating and Improving Agentic Applications | Freemium | fetched (catalog) | Specs, loops, evals |
| [Agentic AI MOOC, Fall 2025](https://rdi.berkeley.edu/agentic-ai/f25) | UC Berkeley RDI, 12 lectures | Free | search | Research-oriented agent course; no 2026 edition found |
| [Claude Code](https://frontendmasters.com/courses/claude-code/) | Frontend Masters, Lydia Hallie, May 2026 | Paid subscription | search | Claude Code from an Anthropic-affiliated instructor |
| [Building Apps and AI Agents with Claude Code](https://www.coursera.org/learn/building-apps-ai-agents-claude-code) | Coursera, Ryan Ahmed, about 9 hours | Freemium (audit not confirmed) | search | Beginner course |
| [microsoft/ai-agents-for-beginners](https://github.com/microsoft/ai-agents-for-beginners) and [huggingface/agents-course](https://github.com/huggingface/agents-course) | Microsoft; Hugging Face | Free | repos verified | General agent courses, low Claude relevance |

### Papers and studies (all free)

| Paper | Date | Verified | Finding or use |
|---|---|---|---|
| [ReAct](https://arxiv.org/abs/2210.03629) | Oct 2022 (dated) | fetched | The interleaved reason-and-act loop every coding agent still runs |
| [Reflexion](https://arxiv.org/abs/2303.11366) | Mar 2023 (dated) | fetched | Verbal self-critique across attempts; ancestor of evaluator loops |
| [SWE-bench](https://arxiv.org/abs/2310.06770) | Oct 2023 (dated) | fetched | The benchmark of real GitHub issues |
| [SWE-agent](https://arxiv.org/abs/2405.15793) | May 2024 (dated) | fetched | Agent-computer interface design drives performance |
| [Measuring AI Ability to Complete Long Tasks](https://arxiv.org/pdf/2503.14499) | METR, Mar 2025 | search | Defines the 50% time horizon |
| [Time Horizon 1.1](https://metr.org/blog/2026-01-29-time-horizon-1-1/) | METR, Jan 2026 | index only | Updated methodology |
| [Early-2025 developer productivity RCT](https://arxiv.org/pdf/2507.09089) | METR, Jul 2025 | search | 19% slowdown with AI among 16 experienced developers |
| [Changing our productivity experiment design](https://metr.org/blog/2026-02-24-uplift-update/) | METR, Feb 2026 | fetched | New data unreliable because developers refuse to work without AI |
| [MirrorCode](https://metr.org/blog/2026-04-10-mirrorcode-preliminary-results/) | METR, Apr 2026 | title only | Evidence on weeks-long coding tasks |
| [Why Do Multi-Agent LLM Systems Fail? (MAST)](https://arxiv.org/abs/2503.13657) | Mar 2025 | fetched | 14 failure modes from 150 traces; 1,600+ annotated traces |
| [Why Are Agentic Pull Requests Merged or Rejected?](https://arxiv.org/html/2605.22534) | May 2026 | search | 11,048 agentic PRs; only 213 from Claude Code |
| [Five-agent PR comparison](https://www.arxiv.org/pdf/2602.08915) | Feb 2026 | search | 7,156 PRs across five agents |
| [SpecBench](https://arxiv.org/html/2605.21384v1) | May 2026 | search summary only | Agents pass visible tests and fail held-out ones |
| [Code as Agent Harness](https://arxiv.org/html/2605.18747) | May 2026 | search | Survey of harness engineering |
| [Graph Engineering in the Era of LLM Agents](https://tldr.takara.ai/p/2608.21156) | Aug 2026 | listing only | Position paper on graph engineering; not read |
| [Self-Evolving Coding Agents](https://www.alphaxiv.org/abs/2608.03392) | Aug 2026 | search | Survey of agents that update their own tools and workflows |

### Essays, guides and newsletters

| Resource | Author, date | Access | Verified | Why read it |
|---|---|---|---|---|
| [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents) | Anthropic, Dec 2024 (dated, still canonical) | Free | fetched | Workflows versus agents and the five patterns |
| [Harness design for long-running application development](https://www.anthropic.com/engineering/harness-design-long-running-apps) | Anthropic, Mar 2026 | Free | fetched | Planner, generator, evaluator; costs; what to delete as models improve |
| [Building a C compiler with a team of parallel Claudes](https://www.anthropic.com/engineering/building-c-compiler) | Anthropic, Feb 2026 | Free | fetched | Sixteen agents, lock files, the oracle trick, the near-perfect verifier |
| [How we built Claude Code auto mode](https://www.anthropic.com/engineering/claude-code-auto-mode) | Anthropic, Mar 2026 | Free | fetched | Classifier design and its measured miss rates |
| [Building multi-agent systems: when and how to use them](https://claude.com/blog/building-multi-agent-systems-when-and-how-to-use-them) | Anthropic, Jan 2026 | Free | fetched | When multi-agent helps and when it hurts |
| [A harness for every task](https://claude.dev/blog/a-harness-for-every-task-dynamic-workflows-in-claude-code/) | Anthropic, Jun 2026 | Free | fetched | Six workflow patterns and named failure modes |
| [Anthropic engineering index](https://www.anthropic.com/engineering) | Anthropic | Free | index fetched; most bodies not | Context engineering, tools, evals, agent memory, containment, Managed Agents |
| [When AI builds itself](https://www.anthropic.com/institute/recursive-self-improvement) | Anthropic, updated Sep 2026 | Free | fetched | Anthropic's internal adoption numbers and their caveats |
| [Agentic Engineering Patterns](https://simonwillison.net/guides/agentic-engineering-patterns/) | Simon Willison, from Feb 2026 | Free | fetched | The best free practitioner guide: TDD, manual testing, subagents |
| [How StrongDM's AI team build serious software](https://simonwillison.net/2026/Feb/7/software-factory/) | Simon Willison, Feb 2026 | Free | fetched | The clearest outside account of the software factory |
| [Software Factories and the Agentic Moment](https://factory.strongdm.ai/) | StrongDM, Feb 2026 | Free | fetched (sub-pages not) | The primary factory description |
| [Attractor specification](https://github.com/strongdm/attractor/blob/main/attractor-spec.md) | StrongDM | Free | fetched (last 2.5% unread) | Engine semantics for a graph runner |
| [The Five Levels](https://www.danshapiro.com/blog/2026/01/the-five-levels-from-spicy-autocomplete-to-the-software-factory/) | Dan Shapiro, Jan 2026 | Free | fetched | The Level 0 to 5 vocabulary |
| [Built by Agents, Tested by Agents, Trusted by Whom?](https://law.stanford.edu/2026/02/08/built-by-agents-tested-by-agents-trusted-by-whom/) | Stanford CodeX, Feb 2026 | Free | search | Critique of the dark factory |
| [3 Years of Graph Engineering with LangGraph](https://www.langchain.com/blog/3-years-of-graph-engineering-with-langgraph) | LangChain, Jul 2026 | Free | fetched | Definition and lineage of the term |
| [How to implement graph engineering](https://www.qawolf.com/blog/how-to-implement-graph-engineering-5-composable-patterns) | QA Wolf, Jul 2026 | Free | fetched | Practical rules per pattern, loop and router pathologies |
| [Harness engineering memo](https://www.martinfowler.com/articles/exploring-gen-ai/harness-engineering-memo.html) | Birgitta Böckeler, Feb and Apr 2026 | Free | search | Guides (feedforward) and sensors (feedback) |
| [Harness engineering: leveraging Codex](https://openai.com/index/harness-engineering/) | OpenAI, Feb 2026 | Free | search | A million lines across 1,500 PRs built by agents |
| [Ralph Wiggum as a "software engineer"](https://ghuntley.com/ralph/) | Geoffrey Huntley, Jul 2025 | Free | fetched | The Ralph loop |
| [Agentic Coding Recommendations](https://lucumr.pocoo.org/2025/6/12/agentic-coding.md) and [The Coming Loop](https://lucumr.pocoo.org/2026/6/23/the-coming-loop/) | Armin Ronacher, 2025 to 2026 | Free | search | Tooling advice from a daily Claude Code user |
| [Welcome to Gas Town](https://steve-yegge.medium.com/welcome-to-gas-town-4f25ee16dd04) | Steve Yegge, Jan 2026 | Medium, possibly metered | secondary only | Fleet orchestration of many Claude Code instances |
| [AGENTS.md outperforms skills in our agent evals](https://vercel.com/blog/agents-md-outperforms-skills-in-our-agent-evals) | Vercel, Jan 2026 | Free | fetched | The under-triggering evidence |
| [ToxicSkills](https://snyk.io/blog/toxicskills-malicious-ai-agent-skills-clawhub/) | Snyk, Feb 2026 | Free | fetched | Malicious skills in public registries; vendor study |
| [CSA note on auto-mode prompt injection](https://labs.cloudsecurityalliance.org/research/csa-research-note-claude-code-automode-prompt-injection-2026/) | Cloud Security Alliance, Sep 2026 | Free | fetched | The main 2026 security critique |
| [What is loop engineering?](https://newsletter.pragmaticengineer.com/p/what-is-loop-engineering) | Gergely Orosz, Jul 2026 | Paid after preview | preview read | History of loops and a practitioner survey |
| [Latent Space](https://www.latent.space/) | swyx and Alessio | Freemium | fetched | Newsletter and podcast for AI engineers |
| [Simon Willison's agentic engineering tag](https://simonwillison.net/tags/agentic-engineering/?page=1) | Simon Willison | Free | search | The most consistent free running record of practice |

### Videos, talks and podcasts (all free to watch unless noted)

URLs come from indexing pages; items marked "weak" or "unconfirmed" need a manual title search. "Older" marks 2025 material that is still foundational.

**Anthropic, Code with Claude 2026** ([playlist](https://www.youtube.com/playlist?list=PLmWCw1CzcFim2obQ-w3ohbULOfwp5lApR); the event date is given as 6 May 2026 by InfoQ and "this week" in a 12 May Anthropic recap)

| Video | Speaker | Length | Why watch |
|---|---|---|---|
| [Opening Keynote](https://www.youtube.com/watch?v=GMIWm5y90xA) | Cat Wu, Boris Cherny and others | 47:29 | What Anthropic shipped in 2026 |
| [What's new in Claude Code](https://www.youtube.com/watch?v=IMZa42k6L6M) | Dickson Tsai | 24:55 | Fastest way to get current on the product |
| [Getting to production faster with Claude Managed Agents](https://www.youtube.com/watch?v=E9gaQHrw_rg) | Jess Yan, Lance Martin | 17:25 | Hosted multi-agent orchestration |
| [Running an AI-native engineering org](https://www.youtube.com/watch?v=igO8iyca2_g) | not listed | 28:37 | Skills architecture and team practice |
| [Caching, harnesses, and advisors at GitHub scale](https://www.youtube.com/watch?v=y5TmF_6o6xk) | Mario Rodriguez, Brad Abrams | 26:15 | Cost design for long-running agents |
| [The expanding toolkit](https://www.youtube.com/watch?v=KLCuxMDZSDg) | not listed | 21:22 | Which older scaffolding can be dropped |
| [The thinking lever](https://www.youtube.com/watch?v=OXJO4LldSnc) | not listed | 24:01 | Prompting, effort and model selection |
| [Evaluating and improving Replit Agent at scale](https://www.youtube.com/watch?v=snroDwX1-JU) | Replit | 27:42 | Evals for a production coding agent (title-level) |
| [Giving coding agents their own computers](https://www.youtube.com/watch?v=BbYSGxtsMic) | Cursor | 14:35 | Cloud sandbox design |
| [Mastering Claude Code in 30 minutes](https://www.youtube.com/watch?v=6eBSHbLKuN0) | Boris Cherny, May 2025 (older) | about 30 min | The most-watched primer |

**Conference talks**

| Video | Speaker, event | Length | Why watch |
|---|---|---|---|
| [Don't Build Agents, Build Skills Instead](https://www.youtube.com/watch?v=CEvIs9y1uog) | Barry Zhang and Mahesh Murag, AI Engineer Code Summit 2025 (older) | not confirmed | The foundational Skills talk |
| [Claude Agent SDK, full workshop](https://www.youtube.com/watch?v=TqC1qOfiVcQ) | Thariq Shihipar, AI Engineer | about 1h52m | The hands-on video for building a harness on the SDK |
| [No Vibes Allowed: context engineering for complex codebases](https://ai.engineer/talks/rmvDxxNubIg-context-engineering-for-complex-codebases) | Dex Horthy, AI Engineer Code 2025 (older) | 20:31 | Research, plan, implement with subagents |
| [Everything We Got Wrong About Research-Plan-Implement](https://youtu.be/YwZR6tc7qYg) | Dex Horthy, MLOps Community, Mar 2026 | not seen | His own revision of the method |
| [Why Software Factories Fail](https://ai.engineer/talks/Ib5GBkD555M-why-software-factories-fail) | Dex Horthy, AI Engineer World's Fair 2026 | 19:18 | Failure modes from a practitioner (title-level) |
| [The Great Loops Debate](https://ai.engineer/talks/c35YoMdnI78-great-loops-debate) | Horthy, Huntley, Livingstone, Pstrucha, AI Engineer 2026 | 1:00:16 | Ralph loops against orchestration |
| [Claude for long-horizon tasks](https://ai.engineer/talks/9QebvrrY3KY-claude-long-horizon-tasks) | Lance Martin, AI Engineer 2026 | 25:19 | Long-running agent design from Anthropic (title-level) |
| [Rethinking Claude Code Best Practices](https://ai.engineer/talks/vlfCjWuv4es-rethinking-claude-code-best-practices) | Lydia Hallie, AI Engineer 2026 | 18 min | Current official advice (title-level) |
| [How to Build a Software Factory That Improves Itself](https://ai.engineer/talks/nKjPBAw_N_0-build-software-factory-that-improves-itself) | Zach Lloyd, AI Engineer 2026 | 22 min | One of few talks with software factories as the subject |
| [Decoupling the Brain from the Hands](https://ai.engineer/talks/Uv0nAf_7tyU-decoupling-brain-from-hands-claude-managed-agents) | Anthropic, AI Engineer 2026 | 17:39 | Managed Agents workshop, part 1 of 4 |
| [Your Sub-Agents Are a Distributed System](https://ai.engineer/talks/DxP5aW4VknQ-your-sub-agents-are-distributed-system-treat) | Girish Konda, AI Engineer 2026 | 23 min | Orchestration as distributed systems (title-level) |
| [Your Spec Has Bugs](https://ai.engineer/talks/0EnLxIbAvYk-your-spec-has-bugs-catch-them-before) | Rajath Mahendrappa Kotyal, AI Engineer 2026 | 8 min | Spec review before coding (title-level) |
| [Merge Is the Bottleneck](https://ai.engineer/talks/TlOAhw9t5DA-merge-is-bottleneck) | Prasanna Sankar, AI Engineer 2026 | 20 min | Where the constraint moved (title-level) |
| [Your SKILL.md Is 70% Stuff the Model Already Knows](https://ai.engineer/talks/yzx4IuEh_tU-your-skill-md-is-70-stuff-model) | Nikolay Petrov, AI Engineer 2026 | 14 min | Skill concision (title-level) |
| [You Can't Tell What an Agent Skill Will Do by Reading It](https://ai.engineer/talks/_7P580m4kPY-you-cant-tell-what-agent-skill-will) | Roey Ben Chaim, AI Engineer 2026 | 15 min | Skill supply-chain risk (title-level) |
| [Agents Made Code Free. Maintaining It Didn't Get Cheaper.](https://ai.engineer/talks/oeknLUsN_GE-agents-made-code-free-maintaining-it-didnt) | Dmitry Buykin, AI Engineer 2026 | 18 min | Maintenance cost at an enterprise (title-level) |
| [2026 in LLMs (so far)](https://www.youtube.com/watch?v=GAkIytR7vcc) | Simon Willison, WeAreDevelopers, Sep 2026 | not stated | Where dark factories sit in the year's story |
| [Software Is Changing (Again)](https://www.youtube.com/watch?v=LCEmiRjPEtQ) | Andrej Karpathy, YC, Jun 2025 (older) | about 39 min | Common vocabulary |
| [Unhobbling Claude](https://www.youtube.com/watch?v=FlHfhwQaAFM) | Thariq Shihipar, Navigate 2026 | not confirmed | Building an effective harness with Claude |

**Practitioners, podcasts and long interviews**

| Video or episode | Speaker, show, date | Length | Why watch |
|---|---|---|---|
| [Full Walkthrough: Workflow for AI Coding](https://youtu.be/-QFHIoCo-Ko) | Matt Pocock, Apr 2026 | about 2 hours | The most complete practitioner workflow: grill-me, PRDs, vertical-slice issues, AFK loops, TDD; argues against pure spec-to-code |
| [Real-world feature build with Claude Code](https://www.aihero.dev/real-world-feature-build-with-claude-code) | Matt Pocock, Mar 2026 | not stated | Unscripted build with Ralph and QA loops |
| [Building Claude Code with Boris Cherny](https://youtu.be/julbw1JuAz0) | The Pragmatic Engineer, Mar 2026 | about 1h37m | The most engineering-detailed Cherny interview |
| [Head of Claude Code: what happens after coding is solved](https://youtu.be/We7BZVKbCVw) | Lenny's Podcast, Feb 2026 | about 1h27m | Product and career implications |
| [An AI state of the union](https://youtu.be/wc8FBhQtdsA) | Simon Willison on Lenny's Podcast, Apr 2026 | about 1h38m | The clearest long explanation of dark factories from outside the vendors |
| [Inside Claude Code With Its Creator](https://youtu.be/PQU9o_5rHC4) | Y Combinator, Feb 2026 | not seen | Building Claude Code |
| [Boris Cherny: We Cut 80% of Claude Code's Prompt](https://www.youtube.com/watch?v=qyPCVqFUyDo) | Y Combinator, mid-2026 (dates conflict) | not seen | Deleting scaffolding for a newer model |
| [Boris Cherny at Sequoia AI Ascent 2026](https://www.youtube.com/watch?v=SlGRN8jh2RI) | Sequoia, May 2026 | about 24 min | The "coding is largely solved" position |
| [Inventing the Ralph Wiggum Loop](https://devinterrupted.substack.com/p/inventing-the-ralph-wiggum-loop-creator) | Geoffrey Huntley, Dev Interrupted, Jan 2026 | 58 min | The technique from its originator |
| [Gas Town, Beads, and the Rise of Agentic Development](https://softwareengineeringdaily.com/podcasts/gas-town-beads-and-the-rise-of-agentic-development-with-steve-yegge/) | Steve Yegge, Software Engineering Daily, Feb 2026 | not stated | Multi-agent coordination |
| [Claude Code: Anthropic's Agent in Your Terminal](https://www.youtube.com/watch?v=zDmW5hJPsvQ) | Latent Space, May 2025 (older) | about 71 min | Design philosophy |
| [Latent Space with Thariq Shihipar](https://latent.space/p/thariq) | Latent Space, Sep 2026 | not opened | Mods, mutable software, agent security |
| [Karpathy: AGI is still a decade away](https://www.dwarkesh.com/p/andrej-karpathy) | Dwarkesh Podcast, Oct 2025 (older) | about 2.5 h | The sceptical case; predates the November 2025 inflection |
| "'Coding Is Solved' Is a Lie" | ThePrimeagen, Jun 2026 | URL unconfirmed | Sceptical counterweight to the Cherny interviews |

No public recorded talk by StrongDM or by Dan Shapiro was found; the dark-factory material reaches video almost entirely through Willison, Horthy, Huntley and Yegge. The channels that carry most verified current material are [Anthropic](https://www.youtube.com/@anthropic-ai), [AI Engineer](https://ai.engineer/talks) (1,508 indexed talks, of which the research saw 36), Lenny's Podcast, The Pragmatic Engineer, Latent Space and Y Combinator; Matt Pocock and IndyDevDan are the most cited hands-on practitioners.

### Official documentation (all free)

Claude Code doc URLs are given in `.md` form; dropping `.md` gives the HTML page. "P" means the page was fetched and read (some truncated at 100,000 characters); "I" means the URL and description come from the vendor's own index and the page was not opened.

**Claude Code**

| Page | Covers | Verif. |
|---|---|---|
| [Docs index](https://code.claude.com/docs/llms.txt) | Machine-readable list of all 204 pages | P |
| [Best practices](https://code.claude.com/docs/en/best-practices.md) | Deterministic versus advisory instructions, checks, unattended runs, what to stop doing | P |
| [Extend Claude Code](https://code.claude.com/docs/en/features-overview.md) | When to use CLAUDE.md, skills, subagents, hooks, MCP, plugins | P |
| [Headless](https://code.claude.com/docs/en/headless.md) | `claude -p`, `--bare`, output formats, `--json-schema`, `--max-budget-usd` | P |
| [Permission modes](https://code.claude.com/docs/en/permission-modes.md) | The six modes and auto mode's default rules | P (truncated) |
| [Sandboxing](https://code.claude.com/docs/en/sandboxing.md) | OS-level sandbox for shell commands | P (truncated) |
| [Hooks reference](https://code.claude.com/docs/en/hooks.md) | 33 events, handler types, exit code 2 | P (first 100k of 294k characters) |
| [Skills](https://code.claude.com/docs/en/skills.md) | SKILL.md, frontmatter, listing budget, compaction | P (truncated) |
| [Plugin evals](https://code.claude.com/docs/en/plugin-evals.md) | `claude plugin eval`, graders, CI gating | P |
| [Plugin security](https://code.claude.com/docs/en/plugins/security.md) | Trust decisions before installing | P |
| [Subagents](https://code.claude.com/docs/en/sub-agents.md) | Custom subagents, fork mode, nesting, isolation | P (truncated) |
| [Run agents in parallel](https://code.claude.com/docs/en/agents.md) | The five approaches compared | P |
| [Dynamic workflows](https://code.claude.com/docs/en/workflows.md) | Script API, limits, resume, cost controls | P |
| [Agent teams](https://code.claude.com/docs/en/agent-teams.md) | Lead, teammates, task list, mailbox; experimental | P |
| [Goal](https://code.claude.com/docs/en/goal.md) | `/goal` completion conditions | P |
| [Memory](https://code.claude.com/docs/en/memory.md) | CLAUDE.md, rules, AGENTS.md support, auto memory | P |
| [Model configuration](https://code.claude.com/docs/en/model-config.md) | Aliases, effort, context | P (truncated) |
| [Costs](https://code.claude.com/docs/en/costs.md) | Benchmarks, spend controls, token reduction | P |
| [Cloud scheduled tasks](https://code.claude.com/docs/en/routines.md) | Schedule, API and GitHub triggers; research preview | P (partly) |
| [Cloud sessions](https://code.claude.com/docs/en/claude-code-on-the-web.md) | `--cloud`, `--teleport`, auto-fix PRs | P |
| [Changelog](https://code.claude.com/docs/en/changelog.md) | Release notes; latest seen 2.1.325 (13 Nov 2026) | P (newest 8% only) |
| [Worktrees](https://code.claude.com/docs/en/worktrees.md), [Checkpointing](https://code.claude.com/docs/en/checkpointing.md), [GitHub Actions](https://code.claude.com/docs/en/github-actions.md), [Code Review](https://code.claude.com/docs/en/code-review.md), [Monitoring](https://code.claude.com/docs/en/monitoring-usage.md), [Sandbox environments](https://code.claude.com/docs/en/sandbox-environments.md), [Settings reference](https://code.claude.com/docs/en/settings-reference.md), [CLI reference](https://code.claude.com/docs/en/cli-reference.md) | As named | I |

**Agent SDK and Claude Developer Platform**

| Page | Covers | Verif. |
|---|---|---|
| [Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview.md) | "Claude Code as a library"; terms and branding rules | P |
| [Subagents in the SDK](https://code.claude.com/docs/en/agent-sdk/subagents) | `AgentDefinition`, caps, budget, resume | P |
| [Structured outputs](https://code.claude.com/docs/en/agent-sdk/structured-outputs.md), [Permissions](https://code.claude.com/docs/en/agent-sdk/permissions.md), [Hooks](https://code.claude.com/docs/en/agent-sdk/hooks.md), [Sessions](https://code.claude.com/docs/en/agent-sdk/sessions.md), [Cost tracking](https://code.claude.com/docs/en/agent-sdk/cost-tracking.md), [Secure deployment](https://code.claude.com/docs/en/agent-sdk/secure-deployment.md) | SDK reference areas | I |
| [Models overview](https://platform.claude.com/docs/en/models/overview) | Line-up, IDs, context, prices, retirement dates | P |
| [Pricing](https://platform.claude.com/docs/en/about-claude/pricing) | All price tables, caching, batch, fast mode | P |
| [Release notes](https://platform.claude.com/docs/en/release-notes/overview) | Dated platform changes (entries after 16 April from a summarised read) | P |
| [Model deprecations](https://platform.claude.com/docs/en/about-claude/model-deprecations) | Lifecycle dates | P |
| [Managed Agents overview](https://platform.claude.com/docs/en/managed-agents/overview) and [Multiagent orchestration](https://platform.claude.com/docs/en/managed-agents/multiagent-orchestration) | Hosted harness; beta | P (second partly) |
| [Agent Skills overview](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview) and [Skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices) | Skills on the API; authoring guidance | P |
| [Prompting best practices](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices) | Includes an "Agentic systems" section on state, multi-window work and test hardcoding | P |
| [Memory tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/memory-tool) | Documents a multi-session software development pattern | P |
| [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching), [Effort](https://platform.claude.com/docs/en/build-with-claude/effort), [Compaction](https://platform.claude.com/docs/en/build-with-claude/compaction), [Structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs) | As named | P (some truncated) |
| [Claude Cookbook](https://platform.claude.com/cookbook) | Recipes including "Orchestrate subagents at scale with dynamic workflows" and "Budgets: cap what a session can spend" | P |
| [System cards index](https://www.anthropic.com/system-cards) | All model system cards; individual Claude 5 cards were not read | P |

**Open standards and other vendors**

| Page | Covers | Verif. |
|---|---|---|
| [Agent Skills specification](https://agentskills.io/specification) | The SKILL.md format | P |
| [MCP specification](https://modelcontextprotocol.io/specification/latest) | Schema revision 2026-07-28; Tasks, Skills over MCP, MCP Apps extensions | P |
| [AGENTS.md](https://agents.md/) | Open instruction format; over 60,000 projects | P |
| [A2A protocol](https://a2a-protocol.org/latest/) | Agent-to-agent interoperability, v1.0 | P |
| [Agentic AI Foundation](https://aaif.io/about) | Hosts MCP, AGENTS.md, A2A, goose and now Agent Skills | P |
| [LangGraph](https://docs.langchain.com/oss/python/langgraph/overview) | Durable graph runtime, interrupts, checkpointers | P |
| [OpenAI Codex docs](https://learn.chatgpt.com/docs) | Codex surfaces, AGENTS.md, skills, subagents, sandboxing, hooks | P (landing only) |
| [GitHub Spec Kit](https://github.com/github/spec-kit) | Constitution, specify, plan, tasks, implement commands | P |
| [Amazon Kiro](https://kiro.dev/docs/) | Specs as a product primitive | P (landing only) |
| [Google ADK](https://adk.dev/) and [Microsoft Agent Framework](https://learn.microsoft.com/en-us/agent-framework/overview/agent-framework-overview) | Graph-based workflows in competing frameworks | P (landing only) |

The vendors have converged on the same primitives (AGENTS.md, skills, subagents, hooks, MCP, sandboxing, cloud agents, scheduled runs). What competitors document and Claude Code does not is a spec file format as a product primitive (Kiro, Spec Kit), explicit durable graph runtimes (LangGraph, ADK, Microsoft Agent Framework) and A2A interoperability. What Claude Code documents and the competitor landing pages did not show is a classifier-based default permission mode, script-defined workflows up to 1,000 agents, plugin evals and mods. The comparison is weak evidence because only landing pages were read for most vendors.

## A recommended learning path in seven stages

No source publishes a validated curriculum; this order is a synthesis. It places the evidence and failure literature before the factory material on purpose, because every factory write-up assumes strong automated verification and the failure literature explains why.

| Stage | Goal | Read or watch | Access |
|---|---|---|---|
| 1. Orientation | Know the product as it is now | Anthropic Academy: Claude Code 101, then Claude Code in Action; the [best-practices page](https://code.claude.com/docs/en/best-practices.md); "What's new in Claude Code" (CwC 2026); "Mastering Claude Code in 30 minutes" | Free |
| 2. Disciplined single-agent work | Get reliable results from one session | Willison's [Agentic Engineering Patterns](https://simonwillison.net/guides/agentic-engineering-patterns/) parts 1 to 3; Ronacher's recommendations; Matt Pocock's two-hour walkthrough; optionally *Beyond Vibe Coding* or *Vibe Coding* | Free; books paid |
| 3. How agents and extensions work | Understand loops, skills, hooks and subagents | [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents); ReAct and SWE-agent; [Extend Claude Code](https://code.claude.com/docs/en/features-overview.md); the skills and hooks docs; "Don't Build Agents, Build Skills Instead"; the Agent SDK workshop | Free |
| 4. Context and harness engineering | Design what surrounds the model | Anthropic's context-engineering and long-running harness posts; [Harness design](https://www.anthropic.com/engineering/harness-design-long-running-apps); Böckeler's harness engineering; OpenAI's harness post; Horthy's two talks | Free |
| 5. Evidence and limits | Calibrate expectations | SWE-bench; METR time horizon and the February 2026 uplift update; MAST; the [auto mode post](https://www.anthropic.com/engineering/claude-code-auto-mode); the CSA injection note; "Why Software Factories Fail" | Free |
| 6. Loops and multi-agent | Run unattended and in parallel | Huntley's Ralph post and interview; [Building multi-agent systems](https://claude.com/blog/building-multi-agent-systems-when-and-how-to-use-them); [A harness for every task](https://claude.dev/blog/a-harness-for-every-task-dynamic-workflows-in-claude-code/); the [C compiler post](https://www.anthropic.com/engineering/building-c-compiler); the workflows and headless docs; "The Great Loops Debate" | Free |
| 7. Factories | Build and judge a graph pipeline | [factory.strongdm.ai](https://factory.strongdm.ai/); Willison on StrongDM and the Stanford critique; the [Attractor spec](https://github.com/strongdm/attractor/blob/main/attractor-spec.md); Shapiro's five levels; Kilroy and Fabro source; the LangChain and QA Wolf graph-engineering posts; Willison on Lenny's Podcast; Yegge's Gas Town series | Free |

## Paid or inaccessible resources

This section merges the corresponding sections of all eight notes files. Nothing here was read in full. Descriptions come from blurbs, catalog pages, search results or free previews. Prices are given only where a source showed one.

### Paid books

| Title | Author / publisher | URL | Price or access | Reportedly covers | Barrier |
|---|---|---|---|---|---|
| Vibe Coding | Gene Kim and Steve Yegge / IT Revolution | https://www.simonandschuster.co.uk/books/Vibe-Coding/Gene-Kim/9781966280033 | Paid; price not captured | Production software with chat and agents; FAAFO framing; Amodei foreword | Paid |
| Beyond Vibe Coding | Addy Osmani / O'Reilly | https://www.oreilly.com/library/view/beyond-vibe-coding/9798341634749 | Paid; O'Reilly subscription | Goals and constraints, critical review, multi-agent systems, security | Paid |
| AI Engineering | Chip Huyen / O'Reilly | https://www.oreilly.com/library/view/ai-engineering/9781098166298/ | Paid; O'Reilly subscription | Evaluation, prompting, RAG, agents, finetuning, architecture | Paid |
| Agentic Coding with Claude Code | Eden Marco / Packt | https://www.packtpub.com/en-us/product/agentic-coding-with-claude-code-9781806022588 | Paid; price not captured | Context engineering, MCP, plugins, GitHub automation, subagents | Paid; Packt page returned HTTP 403 |
| Build with Claude Code | Taeho Jo / Packt | https://www.oreilly.com/library/view/-/9781807781798/ | Paid | Testing, improving and deploying generated apps | Paid; not fetched |
| Claude Code: Up and Running | Ken Kousen / O'Reilly | https://www.oreilly.com/library/view/claude-code-up/0642572388782/ | Paid; forthcoming January 2027 | CLAUDE.md loading rules, headless mode, undocumented details | Paid; HTTP 403 on fetch |
| Vibe Engineering | Lelek and Skowroński / Manning | https://manning.com/books/vibe-engineering | $55.99 ebook, $69.99 print (40% off shown); Manning subscription $19.99 to $24.99 per month | Testing, validation, refactoring, deployment, legacy modernisation, teams | Paid |
| Spec-Driven Development | Hari Krishnan / Manning | https://manning.com/books/spec-driven-development | $49.99 ebook list ($29.99 shown) | Specs as control surface, Spec Kit, OpenSpec, autonomous iteration | Paid; 40% complete |
| Claude at Work | Elton Stoneman / Manning | https://manning.com/books/claude-at-work | $47.99 ebook list ($28.79 shown) | Claude Code and Cowork, BDD/TDD in parallel workstreams, skills, token cost | Paid; 42% complete |
| Build an AI Agent (From Scratch) | Hur and Song / Manning | https://www.manning.com/books/build-an-ai-agent-from-scratch | $47.99 ebook list ($28.79 shown) | Agent loop, context, tools, memory, MCP, sandboxing, A2A, evals | Paid |
| Crack Any Codebase with AI | Manning (author not captured) | https://manning.com/books/crack-any-codebase-with-ai | Paid early access | Code comprehension with agents | Paid; not fetched |
| Designing AI Agents | Manning (author not captured) | https://www.manning.com/books/designing-ai-agents | Paid early access | Agent design | Paid; not fetched |
| Context Engineering | Manning (details not captured) | https://manning.com/books/context-engineering | Paid | Title only | Paid; not fetched |
| Process Over Magic | Uberto Barbini / Pragmatic | https://ingramacademic.com/products/process-over-magic-beyond-vibe-coding-9798888652008 | Paid | Process control while prototyping with AI | Paid |
| The Developer's Guide to AI | Orshalick, Reghunadh, Thompson / No Starch | https://www.oreilly.com/library/view/the-developers-guide/0642572230333/ | $49.99 to $59.99 | LLMs, prompting, RAG, fine-tuning, agents | Paid |
| The Definitive Guide to Claude Code | Andreas Horn (publisher not confirmed) | https://www.booktopia.com.au/the-definitive-guide-to-claude-code-andreas-horn/ebook/9781807780302.html | Paid ebook | Title only | Paid; retailer listing only, details unverified |
| Claude Code Handbook for Software Engineers | Leanpub (author not captured) | https://leanpub.com/claudecodehandbookforsoftwareengineers | Leanpub pricing | Title only | Paid; not fetched |
| Claude Code: Agentic Coding (book or video) | Packt | https://www.packtpub.com/product/claude-code-agentic-coding/9781808349898 | Paid; price not seen | Unknown | Paid; low priority |

### Paid courses, workshops and gated video

| Title | Author / publisher | URL | Price or access | Reportedly covers | Barrier |
|---|---|---|---|---|---|
| Claude Code (course) | Lydia Hallie / Frontend Masters | https://frontendmasters.com/courses/claude-code/ | Subscription; price not captured | 1h56m, published 20 May 2026 | Paid |
| Building Apps and AI Agents with Claude Code | Ryan Ahmed / Coursera | https://www.coursera.org/learn/building-apps-ai-agents-claude-code | Coursera model; price not captured | Beginner, about 9 hours | Paid or audit; not fetched |
| Mastering Claude Code: From Setup to Real Projects | Voroniuk and Vasyliev / Coursera | https://www.coursera.org/programs/wake-forest-universi-google-learning-program-fldtq/learn/mastering-claude-code-from-setup-to-real-projects | Coursera model | Updated May 2026 | Paid or audit; program-gated URL |
| Udemy Claude Code courses (Frank Kane and others) | Udemy | https://www.udemy.com/course/anthropic-claude-code/ | Paid; one course notes $10 to $20 extra in API credits | Hands-on Claude Code; Kane's course updated April 2026 | Paid; which URL is Kane's was not confirmed |
| Claude Harness Engineering | Udacity | https://www.udacity.com/course/claude-harness-engineering--cd15315 | Udacity subscription | Title only; the only course found named for harness engineering | Paid; not fetched |
| Claude Code Bootcamp | Zero To Mastery | https://zerotomastery.io/courses/claude-code-bootcamp/ | Subscription | Title only | Paid; not fetched |
| AI Coding Crash Course | Matt Pocock / AI Hero | https://www.aihero.dev/workshops/ai-coding-crash-course | $299 full price; $99 for previous cohort members; a $199 offer ended 24 August 2026 | Structured version of his AI coding workflow | Paid; not accessed |
| Claude Code for Real Engineers (cohort) | Matt Pocock / AI Hero | Promoted on https://www.aihero.dev/real-world-feature-build-with-claude-code | Paid cohort; price not shown | Grill-me, PRDs, Ralph loops, QA | Paid; a third-party reseller page exists and should not be used |
| Tactical Agentic Coding | IndyDevDan | Official page not found (reportedly agenticengineer.com) | Paid; a reseller shows $1,997 list and a $49 "sale" that looks like unauthorised resale | 14 modules, about 6.5 hours, production agentic engineering (reseller description) | Paid; official price unconfirmed |
| Dynamous community / agentic coding course | Cole Medin | Not found | Unknown | Unknown | No results; unverified |
| Agentic Coding and Workflows for Developers | Dan Mason / Maven | https://maven.com/dan-mason/agentic-coding-and-workflows | Paid cohort; price not seen | Unknown | Paid; low priority |
| "From Vibe Code to Fleet Mode" and the talk introducing Gas City | Steve Yegge / IT Revolution | https://videos2.itrevolution.com/watch/1184927954/ ; https://reader.itrevolution.com/library/authors/steve-yegge | Login wall; pricing not shown | Fleets of autonomous agents; Gas City as SDK successor to Gas Town | Login wall |
| Live with Tim O'Reilly: A Conversation with Steve Yegge | O'Reilly | https://www.oreilly.com/videos/-/0642572330194/ | O'Reilly subscription; March 2026, 57 min | Gas Town as a proof of concept he warned people not to use | Likely subscription; not accessed |
| Anthropic Academy lesson content (Claude Code 101, Claude Code in Action, subagents, agent skills, MCP Advanced Topics, Building with the Claude API and 17 others) | Anthropic / Skilljar | https://anthropic.skilljar.com/ | Free with a Skilljar account | First-party courses on Claude Code, subagents, skills, MCP and the API | Login wall; only the public catalog was read |

### Paywalled, metered or login-walled articles and newsletters

| Title | Author / publisher | URL | Price or access | Reportedly covers | Barrier |
|---|---|---|---|---|---|
| What is loop engineering? | Gergely Orosz / The Pragmatic Engineer (14 Jul 2026) | https://newsletter.pragmaticengineer.com/p/what-is-loop-engineering | Paid subscribers; price not shown | Ralph history, `/goal` and `/loop` timeline, about 210 practitioner replies; paid part begins at detailed examples | Free preview read; remainder paywalled |
| How Claude Code is built | The Pragmatic Engineer (with Boris Cherny and Sid Bidasaria) | https://newsletter.pragmaticengineer.com/p/how-claude-code-is-built | Substack; possibly subscriber-only | Engineering internals of Claude Code | Not opened; possible paywall |
| Latent Space Pro | Latent Space | https://www.latent.space/ | Paid tier; price not shown | Full weekday AI News by email | Subscriber-only |
| Why Writing Skills for Your AI Assistants Is Often a Mistake | Level Up Coding (Medium) | https://levelup.gitconnected.com/why-writing-skills-for-your-ai-assistants-is-often-a-mistake-f8ece70d5f2e | Medium member-only; price not shown | A critique of putting guidance into skills | Paywalled; not opened |
| Spec-Driven Development Frameworks, a Year Later | Level Up Coding (Medium) | https://levelup.gitconnected.com/spec-driven-development-frameworks-a-year-later-pattern-families-measurements-and-a-choice-matrix-125bcddf1e64 | Medium member-only; price not shown | One-year retrospective with measurements and a selection matrix | Paywalled; not opened |
| From One Agent to an Orchestra: How Workflow and ultracode Work in Claude Code | Level Up Coding (Medium) | https://levelup.gitconnected.com/claude-code-workflow-and-ultracode-multi-agent-orchestration-from-the-inside-12b42ba37e64 | Medium; possibly metered | Internals of the Workflow tool and ultracode | Not attempted |
| I tried both ways to let Claude Code run alone, only one actually works | Level Up Coding (Medium) | https://levelup.gitconnected.com/i-tried-both-ways-to-let-claude-code-run-alone-only-one-actually-works-3da5e8a02dbe | Medium member-only; price not shown | Comparison of two unattended-run approaches (apparently Stop-hook loop and `/goal`) | Paywalled; not attempted |
| Ralph Loop: the $297 AI coding trick Anthropic just made official | Towards AI (Medium) | https://pub.towardsai.net/ralph-loop-the-297-ai-coding-trick-anthropic-just-made-official-e8d1772d403f | Medium member-only; price not shown | The Ralph loop and Anthropic's plugin; the title implies a run cost | Paywalled; not attempted |
| Developers think AI makes them 20% faster. The data still can't prove it | Level Up Coding (Medium) | https://levelup.gitconnected.com/developers-think-ai-makes-them-20-faster-the-data-still-cant-prove-it-2ae835e55805 | Medium member-only; price not shown | Sceptical reading of METR and other productivity data | Paywalled; not attempted |
| Graph Engineering for AI Coding Agents: Beyond Prompt Loops | @phoenixarjun007 / Medium | https://medium.com/@phoenixarjun007/graph-engineering-for-ai-coding-agents-beyond-prompt-loops-dd74bc1c4608 | Medium; possibly metered | Graph engineering applied to coding agents | Not attempted |
| Spec-Driven Development Is Eating Software Engineering: A Map of 30+ Agentic Coding Frameworks | @visrow / Medium | https://medium.com/@visrow/spec-driven-development-is-eating-software-engineering-a-map-of-30-agentic-coding-frameworks-6ac0b5e2b484 | Medium; possibly metered | A map of 30+ frameworks; may cover Task Master and OpenHands | Not attempted |
| Coding agent harness comparison 2026 | Tech Stackups (Medium) | https://medium.com/tech-stackups/coding-agent-harness-comparison-2026-claude-code-codex-amp-opencode-gemini-cli-pi-command-ba441d499bc3 | Medium; possibly member-only | Side-by-side harness comparison; a free copy appears at https://techstackups.com/comparisons/coding-agent-harness-comparison-2026/ | Not fetched |
| Welcome to Gas Town (original) | Steve Yegge / Medium | https://steve-yegge.medium.com/welcome-to-gas-town-4f25ee16dd04 | Medium; possibly metered | Gas Town and Beads orchestration | Not fetched; read through secondary sources only |
| FORGET Loop Engineering. Graph Engineering is about THIS | Gao Dalie / Substack | https://gaodalie.substack.com/p/forget-loop-engineering-graph-engineering | Substack; possibly partly subscriber-only | A sceptical take on multi-agent graphs | Not attempted |
| The tweet that started "graph engineering" | Peter Steinberger / X | https://x.com/steipete/status/2078277297791189132 | X login generally needed | "Are we still talking loops or did we shift to graphs yet?" (wording per QA Wolf); would settle the 18 or 20 July date and the reported 2.6M views | Not attempted |
| 2026 Agentic Coding Trends Report (landing page) | Anthropic | https://resources.anthropic.com/2026-agentic-coding-trends-report | Appears to be a lead-capture page | Eight trends and customer case studies | Landing page not attempted; the direct PDF (https://resources.anthropic.com/hubfs/2026%20Agentic%20Coding%20Trends%20Report.pdf) was read |

### Access by request, plan-gated or closed products

| Title | Publisher | URL | Price or access | Reportedly covers | Barrier |
|---|---|---|---|---|---|
| Managed Agents research-preview features (MCP tunnels, dreaming) | Anthropic | https://claude.com/form/claude-managed-agents ; https://platform.claude.com/docs/en/managed-agents/dreams ; https://platform.claude.com/docs/en/agents-and-tools/mcp-tunnels/overview | Access by request; no price shown | Private-network MCP access and background memory consolidation | Gated; pages not fetched |
| Self-hosted Claude Managed Agents | Anthropic | https://platform.claude.com/docs/en/managed-agents/self-hosted | Access by request; "contact your Anthropic account team" | Running the Managed Agents service on your own infrastructure (launched 12 Nov 2026) | Gated; price not public |
| Claude Mythos 5.2 / 5.1 / 5 access and docs | Anthropic | https://support.claude.com/en/articles/14604842 ; https://platform.claude.com/docs/en/models/mythos-5-2/overview | Limited availability to verified organisations; token prices equal Fable ($8/$40 for 5.2) | Restricted-access siblings of the Fable line | Access-gated; not fetched |
| Claude subscription plan pricing (Pro, Max, Ultra, Team, Enterprise) | Anthropic | https://claude.com/pricing | Paid subscriptions; prices not captured | Plan prices and limits that gate cloud sessions, Remote Control, scheduled tasks, Code Review | Not fetched |
| Enterprise-only APIs (Compliance, Enterprise Analytics) | Anthropic | https://platform.claude.com/docs/en/api/compliance ; https://platform.claude.com/docs/en/api/admin/analytics | Enterprise plan only | Audit and per-user usage and cost reporting | Plan-gated; not fetched |
| Amp | Amp (formerly Sourcegraph) | https://github.com/sourcegraph/amp ; https://github.com/ampcode/amp | Commercial; both URLs return 404 | A coding agent often named beside Claude Code and Codex | Closed source |
| Daytona (current product) | Daytona | https://www.daytona.io ; https://github.com/daytona | Closed source since June 2026; pricing not checked | Agent sandbox infrastructure | Closed; partly inaccessible |
| Cursor | Anysphere | https://github.com/cursor/cursor | Commercial, closed source | Agentic IDE | Closed source |
| Devin, Factory (Droid), Tembo, Cosine/Genie | Cognition, Factory, Tembo, Cosine | Listed at https://rywalker.com/research/autonomous-agentic-engineering-tools | Commercial managed platforms; prices not checked | Managed autonomous coding platforms; the listing's author is Tembo's CEO | Paid products; not investigated |
| Conductor | Conductor | No public repository found | Commercial desktop app | Parallel Claude Code session manager | Closed source; not investigated |
| GitHub CLI and authenticated GitHub API | GitHub | https://cli.github.com | Free, but `gh` was not installed and no token was available | Exact activity data beyond the unauthenticated search limit | Tool unavailable during research |

### Free resources that failed to fetch, were truncated or returned errors

| Title | Publisher | URL | What happened | Why it matters |
|---|---|---|---|---|
| System Card: Claude Fable 5.1 and Mythos 5.1 | Anthropic | https://www-cdn.anthropic.com/0339e6a7c5c7b87f5c07798616dc32c215d14235/Claude%20Fable%205.1%20&%20Claude%20Mythos%205.1%20System%20Card.pdf | Exceeded the 10 MB fetch limit | Primary benchmark, autonomy, reward-hacking and injection results |
| System cards for Opus 5, Opus 5.5, Sonnet 5 and Fable/Mythos 5.2 | Anthropic | Sonnet 5: https://www-cdn.anthropic.com/480e0bb54327b9622282e9c39a83a4f490ed377e/Claude%20Sonnet%205%20System%20Card.pdf ; index: https://www.anthropic.com/system-cards | Not fetched; other card URLs not located | Would replace every secondary Claude 5 figure |
| METR time-horizon chart and data file | METR | https://metr.org/time-horizons/ | Page text read; per-model values live in an interactive chart and a YAML file the fetch did not return | Would settle the 12 or 14.5 hour conflict for Opus 4.6 and give 80% horizons |
| Agent Skills client showcase | agentskills.io | https://agentskills.io/clients | Dynamically rendered; no client names returned | Primary source for which tools adopted the standard |
| Claude Code docs truncated at 100,000 characters | Anthropic | https://code.claude.com/docs/en/hooks.md ; .../permission-modes.md ; .../sandboxing.md ; .../skills.md ; .../sub-agents.md ; .../model-config.md | Tails unread (hooks is about 294k characters); includes the sandbox "Security limitations" section and the fork-mode section | Core reference detail |
| Platform docs truncated at 100,000 characters | Anthropic | https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool ; .../build-with-claude/context-editing ; .../build-with-claude/structured-outputs ; .../build-with-claude/prompt-caching ; https://platform.claude.com/llms.txt | Tails unread | Reference detail |
| Claude Code changelog | Anthropic | https://code.claude.com/docs/en/changelog.md | About 1.27M characters; only v2.1.319 to 2.1.325 read | Source of truth for when features shipped; third-party trackers conflict |
| Cloud scheduled tasks; Managed Agents multiagent orchestration | Anthropic | https://code.claude.com/docs/en/routines ; https://platform.claude.com/docs/en/managed-agents/multiagent-orchestration | Output too large; key lines extracted by search; linked "Workflow runs", "Session threads" and "Budgets" pages not opened | Run limits and budget rules |
| Anthropic engineering articles (individual bodies) | Anthropic | https://www.anthropic.com/engineering | Index read (24 of 29 titles); most article bodies not fetched | Primary design rationale |
| ai.engineer talk index and speaker pages | AI Engineer | https://ai.engineer/talks ; https://ai.engineer/orgs/anthropic | Only 36 of 1,508 talks and 6 of 34 Anthropic talks rendered | Many 2026 talks are probably missing from the catalog, including Huntley's "Everything Is a Factory" |
| YouTube pages and the Code with Claude playlist | YouTube | https://www.youtube.com/playlist?list=PLmWCw1CzcFim2obQ-w3ohbULOfwp5lApR | Not opened; IDs come from indexing pages | Lengths, dates and some URLs unverified |
| shanraisshan video index; claude-code-best-practics site; Latent Space episode pages | Various | https://github.com/shanraisshan/claude-code-best-practice/tree/main/videos ; https://claude-code-best-practics.netlify.app ; https://latent.space/p/thariq | Truncated or not opened | Video verification |
| MCP Dev Summit recordings | Linux Foundation | https://mcpdevsummitna26.sched.com/ | Schedules found; no recording links | MCP talks |
| Packt and O'Reilly product pages | Packt; O'Reilly | See book table | HTTP 403 | Book metadata |
| Repositories returning 404 | Various | https://github.com/DeepCreative/dark-factory ; https://github.com/openai/gdpval ; https://github.com/SWE-rebench/SWE-rebench ; https://github.com/nebius/SWE-rebench | Not found (private, deleted or wrong path) | An Attractor implementation and two eval candidates |
| Redirects that resolved | OpenAI; Google; Anthropic | https://developers.openai.com/codex ; https://google.github.io/adk-docs/ ; https://claude.com/blog/a-harness-for-every-task-dynamic-workflows-in-claude-code | Redirected and then read at the new address | Listed for completeness; nothing lost |

### Free and reachable, but not opened

These were out of the research budget, not blocked: Rehberger's original auto-mode disclosure on Embrace The Red (URL not captured); the arXiv papers 2608.21156 (graph engineering), 2605.21384 (SpecBench), 2605.28588 and 2606.01567 (skill injection); the Uvik spec-driven benchmark (https://uvik.net/spec-driven-development-benchmark/); factory.strongdm.ai sub-pages (https://factory.strongdm.ai/products/attractor); the METR limitations note (https://metr.org/notes/2026-01-22-time-horizon-limitations/); the SWE-bench Pro and Terminal-Bench leaderboards (https://labs.scale.com, https://tbench.ai); the Agent SDK changelogs on GitHub; the MCP docs index and Tasks extension pages; the per-model prompting guides on platform.claude.com; Claude Help Center articles on plans and usage credits; and the Claude Code GitHub Actions, worktrees, agent-view, checkpointing and local code-review docs pages.

## What this means for a graph runner built on `claude -p`

This repository's runner already follows most of the consensus design: a plain-Python state graph, a fresh `claude -p` session per node, the repository on disk as the only memory, an orchestrator that owns git and runs the tests itself, bounded loops, a dollar cap, per-node model routing, reviewers that differ from authors, checkpoints after every node and a cheap tracer profile. The notes confirm these choices and point to a specific set of gaps. The recommendations below are inferences from the sources, not tested results.

**The test gate is strong against regressions and weak against tests written to pass.** The gate (exit 0, at least one test, passing count never drops, no new skip markers) catches the failures Carlini hit in the compiler project. It does not catch an implementer that writes weak tests for its own code in the same session, which is the failure SpecBench and the system-card commentary describe. The sources suggest three additions. First, derive holdout acceptance scenarios from the PRD's acceptance criteria in a separate node, store them outside the build repository, and have the orchestrator run them; return only pass or fail to the implementer. Second, treat the gate's own definition as protected: `.factory/contract.json` is written by the scaffold node, so hash it after scaffold and reject later changes, and flag any modification of test files from earlier issues. The rule from the graph notes is that a gate whose inputs the implementer can edit is not a gate. Third, re-run every gate at the ship node before tagging, as Attractor's goal gates do at exit.

**The review node should run the software and demand evidence.** Anthropic's evaluator worked because it drove the running application and graded against explicit thresholds; a reviewer reading a diff is the weaker instrument. The scaffold node already records a run command, so the review node can exercise it. Enforce read-only tools on the reviewer through the allowlist, anchor it to `docs/PRD.md`, require the commands and output behind each finding, and keep the existing severity threshold and two-round cap, which match the warning that a reviewer always finds something. Where a router's structured output is ambiguous, default to the conservative edge (revise, or request changes).

**Add progress-based stopping to the count-based bounds.** Three attempts per issue is a count. The sources add two signals: the same failure signature twice in a row, and A-B-A oscillation. Both justify marking an issue blocked early and save budget. Keep "bound reached" distinct from "failed" in the run report.

**Close the sandbox gap, starting with the research node.** The README says the allowlist "is not a sandbox", and the notes agree that neither allowlists nor auto mode are security boundaries. Claude Code's Bash sandbox uses bubblewrap on Linux, is off by default, and needs `denyRead` for `~/.ssh` and `~/.aws/credentials` and a network allowlist to be useful; a container per run (the Trail of Bits devcontainer is a reference) is the stronger option. The research node deserves particular care because it reads untrusted web content: the Rehberger chain started with a web fetch and ended with the agent's own Python importing an attacker's file. Give that node no Bash and write access only to `docs/research.md`, and treat its output as data in later prompts.

**Decide what configuration each node inherits.** A `claude -p` session without `--bare` loads the user's CLAUDE.md, installed plugins, skills and hooks, which adds context cost and makes runs depend on the operator's personal setup. `--bare` removes that, but it requires an API key and never reads OAuth credentials, so it conflicts with using an existing Claude Code login; the docs also say it will become the default for `-p`. The notes do not document a middle option, so this needs a deliberate choice and a test when the default changes. The same section of the SDK docs restricts offering claude.ai login in third-party products, which matters only if the factory is ever distributed. Keeping node instructions in `prompts/*.md` passed explicitly is the reliable route in any case, because description-based skill triggering is the documented weak point.

**Pin what drifts.** Model aliases move (`opus` now resolves to Opus 5.5), so pin full model IDs for reproducibility and set effort explicitly per node; the docs describe `high` as the level for when "verification matters". Budget estimates made before June 2026 understate tokens by about 30%. Haiku 5.5 costs five times more above 100,000 prompt tokens, which matters for the ship node if it reads the whole repository. Avoid changing model or effort inside a session, because that invalidates the prompt cache.

**Use hooks for enforcement inside a session, and keep the orchestrator as the authority.** A Stop hook that runs the test command and exits with code 2 keeps the implementer working until tests pass, which should reduce failed attempts. A PreToolUse hook can block edits to protected files. Neither replaces the orchestrator's own gate.

**Treat decomposition nodes as provisional and gates as permanent.** Anthropic deleted sprints and context resets within two model generations and kept the planner and evaluator. In this graph the `issues` slicing and the one-issue-per-session rule are the most likely to become overhead; `decide`, `prd`, the test gate and `review` correspond to the parts that survived. A small fixed set of ideas run with and without a node, on each model release, is the cheapest way to find out. An optional human gate after `prd` is the highest-value place for a person, since Level 4 practice puts human review at specs and plans, and spec gaps are the failure that holdouts cannot fix.

**Hold off on parallelism.** Sequential implementation is the right default: coding is less parallelisable than research, multi-agent runs cost 3 to 10 times the tokens, and merge becomes the bottleneck. If a single stage needs fan-out (for example a multi-lens review), a dynamic workflow inside that node is the supported route; it must be requested explicitly because `ultracode` does not trigger under `-p`, and it needs a `Workflow` permission rule. Agent teams are unavailable in headless sessions.

**Calibrate expectations with the published costs.** A $25 run cap sits near Anthropic's $9 solo run, not its $125 to $200 harnessed runs. The published comparison suggests the extra spend buys evaluation depth, so where budget is added, the review and holdout stages are the place to spend it.

## Conclusion

The field's vocabulary changed three times in 2026 (harness, loop, graph), while the working design barely moved: a deterministic program outside the model, fresh contexts joined by files, and verification the generator cannot influence. The durable asset in a software factory is therefore its gates, holdout scenarios and artefact formats; the stage decomposition is disposable and should be re-tested against each model release. Skills, subagents and workflows are useful inside nodes, but none of them is enforcement, and the sources are explicit that only hooks, permission rules, sandboxes and external checks are.

The open questions are empirical, and nobody has published the answers. There is no independent defect-rate data for any dark factory, no equal-budget comparison of single-agent and multi-agent Claude Code, no current trigger-rate benchmark for skills, and no public horizon measurement for any Claude 5 model. A runner that logs every node's prompt, verdict, cost and gate result is in a position to produce that evidence for its own workload, which is more than the public literature currently offers.
