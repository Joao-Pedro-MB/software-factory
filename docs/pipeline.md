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
       → review ──changes──▶ new issues ─▶ implement   (≤4 rounds; also runs the holdout scenarios)
              ├─a spec conflict confirmed──▶ amend ─▶ [holdout again] ─▶ implement   (≤2 amendments, one more round each)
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
| issues | sonnet | `issues/NNN-*.md` vertical slices, each with `covers: [criterion ids]` and, when it needs another slice first, `blocked_by: [...]` | every PRD criterion claimed, every `blocked_by` entry sound and no more files than `max_issues` (a file over the cap that plans nothing is removed) → implement; else retried, then recorded and the run continues (an unsound `blocked_by` entry then counts as absent) |
| implement | sonnet | code + tests for the next open issue | loops until no open issues → review |
| review | opus (≠ implementer) | `docs/review-N.md`; runs the holdout scenarios first; a failing scenario the review disputes with evidence is settled by the `holdout_arbiter` session (rewritten, or overruled and filed) | any blocker/major finding with evidence (in a later round: and in scope, see below) → issues → implement; else → ship; a confirmed spec conflict that can be repaired → amend (after the issues of its findings are filed) |
| amend | opus | `docs/PRD.md` (only that file, taken back from a view of the first writer's tree), corrected from the brief; the issues filed again | checked against HEAD, then read against the brief by `amend_judge` (sonnet, read-only), then committed → holdout (the scenarios of the affected criteria written again and merged) or implement; given up on → implement |
| ship | haiku | README, CHANGELOG, `docs/FACTORY-REPORT.md` | tag → END |

The hidden scenarios after an amendment are written again by one session that is told, after its prompt, which criteria the amendment affected (`amend_note`: it writes for those only, a scenario for each under the criterion's own id (the note says the id form the store takes) and at most `max_holdout_scenarios`, and names one under `uncovered` only when no shell command can check it); the store keeps the scenarios of every other criterion as they were (`merged_store`). An affected criterion that has neither a scenario nor a mention under `uncovered` after that is asked for once more, in one more session for those criteria alone that is told the session before it left them out, when the budget can pay what the first session cost. A second session that ran and left no file that holds changes nothing; one that could not run (an outage, the machine, a session that never started) fails the node as the first session's does, and the node's next try runs both again: one second session for each try of the node, and nothing is kept in the state between tries. In a change run what the second session wrote is judged on the project as it was, as the first session's is. The console line and the `holdout_rewrite` event (criteria, written, asked_again, unchecked, and `not_written`: `budget` or `invalid`) carry counts and criterion ids only. An amended criterion that still has no scenario makes the run `partial`, as before.

A review finding whose subject is the PRD itself (`prd_lines`: two or more `docs/PRD.md:<line>` references to non-blank lines that cannot both hold, on a blocker or major finding with evidence; the orchestrator checks that they exist and differ) is no implement issue: it takes the amend road as a confirmed conflict with cause `prd` does (same judge, same bounds, same budget guard, the affected hidden checks written again) under a conflict record of its own (`state["conflicts"]["prd-contradiction-r<round>-<n>"]`, `review_found`), and the amendment commits the PRD with no issue filed again. The same two lines found again are not recorded again. When the amendment is refused or its bounds are used up, the report's section "PRD contradictions found by the review" holds the note, once. A contradiction about where code lives that no criterion depends on is a minor note (`prompts/review.md`). The plan stage's `docs/open-plan-problems.md` is free text written when the plan review is still not satisfied after its revisions; nothing reads it afterwards, so a contradiction left there reaches the amend road only when a review finds it.

**The PRD against the idea (new builds only; `claims.idea_claims_on` is the one switch).** Every review round is asked to compare the PRD's criteria and examples with `docs/IDEA.md`. A finding with `idea_quote` (one whole sentence or line of the idea, table rows and code lines too, 8 to 1200 characters, verified by the orchestrator; a quote of at least 4 words in the idea's order that lacks its formatting, is a part of a sentence or has `...` in it is replaced by the whole sentence it is from; two findings of one round about the same sentence and line are two claims unless they say the same) and at least one line of the PRD in `prd_lines` (`docs/PRD.md:<line>`, `PRD.md:<line>`, a range of up to 20 lines, or a criterion id; quote marks around the quote are taken off) takes the amend road at any severity, evidence or not, before the scope rule of later rounds, and also with `max_prd_amendments = 0`; a quote or a line that cannot be found leaves an ordinary finding, and the review document says so. The same quote with the same cited text is not sent again unless the PRD was changed for it; after `unchanged`, the same quote is the same claim only when it cites no text that was not judged then. A change made for a claim must change or remove a line the claim cites, else it is refused. Later rounds are told what was decided and why. The amend session must answer every such claim, in `changes` or in `unchanged` with a reason (silence is refused, and so it is for a contradiction inside the PRD, which is also recorded anew when it is found again after a change), and the judge reads the answer whether or not the PRD changed: who is right is both sessions' to say. An `unchanged` answer it rejects is retried with its reason, then given up, so the run is partial (a contradiction inside the PRD with no claim against the idea is judged only when the PRD changed, as before). When the PRD changed for such a claim the orchestrator files one issue (`covers` the affected criteria; `revises` the done issues that claim them and froze tests; `kind: fix` where findings have a kind) to make the code and tests agree; an issue that finds them right changes nothing and is done. The next review is asked about it, and left unfinished it is a serious finding left unfixed. A claim the reviewer gave as a blocker or major finding with evidence (as given, before any downgrade) that ends `unchanged` is still a defect to look at: the orchestrator files one issue, at most one per amendment, that the PRD stands and the code and tests are to be checked against the cited criteria (or lines), with the finding as fenced data; left unfinished it is named among the serious findings left unfixed. Its `revises` covers only the frozen tests the finding cites, since the PRD was just found right. A minor claim that ends `unchanged` files nothing. Repeated as a serious finding after that answer, a claim that got no issue is filed as an ordinary finding, whatever a later round's scope. A serious claim with evidence that no amendment decides (switched off, used up, no budget, skipped or given up) is named among the serious findings left unfixed, and while a review round can still send work back the orchestrator files one issue to check the code against the PRD as it stands; the claim stays undecided. In the first counted review after an issue filed for a claim was done without changing any code (a test, a manifest, Markdown and the factory's papers do not count), a serious finding with evidence is not held back by the round's scope (once per such issue, and the round's prompt says so). An issue filed from a finding that only this let count, or that answers or files again an issue of a claim, is an issue of the claim too, so closed the same way it lifts the scope again; the round cap bounds the chain, and a finding still raised there is named among those left unfixed. What stays unsettled is a partial reason (see [Usage](usage.md)). The plan review's and the fidelity check's prompts ask the same comparison, and in round 1 the reviewer is told to file a claim for every unit the fidelity check left `contradicted`, also when it finds the PRD right, since only decided claims about the same words that together cover every place (criterion or line) the unit names settle it.

A spec conflict claimed by an implementer that no review answered by the time the run would ship (the reviewer gave no verdict, more claims than a round shows, a claim made after the last round) is judged once before ship: `ship` goes back to `review` for one round that has no gate, no scenarios and no findings, only the session of `prompts/judge.md` on the claims. The round is outside `max_review_rounds` (the cap is raised to hold it and the round that sees what it files), happens once per run, and is refused for budget (`claim_judging_budget`) like an amendment. A confirmed claim takes the amend road as ever, a refuted one is filed again as ever. A claim made after it stays `claimed, not judged` in the report.

Models (pinned full IDs), reasoning effort, budgets, timeouts and every loop bound live in `config.toml`. A build with a stack
also gets a block of text at the end of the prompts of decide, prd, plan_review, issues, implement and review (see [Prompt blocks](stacks.md#prompt-blocks-the-design-reviewer-review-finding-kinds-and-the-data-skill)
under [Stacks and staged gates](stacks.md)).

## Why it can run unattended

- **The orchestrator owns ground truth.** It runs the test command itself and
  decides "green": exit 0, at least one test, the passing count never drops
  (one exception, below), and no new skip/xfail markers. An agent saying "done" is not enough.
  Only a `factory change` of a project without a stack lets an added marker line through, judged from lines alone: an equal line
  (whitespace folded) was removed from the same file (one removal pays for one addition), it starts like a comment (`#`, `//`,
  `/*`, `*`), it names `skipIf(`, `skipUnless(`, `skipif(` or `importorskip(` with a condition that is not a literal, or it is a
  `t.Skip` / `pytest.skip` line directly under a less indented `if` with a real condition. The code review
  is shown every marker line added since the project as it was, with the reason and three lines on either side, and a list too
  long to show whole turns the gate red. Skip forms the gate does not judge (`self.skipTest`, `SkipTest`, `pytestmark`, `.only`,
  `assumeTrue`, `@DisabledOnOs`, ...) are named to it as `path:line` (the first 20). The final report and the pull request name the
  first 50 of both as `path:line: reason` (the pull request as many as fit in its notes). That covers added lines only, as git's diff of the two trees has them: a changed condition
  above an old skip adds no marker line, nor does a two-step edit that leaves the marker line unchanged in that diff. Builds with a
  stack and `factory new` refuse every new skip.
  In a change run without a stack an issue with `revises: [base]` may end with fewer passing tests, when the test files it modified
  or deleted, put back as the last commit had them, really fail, and in no such run (all of them, each alone, the test
  configuration as it was, and the source files that start the tests: the `__init__.py` of a test directory, the scripts that the command, a Makefile or
  `package.json` names, up to four steps deep) more tests pass than in the attempt. An old script that no longer runs beside the new code says nothing. A script that is named relative to another script's own place is not followed. A run whose output does not
  say how many tests passed, or whose command ends at the first failure (`pytest -x`), refuses the removal; a runner that skips
  its later modules after a failure (Cargo's test targets, Maven's modules) is not recognised. The review is told of those files. A single test that still passes,
  removed beside an edited one of the same file, cannot be told apart.
  The count is read from the output by a list of known summary lines (vitest, jest,
  cargo, Maven Surefire less what was skipped, node, unittest, pytest) and then, last, by the top-level `--- PASS: ` lines of
  `go test -v` (a subtest line is indented and not counted). A contract's
  `test_count_regex` is tried first: with one capture group the captured numbers are
  added up; with no group the matches are added up when every one is a whole number (`\d+(?= passed)`, as before), else each match counts one (a runner that prints a line
  per passing test and no total).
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
  excepted) discards the attempt and retries the node. One exception: a PRD session (new product or change run, first writing or revision) that also changed or created other files under `docs/` and nothing else keeps its PRD, and those files are put back as the last commit has them (one console line and one `prd_docs_restored` event, paths only); a change anywhere else still discards the attempt.
- **The reviewer is read-only and must show evidence.** It runs in an export of
  `HEAD`: files it creates are gone with its throwaway view (sandbox on) or with the
  export (sandbox off) and never reach the workspace, and its Bash allowlist has no
  `touch`, `mkdir` or `chmod`. Each finding carries `evidence` (the command and
  output, or `file:line`); a blocker or major without it is downgraded to minor.
  Routing follows the findings, not the verdict: any remaining blocker or major
  sends the work back to implement, up to the round cap. A `changes` verdict
  with no such finding is overridden, and `docs/review-N.md` says so.
- **Serious findings left unfixed are named first.** When a review ends at its round cap or for budget, the severity and title of each
  blocker and major finding it leaves unfiled are kept in `state["unfixed_findings"]` (blockers first, at most 50; `unfixed_total` when there
  were more), once the round's commit has returned. A finding of the round held for the next review, when the budget ends the review before
  that one, is one of them (it was never judged); a finding the orchestrator made of a failing hidden check is not (the reason about the checks names it). A later round that looks at the whole build replaces or clears the list. The
  round that only judges claims, and any round scoped to what changed (an operator's extra round), keeps it and may add to it: a scoped round is shown the entries and clears one only when it answers
  that it is fixed, with evidence, or files an issue for it. An answer that an issue is not closed keeps the finding's severity; about an issue that is filed no more (it and its predecessors were filed again twice), with evidence, the finding is kept in the list (not one that stands for hidden checks). An entry also leaves the list when an issue is filed for it, or its issue is answered closed with evidence. At ship the list, and the
  filed findings (blocker or major) whose issue, or the issue it was filed again as, is still blocked, open or deferred, make the first partial
  reason, `N serious finding(s) of the review left unfixed: [blocker] ...; [major] ...` (five titles, then `and N more`; bench code
  `unfixed_findings`). The titles are a session's words: they are cut to 120 characters and made inert (no terminal sequence, heading, link,
  tag, mention or closing reference), and a hidden check's title in one is cut out.
- **A round is added at the cap for a new finding.** When the round at the cap (`max_review_rounds` and `review_extra_rounds`) has blocker or major
  findings and every one of them is new (no earlier round raised it: not a `reopens`, and no issue an earlier round made has its title or its
  `done_when`), has a `done_when`, and what is left of the budget covers the issues they make and one more review round (`work_estimate`,
  `budget_short`), the cap gets one round (`review_extra_rounds` + 1, once per run: `state["cap_extension"]`, the event `extra_review_round`, a
  console line and the report's section `A review round added at the cap`; recorded with the round's work, in `done()`, so a round that fails after the decision and is retried is still the round at the cap). Their issues are built and the extra round is scoped as every round after
  the first. If it ends with a blocker or major finding again, the run ends at the cap as before (`review_rounds`).
- **A fix issue that only asks for a test is closed by it.** When an attempt's red check is `tests_only` and it is committed as progress (the test
  is in HEAD and passes, so the behaviour was already right: `state["tests_kept"]`), a later attempt of that issue that adds nothing (`no_change`)
  is not failed: the issue is `done` on the kept test (event `tests_kept_closed`); one that changes only code (`no_tests`) is refused as ever (that code may be the
  fix); an issue that reaches its attempt cap or stalls with a kept test is closed the same way, not blocked, and what the last attempt left is discarded. The mark holds
  only while every red check since the `tests_only` one is `tests_only`, `no_change` or `no_tests`: any other result (`red`, `not_red`) removes it and the issue is
  judged as any is (`nodes.kept_holds`). Red checks are recorded only for a green gate, so a red attempt that added or changed a test file (the red gate's own
  test of `touched_tests`: it was writing a test that fails) is recorded in `state["kept_red"]` and ends the mark too; a red gate that touched no test (a lint failure on code) leaves it. The next review round is asked about the finding as
  about every issue it made, and issues closed this way are always inside what it is shown (first, within the bound of 20), with a clause saying the issue was closed on a test alone (`state["kept_closed"]`); a finding it raises again is filed again and counts as any other. The issue **counts until a review answers about it** (`claims.awaiting_kept`): closed with evidence stops the count, not closed with evidence files a follow-up that counts as any finding, and no answer (or `closed` without evidence) keeps it counting and is asked again: the run holds one more review round for it, once (`state["kept_held"]`, the road of `awaiting_rejudgement`: a round and the budget are left), and when none is left the run is `partial` with the reason "closed on a test alone were never judged by the review" and the report section `Closed on a test alone, never judged`. A fix that needs code never has a kept test (its test
  fails first). The implement prompt says that a criterion of the kind "the test fails if X is removed" is the mutation check's or the review's to
  judge, not the session's to prove.
- **A finding says when it is done, and the next round checks.** A `blocker` or `major` finding may carry `done_when`: what
  can be run or read to see it closed. It is cut to one line of at most 600 characters and written as the first line of the
  issue's acceptance criteria (`- Done when: ...`), before the generic one, which stays (a `refactor` issue gets it too). The
  state keeps, per round, the issues made from its serious findings with their title and `done_when`
  (`state["review_issues"]`, written only when the round counts, so a repeated round neither doubles nor loses them). A later
  round's prompt lists each one not yet answered (file name, status now, title, `done_when`) as fenced data, and the review answers
  `followups`: `issue`, `closed`, `evidence`. Only names that were shown count, the first answer for a name. One that is not
  closed, with evidence, becomes a `major` finding that names the earlier issue and carries its `done_when`, unless a serious
  finding of the round names it in `reopens` (then there is one issue, not two). One with no answer, or "not closed" without
  evidence, is noted under `## Follow-ups` in the review document and in the log and nothing is filed; it is asked about again.
  Answered names are kept in `state["review_answered"]`. At the last round an unclosed follow-up is a serious finding like any
  other, so the build is `partial`. Only the finding the orchestrator makes itself from a failing hidden check (its title and its
  fixed words carry the scenario) gets no `done_when` and is not tracked: nothing of it reaches a later prompt. A finding the review
  session wrote is its own words, and is treated the same whether it names hidden checks (`holdout_ids`) or not: it gets its
  `done_when` and is tracked (the reviewer sees an id, a title and pass or fail, never a command or a text). The orchestrator's other
  findings have no `done_when` of their own and are tracked as before. A state from before has neither key.
- **A review does not spend the budget it would need to ship.** A run that runs out of the total budget is FAILED and ships nothing, so before a
  review sends work back to be built (to `implement` or to `amend`, in any round, the first included) or begins an amendment, it asks whether
  what is left of `total_budget_usd` covers what follows. The estimate (`nodes.work_estimate`) is built from this run's own sessions
  (`state["sessions"]`; a state without them has the node's total cost in `cost_by_node`, which is at least its dearest session): for each session
  to come, the dearest session of its node so far times 1.5, never more than the node's cap in `node_budget_usd`, and the cap when the run has
  not paid for that node (the amend session is estimated like the `prd` session, ship like `decide`, as the closest sessions the run has run).
  A charge the session did not report is **assumed**: the most it may have spent (a timeout, a kill, unreadable output, a CLI with no price for its model;
  `LLMResult.assumed`, `"assumed": true` in the session record). It counts in full against `total_budget_usd` and in `cost_by_node`, but the estimates of
  this guard are not made from it: a hung review charged its $4 cap would otherwise price every later review there. A node whose recorded sessions are all assumed is
  priced at its cap (not at the node's total, nor at a node it resembles), and the average implement session behind the extra attempts of
  `per_issue_holdout` and of the leftovers check leaves assumed charges out once one implement session reported its cost.
  The hidden-check writer's own guard does likewise: the next batch is priced from the batches that reported their charge (`nodes.batch_price`), and the
  second session of a rewrite from the dearest reported session when the first one's charge was assumed; with none reported, from the charges as they are.
  The sum depends on the kind of each issue, which the orchestrator knows for certain: an issue made from a finding (the reviewer's own fix or
  refactoring, a failing hidden check, a "Not closed" follow-up, a weakened frozen test) is estimated from the **median** implement session of the
  run so far times 1.5, because the first planned issue is by far the dearest session of a run and a fix costs cents; a planned issue (one still open
  that no review filed, one a refuted or frozen conflict files again as a whole, the one an amendment files again) from the **dearest** implement
  session so far times 1.5. The expected case is one attempt and the margin is the rest, so the cap of attempts is not reserved. For an amendment add
  the amend session twice (its judge is a session of the same kind) and the rewrite of the hidden scenarios when there is a store; always add one review
  round and ship. Worked example on the cheap profile ($4 total), the Kotlin build of 2026-12-17 at the end of round 1: $2.07 spent, implement sessions of
  $1.407, $0.195 and $0.163, a review of $0.139, a decide of about $0.03. The one fix issue it filed is estimated at 0.195 x 1.5 = $0.29, the round at
  0.139 x 1.5 = $0.21 and ship at $0.05: $0.55 against $1.93 left, so the round goes on (the work cost $0.14). With the dearest session for the fix it
  would have been $2.11 and the build would have ended partial for budget when it did not need to. With $0.30 left the same round would stop. The
  five builds of that night (Kotlin, two Python, two Go, with 1, 3, 8, 2 and 4 fix issues) are a table in `tests/test_review_rounds.py`.
  When the money does not cover it the review ends as at its round cap (the
  findings stay in `docs/review-N.md`, no issue is filed), the bound `review_budget` is recorded with `state["review_budget"]` (round, left,
  estimated), the build ships `partial` with the reason "the review stopped for budget ..." (bench code `review_budget`), and the report has the
  section "The review stopped for budget". The estimate is a guess from earlier sessions: a session dearer than the margin still meets the hard
  stop (`BudgetExceeded`), which is unchanged everywhere else.
  **What the stop prices (`budget_stop`).** Under `"whole"` (the behaviour of before) the review sends nothing back when `work_estimate` of all of it is more than what is left.
  Under `"first"` (the default) the decisions that send work back, or stop (`review_budget_stop`, `amend_stop`, the amendment check of the round, `cap_extends`, the filing again of
  blocked issues, `judge_before_ship`), price `nodes.stop_estimate`: `first_unit_estimate`, the work of one unit (with an amendment, what the round sends back that is built before the amended issue, the repair and one issue filed again; else one
  planned issue, else one fix) and the review round and ship after it, so the work goes back as far as the money goes; `state["review_budget"]` records the estimate it used.
  The checks that decide whether an arbiter is asked, how the failures are grouped, a finding is held for the next round or a round is held to judge a correction keep pricing the whole.
  `implement` has a guard of its own under `"first"`, armed once a review and an implement session have been paid for and priced as the review priced the issue, `attempt_estimate`: a fix by the median session, a planned issue by the dearest (before that the review is estimated at its cap, $4, and a $4 build would stop before its first attempt): before an attempt (before `preflight`, so before anything is counted) it asks whether what is left covers that attempt and one
  review round and ship (`attempt_estimate`: a fix by the median session, a planned issue by the dearest, plus `work_estimate` with no work: the round and ship, never less than the $0.10 a session needs to start, `MIN_LEFT`, for ship, or for the round in a change run); if not, it does what the run cap does (what the last attempt left red is discarded, an issue waiting only for the
  leftovers session is done on its commit) but marks the open issues `blocked` with "Not attempted: what is left of the budget does not cover it." ("Stopped: what is left of the budget does not cover another attempt." for one that had an attempt: a session ended by its budget), the reason `budget`, the bound `implement_budget`,
  and goes to the review. The review does not file those issues again (`blocked_stragglers` leaves `budget` as it leaves `run_cap`), the report lists them under "Blocked: stopped for budget" and the
  build ends `partial`. The session of the attempt that does run is given a budget of what is left minus that round and ship, when that is less than the node's cap, and an escalated retry runs on the escalated model only when its estimate fits that room too (else on the list's first model, why `budget`).
- **A later round checks the fixes and what changed, and the orchestrator holds it to that.** Round 1 reviews the whole build with the
  prompt it always had. The state keeps `review_commit`, the commit the last round that sent work back to be fixed reviewed (HEAD before the round's own
  documents). Only a round that sends work back records it, whether it routes to `implement` or to `amend` (which goes on to `implement`, also when the amendment is given up on or refused for budget; the amended `docs/PRD.md` is a changed file a finding may cite, the issue files are not): one that ends the review (at its cap, or with nothing serious) leaves it as it was, so
  the operator's `another-round` after the cap reads what the cap round read, not an empty range, and with one round it is a full round; a round that
  fails before it counts records nothing, so its repeat reads the same range. A later round is scoped when that commit
  is a 40-character id that HEAD has in its history; a state from before this change, a damaged value or a commit that is not an ancestor
  of HEAD gives a full round with the unchanged prompt. A scoped round's prompt (`$scope`) says: read `git diff <commit>..HEAD` and
  `git log --oneline <commit>..HEAD` (not `issues/` and `docs/review-*.md`), answer `followups` for each earlier issue, review the changed
  code and give the three subagents that range, and report anything else as `minor`. Everything else the prompt carries is unchanged: the
  gate result, the hidden-check report, conflict claims, frozen cases, test edits and follow-ups; the gate, the hidden scenarios, the
  mutation check and the frozen tests still judge the whole program every round. The orchestrator decides the scope from git alone
  (`gitops.paths_since`: the files that differ between the two commits, a rename being the old path and the new one, a deletion the
  deleted path; `issues/` and `docs/review-N.md` are not counted as changes). A `blocker` or `major` finding the session wrote counts
  only if it names in `reopens` an earlier issue that was shown, or names a `holdout_ids` entry that fails now, or its `evidence` cites
  a `path:line` that exists in the reviewed tree (as for a refactoring finding, with the export directory taken off the path) in a file
  changed since the last round (a finding that cites a changed and an unchanged file is in scope; a file that was deleted cannot be
  cited, and a rename is cited by its new name). In a **change run** (`factory change`) the review is of the change from round 1 and a `blocker` is held to the same scope as a `major`: one that cites only the owner's unchanged files (and names no failing hidden check) is kept as `minor`, files no issue, and is listed in the report under "Noticed outside the change" so that the owner hears of it. In a build: a `blocker` is held to less: it stays a blocker, files its issue and counts in the round when its
  `evidence` cites, as `path:line`, a place that exists in the reviewed tree, changed since the last round or not (the prompt says so: a blocker anywhere in the
  build is reported with its file and line); only a blocker that cites no such place is treated as below, as a finding without evidence is. A blocker in the last
  allowed round ends the review at its cap, partial, as ever. A `major` or a blocker with no existing citation: any other is kept as `minor` with the note "(downgraded: outside this round's scope)"
  after its title and files no issue; it is listed under `## Outside this round's scope` in `docs/review-N.md`, in the state
  (`review_out_of_scope`, at most 20 per round, each a bounded line) and under `## Findings outside a later round's scope` in
  `docs/FACTORY-REPORT.md`. It is counted as `minor` in the `review` event. A finding already downgraded (no evidence, a refactoring that
  cites no place) has its own note and is not noted again. What the orchestrator makes itself (a failing hidden check, a refuted
  conflict, a weakened frozen test, a follow-up that is not closed) is not held to the scope. If nothing serious is left the verdict
  `changes` is overridden as usual and the build ships. The risk that is accepted: a defect in code that no later round touches, which round 1
  missed and no mechanical check sees, is not found by a later round.
- **Every correction of a hidden check is read against the PRD before it is stored** (`holdout_support`, on by default). The arbiter's `scenario` answer passes the mechanical
  rules (a real quote of the PRD, the floor, fails without the behaviour, passes on HEAD), which do not ask whether the quoted words support the new check; so every correction that passes them, a rename of
  fixtures included, goes first to one separate no-tool session on the cheapest model, which is shown the PRD and the stored and the corrected check, whole with their fixtures, as `A` and
  `B` (hash-ordered; no build output, no arbiter reasoning) and says which is the right check. Only the corrected one's pick stores it; any other answer or a session that ran and failed refuses it
  and the check stands; a short budget or an outage leaves the check disputed for a later round. See [hidden scenarios](hidden-scenarios.md).
- **A disputed hidden scenario is settled by an arbiter.** When the review disputes a failing hidden scenario with evidence, one private session on the writer's
  side of the wall (`holdout_arbiter`: the PRD and the plan documents, never the build's code) judges it in that round, once per scenario, at most 5 a run, and only
  when `work_estimate` says it can be paid. `scenario`: the scenario is wrong, and its corrected version replaces it in the store when it is valid, keeps its id,
  fails on the tree that lacks the behaviour (`discriminating_tree`: the first writer's tree, or the owner's project as it was in a change run; with none it is accepted without that
  check and the report says so) and passes on HEAD. `code`: the dispute is overruled and the scenario is filed like one nobody disputed. Anything else (no answer,
  a failed session, a refused rewrite) leaves the scenario as it was and the outcome as it was ("N disputed by the reviewer" stays true). The state has ids, verdicts
  and `settled` only; the reasons and the scenarios stay beside the store; the report has "Hidden checks settled after a dispute". The whole design is in
  [hidden scenarios](hidden-scenarios.md).
- **An implementer sees what the issues before it delivered.** The implement prompt names
  `git log -8 --format='%h %s%n%b'` (a commit's body is its session's summary; the form matches `Bash(git log*)` of the code
  allowlist and none of the denied patterns, and a test checks that) and lists the build's other issues as fenced data, one line
  each (file name, status from `HEAD`, title cut at 70 characters), the last 30 with the rest counted. The issue being built is
  not listed; `done` ones are delivered, the rest are other sessions' work.
- **Progress-based stopping.** Each failed attempt gets a signature (reason plus
  the tail of the test output, with addresses, temp paths, durations and
  timestamps removed; other numbers are kept). The same signature twice in a row
  with no gain in passing tests means `stalled`; a green attempt that reports
  `done: false` is committed progress and counts toward neither, only the
  attempt cap. A, B, A means
  `oscillating`; both block the issue before the attempt cap (`attempt_cap`).
  Issues never reached because of the implement-run cap are `run_cap`; those never reached because the budget left could not pay the attempt and the round and ship after it (`budget_stop`) are `budget`.
- **Escalation.** With `[escalation] implement = [...]` (docs/settings.md, "Model escalation") the model of an attempt follows the attempt number of
  that issue: the cheap model does the first attempt of every issue and the stronger one only the attempts of an issue that already failed. The
  step comes from the same counter the attempt cap uses, so a resume, an outage that gives an attempt back and an interrupt cannot move an issue to
  the wrong model, and a fix issue the review files starts at the first model again. A fix issue made only for hidden checks the arbiter judged wrong keeps the model of the first attempt for every attempt (an `escalation_held` event). The failure notes and the gate are the same for every attempt.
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
  finding and so a new issue, which is the old issue filed again (`nodes.refiled_as`, see "A refuted conflict is the old issue filed again" below).
  A confirmed one is repaired from the brief when it can be (see "A confirmed spec conflict is repaired from the brief" below) and is then filed
  again as a new issue too. The old issue file stays blocked; while no replacement is filed (a refutation at the last round files nothing, nor does an issue whose lineage is full) and
  unless the issues after it delivered its work (next paragraph), the verdict is partial. The event log records the blocking as an
  `issue_status` event with `reason: spec_conflict` (`factory stats` does not break reasons out yet). A state from before this has no `conflicts` and reports as before.
- **A confirmed conflict has a cause, and the cause routes it.** The reviewer's verdict also says what clashes (`cause`): `prd` (two places of
  `docs/PRD.md` cannot both hold; the conflict goes to `amend` as before), `issue` (the issue asks for something the PRD does not say or says
  otherwise, and the PRD is the source of truth) or `test` (an earlier test pins something the PRD does not require or contradicts; `test` names it as
  `path:line`). The orchestrator checks what it can and a verdict with no valid cause is the confirmed conflict as it always was (`nodes.conflict_route`,
  pure): **`test`** needs the cited path to declare frozen tests (`state["frozen_tests"]`) whose origin is a done issue or the scaffold; the conflict then
  carries `origins` and goes the road of a conflict about frozen tests, filed again with `revises` for those origins (the grant is for the whole file: a
  line cannot be tied to one test), and never reaches `amend`; the same is read from what the implementer's claim or the verdict cites when the verdict names
  no cause (an amendment that leaves the PRD as it is gives the new issue the same `revises` when the claim, its reason or its summary cites a frozen
  test file, recorded in `revises_granted` with `by: evidence`). **`issue`** files the issue again, `source: ... the issue disagrees with the PRD`, with one
  fixed sentence first (the PRD decides: where the issue's text says otherwise, build what `docs/PRD.md` says) and the review's reason as fenced data;
  and when the lineage's root was made from a review finding (`source: review round N (major)`), the review's evidence cites `docs/PRD.md:<line>` and the
  line is a line of a criterion or a rule at HEAD (not a heading, a blank line or a fence) whose words (four in a row, or the whole line when it is shorter) the reason repeats, the finding is **withdrawn** instead: `state["withdrawn"][issue] = {round, reason, evidence}`, written once the round is committed
  with the rest of the verdicts. The file stays as it is (`blocked`); a withdrawn issue is in no count of blocked issues, is not a follow-up, is not filed
  again, and the report lists every one under `## Findings withdrawn` with the reason and the line cited. Nothing a build session says can withdraw
  anything (only the review's `confirmed` verdict with that cause and a citation that exists); the hidden scenarios, the later rounds and the ship gate
  are untouched, so a defect that is real still fails them. Issues made from findings have no `blocked_by`, so no issue waits for a withdrawn one.
  **A corrected hidden check does not take back a finding that has a ground of its own.** When the arbiter finds a hidden check wrong and rewrites it, the blocked
  fix issue made for it leaves every count (`state["withdrawn"]`, reason "found wrong by the arbiter and rewritten") only when the orchestrator made it for that
  check alone (`state["hidden_only"]`, or a follow-up that carries it): the check was all it was for. An issue made from a finding the review wrote, that named
  the check and described a defect of its own, is recorded when it is filed (`state["hidden_own"]`: issue to checks) and is kept apart: the correction records it
  in `state["check_corrected"]` and it **counts as blocked** until a review round judges it. The review is shown it again in `followups` (even if it answered
  before) with `HIDDEN CHECK CORRECTED` and the check's id: `closed` with evidence means the finding no longer stands and the issue is withdrawn with that evidence
  (`## Findings withdrawn`); `not closed` with evidence, or no answer, leaves it counted (a `not closed` is filed as any other follow-up). A `not closed` the
  review gave in the round of the correction was given before it and is not filed. The orchestrator never judges this from the issue's words. A round that
  finds nothing to send back is held for the judgement (no issue is built; `implement` goes on to `review`) while a round below the cap and the budget for it are
  left, once per issue (`held_round`: a round that gets no answer is not held for again); a held issue is not taken out of the count as delivered by a later issue; a state that has `hidden_own` but not the issue (evicted by its cap) holds it, only one without the key withdraws it as before; without a round the run ships with the issue counted, and the report's section `## Findings whose hidden check was corrected` says it was never re-judged.
  **A finding of the same round whose only ground is the checks the round corrected is not built, and is judged by the next review.** The arbitration of a round comes before the round's
  findings are made into issues, but the withdrawal above looks only at issues of earlier rounds (`state["hidden_fix"]`), so a review finding of the same round ("the hidden checks fail on
  HEAD") used to go to `implement` for two attempts. Now a serious finding the review wrote is not sent to `implement` when every check it names failed in this round's run and was corrected by
  its arbitration (`checks_only_finding`: rewritten, failing on the scaffold tree, passing on HEAD), and it carries nothing that would be a ground of its own: no place of the build
  (`path:line`) in its detail or evidence, no `reopens`, `tests`, `revises` or `prd_lines`, not a refactoring. That structural test decides only between "build it now" and "ask the next review",
  never "forget it": while a round below the cap and the money for it (`work_estimate(0, 0, 0)`) are left, the finding is filed **blocked** (a "Not attempted" note, `hidden_own`, `review_issues`; nothing in `hidden_fix`),
  recorded in `check_corrected` with `held_round`, the event is `finding_check_corrected` `held_for_review`, and the round goes on to a real review round, which is asked about it with `HIDDEN CHECK CORRECTED`
  (`closed` with evidence: withdrawn; `not closed`: filed as any follow-up and the issue counts; no answer: it counts, the run ends partial). The round's `docs/review-N.md` has a section `## Findings not filed`. With no round or money left it is a
  serious finding as any other, so at the cap it is a cap finding as today (`cap_findings`, `review_rounds`); but at the last round, when the cap may add its one round (`cap_extends`), it is held for that round, which is the review that judges it and builds nothing for it. A held finding the review raises again is built once: the issue made from the "not closed" answer takes the held file's place (`refiled`), so the held file stops counting and no work is done twice. The section `## Findings not filed` of `docs/review-N.md` is written from the decision (held, or held and not judged because the review stopped for budget); a finding no hold was possible for appears only as a finding. A finding that has any ground of its own, or names a check that was not corrected, is filed as ever.
  An issue no record exists for (a state from before) is taken back with its check as it was. Each decision is an event `finding_check_corrected`
  (`result`: `withdrawn`, `held_for_review`, `stands`).
  **A lineage bound**: an issue and its replacements are filed again at most `MAX_REFILES` (2) times in all, by any road (a refuted conflict, a conflict
  about tests, the issue's cause, an amendment, an amendment that left the PRD as it was, a `Not closed` answer: `state["refiled"]` and `state["follows"]`);
  the last stays blocked (and is not amended for), the bound `refile_lineage` is recorded and the report lists the lineage under `## Issues filed again too
  often`. A follow-up never acts on an issue the conflict road has: a tracked issue blocked with a claimed conflict, filed again, or withdrawn is not filed
  again as `Not closed`, and `Not closed: ` is never given twice.
- **A confirmed spec conflict is repaired from the brief.** Nothing else repairs a PRD that contradicts itself, so a review that confirms a
  conflict (not one about frozen tests, which is filed again with `revises`, nor one whose cause is `issue`, which is filed again with the PRD deciding), while `max_prd_amendments` (default 2; 0 is off) and the budget
  allow it, sends the run to `amend` after the issues of that round's findings are filed. The round gets one more (`review_extra_rounds`, the key
  `factory another-round` also adds to), so the repair is built and reviewed; without money for the session and the round after it
  (`nodes.work_estimate`, below; a session that then costs more than was estimated still meets the hard stop) the bound `prd_amendment_budget` is recorded and the run goes on as it did before. Under `budget_stop = "first"` (the default, docs/settings.md) the repair is priced by its first unit (the fixes and planned issues the round files, which are built before the amended issue, the amend sessions, the rewrite of the hidden scenarios, one issue filed again) with the round and ship after it, not by the whole of what it files again; `"whole"` prices all of it, and counts the conflicts as before. (`nodes.amend_refiles`, under `"first"`, estimates what the repair files again and reopens: one issue for each conflict that has one, and the issues blocked for a dependency that `refiled_all` opens again behind them, at least one; a contradiction the review itself found has no issue of its own; the plan of the amend session may name more, which no count made before the session sees. Under `"whole"` it is the number of amendable conflicts.)
  - **The session.** One session (`prompts/amend.md`, tools `Read, Glob, Grep, Write, Edit`, no shell) reads the brief, the PRD and the claims
    (the implementer's and the review's reason, as fenced data: they say where the PRD seems to clash, never what to do), decides from the brief
    which side is wrong and corrects it, for all the conflicts confirmed so far (at most 5) in one amendment. It never sees the build's code: it
    runs in a throwaway view of the tree the second hidden-scenario writer gets (`second_tree`), which is the tree the first writer worked in
    (recorded in `state["holdout_tree"]` when the first `holdout` ran) with HEAD's `docs/PRD.md`. Its `docs/IDEA.md` is as that tree had it, never
    the workspace's (an implement session can edit and commit it). A state with no recorded tree (from before, or a build without hidden scenarios)
    gets only the brief (made from `state["idea"]`, as intake wrote it), `docs/PRD.md`, `docs/decisions.md`, `docs/research.md` and
    `.factory/contract.json`: not the review documents and not what implement sessions wrote in `docs/`. Only `docs/PRD.md` is taken back from that
    view (the rest of it is deleted), and the implement session cannot amend either (`docs/PRD.md` is put back to HEAD's before its gate, only while
    `docs` is a real directory: any other shape of `docs` is left to the gate that refuses it). It returns `changes` (criterion, why, the sentence of
    the brief the decision rests on, the claims it settles) and `unchanged`.
  - **The checks (mechanical).** The orchestrator checks the file against HEAD, and a result that fails any check is discarded and the node tried
    again with the reason (`max_node_retries`; past them the amendment is given up on, recorded as `failed`, and the run goes on as it would
    have: it is never FAILED for it, for a node error of any kind before the commit, an outage excepted): at most 5 criteria are named, each a
    criterion of the PRD; the criterion ids are the same, in the same order; every criterion whose text changed (its line and what follows it up to
    the next criterion or heading) is named; a criterion whose text is unchanged is named only when lines outside the criteria changed (the
    **affected** criteria are those whose text changed and, in that case, those named); the changed lines are at most
    `min(120, 20 + 12 × criteria named)`; and the sentence of the brief each change rests on is **one whole sentence or one whole line** of the
    brief, 8 to 400 characters, or empty when the brief is silent, which the report says. A line is a line of `state["idea"]` (with or without its
    list marker) and a sentence is the text of a line up to a `.`, `!` or `?` followed by white space, never across a line; white space and a
    final full stop are not compared. A fix to a rule or a worked example outside the criteria is allowed inside the line bound.
  - **The judge (a model's judgement, not a mechanical check).** Before anything is committed a second session with its own prompt, which had no part in writing the change (`amend_judge`,
    `prompts/amend_judge.md`; model, effort and fallback configured like `plan_review`, and a judge of `amend`, so its fallback may not be the
    amend session's model; tools `Read, Glob, Grep`, no shell, a throwaway view of the same tree, no transcript) reads the brief, the claims
    and the session's decisions as data, and the changed blocks before and after, and returns `accept` and one `reason`. It is a second reading, not a second opinion from another mind: under a profile that sets one model for every node (`model_all`) it is the same model as the amend session, and it can be wrong in the same way. It rejects when the brief
    decides the question the other way, when the change goes beyond settling the claims, or when the quote does not support the change; with an
    empty quote it must itself find the brief silent. A rejection discards the amendment and the amend session is tried again with the reason,
    inside the same retry bound; an answer that is not the schema is not an acceptance. This is what catches a rule bent to agree with the wrong
    criterion while quoting the brief's opposite sentence, which no mechanical check can: it is only as good as the judge. Its reason is kept
    (bounded) and the report says that a second session accepted the amendment. The `prd_judged` event has the round, the verdict and a count.
  - **What is committed.** One commit holds the PRD and, for each claim a change settles, a new issue (the old one's frontmatter and text,
    `source: review round N (spec conflict confirmed on <old>, PRD amended)`, a section that says what was decided as fenced data (it comes first: the old text follows under "Superseded text", with its own `Done when` lines removed and one fixed line in their place: done when the code and its tests agree with the amended criteria of `docs/PRD.md`, by id), and, when
    the build's earlier tests are frozen, `revises` naming the done issues that claim an affected criterion **and froze a test of the frozen
    record**, as a review finding's grant is tied to the tests it names; the grant is recorded in `state["revises_granted"]` and shown in the
    report). Before the commit a marker (`state["amend_pending"]`: the commit it was written after, its subject, the PRD's blob, the issue files, what
    the bookkeeping needs) is checkpointed. After it `amend_settled` writes, in one place: `state["refiled"][old]` and the claim's `refiled` name the
    new issue (so the old, still blocked one is not counted in the report's reasons and the claim is not offered again), the claims are copied
    (`state["claims"]`; the criterion ids are the same, so `state["criteria"]` stands), the claim's `amended` (`changed`, `unchanged`, `failed`),
    the record in `state["prd_amendments"]` (bounded; the report prints it under `## PRD amendments` for the owner: the decision, its sentence of the
    brief, the affected criteria, the lines changed and how many outside the criteria), and `amend_rewrite`; it then checkpoints, and only then
    emits the events (`prd_amended`, ids and counts only). A kill or an interrupt anywhere after the commit is therefore finished from the marker when
    the run resumes (the marker is believed only when HEAD is the child of the commit it saw, with its subject, its PRD blob and its issue files;
    any other marker is dropped), and the session is not asked again; a resume with the rewrite due and nothing left to amend goes to `holdout`.
    **A claim the session leaves as it is** (`unchanged`: the PRD is right and the clash is with something else, such as a test or the issue's own
    text) is not left blocked for ever: the review confirmed the issue cannot be done as written, so it is filed again by the same road (a commit
    that holds the new issue and the dependents opened again, `refiled_as`, `amend_settled` after the commit), once, with the claims copied and the
    session's summary and reason as bounded fenced data under "The PRD stands". The claim's `amended` stays `unchanged`, the record is `unchanged` with
    its `refiled`, and the replacements are kept in `state["amend_refiled"]`: a conflict claimed again on one of them is not amended for again (it
    stays blocked and the outcome is `partial` with the usual "blocked by a claimed spec conflict" reason), so the loop is bounded by that and by
    `max_prd_amendments`. Nothing is rewritten in the hidden store, since the PRD did not change.
  - **The scenarios.** When the build has hidden scenarios the run goes on to `holdout`, which writes them again from the amended PRD for the
    affected criteria and merges them into the store (hidden-scenarios.md), and then goes to `implement` (`state["amend_rewrite"]`, the affected
    criteria, is removed where the node ends, so an interrupt keeps it, and a first `holdout` has none and goes to `issues`). If that fails past its
    retries the bound `holdout_rewrite_failed` is recorded and the scenarios of the affected criteria are taken out of the store, by id, so that none
    written from the wrong criterion is left to fail for ever; for as long as an affected criterion has no scenario the build is partial with the
    reason `N amended criteria have no hidden check: <ids>` (`state["amended_unchecked"]`; the bench code `amended_unchecked`). Without a store, or
    after a first `holdout` that was skipped, the run goes straight to `implement`. No gate sits on the edges of `amend`: the `before_ship` gate is
    met after the last review. A state from before has none of the keys.
- **Every cycle is bounded** (plan revisions, attempts per issue, implement
  runs, review rounds, node retries, total steps), and there is a hard **USD
  cap** per session and per run.
- **A kill from outside is not a failed attempt.** `implement` counts an attempt before its session starts, so it also writes a marker
  (`state["attempt_inflight"]`) and checkpoints the state, and clears the marker when the session has ended (`factory/inflight.py`). A process that dies
  with no handler (SIGKILL, a power cut) leaves the marker; the resumed run finds it, gives that run and attempt back (`attempt_handed_back` event, a line
  in the report), and runs the attempt again. At most 2 hand-backs per issue (`attempt_kept` event past that: the attempt stays charged), so a
  session that takes the machine down every time cannot be tried for free for ever. The marker and the hand-back count are in `graph.ATTEMPT_STATE`: a node run that is cut off again
  (a machine failure, Ctrl-C) puts them back with the counters, so the next run hands the attempt back from the same start. A state with no marker resumes as before. Review rounds and PRD
  amendments set their counters when the step ends, not before its session, and have no such window.
- **An outage is not a failed attempt.** A session that ends without a trustworthy result (it never started, timed
  out, exited oddly or printed something that is not exactly one JSON document), or whose result carries an
  `api_error_status` of 408, 429 or any 5xx (529 "overloaded" included), or whose error is named an outage or a limit by "An API
  failure is named" below, is a transient failure. Other statuses (400, 403, 404 ...) and ordinary agent errors are not: waiting does
  not fix them, so they use the node's retries as before; a 401 and a 402 stop the run (below), and a usage limit is waited out (below). A transient failure uses its own counter, `max_infra_retries` (default 4), and waits `infra_backoff_s`
  (default 30) seconds, doubling per try up to 600, before the node runs again; it uses no node retry, no implement
  run and no issue attempt (`implement` puts both counters back, so three outages then a green session leave the
  issue at attempt 1). At the cap the run fails at that node. When the failure that reached the cap was an API outage or limit (the
  `fault` `AgentFailed` carries, not the message) it is the machine's failure (an outage that lasts is not the idea's: `factory bench`
  counts the trial `stopped` and `bench resume` runs it again); a timeout, an untrusted ending or an exit by signal can be the build's own
  doing (a hanging test, a session that kills its claude) and stay `failed` and `factory resume <slug> --retry` continues it. The
  pause is checkpointed first and Ctrl-C ends it like any interrupt. This does not weaken G6: an untrusted ending is
  still charged the whole session budget (unless it failed within one second of its start with nothing printed, `llm.most_spent`; the charge is marked assumed, see above), still counts a step, and the cap bounds how many a session can buy.
- **An API failure is named.** `llm.classify_fault` reads the result document of a session that ended in an error (an
  exit status of 1, or `is_error` true; never a success) and names the failure: `login` (status 401), `credit` (402),
  `limit` (429, the CLI's `usage_limit_reached`, or words such as "hit your weekly limit", "5-hour limit reached", "too many requests", read by one bounded regular expression; a text that only mentions a limit, as "reached maximum number of turns", "file size limit" or "the session limit is enforced", is not one), `outage` (408, 5xx, a connection error) or none. The status wins, then
  the `api_error` word, then the words of `result`; those are not read when the session ended by its own limits
  (`error_max_turns`, a budget, a failed structured output: the text is then the model's last message). `limit` and `outage`
  are transient, as above (a connection error with no status used to be an ordinary failure that used up an issue's
  attempts). `login` and `credit` stop the run at once as the machine's failure: the message names the fault in fixed words,
  the session's log file and the remedy (`log in again with `claude`, then `factory resume <slug> --retry``), `implement`
  gives back the run and the attempt it counted, and `factory bench` counts the trial `stopped`. A session's own text is
  never put in these messages (a `holdout` session's could hold a scenario). `ok`, `ran` and the charge are decided
  exactly as before; the classes were tried on made-up documents only, nobody has seen what a real 401 or a real
  usage limit prints, so a document the words do not match is an ordinary failure, as it always was.
- **A usage limit is waited out.** A session whose fault is `limit` (a 429, the CLI's `usage_limit_reached` or the words above) is not an
  outage: a retry in half a minute meets the same limit. The result document of the `json` output the run's sessions use has no
  reset time; the `rate_limit_event` of `stream-json` has (`rate_limit_info`: `status`, `resetsAt` in epoch seconds,
  `rateLimitType`, `isUsingOverage`; seen with CLI 2.1.337 on 2026-12-17). So after such a session the orchestrator asks with a probe
  of its own (`nodes.limit_probe`): the model whose session hit the limit (a limit can be one model's alone, a weekly window for Opus say, and a probe with another model would say `allowed` while the run's model is still refused; it is carried on the failure and kept in `state["limit_wait"]["model"]`, so a resumed wait asks about the same one; `claude-haiku-5-5` when it is not known, and `[models] limit_probe` overrides both), no tools, no plugin, none of
  your own settings (`project` isolation), `stream-json`, at most $0.05, 90 seconds, in an empty directory, under the session sandbox
  and a home of its own when there is one. No agent command runs in it, so nothing can write its output; a timeout is killed and
  charged like any session's, and its cost is charged to the run (a refused request costs nothing; a dearer model that answers `allowed` is charged what it cost, never more than the $0.05 the CLI is told to stop at, and the status is read from the stream whether or not that cap ended the session) (`cost_by_node.limit_probe`). Then: `rejected` with a reset time
  that is believed (not more than five minutes in the past, not more than 8 days ahead, a finite number): wait until it plus a minute
  and run the node again. `allowed`: the limit is over or never was, so this is an ordinary outage, on its counter. Nothing usable (no
  probe, a probe that failed or said nothing, as it does with an API-key login that has no `rate_limit_event`, a value that is not believed):
  a pause of 1 minute, doubling at each further limit failure up to 30 minutes, and then the node itself is the test (the probe is asked
  once per failure, not again after the pause: a probe that says nothing must not keep the run from trying). A forged or odd value can cost waiting time only, within
  `usage_limit_wait_s`. A wait uses no node retry, no outage retry, no step and no issue attempt. `usage_limit_wait_s` (default 6 hours; 0
  stops the run at once) bounds all the waits of a run together; a reset beyond what is left stops the run as the machine's failure
  (`factory bench` counts it `stopped`) with a message that names the reset time. The wait is wall-clock time slept in pieces of at most a
  minute (a suspended machine's monotonic clock stands still), planned in `limits.wait_out`, and its deadline is kept in
  `state["limit_wait"]` before the first pause: Ctrl-C leaves it there, `factory resume` waits only for the rest (or not at all when the
  deadline has passed; never longer than the bound it is resumed with), and `factory resume --retry` starts the bound anew (the operator asked again). `factory status` says what the
  run is waiting for and until when, and a `limit_wait` event records each wait. A probe is not asked when what is left of the run's
  budget cannot pay for it and then a session (the pauses go on without it), and a run with less than $0.10 left does not wait at all.
  When the stored login will not outlast a wait the log warns; the check before the next session decides. What the CLI prints when a
  limit is really hit has not been seen: the unit tests use made-up documents and made-up events.
- **Checkpointed.** State is saved after every node; `factory resume` picks up
  where a crash, Ctrl-C or budget stop left off.
- **Ctrl-C leaves nothing running.** A session (`llm._run`), a gate command (`gate._run_cmd`) and a toolbox command run on the host
  (`toolbox._host`) each start a process group of their own. Any exception while one is waited for (Ctrl-C, SIGTERM, an error of the
  orchestrator's) kills the group and reaps it (`procio.kill_group`), as the timeout did and as `gitops` does; before, a run with the sandbox
  off that was interrupted left its session working, and spending (reproduced). A run that is killed outright (SIGKILL) cannot do this:
  see "The machine does not go to sleep under a run" for what is held while it lives.
- **The machine does not go to sleep under a run.** `cli.run` (so `factory new`, `resume`, `approve` and every bench trial) holds
  `systemd-inhibit --what=idle:sleep --mode=block --who=software-factory ...` for the length of the graph run (`prevent_sleep`, default
  true; `factory/inhibit.py`). The command it holds is `sh -c 'echo held; exec cat'`: `held` is how the orchestrator knows the lock was granted
  (the tool starts its command only then; ten seconds without it is a refusal), and `cat` keeps the lock for as long as its stdin, a pipe
  whose write end only the orchestrator holds, has not ended. The lock is released when the block ends, on an exception and on Ctrl-C, and
  also when the orchestrator is killed outright (SIGKILL): the kernel closes the descriptor, `cat` reads the end of its input, and the tool
  releases the lock. The write end is non-inheritable (`os.pipe`), the holder is started with only the read end as its stdin, and every
  other child (`close_fds`, the default, is never turned off here) has neither, so no session, command or holder can keep the lock alive. A
  machine without `systemd-inhibit`, or one that refuses (no session bus, a policy), gets one warning line (in the log and on the terminal) and
  the run goes on. Not verified: that the lock keeps a given machine awake against its lid switch or a battery policy (that is the desktop's and logind's
  rules for a `sleep` lock, not tested here); it is held while the graph runs only, not between the trials of a sweep or while a run waits
  at a gate (the process has exited then). Tested with a stand-in for the tool and, where this machine has a
  working one, the real tool.
- **Permissions are allowlisted per node.** Edits are auto-accepted inside the
  build repo only. Bash is limited to toolchain/test/read-only commands, and
  denied calls are recorded in the report. Sessions run with `--permission-prompts none`, so a call
  outside the allowlist is denied at once instead of waiting for an answer nobody gives, and the
  rules every session reads say to make one plain command per call (no chaining, heredocs or `cd`).
  The allowlist prevents accidents;
  the [OS sandbox](sandbox.md) is what contains a session that runs arbitrary code
  (`python3 …`/`npm …`).
  **`rm` with the sandbox on.** The scaffold, implement (the leftover tidy session included) and ship sessions, and no other, are allowed `Bash(rm *)` when
  `[sandbox] mode = "bwrap"` (`nodes.rm_allowed`, added in `nodes.call`); with the sandbox off they are refused it as before. They could already delete files
  through `find … -delete` or `os.remove`, so the refusal protected nothing. What contains it is the sandbox's write bounds (see [the sandbox](sandbox.md#rm-in-a-session)),
  `rm -rf /*` and `rm *.git`, `rm *.git *` and `rm *.git/*` (`.git` itself) stay on the command line's deny list, and the gate still refuses a removed or changed test of an earlier issue whichever tool removed it.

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

## A refuted conflict is the old issue filed again

The issue the review makes from a refuted conflict (the orchestrator's own finding, found by identity: no session's finding is one)
carries the old issue's `covers`: the claims the orchestrator recorded for it (`state["claims"]`), kept only if the PRD has the id, at
most MAX_COVERS; no scenario is involved. Its text tells the implementer to do what the old issue file asks. `nodes.refiled_as(ctx, state,
old, new)` is the one place that records "`new` is `old` filed again" (the conflict confirmed about earlier tests uses it too):
`state["refiled"][old]`, the conflict's `refiled`, the claims for `new`, so `partial_reasons`, the report and `delivered_issues` treat both
alike. It also opens again the issues the orchestrator blocked for a dependency on `old` (`blocked_reason` is `dependency` and `old` is among
what they waited for): their `blocked_by` names `new` for `old`, their status is `open` and the factory's "Not attempted" note and the
reason are removed, in the review round's commit, with an `issue_status` event. An issue that waited for one of those is opened too, so a
chain follows. A done, deferred or refiled issue, or one blocked for another reason, is not touched, and one that still waits for another
blocked issue is blocked again by the scheduler. Only the review's `confirmed: false` with evidence reaches this; a session never reopens an
issue. At the last round no issue is filed, so nothing is filed again or reopened and the old issues are counted. A state from before has no
reopening for what it blocked already.

## A blocked issue whose work was delivered is not counted

An issue can end `blocked` while the issues the review filed after it deliver what it was for. `nodes.delivered_issues` decides, and
its docstring is the rule: the issue is `blocked` at `HEAD` and has a claim in `state["claims"]` (the criteria the orchestrator recorded
from its `covers`; what a session says of its own work is never read), and **every** criterion of that claim is claimed by a **`done`**
issue with a higher number that was filed after the block (not one the `issues` session planned: `state["planned_issues"]`, recorded by the orchestrator when it committed the backlog, names those, and only the orchestrator adds an issue file after it: from a review finding, filed again, or by an amendment; a state without the record delivers nothing) (one done successor, or several together; a successor that claims only some of them, or that is blocked,
open or deferred, delivers nothing). An issue with no claim is counted as always. An issue filed again (`state["refiled"]`) is delivered
by its replacement like by any other done successor. Such an issue is left out of all three counts in `partial_reasons` (blocked, blocked
by a spec conflict, blocked by a dependency), which `reasons_before_ship` (the ship gate) and the report read through the same function,
so the three places agree; it is the whole effect: a failing hidden check, a criterion claimed by no issue and the review's round cap
are other reasons and stay, so a delivered issue never hides a failing check. The report's counts line says `blocked: N` without them and
adds `K blocked, delivered by other issues`, the `## Blocked: ...` sections leave them out, and `## Blocked, delivered by other issues`
names, for each, the issues that delivered it (the criteria matrix still shows its true status `blocked`). `factory stats` reads the
`issue_status` events and its `blocked` column is the number of issue files that ended `blocked`, delivered or not; it is not the report's
count and is left as it is (it can be higher by these issues). The bench row's `partial_reasons` codes come from the sentences, so a
reason that is gone is gone from the row, and no new code is needed.

## The PRD fits what the profile can build

A build can claim `max_issues` × 20 criteria (an issue claims at most 20: `MAX_COVERS`), so a PRD with more has criteria that
no issue can claim before any code is written. The `prd` session is told the number in its prompt (`$max_criteria`) and a target of three quarters of it (`$target_criteria`; the issues of the real builds claimed 63%, 100%, 65% and 77% of what three issues can claim, because they rarely divide the criteria evenly into slices of 20), in one sentence: write fewer, wider criteria and never drop a requirement of the brief. The refusal is at the limit, not at the target, and the orchestrator counts the criteria of the PRD as committed (the
text `HEAD` has, as the other checks read it, by the rule below) before the plan review. More than the limit is a retryable refusal
that gives both numbers (the count and the limit); the retry's prompt carries it through `last_error`. When the retries are spent
the run continues, as it does for a criterion claimed by no issue: it records `prd_criteria_limit` under "Bounds reached", and the
criteria no issue can claim end as `claimed by no issue` and the build is `partial`. A wider profile may build such a PRD, so the
run is not failed for it. A revision after the plan review comes back through the same node and is checked the same way. A run
resumed past the `prd` node keeps the PRD it has: the check is not repeated for it, the count rule below still names what no issue claims.

## The PRD must still say what the brief said

The plan review judges consistency and buildability; it does not check that the PRD says everything `docs/IDEA.md` said, at the strength the brief said
it. After each PRD (not after an operator's edit) the `plan_review` node therefore also runs a fidelity check
(`factory/fidelity.py`, `prompts/fidelity.md`). The orchestrator splits the brief into numbered units, mechanically and the same way each time (a sentence of
a paragraph, a bullet or numbered item, a table row, a line of a code block; headings, rules and empty lines are skipped; a unit is at most 300
characters). One session per batch of `fidelity_batch` units (40; a short brief is one session; at most `fidelity_max_units` = 300 units are judged) gives
every unit one verdict, with the plan review's model and effort: `carried` (with the criterion ids and/or PRD line numbers that carry it), `weakened` (the PRD says
less, or says a requirement the brief states generally only for one command, path or example), `missing`, `contradicted` (the PRD carries the unit's words but says
somewhere else something that breaks it: where the brief says a list or rule is complete, such as "nothing else is checked", a further check, refusal, state or limit the
PRD adds to it is `contradicted`, whatever reason the PRD gives; it needs a `gap` and `broken_by`, the criterion ids and/or PRD lines where the PRD says it), or
`not_a_requirement`. The orchestrator refuses a verdict
for a unit it did not give, a `carried` that cites nothing or cites a criterion or line the PRD does not have, a `contradicted` without a `gap` or whose `broken_by`
cites nothing that exists; the units left without a usable verdict are asked for
once more, and what is still unanswered is `unjudged` (state `fidelity.unjudged`, the report). A session that fails (not an outage) leaves its batch unjudged:
the check never fails the plan, and a run whose budget does not cover its sessions skips it (bound `fidelity_budget`).

`weakened`, `missing` and `contradicted` units go back to the PRD writer with the plan review's own problems, each with the unit's number and words: the same revision round and
the same bound, `max_plan_revisions`. The first pass judges every unit; the check after a revision judges only the units still open or not yet judged (cheaper;
a revision that breaks a unit that was carried is not noticed, the review's later rounds are where that is caught). The units still open when the revisions end
are kept in `state["open_plan_problems"]` (`OP-F<unit>`), shown to the issue planner and to the first review round like the plan review's open problems, and
listed in the report under "Brief units the PRD does not carry" with the unit's text and the issues that touch it. The event `fidelity_pass` counts each pass.
`fidelity_check = false` is the switch (no session, no state, no report section).

**In a change run** the same check runs, in the same `plan_review` node: the brief is the request (`docs/IDEA.md`; for a ticket of a queue the whole file, body
included) and the spec is the change's PRD, so a statement the PRD drops or narrows is sent back to the `prd` node before the hidden checks are written from it.
Until this was added the check was switched off for change runs by a plain guard in `fidelity_pass` and in `plan_review` (`state.get("change")`), and the
report said "does not run in a change run"; nothing else about the product loop was in the way. What differs from a build, because a request is not a brief:

- **Its own judge** (`prompts/fidelity_change.md`, same answer schema): a request may describe how the project behaves today, how to reproduce a problem, logs,
  tracebacks, history and motivation; none of that is a requirement, and a unit that only describes the present or the past is `not_a_requirement`. Only what the
  request asks to be different, to exist or to stay as it is counts. The build's `prompts/fidelity.md` is not read by a change run.
- **A code fence is not a unit per line.** In a request the whole fence (a traceback, a log, a wanted output) is joined to the line directly before it
  (`Actual:`, `Expected:`: no heading and no empty line between); with a heading or an empty line between it is one unit of its own, starting with the text of
  the nearest heading. A unit that holds a fence is cut at 1200 characters (a sample of a few dozen lines is whole; 300 was too little for a wanted output) and
  ends with " (truncated)" so the judge knows it did not see all of it. A request that is only a fence is one unit (below the default minimum of 2 it is not
  judged: set `change_fidelity_min_units = 1`). A build's brief keeps a line of a fence as a unit of its own.
- **Rounds of its own, only after an approval.** The review's own problems are all the PRD writer is told until the review has approved a PRD once; nothing of the request's statements is sent with them. A repair for the request's statements is bounded by `change_fidelity_rounds` (1; 0 judges and reports only), apart from
  `change_max_plan_revisions` (4), which stays for the review's own problems. The repair is told to add or strengthen only the criterion for that statement and to
  leave the `Changes:` header, the other criteria and the scope alone, and not to go past `change_max_criteria`.
- **A repair never stops a run.** The PRD the plan review last approved is kept (`state["change"]["approved_prd"]`, a commit, and the units that were open
  then). A repair is reviewed like any PRD; if the review rejects it, or the `prd` step refuses it (the criteria cap, a bad header, a `Kind:` or `Changes:` that is
  not the approved one, a stray file, a session that failed for any reason but an outage or a limit: not retried), the approved PRD is put back (a commit "the PRD the plan review approved"), the units stay open and the run goes on to the
  gate edge as for an approved plan (bound `fidelity_rounds`). Only a PRD the review never approved stops a run at `change_max_plan_revisions`, as before.
- **Open units are reported, not built.** What is still weakened, missing or contradicted is not put in `open_plan_problems`: the issue planner and the review are not told
  (a change must not grow work the owner did not ask for). It is listed in the report ("Brief units the PRD does not carry") and in `.factory/CHANGE-REVIEW.md` for
  the owner to read, and it does not change the outcome. `docs/open-plan-problems.md` is not written (the owner's `docs/` is not ours).
- **A refresh (`factory change --refresh`) is not judged.** Its request is written by the factory (`revise.refresh_request`), not by an owner, so there is no brief to be
  faithful to, and it speaks of the earlier change's hidden checks, which a PRD cannot (the factory asks them again by itself). `fidelity_pass` returns at once, whatever the
  merge held (conflicts or none), and clears any open unit a state written earlier holds when the plan review runs again; a refresh state from before, resumed past the plan
  review, keeps the units in its state but the report and the write-up read it as a refresh (`planlines.refreshing`): no open unit, and they say that the check does not apply. `--revise` keeps it.
- **A request of fewer than `change_fidelity_min_units` (2) units** (such as "fix the repeated id bug") is not judged at all, the report and the write-up say so:
  one statement leaves nothing to narrow between statements, and a session would cost more than the request is worth.

Costs: one session more in the usual case (a request of at least two statements that the PRD carries); each repair round adds the PRD session, a review and a re-check
of the open units only. The budget guard (`fidelity_budget`) and `fidelity_max_units` apply as for a build. The report's "Brief fidelity check" section says what was
judged, and `.factory/CHANGE-REVIEW.md` has a line "Request fidelity check" under "How it was verified": the statements judged carried, the ones found weakened or
missing and whether the spec was repaired, or that the check did not run and why (including "no session judged the request": a pass that failed with an outage is
made again from the start, it is not counted as made).

## An invariant is established on every way data enters

A PRD's data model often holds an invariant that an output rule of the brief depends on (the order a list is printed in, a uniqueness, a normal form). A build
can keep it true in the one command its tests use and assume it everywhere else, so data that came in another way (an import, a file the user supplies) is
printed wrong. Three sessions are told about it, in prompt text only; no code checks it. The PRD writers (`prompts/prd.md`, `prompts/prd_change.md`) go through
the ways data enters that can carry input which breaks the invariant: where that input is refused (by the brief or by `docs/decisions.md`) the refusal is a
criterion, and where it is accepted the PRD says whether the product puts the data into that form on the way in or produces the output form on the way out, and
has a criterion that feeds such input through that way; the invariant never becomes a refusal of input the brief accepts. In a change run this covers the ways
the change adds and the ways the project already has, and a way where the project already establishes the invariant is named in the Approach and gets no
criterion. The plan review (`prompts/plan_review.md`, `prompts/plan_review_change.md`) rejects a PRD that leaves such a way without that statement and
criterion; a way that refuses the input or cannot carry it is not a problem. The code review (`prompts/review.md`) is told that an output rule of the PRD holds
for data from every way the app takes data, and to try at least one accepted input in a form that breaks the invariant with `run_cmd` when the checkout allows
it.

## What a session leaves behind is not shipped unseen

The orchestrator commits the whole workspace, so a file a session made while trying its program out (`tmp.json`) or a file its own tools wrote (`.coverage`) used
to ship. Two mechanical checks, no model judgement to find them. (1) A stack's `stack.toml` has a `gitignore` list of the outputs of the tools its gate runs
(coverage data, caches, build output); once the stack is chosen they are added to the build's `.gitignore` (before the decision is committed, and again after every scaffold and implement
session, which may have rewritten the file; a change run puts them in `.git/info/exclude` instead, except a line that names what the project already tracks (a committed `vendor/`), and never touches the owner's `.gitignore`).
(2) After an implement attempt's gate is green, `factory/leftovers.py` lists the files the attempt added (not in HEAD) that nothing refers to. A candidate is
none of: in a place the project already uses (below the root: any directory above it that holds a tracked file; at the root: a tracked file of the same
extension there, except for data extensions (`.json`, `.csv`, `.txt`, `.log`, `.db`, `.xml`, `.yaml` ...), where a project's own `renovate.json` excuses nothing; a path an
earlier attempt's leftovers listed never makes a place), a source file (the gates and the review judge code; at the root a source file is a candidate when the stack
declares where its source lives, which a stack with a mutation check does, and exempt otherwise), a manifest or lock file the stack names (`neutral_paths`), `py.typed`, under `docs/`,
`issues/` or `.factory/`, a test (`test_paths`), hidden or a well-known project file, named (path or base name) in the issue, or a file whose base name is in
another tracked text file. What is left is data and scratch files at the root or in a directory nothing else lives in; the owner's files in a change run are
never candidates (only added files are looked at). When the attempt is green and says done, a run and the budget for one more session are left (the guard of
the hint's extra attempt, and four sessions more for the review and the ship) and the issue was not told before, the attempt is committed first (`wip:`, the issue
stays open) and one extra session is told to remove the files (with the sandbox on, `rm <path>`; with it off, which gives the session no `rm`, `python3 -c "import os; os.remove('<path>')"` or `find <path> -delete`) or refer to them. That session is no attempt: it
is not counted in `issue_attempts`, so it is not capped, not escalated and not listed under escalated attempts, and it can never block the issue: if it does not
end green and done, its work is discarded and the issue stands as the commit left it. A failure of the session itself ends it the same way (the node does not fail for an optional session). It has its own names: `why: leftover_tidy` in the red-check
event (exempt, as the hint's extra attempt is) and `leftovers_kept` instead of `issue_hint_exhausted`. An issue still waiting for it when the run cap is reached is done on
its commit, not blocked. A green attempt that says not done is committed as `wip:` as ever, untold.
The files are recorded (`state["leftovers"]`) and the review's input gets those still in HEAD and still unreferenced under "Files nothing refers to: check";
the report lists them under "Files nothing refers to". At most 20 are listed, at most 60 get a search. A file a test loads under a computed name looks like a
candidate: nothing is deleted.
`leftover_check = false` is the switch (today's behaviour). Events: `leftovers_told`, `leftovers_kept`.

## Every PRD criterion is claimed by an issue

An issue declares the criteria it delivers in its frontmatter: `covers: [US-1.1, US-1.2]` (one line, a bracketed
list; the same one-line `key: [a, b]` form is where other issue keys will go). The `issues` node reads the PRD from
`HEAD` and fails, naming the ids, when a criterion is claimed by no issue that is not deferred, or an issue claims an
id the PRD does not have; the retry's prompt is shown the list (through `last_error`), with the room it has (at most `max_issues` issues, at most 20 criteria in each `covers`, the product in all), and the first prompt says the 20, and the failed attempt's files
are discarded. An entry of `covers` that is not an id at all (`US-1`, `1.1`) is named in that message with the issue file it
is in (`` `US-1` (001-thing.md) ``) when it is short and plain (letters, digits, `.`, `_`, `-`, up to 24 characters), and by its place
(`entry 3 of 001-thing.md (not quoted: ...)`) otherwise, since a long or odd entry is text a prompt does not carry; this is so for every
build, with a stack or without. When the retries run out the run continues, records `criteria_uncovered` under "Bounds reached", lists
the unclaimed ids in the report (`## Acceptance criteria claimed by no issue`) and the build is `partial`.

### More issue files than `max_issues`, and files that plan nothing

The prompt says how many issues may be written. Two switches deal with a session that wrote more files than `max_issues`.

- `issue_cap_retry` (default **true**) changes nothing about what `complete` means. More files than the cap is a planning error the session can
  correct, so it gets **one** second attempt, and the attempt can only improve the result. The node's other retries are not used for it.
  - A plan whose only fault is its count is *kept* (its files as written, in `<run dir>/logs/issues-plan1/`, which a discard leaves alone and git
    ignores; `state["issue_plan1"]` names the files and holds the message, and the state is checkpointed first, so a resume between the discard and
    the second attempt finds plan 1 and does not plan it again). The workspace goes back to `HEAD` and the session is told: *You wrote 9 issue files;
    the cap is 8: the files over it are issues/009-placeholder.md. Plan the same acceptance criteria in at most 8 issues, and write no placeholder or
    empty file.* (at most six files are named). It needs a node retry in hand (`max_node_retries` above what is used), and does not use it.
  - The second plan **replaces** plan 1 only when it has no more files than the cap and none of the problems the node checks (criteria claimed by
    no issue, bad `blocked_by`, kinds, revises, reserved asks). In every other case (still over the cap, a problem of its own, an empty or failed
    session, a stray file) plan 1 is put back and the node goes on exactly as it did before this existed: the over-cap file is deferred (or dropped,
    see below), and a problem of plan 1 itself gets the node's ordinary retry. An outage or usage limit is the graph's, as ever, and the second attempt
    is made again after it.
  - A plan that has another fault as well as its count takes the node's ordinary retry for that fault, and the count is part of that retry's message;
    the count is not tried again after it (`state["issue_cap_retried"]`). The other reasons keep their own retries.
  So a planner that writes nine real issues every time costs one extra planning session, never more, and a bad second plan costs no work.
- `issue_stub_drop` (default **true**: the owner decided that a file that plans nothing is not scope that was cut, so a run whose only fault was such a file ends `complete` and the report lists it; `false` defers it as before). After the retries, a file
  over the cap that **plans nothing** is removed instead of deferred. Exactly: it names no criterion id that the PRD has (a `US-<story>.<n>` of
  the PRD's criteria anywhere in its text, `covers` or not) **and** its body, with the frontmatter, the heading lines and extra whitespace taken
  off, is shorter than 20 characters or made only of the words `placeholder`, `todo`, `tbd`, `n/a`, `none` (and punctuation). The file is deleted
  from the workspace before the backlog commit (it is never committed), `issues: dropped 009-placeholder.md: it claims no acceptance criterion and
  plans nothing` is logged, an `issue_dropped` event is written, `state["dropped_issues"]` lists it, and the report has a section `## Issue files
  dropped`. A `blocked_by` entry of another issue that names the dropped file is absent (logged once), not a bad entry. It is in no `planned_issues`, count, traceability row or partial reason, so a resumed run, a change run and the queue never see it.

**Who decides that a file over the cap is not needed.** The rule above is only the cheap first pass (and the fallback): a file it settles is dropped with no
session. For the over-cap files it does not settle, when the plan is over the cap for good (the count was tried again, or could not be), **one** session of the
node `issue_prune` (`prompts/issue_prune.md`; the cheapest configured model, `[models] issue_prune`, haiku by default, effort `low`, budget `[node_budget_usd] issue_prune`
0.5, timeout 300 s; no tools, no factory rules, the data in the prompt: the PRD's criteria with the kept issue that claims each, the kept issues, and the text of up
to 8 over-cap files cut at 3000 characters) answers per file `needed` (work a criterion needs that no kept issue covers: it names the criterion) or `not_needed`
(a duplicate of a kept issue, a placeholder, notes or a summary, housekeeping no criterion asks for) with one line of reason. A configuration that lacks the node's keys gets the model of `ship` (else the default model), 0.5 dollars, 300 s and effort `low`. The owner's reason for this is that
what is irrelevant is a judgement for an agent, and the code is the harness around it. The code's guardrails hold whatever it says:
- only files beyond the cap are ever shown or dropped, never a kept one, and a name that is not one of them is ignored;
- a file that names any criterion of the PRD (in its frontmatter or its body) is not shown to the session and is never dropped: it is deferred and the build is partial (a criterion split over a kept file and this one is not a duplicate); a file that a kept, counting issue names in `blocked_by` is not shown either (dropping it would release the dependency: the dependent stays blocked and the run is partial); so the session can drop only a file that names no criterion id at all (notes, housekeeping, prose-only duplicates; a duplicate that cites a criterion id is deferred and the build is partial: this fails safe, at the price of some partial builds), and it is shown the start of what each kept issue plans (300 characters each, 3000 in all);
- a `needed` answer, a missing, empty or invalid answer, a `not_needed` with no reason, a failed session, the budget guard refusing it (`budget_short` for
  `session_estimate`), `issue_stub_drop = false`, a change run's own issue, or a run that already had its one session, drops nothing: the file is deferred as before;
- at most one such session per run (`state["issue_prune"]`, set once the session has answered or failed). The session is optional: every failure of it, an
  outage or a usage limit included, is no judgement and the files are deferred. The checked plan is **committed first** (`docs(factory): issue backlog`) and
  `state["issue_judge"]` (checkpointed) names the over-cap files, and the session's verdicts are recorded there (`judged`, checkpointed) before the files are removed, so a kill in between loses nothing; turning `issue_stub_drop` off between a stop and a resume leaves the files deferred; what the session drops is a second small commit (`docs(factory): drop issue files that are not needed`).
  A stop, a budget stop or an interrupt in the session therefore finds the committed backlog on a resume and asks only the judge again: nothing is planned again. The node also
  discards uncommitted files under `issues/` before it plans;
- every drop is in `state["dropped_issues"]` (names) and `state["dropped_reasons"]` (the rule's, or `judged by a session: <its reason>`), in an
  `issue_dropped` event (`why`: `rule` or `session`, and the reason), and in the report section "Issue files dropped", which says that a session's
  judgement is not a verification. An `issue_judged` event counts the files shown and dropped. The session's cost and time are in `cost_by_node["issue_prune"]`,
  the session records and the run log like any session's.
A blocked_by entry that names a dropped file is absent, as for a stub.

With `issue_stub_drop` off, or for any file that is not a stub (it claims a criterion, or has a real body even with no criterion: a chore, a README
task), a file over the cap is **deferred** as before (`Deferred by the factory: over the MVP issue cap.`) and the build is `partial` with
`N issue(s) deferred`: that is scope that was cut. A file within the cap is left alone, whatever it holds. The orchestrator's own issue of a small
change run is not looked at. Both switches off is the behaviour from before this was added.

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

**The writer in batches (`holdout_plan`, `holdout_batched`).** One session cannot cover a large spec: a PRD with more criteria than
`holdout_batch_criteria` (default 30) is written in batches, never a PRD with that many or fewer (one session, the prompt as it was). The
criteria ids, in PRD order, are split into the fewest batches that each fit, as even as they can be (70 criteria: 24, 23, 23), and one session
for each is told, after the prompt (an appendix, as a build's service paragraph is; `prompts/holdout.md` is not changed), which criteria are its own; the whole PRD stays readable as context.
Each may write up to `max_holdout_scenarios`. What a batch writes under an id of another criterion, or under an id an earlier batch used, or
past `max_holdout_total`, is dropped (the console line and the event split the count by reason: an id that checks none of the batch's criteria, an id used before, past the total; ids and counts only). The appendix states the id form exactly as the amendment's does: the criterion's id, a second scenario of it that id, `-` and a short word, no other separator, no id twice. The store is written after each batch and the progress (the plan, the batch
in hand, its failures) is `state["holdout_batches"]`, removed when the node ends, so an interrupt or a retry goes on at the batch it was in. A
batch whose session fails is tried again as the single session is (`max_node_retries`; the batches already written are kept, and only the failed one is run again), the failure and the retried session are told why it left nothing (the validator's own reason: a missing file, an id or key, a shell problem, never a scenario's content), and then its criteria stay without a check. After the
batches, **one** top-up session (never a second) is told the criteria that still have no scenario and are not named under `uncovered`
(at most twice a batch's size), skipped when there are none. Each session goes through the budget guard as the single one does; the next
batch (or the top-up) is not started when what is left of `total_budget_usd` is less than the dearest session of this node so far that reported its charge (the dearest of all when none did, or
$0.10): the writing stops, the scenarios written stay, `holdout_budget` is recorded, and the criteria that are left are listed by the
report's section above. Nothing about what `complete` means changes. A change run has its own writer (`factory/change.py`) and is not batched;
the rewrite after a PRD amendment is one session (and one more for a criterion it left out without a word, see the amendment above) and its scenarios are merged under `max_holdout_total`. Events: `holdout_batch` (batch, of,
criteria, written, dropped, `dropped_foreign`/`dropped_repeated`/`dropped_over_total` with the first ids, status, `why` of a failed one), `holdout_topup` and (the rewrite after an amendment) `holdout_rewrite` (criteria, written, asked_again, unchecked, not_written). Worst case: `max_holdout_total` (240) scenarios of `holdout_scenario_timeout_s`
(30 s) each is 2 hours at each of review and ship if every one hangs; a service's container lives that long too (`services.limit_s`).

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
  `max_holdout_total` × `holdout_scenario_timeout_s` seconds on them at each
  of review and ship. Captured output is capped at 1,000,000 characters per
  stream and files a scenario writes itself at 64 MB each (a program that is stopped there, a database or a generated input over 64 MB, fails the
  scenario: the reason says `a file it wrote was over the 64 MiB limit`, or shows the end of stderr). A scenario that is still running at
  `holdout_scenario_timeout_s` is reported as `timed out after N s` whatever its expectations say. The session that writes the scenarios is told both
  limits (`prompts/holdout.md`), so that it keeps inputs small and lists a criterion that needs a large one under `uncovered`. The environment of a
  scenario is the orchestrator's; with a stack and `[sandbox] mode = "off"` the toolbox's `bin` is first on PATH and the stack's `env` is set, as for a stage.
