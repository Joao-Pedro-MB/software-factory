# Run survival, review follow-up, better measures, faster tests

Date: 2026-12-17. Four groups of changes, each item its own commit with its own tests. New tests go in a new file per
group (`tests/test_run_survival.py`, `tests/test_review_followup.py`, `tests/test_measures.py`,
`tests/test_orchestrator_process.py`, `tests/test_source_rules.py`), so that the groups can be built side by side.

What was measured first: 317 recorded sessions, none ended in an error, so group A protects longer and costlier runs
and does not fix something seen. Group B does: in `reports/2026-12-05-builds-on-the-finished-gate.md` the Python
build's second review round raised the same subject as its first, and all three builds ended `partial`.

## A. A run survives what is not its fault

### A1. An outage that lasts is the machine's failure
`Graph.run` ends a run whose transient failures persisted with `_fail(...)` and no `machine=True`, so `factory bench`
counts the trial as the idea's `failed` and `bench resume` never runs it again. It becomes `machine=True`.

### A2. What an API failure is, is read and named
`llm.parse_result` drops the document of a session that exited 1 and keeps its `api_error_status` only. Fed made-up
documents, it calls a 401, a connection error and a usage limit without a status ordinary failures: three of them use
up an issue's attempts and the record says only "untrusted session result (exit 1)".

