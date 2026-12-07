# Catalog: videos, conference talks, podcasts and channels on agentic software development (state as of 14 November 2026)

Reading notes for the report writer:

- Verification levels used in every entry:
  - **[V-page]** = I fetched a page that carries the video ID / link (Anthropic blog, ai.engineer talk index, GitHub index, the author's own blog).
  - **[V-ref]** = confirmed only through a search-result reference or third-party index (title + ID or page appear consistently, but I did not open the page).
  - **[URL unconfirmed]** = the video is referenced by reliable-looking secondary sources but I could not confirm a direct URL. Search by title.
- ai.engineer talk pages use the pattern `https://ai.engineer/talks/<YouTubeID>-<slug>` (stated by ai.engineer's own llms.txt), so `https://www.youtube.com/watch?v=<YouTubeID>` is derived from the page path, not separately opened.
- I did not open youtube.com pages directly; lengths and dates come from the indexing pages cited. Where a date is missing I say so rather than guess.
- Annotations describe what the cited source says the video covers. Where I only have a title, the annotation says so.

---

## Key question 1: Which 15 to 20 videos are the must-watch core, and in what order? (plus the full catalog)

### Takeaway

The core is small and well agreed on across independent indexes: the Code with Claude 2026 sessions (Anthropic's own account of Claude Code, Managed Agents, skills and AI-native orgs), three or four AI Engineer talks (Skills, context engineering, Agent SDK workshop, the 2026 "loops" and "software factories fail" sessions), the Boris Cherny long interviews (Pragmatic Engineer, Lenny, YC), Simon Willison on dark factories, and Matt Pocock's two-hour workflow walkthrough. There is no public recorded talk by StrongDM on its software factory that I could find; the dark-factory material is carried on video almost entirely by Simon Willison, Dex Horthy, Geoffrey Huntley and Steve Yegge.

### Cited Findings

#### A. Official Anthropic videos

**Code with Claude 2026 (San Francisco).** Anthropic's recap says keynotes and breakouts are on YouTube and links the playlist — [Anthropic blog](https://claude.com/blog/code-w-claude-sf-2026-sf). Playlist: https://www.youtube.com/playlist?list=PLmWCw1CzcFim2obQ-w3ohbULOfwp5lApR . Date conflict: InfoQ says the event was 6 May 2026 — [InfoQ](https://www.infoq.com/news/2026/05/code-with-claude/); the Anthropic recap is dated 12 May 2026 and says "this week". Titles, durations and video IDs below come from a community transcript repo covering "all 19 talks" — [PiLastDigit/Code-With-Claude](https://github.com/PiLastDigit/Code-With-Claude); speakers from a session-summary post — [James Jung](https://jamesjung.net/posts/code-with-claude-2026-session-summaries/). All are [V-page] unless noted. A community post notes the hands-on workshops do not appear to be in the published recordings — [chrisebert.net](https://chrisebert.net/code-with-claude-2026-recordings-now-available/).

1. **Opening Keynote** — Ami Vora, Dianne Na Penn, Angela Jiang, Katelyn Lesse, Cat Wu, Boris Cherny; Code with Claude SF, May 2026; 47:29; https://www.youtube.com/watch?v=GMIWm5y90xA . Announces Managed Agents features and Claude Code updates and previews vulnerability-finding research. It is the single best orientation to what Anthropic shipped in 2026 — [James Jung](https://jamesjung.net/posts/code-with-claude-2026-session-summaries/).
2. **What's new in Claude Code** — Dickson Tsai; May 2026; 24:55; https://www.youtube.com/watch?v=IMZa42k6L6M . A structured tour of a year of Claude Code releases across CLI, IDE, desktop and web. The fastest way to get current on the product surface — [James Jung](https://jamesjung.net/posts/code-with-claude-2026-session-summaries/).
3. **Live coding session with Boris Cherny & Jarred Sumner** — May 2026; 32:00; https://www.youtube.com/watch?v=DlTCu_pNDHE . Main-stage demo building with Claude Code inside the Bun runtime. Worth watching to see the tool's creator actually drive it — [PiLastDigit repo](https://github.com/PiLastDigit/Code-With-Claude).
4. **Getting to production faster with Claude Managed Agents** — Jess Yan, Lance Martin; May 2026; 17:25; https://www.youtube.com/watch?v=E9gaQHrw_rg . Walks through multi-agent orchestration, Outcomes and Dreaming in Managed Agents. Directly relevant to anyone designing an orchestrated factory on Anthropic's hosted stack — [James Jung](https://jamesjung.net/posts/code-with-claude-2026-session-summaries/).
5. **Running an AI-native engineering org** — speakers not listed in my sources; May 2026; 28:37; https://www.youtube.com/watch?v=igO8iyca2_g . Anthropic's blog describes this session as covering architecting skills and scaling AI-native engineering teams. The organisational counterpart to the tooling talks — [Anthropic blog](https://claude.com/blog/code-w-claude-sf-2026-sf).
6. **Caching, harnesses, and advisors: Building on Claude at GitHub scale** — Mario Rodriguez, Brad Abrams; May 2026; 26:15; https://www.youtube.com/watch?v=y5TmF_6o6xk . How GitHub Copilot uses prompt caching, harness tuning and the Advisor strategy to cut cost without losing quality. Useful for cost design of long-running agents — [James Jung](https://jamesjung.net/posts/code-with-claude-2026-session-summaries/).
7. **The expanding toolkit** — speakers not listed; May 2026; 21:22; https://www.youtube.com/watch?v=KLCuxMDZSDg . Argues that tool use and context management now live in the model, so much older scaffolding can be dropped. Important corrective if your harness was designed for 2025 models — [James Jung](https://jamesjung.net/posts/code-with-claude-2026-session-summaries/).
8. **Memory and dreaming for self-learning agents** — May 2026; 24:28; https://www.youtube.com/watch?v=RtywqDFBYnQ (repo ID). Title-level only: covers agent memory and the "dreaming" feature. Note a search result shows the same title at a different ID, https://www.youtube.com/watch?v=YPOgIvC_RwA , possibly a London/Tokyo edition or re-upload; unresolved — [PiLastDigit repo](https://github.com/PiLastDigit/Code-With-Claude).
9. **Giving coding agents their own computers: How Cursor built cloud agents** — May 2026; 14:35; https://www.youtube.com/watch?v=BbYSGxtsMic . Customer talk on cloud sandboxes for coding agents. Short and relevant to sandbox design — [PiLastDigit repo](https://github.com/PiLastDigit/Code-With-Claude).
10. **How Datadog built a universal machine tool for Claude Code** — May 2026; 30:50; https://www.youtube.com/watch?v=EdmuYPBt_EM . Customer deep-dive on tooling for Claude Code at Datadog. One of the few production accounts from a large engineering org — [PiLastDigit repo](https://github.com/PiLastDigit/Code-With-Claude).
11. **Evaluating and improving Replit Agent at scale** — May 2026; 27:42; https://www.youtube.com/watch?v=snroDwX1-JU . Title-level: evaluation of a coding agent in production. Relevant to anyone building gates and evals — [PiLastDigit repo](https://github.com/PiLastDigit/Code-With-Claude).
12. **The thinking lever** — May 2026; 24:01; https://www.youtube.com/watch?v=OXJO4LldSnc . Anthropic's blog describes this slot as prompting and model selection. Useful for effort/model routing decisions — [Anthropic blog](https://claude.com/blog/code-w-claude-sf-2026-sf).
13. **The capability curve** — May 2026; 15:05; https://www.youtube.com/watch?v=tP4MGcJ80Y0 . Title-level; InfoQ lists "capability curve" as a headline theme of the event. Short framing talk — [InfoQ](https://www.infoq.com/news/2026/05/code-with-claude/).
14. **Architecting for model step-changes: fireside with Guillermo Rauch (Vercel)** — May 2026; 27:15; https://www.youtube.com/watch?v=bJKdXhnw7NU . Title-level: designing products that survive model upgrades — [PiLastDigit repo](https://github.com/PiLastDigit/Code-With-Claude).
15. **Building with Claude Managed Agents and Asana AI teammates** — May 2026; 24:56; https://www.youtube.com/watch?v=BrpB-h1e--k . Customer implementation of Managed Agents — [PiLastDigit repo](https://github.com/PiLastDigit/Code-With-Claude).
16. **Building AI-native: inside the stacks powering Cognition, Gamma, and Harvey** — May 2026; 28:15; https://www.youtube.com/watch?v=OFDm3T7pVlc . Panel-style customer session — [PiLastDigit repo](https://github.com/PiLastDigit/Code-With-Claude).
17. **A conversation with Dario & Daniela Amodei** — moderated by Ami Vora; May 2026; 33:10; https://www.youtube.com/watch?v=7xco5Qd2Oo8 . Strategy context rather than technique; optional — [Anthropic blog](https://claude.com/blog/code-w-claude-sf-2026-sf).
18. Remaining SF sessions, lower priority: **Getting more out of the Claude Platform** (28:15, https://www.youtube.com/watch?v=7oO37GRhwGk) and **Building with Claude on Google Cloud** (26:29, https://www.youtube.com/watch?v=SqHsS737CeA) — [PiLastDigit repo](https://github.com/PiLastDigit/Code-With-Claude).
19. **Code with Claude London 2026 sessions**: session pages exist for "Beyond the basics with Claude Code" (https://claude.com/code-with-claude/session/ldn-beyond-the-basics-with-claude-code) and "What's new in Claude Code" (https://claude.com/code-with-claude/session/ldn-whats-new-in-claude-code); a YouTube result titled "Code with Claude 2026: What's New in Claude Code" exists at https://www.youtube.com/watch?v=2g8A53SIv3w [V-ref]. I did not open these, so recording availability for London/Tokyo is unverified.

**Older official material, still foundational**

20. **Mastering Claude Code in 30 minutes** — Boris Cherny; Anthropic channel, posted 22 May 2025 (Code with Claude 2025 era; event name not confirmed by my sources); ~30 min; https://www.youtube.com/watch?v=6eBSHbLKuN0 [V-ref]. Practical daily-usage walkthrough from the creator; one listing shows about 1.5M views. OLDER (2025) but the most-watched primer — [Glasp summary](https://glasp.co/youtube/6eBSHbLKuN0), [Podwise listing](https://podwise.ai/episodes/4254885).
21. **Claude Agent Skills Explained** — Anthropic; ~3 min; ID reported as fOxC44g8vig by a transcript site, https://www.youtube.com/watch?v=fOxC44g8vig [V-ref, weak]; date not confirmed. Short explainer of Skills, listed in a ranking of Agent Skills tutorials — [developereducators.com](https://developereducators.com/best/agent-skills/), [tubescript](https://tubescript.cc/transcript/fOxC44g8vig).
22. Code with Claude 2025 event page (session list, May 2025): https://www.anthropic.com/events/code-with-claude-2025 [V-ref; not opened].

#### B. Conference talks

**AI Engineer (World's Fair, Code Summit, Europe).** Index pages: https://ai.engineer/talks (1,508 talks; I saw 36) and https://ai.engineer/orgs/anthropic (34 Anthropic talks; I saw 6). Exact publication dates are not shown on these pages.

23. **Don't Build Agents, Build Skills Instead** — Barry Zhang & Mahesh Murag (Anthropic); AI Engineer Code Summit 2025 (Nov 2025; a third-party page gives a 9 Dec 2025 publish date); length not confirmed; https://www.youtube.com/watch?v=CEvIs9y1uog [V-ref]. Argues for packaging procedural knowledge into reusable Skills (folders of files) rather than building domain-specific agents. OLDER but the foundational Skills talk — [videohighlight](https://videohighlight.com/v/CEvIs9y1uog), [ai.engineer data track](https://ai.engineer/data).
24. **No Vibes Allowed: Solving Hard Problems in Complex Codebases** (indexed as "Context Engineering for Complex Codebases: Research, Plan, Implement") — Dex Horthy (HumanLayer); AI Engineer Code 2025; 20:31; https://ai.engineer/talks/rmvDxxNubIg-context-engineering-for-complex-codebases , YouTube ID rmvDxxNubIg [V-page]; Podwise lists the YouTube post as 2 Dec 2025. Treats the context window as a scarce resource and lays out research-plan-implement with subagents; ranked "Popular #5" on ai.engineer. OLDER but foundational; pair with entry 44 where he revises it — [ai.engineer speaker page](https://www.ai.engineer/speakers/dex-horthy), [Podwise](https://podwise.ai/episodes/6205035).
25. **12-Factor Agents: Patterns of reliable LLM applications** — Dex Horthy; AI Engineer (2025; event not shown); 17:06; https://ai.engineer/talks/8kMaTybvDUw-12-factor-agents [V-page]. Design principles for reliable agent applications; ranked "Popular #13". OLDER, foundational for harness builders — [ai.engineer](https://www.ai.engineer/speakers/dex-horthy).
26. **Why Software Factories Fail** — Dex Horthy; AI Engineer World's Fair 2026; 19:18; https://ai.engineer/talks/Ib5GBkD555M-why-software-factories-fail [V-page]. Title-level: a practitioner's account of failure modes in software factories. Essential counterweight for anyone building one — [ai.engineer](https://www.ai.engineer/speakers/dex-horthy).
27. **The Great Loops Debate** — Dex Horthy, Geoff Huntley, Ian Livingstone, Greg Pstrucha, moderated by Allie Howe; AI Engineer World's Fair 2026; 1:00:16; https://ai.engineer/talks/c35YoMdnI78-great-loops-debate [V-page]. Debate on coding-agent loops; Huntley defends practical automation while rejecting the claim that fully autonomous software factories are already solved. The best single video for the Ralph-versus-orchestration argument — [ai.engineer speaker page](https://www.ai.engineer/speakers/geoffrey-huntley).
28. **Claude Agent SDK [Full Workshop]** — Thariq Shihipar (Anthropic); AI Engineer (Code Summit 2025 era; a Threads post about it dates from early Jan 2026); ~1h52m; https://www.youtube.com/watch?v=TqC1qOfiVcQ [V-ref, YouTube page in search results]. Explains how the SDK builds on Claude Code, why files and Bash make agents adaptable, and the gather-context / act / verify loop. The definitive hands-on video for building your own harness on the SDK — [ai.engineer](https://ai.engineer/talks/TqC1qOfiVcQ-claude-agent-sdk-workshop), [Class Central](https://www.classcentral.com/course/youtube-claude-agent-sdk-full-workshop-thariq-shihipar-anthropic-519150).
29. **Claude Code & the evolution of agentic coding** — Boris Cherny; AI Engineer World's Fair 2025 (June 2025); 18:12; https://ai.engineer/talks/Lue8K2jqfKk-claude-code-evolution-agentic-coding [V-page]. History and design philosophy of Claude Code. OLDER, foundational — [ai.engineer](https://www.ai.engineer/speakers/boris-cherny).
30. **Rethinking Claude Code Best Practices** — Lydia Hallie (Anthropic); AI Engineer (2026, event not shown); 18 min; https://ai.engineer/talks/vlfCjWuv4es-rethinking-claude-code-best-practices [V-page]. Title-level: an Anthropic engineer revisiting standard Claude Code advice. Likely the most current official "best practices" talk — [ai.engineer talks](https://ai.engineer/talks).
31. **Claude for long-horizon tasks** — Lance Martin (Anthropic); AI Engineer World's Fair 2026; 25:19; https://ai.engineer/talks/9QebvrrY3KY-claude-long-horizon-tasks [V-page]. Title-level: long-running agent design from Anthropic. Directly on the long-running-agents question — [ai.engineer Anthropic page](https://ai.engineer/orgs/anthropic).
32. **Claude Fable, Claude Tag, and Anthropic's Culture** — Cat Wu & Thariq Shihipar with Simon Willison; AI Engineer World's Fair 2026; 51:30; https://ai.engineer/talks/uU5Gv2h8-9g-claude-fable-claude-tag-anthropics-culture [V-page]. Conversation with the Claude Code product lead and an engineer, interviewed by Willison. Good for product direction and team practice — [ai.engineer](https://ai.engineer/orgs/anthropic).
33. **Decoupling the Brain from the Hands: Claude Managed Agents (Part 1 of 4)** — Priyanka Phatak, Gabe Cemaj; AI Engineer World's Fair 2026; 17:39; https://ai.engineer/talks/Uv0nAf_7tyU-decoupling-brain-from-hands-claude-managed-agents [V-page]. First of a four-part workshop; Part 2 "Build a Research Agent" (35:35, https://ai.engineer/talks/FGftGOzfohc-build-research-agent-claude-managed-agents-part) and Part 4 Q&A on evals, CI/CD and multi-tenancy (18:57, https://ai.engineer/talks/QSeaZ6qHyXs-claude-managed-agents-q-evals-ci-cd). Part 3 not seen — [ai.engineer](https://ai.engineer/orgs/anthropic).
34. **Anthropic's Applied AI team on the Evolution of Agentic Surfaces** — Gagan Bhat, Isabella Kai He; AI Engineer World's Fair 2026; 31:24; https://ai.engineer/talks/K0X9QDRkIdg-anthropics-applied-ai-team-on-evolution-agentic [V-page]. Title-level — [ai.engineer](https://ai.engineer/orgs/anthropic).
35. **2026: The Year the IDE Died** — Steve Yegge; AI Engineer Code 2025; 24:59; https://ai.engineer/talks/7Dtu2bilcFs-2026-year-ide-died [V-page]. Yegge's argument for moving from IDE-centred work to fleets of agents, just before he open-sourced Gas Town (January 2026). OLDER, sets up the Gas Town material — [ai.engineer](https://www.ai.engineer/speakers/steve-yegge).
36. **Agentic Security: Permissions, Provenance, and the Agent Supply Chain** — Steve Yegge; AI Engineer World's Fair 2026; 22:32; https://ai.engineer/talks/yWS0udrIOc8-agentic-security-permissions-provenance-agent [V-page]. Title-level: security of unattended agents — [ai.engineer](https://www.ai.engineer/speakers/steve-yegge).
37. **Ralph Loops: Build Dumb AI Loops That...** — Chris Parsons; AI Engineer Europe 2026; length not seen; https://ai.engineer/talks/2TLXsxkz0zI-ralph-loops-build-dumb-ai-loops-that [V-ref]. Credits Huntley and recommends starting with one agent before adding orchestration such as Gas Town — search summary of [ai.engineer](https://ai.engineer/talks/2TLXsxkz0zI-ralph-loops-build-dumb-ai-loops-that).
38. **How to Build a Software Factory That Improves Itself** — Zach Lloyd (Warp); AI Engineer (2026); 22 min; https://ai.engineer/talks/nKjPBAw_N_0-build-software-factory-that-improves-itself [V-page]. Title-level; one of very few recorded talks with "software factory" as the explicit subject — [ai.engineer talks](https://ai.engineer/talks).
39. **From Vibe Coding to Agentic Engineering** — Andrej Karpathy; listed as "AI Engineer", 2 May 2026; https://www.youtube.com/watch?v=96jN2OCOfLs [V-page via a GitHub index; event attribution not independently confirmed]. Title-level — [shanraisshan/claude-code-best-practice](https://github.com/shanraisshan/claude-code-best-practice).
40. Shorter AI Engineer 2026 practitioner talks, all [V-page] via [ai.engineer talks](https://ai.engineer/talks), title-level only:
    - **Your Sub-Agents Are a Distributed System. Treat Them Like One.** — Girish Konda (Microsoft); 23 min; https://ai.engineer/talks/DxP5aW4VknQ-your-sub-agents-are-distributed-system-treat
    - **Your Team's Agents Are All Shipping to the Same Code at Once** — Patrick Debois (Tessl); 23 min; https://ai.engineer/talks/fTUinMqA1XQ-your-teams-agents-are-all-shipping-same
    - **How One Founder Manages 20 AI Coding Agents at Once** — Ryan Carson; 15 min; https://ai.engineer/talks/BTtyguoPvBU-one-founder-manages-20-ai-coding-agents
    - **AI Writes Code Faster Than Uber Can Merge It** — Preetam Dwivedi & Manjari Akella (Uber); 28 min; https://ai.engineer/talks/hX140a5klW0-ai-writes-code-faster-than-uber-merge
    - **Merge Is the Bottleneck** — Prasanna Sankar; 20 min; https://ai.engineer/talks/TlOAhw9t5DA-merge-is-bottleneck
    - **60% of Our Data PRs Now Merge With No Human Review** — Chetas Joshi (Robinhood); 28 min; https://ai.engineer/talks/MQiojLnK-E0-60-our-data-prs-now-merge-no
    - **225,000 Lines of Tests, Written and Merged by Agents** — Kush Agrawal (Duolingo); 13 min; https://ai.engineer/talks/D_4Rn6uLdQM-225-000-lines-tests-written-merged
    - **Your SKILL.md Is 70% Stuff the Model Already Knows** — Nikolay Petrov (Intel); 14 min; https://ai.engineer/talks/yzx4IuEh_tU-your-skill-md-is-70-stuff-model
    - **Your Spec Has Bugs. Catch Them Before Your Agent Codes.** — Rajath Mahendrappa Kotyal (AWS); 8 min; https://ai.engineer/talks/0EnLxIbAvYk-your-spec-has-bugs-catch-them-before
    - **Stop Doing Agent Archaeology on Your Team's Code** — Richard Feldman; 19 min; https://ai.engineer/talks/Enn9dVrRXAo-stop-doing-agent-archaeology-on-your-teams
    - **What Your Coding Agent Can't See in the Code** — Tom Moor (Linear); 21 min; https://ai.engineer/talks/Xw9utONfhIY-what-your-coding-agent-cant-see

**Other events**

41. **Boris Cherny at Sequoia AI Ascent 2026** — interviewed by Lauren Reeder ("Reader" in the summary); May 2026; ~24 min; https://www.youtube.com/watch?v=SlGRN8jh2RI [V-ref, aggregator pages]. Argues coding is largely solved and reports merging dozens of PRs a day with a single-day record of 150. Short, high-signal statement of the Claude Code team's position — [jc-aiwiki summary](https://jc-aiwiki.pages.dev/claude-ai/boris-cherny-ai-ascent-2026).
42. **2026 in LLMs (so far)** — Simon Willison; closing keynote, WeAreDevelopers World Congress North America, San Jose; slides dated 25 Sep 2026; length not stated; https://www.youtube.com/watch?v=GAkIytR7vcc [V-page]. Places the November 2025 reliability inflection, StrongDM's Software Factory (two rules: no human-written code, no human-reviewed code) and Dan Shapiro's "Dark Factory" naming in one narrative. The best recent single overview of where dark factories sit in the year's story — [Simon Willison](https://simonwillison.net/2026/Sep/27/2026-in-llms-so-far/).
43. **Unhobbling Claude, the difficulties and processes of building agents** — Thariq Shihipar (Anthropic); Navigate 2026; date and length not confirmed; https://www.youtube.com/watch?v=FlHfhwQaAFM [V-ref, YouTube page in search results]. Description says it covers how to build an effective harness with Claude — search result for the YouTube page.
44. **Everything We Got Wrong About Research-Plan-Implement** — Dex Horthy; MLOps Community, 24 Mar 2026; length not seen; https://youtu.be/YwZR6tc7qYg [V-page]. Horthy's revision of his own 2025 RPI method. Watch after entry 24 to see what did not survive contact with practice — [shanraisshan index](https://github.com/shanraisshan/claude-code-best-practice).
45. **Andrej Karpathy: Software Is Changing (Again)** — YC AI Startup School, June 2025 (one source says 17 June 2025); ~39 min; https://www.youtube.com/watch?v=LCEmiRjPEtQ [V-ref]. The Software 1.0/2.0/3.0 framing and partial-autonomy products. OLDER, still the common vocabulary — [Kyle Howells notes](https://ikyle.me/blog/2025/andrej-karpathy-software-is-changing-again).
46. **Inside Claude Code With Its Creator Boris Cherny** — Y Combinator (Lightcone), 17 Feb 2026; length not seen; https://youtu.be/PQU9o_5rHC4 [V-page]. YC partners interview Cherny on building Claude Code; YC's own post gives chapters starting with the most surprising moment in its rise — [shanraisshan index](https://github.com/shanraisshan/claude-code-best-practice), [YC on X](https://x.com/ycombinator/status/2023774438798299479).
47. **Boris Cherny: We Cut 80% of Claude Code's Prompt** — Y Combinator; secondary write-ups date a YC podcast entry 28 Jul 2026 and tie it to a Startup School 2026 conversation with Diana Hu; https://www.youtube.com/watch?v=qyPCVqFUyDo [V-ref]. Says the team deleted about 80% of Claude Code's system prompt for a newer model. Dates across sources do not line up cleanly; verify on the channel — [inshort.io](https://inshort.io/podcast/y-combinator-startup-podcast/boris-cherny-building-claude-code).
48. **Advanced Context Engineering for Agents** — Dex Horthy on YC Root Access; 14m37s, ~198K views; [URL unconfirmed] — [rosetta.to listing](https://rosetta.to/u/ycrootaccess/advanced-context-engineering-for-agents). Companion essay (29 Aug 2025): https://humanlayer.dev/blog/advanced-context-engineering .
49. **Advanced Claude Code Techniques for 2026** — GitNation; a search summary attributes a 127-minute March 2026 session on planning, validation and research subagents to Cole Medin; https://gitnation.com/contents/advanced-claude-code-techniques-for-2026 [V-ref; speaker attribution not confirmed by opening the page].
50. **What Is a Software Factory and How to Build One in 20 Minutes** — WeAreDevelopers; speaker and date not seen; https://www.wearedevelopers.com/videos/100483-what-is-a-software-factory-and-how-to-build-one-in-20-minutes [V-ref]. Also listed at the same congress: "Automating software development with dark factories" by Simon Willison [URL unconfirmed].
51. **MCP Dev Summit North America** — New York, 2–3 April 2026; about 1,200 attendees, 17 keynotes, 95+ sessions; schedule https://mcpdevsummitna26.sched.com/ ; recap [AAIF](https://aaif.io/blog/mcp-is-now-enterprise-infrastructure-everything-that-happened-at-mcp-dev-summit-north-america-2026). I found no direct YouTube links to recordings; Toronto edition ran 5–6 Oct 2026 — [Linux Foundation](https://events.linuxfoundation.org/mcp-dev-summit-toronto/).

#### C. Practitioner channels and specific videos

52. **Full Walkthrough: Workflow for AI Coding** — Matt Pocock; 24 Apr 2026; about 2 hours (conference workshop); https://youtu.be/-QFHIoCo-Ko [V-page]. Covers the ~100k-token "smart zone", a "grill me" alignment skill, PRDs split into vertical-slice issues, human-in-the-loop planning versus AFK implementation loops in a Docker sandbox, TDD feedback loops, deep modules, and parallel sandboxed agents. He explicitly argues against pure spec-to-code and says fully automated pipelines produce low-quality output, which makes it the most complete single practitioner workflow on video — [transcript notes](https://github.com/shanraisshan/claude-code-best-practice/blob/main/videos/claude-matt-pocock-24-apr-26.md).
53. **Real-world feature build with Claude Code: every step explained** — Matt Pocock / AI Hero; page updated 20 Mar 2026; length not stated; https://www.aihero.dev/real-world-feature-build-with-claude-code [V-page]. Unscripted build using the grill-me skill, PRDs to GitHub issues, unattended "Ralph" loops and QA loops — [AI Hero](https://www.aihero.dev/real-world-feature-build-with-claude-code).
54. **How I use Claude Code for real engineering** — Matt Pocock; ~317K views per an October 2026 tracker; [URL unconfirmed]. Also a skills-repo walkthrough at ~610K views [URL unconfirmed] — search summary of [shanraisshan tracker](https://github.com/shanraisshan/claude-code-best-practice/blob/main/videos/claude-matt-pocock-24-apr-26.md).
55. **Claude Code Multi-Agent Orchestration with Opus 4.6, Tmux and Agent Sandboxes** — IndyDevDan; 9 Feb 2026; [URL unconfirmed]. Builds two teams of four agents that stand up applications in separate sandboxes — [recapio summary](https://recapio.com/digest/claude-code-multi-agent-orchestration-with-opus-4-6-tmux-and-agent-sandboxes-by-indydevdan), [Podwise](https://podwise.ai/episodes/7642286).
56. **One Agent Is NOT ENOUGH: Agentic Coding BEYOND Claude Code** and **The One Agent to RULE them ALL: Advanced Agentic Coding** — IndyDevDan; archived April 2026 (upload dates not confirmed); [URLs unconfirmed]. Multi-team agentic coding and the orchestrator-agent pattern — [transcript archive](https://hq-raydata-co.pages.dev/vault/06-reference/2026-04-21-indydevdan-one-agent-is-not-enough/).
57. **Matt Pocock's Claude Code Skills Beat Superpowers Now** — third-party review video; https://m.youtube.com/watch?v=8D8ewFBJfFM [V-ref]. Review states his skills passed 13 million downloads and walks through grill-me and to-spec; channel and date not confirmed.
58. **Theo (t3.gg)** — 2026 videos referenced by aggregators: "You're using AI agents wrong", "Coding Isn't About Code Anymore", "My last video about ai harnesses", and a critique of Anthropic's post on reviewing agent-written code in which he argues line-by-line human review no longer catches the bugs that matter; [URLs unconfirmed, summaries are auto-generated] — [BigGo summaries](https://finance.biggo.com/podcast/3425bc9e507bd8f7).
59. **Cole Medin** — a roundup lists his video on turning Claude Code into an engineering team with subagents; [URL unconfirmed] — [dev.to Claude Code Club #1](https://dev.to/paweljanda/claude-code-club-issue-1-106f).

#### D. Podcasts and long interviews

60. **Building Claude Code with Boris Cherny** — The Pragmatic Engineer (Gergely Orosz); 4 Mar 2026; ~1h37m; https://youtu.be/julbw1JuAz0 [V-page]; show page https://newsletter.pragmaticengineer.com/p/building-claude-code-with-boris-cherny . How Claude Code was built and what changes when engineers no longer write most of the code. The most engineering-detailed Cherny interview — [index page](https://claude-code-best-practics.netlify.app/videos/boris-pragmatic-engineer).
61. **Head of Claude Code: What happens after coding is solved** — Lenny's Podcast with Boris Cherny; 19 Feb 2026; ~1h27m; https://youtu.be/We7BZVKbCVw [V-page]. Product and career implications; one source cites Claude Code at 4% of public GitHub commits (secondary claim) — [shanraisshan index](https://github.com/shanraisshan/claude-code-best-practice).
62. **An AI state of the union: We've passed the inflection point, dark factories are coming, and automation timelines** — Lenny's Podcast with Simon Willison; 2 Apr 2026; at least ~1h38m; https://youtu.be/wc8FBhQtdsA [V-page]. Vibe coding versus agentic engineering (10:42), the dark-factory pattern (13:57: no typing code, then "nobody reads the code"), bottleneck shift to testing, parallel-agent fatigue, red/green TDD, lethal trifecta. The clearest long-form explanation of dark factories by someone outside the vendors — [Simon Willison](https://simonwillison.net/2026/Apr/2/lennys-podcast/).
63. **How Anthropic's product team moves faster than anyone else** — Lenny's Podcast with Cat Wu (Head of Product, Claude Code); April 2026 (exact day not confirmed); https://www.lennysnewsletter.com/p/how-anthropics-product-team-moves [V-ref]. How the Claude Code product team works, including with Boris Cherny — search listing of Lenny's Newsletter.
64. **Claude Code: Anthropic's Agent in Your Terminal** — Latent Space with Cat Wu and Boris Cherny; 7 May 2025; ~71 min; https://www.youtube.com/watch?v=zDmW5hJPsvQ ; https://www.latent.space/p/claude-code [V-page]. Origins, "do the simple thing first", CLAUDE.md memory, non-interactive mode, cost per user. OLDER, the foundational design-philosophy interview — [Latent Space](https://www.latent.space/p/claude-code).
65. **Latent Space with Thariq Shihipar** — 29 Sep 2026; https://latent.space/p/thariq [V-ref; not opened]. Claude Code's direction: mods, mutable software, agent security. The most recent Anthropic long interview I found.
66. **Why Anthropic Thinks AI Should Have Its Own Computer** — Latent Space with Felix Rieseberg (Claude Cowork / Claude Code Desktop); 2026, exact date not confirmed; https://www.latent.space/p/felix-anthropic [V-ref].
67. **Steve Yegge's Vibe Coding Manifesto: Why Claude Code Isn't It & What Comes After the IDE** — Latent Space; 26 Dec 2025; https://swyx.substack.com/p/steve-yegges-vibe-coding-manifesto [V-ref]. Pre-Gas Town statement of the fleet thesis. OLDER (end 2025).
68. **Gas Town, Beads, and the Rise of Agentic Development with Steve Yegge** — Software Engineering Daily, episode 1908; Feb 2026; transcript https://softwareengineeringdaily.com/wp-content/uploads/2026/02/SED1908-Steve-Yegge.txt [V-ref]. Beads and Gas Town for multi-agent coordination.
69. **The AI Vampire with Gas Town's Steve Yegge** — Hanselminutes 1035; date not seen; https://hanselminutes.com/1035 [V-ref]; a video version is offered.
70. **Inventing the Ralph Wiggum Loop | Creator Geoffrey Huntley** — Dev Interrupted; 13 Jan 2026; 58 min; https://devinterrupted.substack.com/p/inventing-the-ralph-wiggum-loop-creator [V-ref]. Huntley explains Ralph as a bash loop feeding the agent back into the task and discusses Gas Town as the multi-agent extension. The primary long interview with the technique's originator.
71. **Ralph Wiggum goes to Gas Town and the death of the IC** — Dev Interrupted; 16 Jan 2026; https://devinterrupted.buzzsprout.com/1422892/episodes/18521799-ralph-wiggum-goes-to-gas-town-and-the-death-of-the-ic [V-ref].
72. **The Secrets of Claude Code From the Engineers Who Built It** ("How to Use Claude Code Like the People Who Built It") — Every, with Cat Wu and Boris Cherny; 29 Oct 2025; https://youtu.be/IDSAMqip6ms ; https://every.to/podcast/how-to-use-claude-code-like-the-people-who-built-it [V-page]. OLDER; practical usage from the team.
73. **Boris Cherny (Creator of Claude Code) On What Grew His Career** — Ryan Peterman; 15 Dec 2025; https://youtu.be/AmdLVWMdjOk [V-page]. OLDER; career-focused, optional.
74. **Andrej Karpathy — AGI is still a decade away** — Dwarkesh Podcast; 17 Oct 2025; ~2.5 h; https://www.dwarkesh.com/p/andrej-karpathy [V-ref]. See sceptical section.
75. **Claude Code & the Future of Engineering** — Boris Cherny, Acquired Unplugged (WorkOS); https://www.youtube.com/watch?v=RkQQ7WEor7w [V-ref, single secondary wiki source; date not confirmed].
76. **CHM Live with Boris Cherny** — Computer History Museum, 26 Sep 2026 per Podwise; [URL unconfirmed] — [Podwise](https://podwise.ai/episodes/9032047).

#### E. Software factories / dark factories / spec-driven development

- Core videos already listed: entries 42 and 62 (Willison), 26 and 27 (Horthy, Huntley), 38 (Zach Lloyd), 35/67/68/69 (Yegge), 70/71 (Huntley), 37 (Ralph loops), 52/53 (Pocock's Ralph-style AFK loops), 50 (WeAreDevelopers).
- StrongDM: the primary source is written, not video — "Software Factories And The Agentic Moment", Justin McCarthy, 6 Feb 2026 — [factory.strongdm.ai](https://factory.strongdm.ai/); Willison's write-up — [simonwillison.net](https://simonwillison.net/2026/Feb/7/software-factory/). Willison saw a StrongDM demo in October 2025 — [simonwillison.net](https://simonwillison.net/2026/Sep/27/2026-in-llms-so-far/); I found no public recording of it.
- Justin McCarthy is listed as a speaker at an event with a Sched page (eaischarlotte2026) — [Sched](https://eaischarlotte2026.sched.com/speaker/justin_mccarthy.29xiwcti); not opened, recording status unknown.
- Dan Shapiro: StrongDM cites his "Five Levels from Spicy Autocomplete to the Software Factory" as related work — [factory.strongdm.ai](https://factory.strongdm.ai/). I found no video or podcast by Shapiro himself; a podcast episode discussing level five and StrongDM exists on Podwise but its host/guest is unconfirmed — [Podwise](https://podwise.ai/dashboard/episodes/7262688).
- Steve Yegge, "From Vibe Code to Fleet Mode" (AI Summit Spring 2026, 22 min) and a talk introducing "Gas City" exist on IT Revolution's video library but are behind login — see Paid section.

#### F. Sceptical or critical material

77. **Why Software Factories Fail** — Dex Horthy (entry 26) and **The Great Loops Debate** (entry 27): criticism from people who build these systems.
78. **Agents Made Code Free. Maintaining It Didn't Get Cheaper.** — Dmitry Buykin (Maersk); AI Engineer 2026; 18 min; https://ai.engineer/talks/oeknLUsN_GE-agents-made-code-free-maintaining-it-didnt [V-page]. Title-level: maintenance cost of agent-written code from a large enterprise — [ai.engineer talks](https://ai.engineer/talks).
79. **You Can't Tell What an Agent Skill Will Do by Reading It** — Roey Ben Chaim (Zenity); AI Engineer 2026; 15 min; https://ai.engineer/talks/_7P580m4kPY-you-cant-tell-what-agent-skill-will [V-page]. Title-level: security risk in the skills supply chain — [ai.engineer talks](https://ai.engineer/talks).
80. **No More Slop** — swyx; AI Engineer; https://ai.engineer/talks/IoiHI7p12Ao-no-more-slop-swyx [V-page]. Title-level only (no description on the page I read) — [ai.engineer llms.txt](https://www.ai.engineer/llms.txt).
81. **"'Coding Is Solved' Is a Lie"** — ThePrimeagen (The PrimeTime); June 2026 per a summary index; [URL unconfirmed]. Described as a rant against the "coding is solved" narrative from Anthropic and Boris Cherny; pair with entry 41 — [rosetta.to index](https://rosetta.to/u/theprimetimeagen/2026). Also "Prime Reacts - Why I Stopped Using AI Code Editors" (2025, OLDER) — [yt.chop.dev](https://yt.chop.dev/en/v/y3_TY4K8hVE).
82. **Theo, "Coding with agents is a trap, and we all fell for it"** — X post, May 2026 — [X](https://x.com/theo/status/2053924497267593593); a matching video is implied by aggregators but [URL unconfirmed]. A May 2026 summary describes Theo responding to ThePrimeagen's sceptical takes by arguing the problem is process, not technology — [rosetta.to](https://rosetta.to/u/t3dotgg/topic/artificial-intelligence/2026).
83. **Karpathy on Dwarkesh** (entry 74): argues "decade of agents" rather than year of agents; coverage notes he found coding agents not net useful for his nanochat project — [dwarkesh.com](https://www.dwarkesh.com/p/andrej-karpathy), [Dataconomy](https://dataconomy.com/2025/10/20/karpathy-ai-agents-are-a-decade-away-from-viability/). OLDER (Oct 2025), predates the November 2025 inflection Willison describes.
84. Matt Pocock (entry 52) is a constructive sceptic: he argues against spec-to-code pipelines and says fully automated pipelines produce low-quality output — [transcript notes](https://github.com/shanraisshan/claude-code-best-practice/blob/main/videos/claude-matt-pocock-24-apr-26.md).

### Inferences

Proposed must-watch core, in order (my ranking; based on source authority, recency and coverage of the factory question, not on view counts):

1. Mastering Claude Code in 30 minutes (entry 20) — baseline, older.
2. What's new in Claude Code, CwC 2026 (2) — get current.
3. CwC 2026 Opening Keynote (1).
4. Building Claude Code with Boris Cherny, Pragmatic Engineer (60).
5. Don't Build Agents, Build Skills Instead (23).
6. No Vibes Allowed / Context Engineering for Complex Codebases (24).
7. Everything We Got Wrong About Research-Plan-Implement (44).
8. Matt Pocock, Full Walkthrough: Workflow for AI Coding (52).
9. Claude Agent SDK Full Workshop (28).
10. Getting to production faster with Claude Managed Agents (4).
11. Claude for long-horizon tasks (31).
12. Simon Willison on Lenny's Podcast, dark factories (62).
13. Simon Willison, 2026 in LLMs (so far) (42).
14. Inventing the Ralph Wiggum Loop, Dev Interrupted (70).
15. Steve Yegge on Gas Town, Software Engineering Daily 1908 (68) (or 35 for the short talk).
16. The Great Loops Debate (27).
17. Why Software Factories Fail (26).
18. Running an AI-native engineering org (5).
19. The expanding toolkit (7).
20. One sceptical outsider: ThePrimeagen "'Coding Is Solved' Is a Lie" (81) or Maersk's maintenance talk (78), after Boris at Sequoia AI Ascent (41).

- The order runs tool basics, then method (skills, context), then harness building, then autonomy/factories, then critique. Items 16, 17 and 20 are deliberately last so the factory material is tested against its strongest objections.
- The dark-factory idea reached video mainly through commentators (Willison) rather than through StrongDM itself, so claims about StrongDM's results rest on its written post and Willison's reporting.
- Several 2026 AI Engineer talks (Uber, "Merge Is the Bottleneck", Robinhood) suggest by their titles that the binding constraint has moved from code generation to merge and review; I have not watched them, so this is a title-based inference.

### Gaps

- I did not open any youtube.com page, so view counts, exact upload dates and several lengths are unverified; all "[URL unconfirmed]" items need a manual title search.
- No recorded talk found from StrongDM (McCarthy, Jay Taylor, Navan Chauhan) or from Dan Shapiro.
- LangChain Interrupt 2026, QCon 2026, GOTO 2026 and Strange Loop-style talks: searches returned nothing usable. Not evidence that none exist.
- Changelog episodes on agentic coding: none surfaced.
- No METR-productivity-study talk found; only secondary written coverage.
- Code with Claude 2025 individual session URLs (other than entry 20) and Code with Claude London/Tokyo 2026 recordings not verified.
- The catalog has roughly 85 line items but only about 55 have a page-verified or ID-bearing URL; the rest are flagged.

---

## Key question 2: Which channels consistently publish high-quality, current material?

### Takeaway

Three sources carry most of the verified, current material: Anthropic's own channel (Code with Claude playlist), AI Engineer (1,508 indexed talks, with heavy 2026 coverage of coding agents), and a handful of interview shows (Lenny's Podcast, Pragmatic Engineer, Latent Space, Y Combinator). Among individual practitioners, Matt Pocock and IndyDevDan are the most consistently cited for hands-on Claude Code workflow.

### Cited Findings

- **Anthropic** — https://www.youtube.com/@anthropic-ai . Hosts the Code with Claude 2026 recordings (19 SF videos, about 8 hours) — [Anthropic blog](https://claude.com/blog/code-w-claude-sf-2026-sf), [PiLastDigit repo](https://github.com/PiLastDigit/Code-With-Claude). A July 2026 channel review calls it "underused as a learning resource" and notes release demos rarely exceed 15 minutes — [rentierdigital](https://rentierdigital.xyz/blog/best-claude-code-youtube-channels-2026). One community post says recordings are on the "@claude" channel; channel handle for the playlist is therefore ambiguous — [chrisebert.net](https://chrisebert.net/code-with-claude-2026-recordings-now-available/).
- **AI Engineer** — talk atlas at https://ai.engineer/talks lists 1,508 talks; each talk page embeds the YouTube ID and offers a `.md` transcript version — [ai.engineer llms.txt](https://www.ai.engineer/llms.txt). 34 talks are tied to Anthropic speakers — [ai.engineer/orgs/anthropic](https://ai.engineer/orgs/anthropic).
- **Lenny's Podcast** (https://www.youtube.com/@LennysPodcast), **Y Combinator** (https://www.youtube.com/@ycombinator), **The Pragmatic Engineer** (https://www.youtube.com/@pragmaticengineer), **Every** (https://www.youtube.com/@every_media), **MLOps Community** (https://www.youtube.com/@MLOps), **Ryan Peterman** (https://www.youtube.com/@ryanlpeterman) — listed as the subscribe set by a widely used Claude Code best-practice repo — [shanraisshan](https://github.com/shanraisshan/claude-code-best-practice).
- **Latent Space** — 2025–2026 episodes with Cherny/Wu, Yegge, Rieseberg, Shihipar — [latent.space](https://www.latent.space/p/claude-code), [latent.space/p/thariq](https://latent.space/p/thariq).
- **Simon Willison's blog** — not a channel, but he posts annotated notes with timestamps for each of his talks and podcast appearances — [example](https://simonwillison.net/2026/Apr/2/lennys-podcast/).
- **Matt Pocock / AI Hero** — skills-driven Claude Code workflow; tracker reports videos at ~610K and ~317K views (single October 2026 tracker) — search summary of [shanraisshan tracker](https://github.com/shanraisshan/claude-code-best-practice/blob/main/videos/claude-matt-pocock-24-apr-26.md); site https://www.aihero.dev .
- **IndyDevDan** — described as the most systematic on CLAUDE.md, hooks and MCP, intermediate to advanced — [rentierdigital](https://rentierdigital.xyz/blog/best-claude-code-youtube-channels-2026); active in 2026 on multi-agent orchestration — [recapio](https://recapio.com/digest/claude-code-multi-agent-orchestration-with-opus-4-6-tmux-and-agent-sandboxes-by-indydevdan).
- **Dev Interrupted** — carried both the Huntley and the Ralph/Gas Town episodes in January 2026 — [Dev Interrupted](https://devinterrupted.substack.com/p/inventing-the-ralph-wiggum-loop-creator).
- **Theo (t3.gg)** and **ThePrimeagen (The PrimeTime)** — both active in 2026 on agents; Theo broadly bullish with process criticism, ThePrimeagen sceptical — [rosetta.to Theo](https://rosetta.to/u/t3dotgg/2026), [rosetta.to PrimeTime](https://rosetta.to/u/theprimetimeagen/2026). Summaries are auto-generated.
- Other channels named in the same July 2026 review: **Fireship** (fast install-to-first-loop, skips CLAUDE.md and permissions), **Matthew Berman** (model comparisons), **Corbin Brown** (long project builds showing how agentic workflows fail) — [rentierdigital](https://rentierdigital.xyz/blog/best-claude-code-youtube-channels-2026).
- **Cole Medin** — cited for subagent workflow videos and a long March 2026 session — [dev.to](https://dev.to/paweljanda/claude-code-club-issue-1-106f).

### Inferences

- Tier 1 (primary, current, verifiable): Anthropic, AI Engineer, Simon Willison's annotated posts. Tier 2 (long interviews with primary sources): Pragmatic Engineer, Lenny's Podcast, Latent Space, Y Combinator, Dev Interrupted. Tier 3 (hands-on practitioners): Matt Pocock, IndyDevDan, Cole Medin; Theo and ThePrimeagen for opinion and balance.
- "AI Jason" was named in the brief; no search surfaced current agentic-coding material from that channel, so I cannot confirm it is relevant or active in 2026.

### Gaps

- I have no subscriber counts or posting-frequency data for any channel.
- The one channel-ranking article I used is a single blog of unknown authority; treat its rankings as one opinion.
- Cole Medin, AI Jason and Theo relevance rests on thin or auto-generated secondary sources.

---

## Paid or inaccessible resources

| Title | Speaker / channel | URL | Access model / price shown | Reportedly covers | Why it looked worth investigating | Status |
|---|---|---|---|---|---|---|
| AI Coding Crash Course | Matt Pocock / AI Hero | https://www.aihero.dev/workshops/ai-coding-crash-course | Paid; $299 full price, $99 for previous cohort members; a $199 offer ended 24 Aug 2026 (from search listing) | Structured version of his AI coding workflow | Same author as the strongest free practitioner walkthrough (entry 52) | Paid; not accessed |
| Claude Code for Real Engineers (cohort) | Matt Pocock / AI Hero | promoted on https://www.aihero.dev/real-world-feature-build-with-claude-code | Paid cohort; price not shown on the page I read | Claude Code workflow: grill-me, PRDs, Ralph loops, QA | Source of the skills referenced across his free videos | Paid; price not found. A third-party reseller page (genitrader.com) lists it; not an official source, do not use |
| Tactical Agentic Coding | IndyDevDan | official page not found (reportedly agenticengineer.com); only a reseller listing at udcourse.com surfaced | Paid; reseller shows $1,997 list price and a $49 "sale", which I could not match to official pricing and which looks like an unauthorised resale | 14 modules, ~6.5 h, production agentic engineering (reseller description) | The paid backbone of the most-cited advanced Claude Code channel | Paid; official price unconfirmed |
| Dynamous community / agentic coding course | Cole Medin | not found | Unknown | Unknown | Named practitioner in the brief | No results; unverified |
| Steve Yegge talk introducing "Gas City" (Gene Kim / IT Revolution event) and "From Vibe Code to Fleet Mode" (AI Summit Spring 2026, 22 min) | Steve Yegge / IT Revolution | https://videos2.itrevolution.com/watch/1184927954/ ; author page https://reader.itrevolution.com/library/authors/steve-yegge | Login wall ("Log in to watch"); pricing not shown | Shift to fleets of autonomous agents; Gas City as SDK successor to Gas Town | Most recent Yegge talk on fleet orchestration; not on YouTube as far as I found | Login wall |
| Live with Tim O'Reilly: A Conversation with Steve Yegge | O'Reilly | https://www.oreilly.com/videos/-/0642572330194/ | O'Reilly learning platform (subscription); March 2026, 57 min | Gas Town as a proof-of-concept orchestrator he warned people not to use | Candid long-form Yegge on the limits of Gas Town | Likely subscription; not accessed |
| How Claude Code is built (newsletter deep dive with Boris Cherny and Sid Bidasaria) | The Pragmatic Engineer | https://newsletter.pragmaticengineer.com/p/how-claude-code-is-built | Substack; may be partly subscriber-only (not checked) | Engineering internals of Claude Code | Written companion to entry 60 | Not opened; possible paywall |
| Claude Code: Agentic Coding (book/video) | Packt | https://www.packtpub.com/product/claude-code-agentic-coding/9781808349898 | Paid; price not seen | Unknown | Surfaced in course search only | Paid; low priority |
| Agentic Coding and Workflows for Developers | Dan Mason / Maven | https://maven.com/dan-mason/agentic-coding-and-workflows | Paid cohort; price not seen | Unknown | Surfaced in course search only | Paid; low priority |

Fetch-limited or partially read resources (not paywalled):

- https://ai.engineer/talks — only 36 of 1,508 talks rendered; no event/date/view fields. Many relevant 2026 talks are probably missing from this catalog.
- https://ai.engineer/orgs/anthropic — only 6 of 34 Anthropic talks rendered ("Load more").
- ai.engineer speaker pages (Cherny, Yegge, Huntley, Horthy) — "Loading more talks" truncated the lists; Huntley's keynote "Everything Is a Factory" (Ralph to Loom) is mentioned in search results but I could not get its URL.
- https://github.com/shanraisshan/claude-code-best-practice/tree/main/videos — directory listing truncated at 8 files.
- https://claude-code-best-practics.netlify.app — page over 125K characters, only first 100K read.
- https://www.latent.space/p/claude-code — last ~13K characters not read; https://latent.space/p/thariq and https://www.latent.space/p/felix-anthropic not opened.
- YouTube pages and the Code with Claude playlist were not opened directly; all IDs come from indexing pages.
- MCP Dev Summit recordings: schedules found, no recording links found.
- X/Twitter posts (YC, Theo) seen only through search snippets.
