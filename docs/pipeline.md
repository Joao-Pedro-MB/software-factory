# The pipeline

How a run moves through the graph, why it can run unattended, and how the issues are planned.

It is a plain-Python **state graph** (no LangChain/LangGraph). Every LLM node
is a *fresh* headless `claude -p` session using your existing Claude Code
login; the repo on disk is the only memory between nodes.

## The graph

```
intake → research → decide → prd ⇄ plan_review → scaffold → holdout → issues
                                    (≤2 revisions)      (optional: hidden acceptance scenarios)
       → implement ⟲ (one issue per session, TDD, ≤3 attempts per issue, stops early on a repeated failure)
       → review ──changes──▶ new issues ─▶ implement   (≤2 rounds; also runs the holdout scenarios)
              └─ship──▶ ship → END (tag v0.1.N, or v0.1.N-partial)
```

| node | model | writes | routing |
|---|---|---|---|
| intake | — | git repo, `docs/IDEA.md` | → research |
| research | sonnet + web | `docs/research.md` | → decide |
| decide | opus | `docs/decisions.md` (self-grilled Q→A, stack, **MVP cap**) | → prd |
| prd | opus | `docs/PRD.md` with testable acceptance criteria | → plan_review |
| plan_review | sonnet (≠ author) | — | approved → scaffold, else → prd |
| scaffold | sonnet | skeleton, smoke test, `.factory/contract.json` | gate green → issues |
| holdout | opus (≠ implementer) | hidden scenarios, moved at once into an external store (never committed) | → issues; no valid file after retries → skipped, run continues |
| issues | sonnet | `issues/NNN-*.md` vertical slices, each with `covers: [criterion ids]` and, when it needs another slice first, `blocked_by: [...]` | every PRD criterion claimed and every `blocked_by` entry sound → implement; else retried, then recorded and the run continues (an unsound `blocked_by` entry then counts as absent) |
| implement | sonnet | code + tests for the next open issue | loops until no open issues → review |
| review | opus (≠ implementer) | `docs/review-N.md`; runs the holdout scenarios first | any blocker/major finding with evidence → issues → implement; else → ship |
| ship | haiku | README, CHANGELOG, `docs/FACTORY-REPORT.md` | tag → END |