`LLMResult` gains `fault`: `""`, `"login"`, `"credit"`, `"limit"` or `"outage"`, from a pure function over the
document's `api_error_status`, its `api_error` (the CLI has `usage_limit_reached`) and its `result` text. It is read
only from a document with `is_error` true or an exit status of 1, never from a success: a model's own words must not
earn anything. `login` and `credit` stop the run (a `MachineStopped`), say what to do ("log in again, then `factory
resume <slug> --retry`"), and give back the `implement` run and attempt, as an outage does. `limit` and `outage` are
transient. The error text names the fault in fixed words and the log file; the session's own text is not quoted (a
`holdout` session's could hold a scenario). `ok`, the charge and the trust rules of `parse_result` do not change.

### A3. A usage limit is waited out
The result document of `--output-format json` carries no reset time. `stream-json` does, in a `rate_limit_event`
(seen with CLI 2.1.337 on 2026-12-17: `rate_limit_info` holds `status`, `resetsAt` in epoch seconds,
`rateLimitType`, `isUsingOverage`). Real sessions keep `json` and its strict parser. After a session whose fault is
`limit` (or a status of 429), the orchestrator asks with a probe of its own: the cheapest model, no tools, no plugin, a budget of a
few cents, `stream-json`, in an empty directory, under the session sandbox when there is one. No agent command runs in
it, so nothing can write its output. Its cost is charged to the run.

- `rejected` with a reset time: wait until it plus a minute.
- `allowed`: the limit is over or never was; an ordinary outage, on its counter.
- nothing usable: wait with doubling pauses, 1 minute up to 30, probing again after each.

The wait has its own bound, `usage_limit_wait_s` (config.toml; default 6 hours, all waits of a run together; 0 means
stop at once). A reset beyond what is left stops the run as a `MachineStopped` that names the reset time. Waiting uses no node retry, no
outage retry, no step and no attempt. The deadline is wall-clock time, slept in pieces of at most a minute (a suspended
machine's monotonic clock stands still), and is kept in the state: an interrupted run that is resumed waits only for
the rest. `factory status` says what the run is waiting for and until when; a `limit_wait` event records it. When
the stored login will not outlast the wait, the log warns; the check before the next session decides.

Not established: what the CLI prints when a limit is really hit. The unit tests use made-up documents.

### A4. Ctrl-C leaves nothing running
`llm._run`, `gate._run_cmd` and `toolbox._host` start a process group of its own and kill it on a timeout only. With
the sandbox off, an interrupt leaves the session working and spending (reproduced). Any exception kills the group, as
`gitops` does.

### A5. The machine does not go to sleep under a run
While a run works, the orchestrator holds `systemd-inhibit --what=idle:sleep --mode=block ... cat`, with `cat`'s stdin
a pipe the orchestrator holds: when the orchestrator ends, however it ends, the pipe closes and so does the lock. A
machine without it, or that refuses, gets one warning line and the run goes on. `prevent_sleep = true` in config.toml.
No other process the orchestrator starts may inherit the pipe's write end.

## B. What a review finds gets closed

### B1. A finding says when it is done, and the next round checks
Every issue made from an ordinary finding has the same criterion ("the problem above is fixed and covered by a test
that would have caught it"), and the next review is not told what the last one found. A finding gains `done_when` (one
line, at most 600 characters; asked for on a `blocker` or `major`): what can be run or read to see it closed. It is
written into the issue's acceptance criteria, before the generic one, which stays. A finding without it is kept as today.

The state keeps, per round, the issues made from its serious findings with title and `done_when`. Later rounds get them
in the prompt, as data, with each issue's present status, and answer `followups`: `issue`, `closed`, `evidence`. Only
names that were shown count, once each. One that is not closed, with evidence, becomes a `major` finding that names the earlier issue
and carries its `done_when`, unless one of the round's own serious findings already covers it (`reopens`: the issue's
name). One with no answer, or "not closed" without evidence, is noted in the review document and the log and nothing is
made of it. A finding that comes from a hidden scenario keeps the wording it has today: nothing about the
scenario may reach the issue through `done_when`.

### B2. An implementer sees what the issues before it delivered
Every done issue's commit already has the session's summary in its body, and the prompt asks for `git log --oneline`,
which hides it. The prompt names a form that shows the body, within the Bash patterns the session is allowed, and
lists the build's issues with their status, as data: which are done, and which belong to somebody else.

## C. Figures that can be trusted

### C1. Tokens include the subagents'
`session_meta` reads `usage`, which counts the main thread. In 29 review sessions `modelUsage` adds up to 7.9 times as
much (research 1.4 times, every other node the same). Tokens come from `modelUsage` when it has usable numbers and from `usage` otherwise,
with the same bounds. Runs already recorded keep the figures they have; the docs say so.

### C2. Which factory built it, and what each round found
Every run records the factory's commit (`bench.factory_commit`, moved to where both can use it): a short list, one
entry each time it changed across resumes. `factory stats` shows it, and the serious findings per review round (`3,1`), from
the `review` events. A run without them shows none, not zero.

## D. Working on the factory

### D1. The suite in parallel
`tests/run_parallel.py`, standard library only: lists the test classes, spreads them over a few worker processes by
their last measured time, keeps the classes that use the real Docker or a fixed shared directory in one worker, prints every failure in full, and
exits non-zero when a test failed, errored, or a worker died or ran fewer tests than it was given. Serial `unittest discover` keeps working.

### D2. A whole run is killed and goes on
A test starts `bin/factory new` as a real process with a stand-in `claude` on PATH, kills it with SIGKILL in the middle of a session
and again elsewhere, resumes, and checks the release, the counters and that no work was lost or done twice.

### D3. Standard library only, by test
`factory/` may import only the standard library and itself. A test reads the imports.

## Order and review
Groups are built in separate worktrees and put on one branch in the order A, B, C, D. Then one independent review of
the whole, its fixes, and the full suite.

## E. Why builds still end partial, and what changes (added the same day, after the first real builds)

Three real builds finished on 2026-12-17 (cheap profile): `ledger` in Python on `main` and on this branch, `sessions` in
Go on `main`. All three `partial`. With the ten earlier stack builds that is thirteen of thirteen. What their records
say:

- Both Python builds: the PRD session wrote a worked example that contradicts a rule it wrote itself (the brief was
  clear both times). The implementer claimed the conflict, the review confirmed it, and nothing repairs a PRD: the
  issue stays blocked, the hidden check written from the wrong criterion fails for ever. The build on this branch
  passed 18 of 18 of the owner's checks and is `partial` on the factory's own wrong criterion.
- The PRDs had 77 and 67 criteria. An issue may claim 20 and the cheap profile allows 3 issues: 60. "Criteria claimed
  by no issue" was certain before any code was written.
- In the Go build two issues count as blocked although issues the review filed delivered what they asked for.
- B1 did not engage: every serious finding of round 1 named a failing hidden check, and the code as built leaves all
  of those out. The reviewer never sees a scenario (an id, a title and pass or fail), and its own words already go into
  the issue as `detail` and `evidence`, so its `done_when` is no new road.
- All thirteen end with a serious finding at the round cap. Not changed here: what a last round may open is a decision
  about what `complete` means, and it is the owner's.

### E1. A confirmed spec conflict is repaired from the brief
After a review round that confirmed a conflict (not one about frozen tests, which has its own road), and while the run
has amendments left (`max_prd_amendments`, default 2), the run goes to a new node `amend`. One session reads
`docs/IDEA.md` (the brief: what decides), the PRD and the claim (as data), corrects the PRD's criteria that are wrong
and nothing else, and returns which criterion ids it changed and why. The orchestrator checks: only `docs/PRD.md`
changed; the set of criterion ids is the same; the criteria whose text changed are the ones named, at most five; else
the change is discarded and the node retried. It commits, writes the decision into the report, and:

- the hidden scenarios are written again from the amended PRD by the `holdout` node (the whole store, by the road that
  exists), and the run then goes on to `implement`;
- the blocked issue is filed again as a new issue that says what was decided (the old one stays blocked and is its
  replacement's business, as `state["refiled"]` already means), with `revises` where frozen tests of done issues
  check a changed criterion;
- the run gets one more review round per amendment, so the repair can be built and seen.

A brief that is itself silent or contradictory: the session takes the reading that fits the brief's rules best and
writes it under the PRD's assumptions. Bounded: amendments per run, the budget, one session each.

Before it happens: the plan review is asked to work every concrete example of the PRD out from the PRD's own rules and
fixtures and to report an example that does not follow.

### E2. The PRD fits what the profile can build
`prd` counts the criteria: more than `max_issues` × the per-issue cover cap is refused before the plan review, with the
numbers, and the session is told the limit in its prompt.

### E3. `done_when` and follow-ups for the reviewer's own findings
A finding the review session wrote gets its `done_when` and is tracked, whether or not it names hidden checks. Only
the findings the orchestrator makes from a failing scenario stay out.

### E4. A blocked issue whose work was delivered is not counted
An issue that is blocked and has `covers`, every one of which is claimed by an issue that is `done`, is its successors'
business: it is not counted among the blocked ones, nor as blocked by a conflict or a dependency, and the report says
which issues delivered it. An issue without `covers` is counted as today.

### E5. Later review rounds check the fixes and what changed; up to four rounds
The owner's decision (2026-12-17). Round 1 reviews the whole build, as today. A later round is asked for two things:
whether each issue made by earlier rounds is closed (the follow-ups of B1), and a review of what changed since the
last round (`git diff <the commit the last round reviewed>..HEAD`); its subagents are given that range. The whole
program is still judged every round by what is mechanical: the gate, the hidden scenarios, the mutation check, the
frozen tests.

The orchestrator holds a later round to its scope: a `blocker` or `major` the session wrote counts only when it
`reopens` an earlier issue, names a failing hidden check, or its evidence cites a file changed since the last round.
Any other is kept as `minor` with a note ("outside this round's scope") and listed in the review document and the
factory report for the owner, so nothing a reviewer saw is lost. The orchestrator's own findings (a failing scenario,
a refuted conflict, a weakened frozen test, a follow-up that is not closed) are not touched by this.

`max_review_rounds` is 4, in the default configuration and in the cheap profile; a round with nothing serious ends
the review, as today. The risk that is accepted: a defect in code no later round touches, which round 1 missed and no
mechanical check sees, is not found by a later round.

**As built (E5).** `prompts/review.md` ends the issue-status list with `$scope`: empty in round 1 and in any round the orchestrator
cannot scope (the prompt is then the text it was, apart from the placeholder), and in a later round (`nodes.scope_text`) the range, what
to answer about each earlier issue, and what a serious finding must be about. The state keeps `review_commit` (HEAD before the own documents of the last round that sent work
back; a round that ends the review records none, so an operator's extra round after the cap reads the cap round's range; the `amend` route records it, as `implement` does). `nodes.review_scope` makes the range from it with `gitops.paths_since` (a 40-hex commit that HEAD has in its
history, else a full round; `issues/` and `docs/review-N.md` are not changes), and `nodes.hold_to_scope` applies the rule after
`file_refactors` and before the orchestrator's own findings are added. Differences from the plan above: a citation counts only as
`path:line` of a file that exists in the reviewed tree (a deleted file cannot be cited, a rename is cited by its new name); the
factory's own papers are not "changed files"; a hidden check counts only if it fails in this round's run; the kept findings are in
`state["review_out_of_scope"]` (20 per round) as well as in the document and the report, under their own headings; a round with no
changed file is still a scoped one (only follow-ups, hidden checks and the orchestrator's findings can then be serious). Four rounds
is the default and the cheap profile's; an earlier test of the follow-ups was changed to cite a changed file, because its findings
now have to.

**Amended after review (E5, blockers).** The narrow round holds `major` findings to the changed code as designed, but never sets a `blocker` aside for citing unchanged code: a blocker whose `evidence` cites a `path:line` that exists in the reviewed tree (changed or not) stays a blocker, files its issue and counts; only a blocker citing no existing place is downgraded as a finding without evidence is. The later-round prompt says so in one sentence. At the last allowed round such a blocker ends the review at its cap (partial); in the budget guard it is a fix issue.