Models (pinned full IDs), reasoning effort, budgets, timeouts and every loop bound live in `config.toml`. A build with a stack
also gets a block of text at the end of the prompts of decide, prd, plan_review, issues, implement and review (see [Prompt blocks](stacks.md#prompt-blocks-the-design-reviewer-review-finding-kinds-and-the-data-skill)
under [Stacks and staged gates](stacks.md)).

`factory change` runs a shorter graph on a clone of an existing project: no research, decide or scaffold, an
`onboard` node that writes the gate from the project's own checks, and a `deliver` node that pushes one commit and
opens a draft request. The loops, the bounds and everything below are the same. See
[existing-projects.md](existing-projects.md).

## Why it can run unattended

- **The orchestrator owns ground truth.** It runs the test command itself and
  decides "green": exit 0, at least one test, the passing count never drops,
  and no new skip/xfail markers. An agent saying "done" is not enough.
- **The orchestrator owns git.** Agents can't commit, reset, tag or push. Each
  green issue is one commit; an issue that fails 3 times is marked `blocked`
  and its changes are discarded so the next issue starts from green.
- **The gate judges a tree, not the workspace.** After a writer session the orchestrator stages the workspace,
  gets a git tree id, checks that tree as data, has git write it into a fresh directory (an *export*) and runs the
  tests there; see [Exports and guarantees](sandbox.md#exports-and-guarantees). The sha256 of `.factory/contract.json` is recorded when scaffold is
  green; a later gate whose tree holds a different contract is red. The staging step before the gate removes nested repositories, over-limit files and special
  files from the workspace (see [Exports and guarantees](sandbox.md#exports-and-guarantees)); apart from that the gate deletes nothing: a red result leaves
  the work in the workspace and tells the agent why (a node that gives up on an attempt discards it). Git paths are read unquoted (`core.quotepath=off`, `-z`), so non-ASCII names
  work. Edits to test files committed earlier are not blocked (later issues legitimately extend them) but are
  recorded in `state.json` (`test_edits`), shown to the reviewer and listed in the report. In a build with a stack the tests
  earlier issues committed are also **frozen**: a later attempt may add tests and cases and move tests, but a test that no longer runs, that has fewer
  cases or that fails is refused unless the planner said the issue may revise it, and the test files an attempt changed or deleted are run again as the last commit had them
  against the attempt's code (see [Frozen tests](stacks.md#frozen-tests)).
- **Planning nodes are confined.** research, decide, prd and issues may write
  only their own artifact (`docs/research.md`, `docs/decisions.md`,
  `docs/PRD.md`, `issues/*.md`). Any other changed file (gitignored paths
  excepted) discards the attempt and retries the node.
- **The reviewer is read-only and must show evidence.** It runs in an export of
  `HEAD`: files it creates are gone with its throwaway view (sandbox on) or with the
  export (sandbox off) and never reach the workspace, and its Bash allowlist has no
  `touch`, `mkdir` or `chmod`. Each finding carries `evidence` (the command and
  output, or `file:line`); a blocker or major without it is downgraded to minor.
  Routing follows the findings, not the verdict: any remaining blocker or major
  sends the work back to implement, up to the round cap. A `changes` verdict
  with no such finding is overridden, and `docs/review-N.md` says so.
- **Progress-based stopping.** Each failed attempt gets a signature (reason plus
  the tail of the test output, with addresses, temp paths, durations and
  timestamps removed; other numbers are kept). The same signature twice in a row
  with no gain in passing tests means `stalled`; a green attempt that reports
  `done: false` is committed progress and counts toward neither, only the
  attempt cap. A, B, A means
  `oscillating`; both block the issue before the attempt cap (`attempt_cap`).
  Issues never reached because of the implement-run cap are `run_cap`.
- **A spec conflict is a third ending.** An implementer that finds two criteria contradict, or that its issue cannot be
  done as written, returns a `conflict` object (`criterion`, `explanation`, `evidence`) with its result and `done: false`; a conflict beside
  `done: true` is ignored (a `conflict_ignored` event) and the attempt is judged as any other. The issue is
  blocked at once with reason `spec_conflict`; the attempt's changes are discarded and nothing of them is committed
  (the gate does not run: G3 is untouched); no further attempt is made. It is neither a failed attempt (no failure
  signature, no retry note) nor an outage, but it is a session, so it counts against `max_implement_runs`: an
  implementer claiming a conflict on every issue costs one session per issue, and the run ends partial (G6). The claim
  is kept in `state["conflicts"][<issue file>]` as `{criterion, explanation, evidence, verdict}` (`verdict` is empty
  until reviewed, then `confirmed` or `refuted`). It is text the implementer controls, so each field is one bounded
  line (explanation 500 characters, evidence 800), `criterion` is kept only if it is a criterion id of the PRD, and
  wherever the claim lands (the issue's factory note, the review prompt, `docs/FACTORY-REPORT.md`) it is inside a
  code fence its own backticks cannot close; the review prompt labels it as unverified data. The reviewer returns a
  `conflict_verdicts` entry per claim: a confirmed one stays blocked; a refutation with evidence becomes a major
  finding and so a new issue. Either way the issue stays blocked and the verdict is partial. The event log records the blocking as an
  `issue_status` event with `reason: spec_conflict` (`factory stats` does not break reasons out yet). A state from before this has no `conflicts` and reports as before.
- **Every cycle is bounded** (plan revisions, attempts per issue, implement
  runs, review rounds, node retries, total steps), and there is a hard **USD
  cap** per session and per run.
- **An outage is not a failed attempt.** A session that ends without a trustworthy result (it never started, timed
  out, exited oddly or printed something that is not exactly one JSON document), or whose result carries an
  `api_error_status` of 408, 429 or any 5xx (529 "overloaded" included), is a transient failure. Other statuses (400,
  401, 403, 404 ...) and ordinary agent errors are not: waiting does not fix them, so they use the node's retries as
  before. A transient failure uses its own counter, `max_infra_retries` (default 4), and waits `infra_backoff_s`
  (default 30) seconds, doubling per try up to 600, before the node runs again; it uses no node retry, no implement
  run and no issue attempt (`implement` puts both counters back, so three outages then a green session leave the
  issue at attempt 1). At the cap the run fails at that node and `factory resume <slug> --retry` continues it. The
  pause is checkpointed first and Ctrl-C ends it like any interrupt. This does not weaken G6: an untrusted ending is
  still charged the whole session budget, still counts a step, and the cap bounds how many a session can buy.
- **Checkpointed.** State is saved after every node; `factory resume` picks up
  where a crash, Ctrl-C or budget stop left off.
- **Permissions are allowlisted per node.** Edits are auto-accepted inside the
  build repo only. Bash is limited to toolchain/test/read-only commands, and
  denied calls are recorded in the report. Sessions run with `--permission-prompts none`, so a call
  outside the allowlist is denied at once instead of waiting for an answer nobody gives, and the
  rules every session reads say to make one plain command per call (no chaining, heredocs or `cd`).
  The allowlist prevents accidents;
  the [OS sandbox](sandbox.md) is what contains a session that runs arbitrary code
  (`python3 …`/`npm …`).

## Issues can say what blocks them

An issue lists the issues that must be done before it in its frontmatter: `blocked_by: [001, 002]` (the same one-line
form as `covers`; each entry is the number or the file name of another issue, at most 10). The `issues` node refuses,
with the list in the retry's prompt and the attempt's files discarded, an entry that names no existing issue file (or
two), an issue that blocks itself, more than 10 entries, and a cycle. When the retries run out the run continues, as
with an uncovered criterion: it records `blockers_invalid` under "Bounds reached", keeps the entries (bounded, issue file and
entry only) in the state's `invalid_blockers`, lists them in the factory report, and **treats each such entry as absent**: an
unresolvable or surplus entry and a self-reference are dropped, and of a cycle the one edge that closes it is dropped, so an
issue never waits for ever on something that cannot happen. A name is data: only an entry that resolves to an
existing issue file is ever used, and wherever one is shown (failure text, retry prompt, factory note, report) it is cut
to letters, digits and `. _ + -`, bounded.

The next issue is the first open one whose blockers are all `done`, read from `HEAD`'s blobs (never from the workspace,
where an implementer could rewrite another issue's blockers or status: the copies are restored from `HEAD` before the
gate and ignored by the choice). A build without `blocked_by` therefore works the open issues in file order, as before.
Issues the review creates have no blockers.

When open issues remain and none is ready, each waits on an issue that is blocked, deferred or missing. All of them are
then blocked at once, in one commit (`docs(factory): issues blocked by a dependency`), with reason `dependency` in
`state["blocked_reason"]`, the `issue_status` event and the report (`## Blocked: dependency`, a `blocked-dependency` cell
in the traceability matrix, and a partial reason). This runs no session and counts no implement run or attempt, so it
spends no budget and cannot loop: after it no issue is open (G6). Before marking, the workspace is reset to `HEAD`, so
a marking that an interrupted run left uncommitted is neither applied twice nor committed with red work, and if the
commit fails or the run is interrupted the files are put back: the issues stay open and the resumed run marks them
again (a kill between the commit and the state save leaves them blocked at `HEAD` with no `dependency` entry in the
state: they report as plain blocked). This touches G3 (only orchestrator-written issue files change; nothing ungated is
committed) and G6; tested in `DependencyEdges`. The run cap still wins: at the cap the open issues are `run_cap`.

## Issues carry their interfaces and constraints

Each issue file has an `## Interfaces` section (what the slice consumes and produces, with exact signatures) and a
`## Constraints` section (the PRD requirements that bind it, copied word for word), both asked for by
`prompts/issues.md`. A session builds one issue from a fresh start, so `prompts/implement.md` tells it to honour both.
They are prompt guidance, not checked by the orchestrator.

## Every PRD criterion is claimed by an issue

An issue declares the criteria it delivers in its frontmatter: `covers: [US-1.1, US-1.2]` (one line, a bracketed
list; the same one-line `key: [a, b]` form is where other issue keys will go). The `issues` node reads the PRD from
`HEAD` and fails, naming the ids, when a criterion is claimed by no issue that is not deferred, or an issue claims an
id the PRD does not have; the retry's prompt is shown the list (through `last_error`), and the failed attempt's files
are discarded. An entry of `covers` that is not an id at all (`US-1`, `1.1`) is named in that message with the issue file it
is in (`` `US-1` (001-thing.md) ``) when it is short and plain (letters, digits, `.`, `_`, `-`, up to 24 characters), and by its place
(`entry 3 of 001-thing.md (not quoted: ...)`) otherwise, since a long or odd entry is text a prompt does not carry; this is so for every
build, with a stack or without. When the retries run out the run continues, records `criteria_uncovered` under "Bounds reached", lists
the unclaimed ids in the report (`## Acceptance criteria claimed by no issue`) and the build is `partial`.

What counts as a criterion id: `US-<story>.<n>` (one to three digits each) that *starts a criterion line* (after a list
marker, checkbox, table bar or bold), so an id quoted inside a sentence is not required; lines under an "Out of scope"
(or "Not in scope", "Non-goals") heading, or a bold line of that name, up to the next heading of the same or a higher
level, and lines inside code fences are skipped, so an id quoted there is not required (claiming one is an unknown
id). At most 200 criteria are read, each once. A PRD with no such ids has nothing to claim: nothing is checked or
recorded, which is also how a build from before this check behaves. Issue files and the PRD are written by sessions, so
an id is data: an entry of `covers` is kept only if it has that shape and names a PRD criterion (at most 20 per
issue, each cut at 100 characters); anything else is only counted (`criteria.unknown`) and never reaches state, an
event, the report or a retry prompt.

State: `claims` (issue file name to its criterion ids, only for issues that are not deferred; issues made by the
review are added) and `criteria` (`required`, `unclaimed`, `unknown`), both absent in a state from before. Claims are
what an agent says; the report's traceability matrix (below) is where a false one shows, an issue done while
its criterion's hidden check fails.

Issues the review makes from a failing hidden check carry that criterion's id in `covers`. The id is the scenario's
own id, one of the three things (id, title, pass/fail) that may leave the holdout store: it is a claim only if it is a
failing scenario's id and also a criterion of the PRD, and nothing else of the scenario is read. This touches G4
(hidden scenarios): tested in `CriterionCoverageFromHoldouts` with a marker string that must not appear in the
issue, state, prompts or git history.

## The report traces each criterion to its issues and its hidden check

At ship `docs/FACTORY-REPORT.md` gains `## Criteria traceability`, a table with one row per PRD criterion: `Criterion`,
`Issues` (the issues that claimed it, at most five, then `+N`), `Status` (how each ended: done, blocked, open or
deferred, read from `HEAD`) and `Holdout`: `PASS`, `FAIL`, `uncheckable` or `none`. A scenario checks a criterion when
its id is the criterion's id (or that id plus a short `-suffix`); with several scenarios, all must pass for `PASS`.
`uncheckable` means no scenario but the holdout writer named the criterion in its `uncovered` list; `none` means
neither (also the value when no hidden scenarios ran). A false claim shows as an issue `done` beside `FAIL`. The table
is absent from a state without `criteria` (one from before this), and is built only at ship, from criterion ids, issue
file names, statuses and pass/fail: no scenario title, command or text (G4, hidden scenarios; tested with marker strings
in `TraceabilityMatrix`). Cells keep only letters, digits and `. _ + -`, bounded, so nothing can break the table. No
prompt is given the matrix; a build's prompts never include the report.

After the holdout writer runs, `holdout.uncheckable` (PRD ids named in its `uncovered` list; only ids the PRD really has
are taken, never its text) and `holdout.unaccounted` (PRD criteria with neither a scenario nor such a mention) are
recorded as ids, and the report lists the unaccounted ones under `## Acceptance criteria with no hidden check and not
listed as uncheckable`.

Limits to know about:

- Scenarios never run in the workspace: they run in an export of `HEAD`. With the
  sandbox on each scenario gets a throwaway overlay of it, so nothing a scenario
  writes survives; with `mode = "off"` the export is a disposable directory that
  is deleted after the batch, and what one scenario writes there is seen by the
  next.
- Scenario titles and the `uncovered` list are free text written by the holdout
  agent. They do appear in `state.json`, prompts and the report, so they are
  format-checked (single line, bounded length) but their content is not
  otherwise policed.
- Scenarios run with the orchestrator's environment, and a run can spend up to
  `max_holdout_scenarios` × `holdout_scenario_timeout_s` seconds on them at each
  of review and ship. Captured output is capped at 1,000,000 characters per
  stream and files a scenario writes itself at 64 MB each (a program that is stopped there, a database or a generated input over 64 MB, fails the
  scenario: the reason says `a file it wrote was over the 64 MiB limit`, or shows the end of stderr). A scenario that is still running at
  `holdout_scenario_timeout_s` is reported as `timed out after N s` whatever its expectations say. The session that writes the scenarios is told both
  limits (`prompts/holdout.md`), so that it keeps inputs small and lists a criterion that needs a large one under `uncovered`. The environment of a
  scenario is the orchestrator's; with a stack and `[sandbox] mode = "off"` the toolbox's `bin` is first on PATH and the stack's `env` is set, as for a stage.
