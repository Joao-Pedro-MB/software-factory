# Hidden acceptance scenarios

The acceptance scenarios the build agents never see.

With `use_holdouts = true` (the default), a separate session reads the PRD and
writes declarative acceptance scenarios (`cmd`, optional `stdin` and fixture
`files`, an `expect` block) that the build agents never see. The orchestrator
moves them out of the repo to `<holdout_dir>/<slug>/scenarios.json`
(default `~/.local/state/software-factory/holdouts`), runs them itself at
`review` and again at `ship`, and tells the reviewer only each scenario's id,
title and PASS/FAIL. Nothing else about a scenario enters the repo,
`state.json`, a prompt or an issue.

The gate is soft. A failing scenario does not block shipping on its own, but at
review it must be covered by a blocker or major finding (`holdout_ids`) or
disputed by the reviewer with evidence (`holdout_disputes`); otherwise the
orchestrator files an issue with the scenario's id and title. `max_review_rounds`
still bounds the loop. `docs/FACTORY-REPORT.md` states the pass rate and lists
the failing, disputed and uncovered criteria. If the holdout session cannot
produce a valid file within its retries, the run continues and records
`holdout_skipped` under "Bounds reached". A run from before this feature
resumes and ships without holdouts.

When the PRD is amended after a confirmed spec conflict (pipeline.md, "A confirmed spec conflict is repaired from the brief"), the
scenarios of the **affected** criteria (those whose text the amendment changed and, when it changed lines outside the criteria, those it
named) are written again by the same `holdout` node from the amended PRD, with the same rules and the same prompt, in the tree the first
writer worked in (recorded as `state["holdout_tree"]`) with the amended `docs/PRD.md` put in, so that it never sees the build's code (its
contract is the first writer's: the gate holds the contract to the scaffold's; a state without the record gets the brief made from
`state["idea"]`, the PRD, the decisions and research papers and `.factory/contract.json` of HEAD only, the same view the amend session and its
judge have). The store is **merged, not replaced** (`merged_store`): every scenario of the old store that checks no affected criterion stays
exactly as it was, in its order, so a failing check of an unaffected criterion cannot disappear in a rewrite; then the new writer's scenarios
that check an affected criterion follow, and nothing else it wrote is taken (its `uncovered` lines follow the same rule, by the criteria they
name). "Checks" is `scenario_checks`: a scenario's id is the criterion's id or that id and a short suffix, so by id a scenario checks one
criterion, and there is no scenario that checks an affected and an unaffected one; what its command exercises is the writer's business, and the
scenario is kept or replaced with the criterion it is filed under. At most `max_holdout_total` are kept: the new ones are the last, so they are
what the bound takes. The amend prompt, the amended PRD's issue, the state and the events carry nothing of a scenario beyond what they carried
before (ids, titles and counts). If the second writing fails past its retries, `holdout_rewrite_failed` is recorded and only the scenarios of
the affected criteria are taken out of the store (the others stay and are still run), so a scenario written from the wrong criterion is not
left to fail for ever; those criteria count as uncheckable. For as long as an affected criterion has no scenario (the rewrite failed, or the
writer wrote none for it) the build is partial with `N amended criteria have no hidden check: <ids>` (`state["amended_unchecked"]`, one reason
for the ship gate and the report), until a later rewrite gives it one.

A scenario can also say what must be absent: `stdout_not_contains` and `stderr_not_contains` (non-empty lists of
non-empty strings that must not appear in that stream) and `files_absent` (non-empty list of paths below
`$HOLDOUT_TMP` that must not exist). Paths follow the rules of `files` (relative, no `..`) and are looked up without
following a link: a link, a directory or a link on the path counts as present or unverifiable, so a failure. Each list
holds at most 100 entries, texts at most 2000 characters, paths at most 1024. Scenario files written before these keys
existed stay valid. This touches G4 (hidden scenarios): a failed negative expectation is described only in
`results-*.json`; state, events, prompts and the report still get only id, title and pass/fail (tested in
`HoldoutSchema` and `HoldoutRunner`).

## A disputed scenario is settled by an arbiter

A scenario that fails, and that the review disputes with evidence (`holdout_disputes`), is not filed as an issue. Left there, a scenario that was wrong could
never be corrected (it runs the program in a way the PRD does not describe, or expects something the PRD does not say) and a reviewer that was wrong could
never be made to send the work back: the run ended `partial` with "1 holdout scenario(s) fail (1 disputed by the reviewer)". An **arbiter** now settles it,
in the review round that records the dispute (any round, the last one too: it sends no work back).

- **Who.** One private session (`holdout_arbiter`, `prompts/holdout_arbiter.md`; its model and effort are `[models]` and `[effort]` entries, not required to
  differ from the writer's) on the scenario writer's side of the wall: a view of the tree the first writer worked in with the PRD as HEAD has it
  (`second_tree`: the PRD, the contract, the plan documents, never the build's code), read-only tools, no transcript. It is shown the PRD, each disputed
  scenario as stored, what its failing run printed and returned (the build's output, bounded to 3000 characters, as data) and the reviewer's reason and
  evidence as fenced data. For each scenario it answers `scenario` (the scenario is wrong: it names the step and the words of the PRD it goes beyond or
  against, with a corrected scenario of the same id) or `code` (the scenario is right). **Its answer is a model's judgement, not a mechanical check**: it
  never sees the code, and "when you cannot tell, say `code`" is the prompt's rule.
- **When, and how often.** Each scenario id once a run, at most 5 a run (`disputes.MAX_ARBITRATIONS`), one session for the scenarios of a round, and only
  when the budget guard says it can be paid (`work_estimate(..., arbitrations=1)`: the session like the writer's, the round and ship after it); with no money
  nothing is arbitrated and the dispute stands as it did. A scenario a finding already covers is not arbitrated. A dispute without evidence is not a dispute
  and is not arbitrated. A reviewer that disputes everything gets five answers, and the arbiter, who never sees the code, may say `code` to each.
- **`scenario`.** The orchestrator checks the correction, it does not believe it: it must pass `hs.validate` (so it has an assertion) and the `sh` check,
  keep the id (so the criterion) and the stored title, differ from the old scenario, **fail on the tree that lacks the behaviour** and **pass on HEAD**. That tree
  is `nodes.discriminating_tree`: the tree the first writer saw (`state["holdout_tree"]`, the scaffold) in a product build, the owner's project as it was
  (`state["change"]["target_tree"]`, set up with the survey's command) in a run that changes an existing project. With neither the rewrite is accepted without that check: what is bounded is then
  the id, the title, one assertion at least and the run on HEAD, and the report says the check "could not be shown to fail without the behaviour" (the entry
  is `unchecked`). That is the residual risk: a corrected scenario can be weaker than the original (for example one that any program passes except for its
  exit status), and without the tree nothing proves it is not. Passing both runs, only that scenario is replaced in the store (the others stay byte for byte),
  and the dispute is settled. In a run that changes an existing project the project is there and runs, so a correction that timed out or could not run on it is refused too: no assertion ran, so it shows nothing. A product build's scaffold may lack the program, and its scenarios were never run there when stored: there a correction that timed out or exited 126 or 127 is refused unless it only renames the stored scenario's fixtures (`nodes.renaming`: the same contents under new names and the same suffixes, its `cmd` changed only by putting each new name in place of the old one as a whole token, `expect` and `stdin` as stored), which gives the program what the stored check gave it; on the triage road it is refused even then (2026-12-20). A correction that is refused, or fails on HEAD, leaves the old scenario: the outcome is what it was (the scenario fails at ship,
  "N disputed by the reviewer"), and the arbitration is recorded as unsettled.
- **A correction whose `prd_words` are not a quote of the PRD is shown what to copy.** `prd_words` must be ONE unbroken run copied character for character from HEAD's `docs/PRD.md` (white space, backticks and asterisks aside, at least 8 characters): a paraphrase is refused (`dp.CITATION_REFUSAL`, one line that says so), and a second refusal is final as before. When the refusal that is put back to the arbiter (`nodes.reask_refused`; the only road that can carry it: the shared-cause pass takes its answers as given and asks nothing again, so a check it refused for this goes to a single arbitration when it is disputed and within the five a run arbitrates, and a run refusal comes after this check) is that one, the ask is followed (`dp.citation_help`) by: for each distinct citation (ids that share one are named together) the words it cited, quoted as "not in docs/PRD.md as one unbroken quote"; the lines of the PRD nearest to those words (`docs/PRD.md:<line>: <text>`, at most 3, by the longest run of characters shared, of at least 8; a line longer than 300 characters is shown around that run, with `[…]` standing apart where it is cut, so what is shown can be copied); for each id the lines that carry its criterion id as a whole id (at most 2, `US-1.1` never takes the line of `US-1.10`; a line shown already is named by its number); and, once, the sentence to copy the quote from the PRD text and not retype it from memory. The whole addition is at most 4,000 characters: a line that does not fit is left out and the text says so. It holds ids, the arbiter's own cited words and lines of the PRD, and no value of a hidden check; it goes to the arbiter's prompt only.
- **Every correction is read against the PRD by an independent reader (`holdout_support`, on by default).** The rules above do not ask whether the quoted
  PRD words SUPPORT the new check, and "passes on HEAD" is met by a correction that mirrors the build: a run was lost this way when the PRD said the program prints
  `goodbye`, the build printed `hello`, and an arbiter that had judged wrongly quoted a real sentence of the PRD and gave eight corrections that expected `hello`. A rename of
  fixtures can mirror a build too (a file's name is input to the program whenever it derives it: `cat "$HOLDOUT_TMP/$(cat app.txt).txt"`, an implicitly read default file, a glob order, a name
  filter). So NO correction is stored without the reading, a rename included: every correction that passes the mechanical rules is stored only if a SEPARATE session (`holdout_support`,
  `prompts/holdout_support.md`, no tools, the cheapest model: `[models] holdout_support`, haiku by default) chooses it. It is shown the PRD (the whole `docs/PRD.md`; over 60,000 characters the lines
  that carry the criterion ids, then the start, with a line saying what was left out) and two candidates, `A` and `B`, each the whole check (`cmd`, `expect`, and `stdin` and `files` when either has them, the
  same keys in both) with every fixture file's name and content (a file over 2,000 characters, or the files of a candidate over 8,000 in all, are cut and the cut is marked). Which is `A` is fixed by
  a hash of the id and the two shown texts (`arbitration.support_new_is_a`), so the order says nothing. It is NOT shown the arbiter's reasons or `prd_words`, nothing a run of the build printed, and no pass or
  fail; the prompt does not call the candidates old, new or corrected. For each id it answers `A`, `B`, `neither` or `unclear`, with one line. Code decides: the correction is taken only when the pick is the
  corrected candidate. The stored one, `neither`, `unclear`, a missing id, a malformed answer and a session that ran and failed refuse it for good with a fixed sentence of the code; a pair that cannot be shown so
  that it can be told apart (a candidate over 12,000 characters, or equal as shown) is refused unasked. **A reading that could not be had is not a refusal**: a short budget or an outage of the session
  (`AgentFailed.transient`) writes NO entry for those checks, so they stay disputed and a later round asks again within the existing caps, as the arbiter's own outage does (its error goes to `errors.log` beside the store, the
  run log gets a fixed sentence). The budget guard that decides whether the arbiter is asked at all prices the reading with it (`work_estimate`). The answer is final: no second ask. One session judges all the corrections of one arbiter
  answer (at most 12 by id, `MAX_SUPPORT_BATCH`; the rest are refused unjudged), asked after the mechanical rules (a correction they refuse is never sent) and before the scaffold and HEAD runs. It is made in
  `nodes.arbitrated`, so the single arbitration, its re-asks (the second answers are read in a session of their own), the triage, and both shared-cause passes all go through it. The refusal reasons are fixed sentences of
  the code, never the session's words; its one-line reasons are not kept at all (its session log goes beside the store with the arbiter's). The state has `holdout.support` (per session: round, ids, count taken, count
  refused; at most 20) and `holdout.support_totals` (running totals), the event `holdout_support` the same counts, and the report one line from the totals. `holdout_support = false`: nothing is asked and behaviour is as it was.
- **A correction refused after a run is asked about once more.** A correction that fails on HEAD, or (in a product build only) passes on the scaffold, is put back to the arbiter once: one session for all such scenarios of the answer, priced like an arbitration, no probes. At most ONE re-ask of either kind (this and the one for a mechanical refusal) for a scenario in a run, whichever road asked: `reasked` in the record, and for the shared-cause pass the ids in `shared.json` (`reasked`, ids only, written before the session, since a still-refused shared entry is dropped from the record). For a refusal on the scaffold (its program may print nothing and exit 0 whatever its arguments) the ask says the correction would check nothing and allows only the correction plus a control: the same `files` and `stdin`, a `cmd` that is the first correction's unchanged, then ` && `, then one control command whose output the PRD fixes (sent to stderr or to a file when the stored scenario asserts on stdout), and every expectation kept with at least one added (`dp.control_problem`, checked before any run); anything else is refused for good, and so is the answer when it still passes there. In a change run a refusal on the owner's project before the change is final: no re-ask. For a refusal on HEAD the ask shows the correction's own output there and wants a corrected scenario or `code` with the PRD words the build breaks. The second answer goes through the same checks (the floor, fails on the base tree, passes on HEAD) and a second refusal is final; a second answer that is neither `scenario` nor `code` leaves the first refusal (marked as asked). The shared-cause pass counts a correction accepted on the second ask as corrected. A held triage correction is not a refusal and is not asked again. **The second ask is the last chance, so it escalates**: with `[escalation]` configured (the `implement` list, the one ladder there is) it runs on the first model of that list dearer than the model of `holdout_arbiter` (`escalation.reask_choice`), for both kinds of re-ask (`nodes.reask_refused`, `nodes.reask_run_refused`) and on every road that reaches them (single arbitration and triage reach both; the shared-cause pass re-asks only a refusal made after a run, `reask_run_refused`, and never one made before any run); the first ask never does. Without the table, or with no model of it dearer than the arbiter's own, it runs on the arbiter's model as before; when the budget left cannot pay the dearer session (the plain estimate scaled by the relative prices, on top of the work that follows) but can pay the plain one, or when that dearer estimate is over the node's cap (the session's own budget, so it would likely be cut and the one re-ask burnt), it runs on the arbiter's model and the log says so; the arbitration term of the budget estimate is priced at the arbiter's own model. An escalated ask is recorded as an escalated attempt is: the console line ends `(escalated: <model>)`, a `reask_escalated` event (the kind of ask, the ids, a count, the model), `state["escalated_reasks"]` (bounded; ids, count and model, never a scenario) and an "Escalated arbiter second asks" report line (all written after the session has run or failed having run, never before it starts; a repeat of the same kind and ids replaces the record); its cost is booked on its model. A scenario whose second answer is refused again keeps `verdict: scenario`, `settled: False`; it stays a failing hidden check (`holdout.failing`, and `holdout.disputed` when the reviewer disputed it), the report says "left as it was; ... the corrected one was refused", and the run is partial as ever. A session that failed, or a budget that cannot pay it, leaves the first refusals. A shared pass cut short (a kill, a stopped service) leaves its refused corrections out of the record when the next round reads it, so the disputed scenario is arbitrated singly.
- **`code`.** The dispute is overruled: the scenario is a failing scenario nobody disputed, so it becomes the orchestrator's own finding and issue (id and
  title only) and the work goes back when rounds and budget allow; in the last round it stays a failing check, and the build is `partial` without the
  "disputed" words (the arbiter overruled the dispute). The same holds in a later round: the answer of the first arbitration stands.
- **A kept scenario in a change run.** The arbiter never rewrites a scenario of kept behaviour (a `KEEP-` or a regression scenario that checks no criterion of
  the change). It answers `code`, or `retire` only when the PRD's `Changes:` line is not `none` and it quotes the entry that alters what the scenario
  checks: the scenario then leaves the store and its id is recorded with the retired ones. With `Changes: none` a disputed kept scenario is overruled
  without a session. A scenario of a change criterion keeps the rule of a build.
- **Probes.** Evidence instead of judgement: in its first answer the arbiter may give up to three `probes` (`cmd`, optional `stdin` and `files`: a scenario
  without `expect`, validated and held to POSIX `sh` as a scenario is). The orchestrator runs them on HEAD with the runner, sandbox and `$HOLDOUT_TMP` rules of the
  hidden scenarios and asks the arbiter again, once, with what each printed and returned (stdout and stderr, 3000 characters each); its answer then is the arbitration
  (one arbitration, priced by the budget guard for the second ask; a second ask the budget cannot pay or that fails leaves the first answer as it was). A probe that is
  not valid is shown as not run with the mechanical reason; one that timed out or could not start is shown as that, with nothing it printed. The commands and what they
  printed are in `probes.json` beside the record; the state has only `holdout.probes_run`, the event `holdout_probed` a count, the report a count. No probes asked:
  as before.
- **A shared-cause pass when many checks fail together.** A round with more failing hidden checks than the grouping bound (5) AND a sign that the build may be right
  gets ONE extra arbiter session (`prompts/holdout_shared.md`, the same node, model and effort), outside the cap of five single arbitrations. The signs are the
  orchestrator's own records, never a session's words: a failing check the review disputed with evidence this round, or one that failed in the round before and whose
  fix issue was tried since (done or blocked) and still fails. It is shown the failing scenarios of the round, the first 40 by id and at most 90000 characters (each
  scenario 3000, each run's output 1200; the rest are named as "also failing" and are not part of the pass), kept scenarios of a change run never, with probes as above. It says
  whether they share one mistake that lies in the scenarios. Yes: it gives a corrected scenario for each scenario that has the mistake, and each goes through the
  checks a single rewrite goes through, one by one (valid, same id and title, differs, fails on the tree that lacks the behaviour, passes on HEAD), so a wrong claim
  of a shared cause corrects nothing; a scenario that a single arbitration answered `code` earlier and that still fails is shown too, marked as such (a `code` from a judge who saw one scenario does not exempt it from a pass that sees the group; the earlier record stays in the log and the report says the pass corrected it); a refused correction leaves its scenario failing (and arbitrated singly if disputed). No: `code` for the group, nothing changes,
  the checks are filed as grouped issues as today and the scenarios are not arbitrated singly. A pass is made once a round and twice a run at most, and is priced by the
  budget guard like two arbiter sessions. The state has `holdout.shared_passes` (round, verdict, how many shown, the ids also failing, ids corrected, refused ids with the
  mechanical reason); `shared.json` beside the store has the same; the event `holdout_shared` has counts; the report names by id what was corrected and what was refused.
- **The shared-cause pass asked before any fix issue (2026-12-20).** A real feature build had 10 of 11 hidden checks fail in round 1 on a build whose own gates were green;
  the first reaction was a fix issue with two implement attempts (one on the dearer model), and the pass found the checks wrong a round later, only once the
  review disputed them. So a round with no dispute and no fix tried asks the pass first when `failing_together` holds: the gate of the round is green (`GateResult.ok`), more checks would be
  filed as fix issues (failing, covered by no finding of the round, not a kept scenario of a change run) than the grouping bound (5), AND they are most of the checks the
  round ran (`2 * failing > run`, so a build that is simply unfinished does not trigger it), and the round is not the last. **A correction is taken on this road only as a triage takes one
  (`triage_takes`: fixtures renamed, nothing expected changed)**: a build that misreads the PRD and passes its own tests must not get right checks rewritten to its own output, so any other
  correction is deferred as a triage defers one (the check is filed in the fix issue and can be arbitrated after a fix was tried, on the roads that exist without this one). A ruling `shared`
  with taken corrections files no fix issue for those; `code`, `none`, a refusal or a deferred correction leave the checks to the fix issue as ever. The first pass is made at most once a run and has a count of its own
  (it uses none of `dp.MAX_SHARED_PASSES`); it is priced with the fix issues a `code` ruling would file (`group_failures`, one for each story). **It bars nothing later**: it records (`ids` in `shared.json`)
  only the checks whose corrections it took; a `code`, a deferred or refused correction, `none` and a pass cut short leave the checks free for the dispute road, the roads after a fix and the later passes, and a later pass
  may show checks an earlier one was shown. The log line ends `(asked before any fix issue)` and the event `holdout_shared` has `first`.
- **Triage before any fix (`holdout_triage`, on by default; 2026-12-19).** A real build spent about 50 of its 124 minutes on five fix issues for hidden checks
  that were wrong (each tried twice and given up at the attempt cap), and then one arbiter session of 22 seconds corrected all five. So a failing check that
  no finding of the round covers, that nobody disputed, that has no fix issue yet and that did not pass in an earlier round is judged by the arbiter in this
  round, before its fix issue is filed: one session for all such checks of the round, as a single arbitration (probes, the one more ask on a refusal made
  before any run, every check of a correction), with a case text that says no fix was tried. This early a correction is taken only when it renames the
  stored scenario's fixtures and nothing else (`nodes.renaming`; 2026-12-20, after a second review found the first gate looser than its statement): a
  one-to-one pairing of old and new fixture paths with the same contents and suffixes, a `cmd` that differs from the stored one exactly by those names as
  whole tokens, and `expect` and `stdin` as stored. That is the harness mistake seen in a real build (a helper reading `1.out` while the check supplied
  `p1.out`). A flag, a pipe, a changed content, contents swapped between paths, a file the command still reads under its old name: all held. It then passes
  the floor, quotes the PRD, fails conclusively on the tree lacking the behaviour (no exception for an inconclusive result on this road) and passes on HEAD.
  A check it settles needs no fix issue. Any other correction is held, not refused: the fix issue is filed as without
  triage, and the check may be arbitrated once after the fix (after-fix or dispute road), with the evidence of the attempt. `code` is the check's one
  ruling of the run, as a dispute's `code` is: the issue is filed and no later road arbitrates it again (so a wrong check misjudged `code` here loses the
  rescue it would have had after a fix). No answer or a refused correction: filed as without triage, and one arbitration after the fix stays possible.
  Not made in the last round (no issue would be filed there, so it would be a new road to `complete` rather than an earlier one), when the budget guard
  cannot pay the triage together with the fixes it stands in for (a round the budget would stop files nothing either), for more than 5 checks
  (they are grouped, and the shared-cause pass is theirs), in a round the shared-cause pass ran, for a kept scenario of a change run, more than twice a run
  (`disputes.MAX_TRIAGE_SESSIONS`; outside the cap of five single arbitrations). The record keeps these entries in their own lane (`triage`), the event is
  `holdout_triaged` (ids and counts), and the report's section "Hidden checks judged before any fix was tried" says which checks were settled, held, found
  the code's or left. A triage spends the check's one more ask of the run when it uses it. A variant of `factory bench` cannot set the switch. Why not the shared-cause pass with its threshold at one: its `false` closes every check it was shown for
  the run, it has no re-ask, and its two passes a run are for the many-fail case. What it does not change: the same arbiter and the same checks of a
  correction decide; what it does change is that a real defect meets the arbiter without a fix attempt before it, which is why a correction that changes
  what is expected waits for one.
- **A malformed answer, a failed session, a refused rewrite** never fail the run: the scenario stays as it was and the arbitration is recorded with the verdict
  `none`. An outage (a transient failure) records nothing, so a later round asks again.
- **The wall.** The scenario's text, the arbiter's reasons and the run's output stay in the store's directory: `arbitrations.json` (the record, with the reasons,
  for the owner) and `logs/` (the session's log, moved out of the run directory as the writer's is). The state gets `state["holdout"]["arbitrated"] = [{id,
  verdict, settled}]` (and `unchecked: true` when the check on the earlier tree was not possible); the event `holdout_arbitrated` has ids and counts; the
  report has the section "Hidden checks settled after a dispute" (ids and what happened: rewritten and now passing, overruled, left as it was), so the owner
  knows which checks were changed after the build was written. Prompts of the build's sessions and `run.log` carry nothing.
- **A kill at any step.** The order of the writes: the record beside the store first (the intent, with the digest of the corrected scenario), then the store, then
  the record again with `settled`; the state is made from the record after the round's commit (and again whenever the scenarios are run). A kill after the store
  write finds the scenario in the store and settles the entry; a kill before it finds the old scenario: the record holds the accepted corrected scenario while the entry is pending, so the resumed run finishes the write when the store still has the old one, and when the record cannot rebuild it the entry is `interrupted` (the check stands as it was, and the report says so, not that the corrected one was refused). A retirement (change runs) is written in the same order. Either way the
  scenario is not arbitrated again. Written the other way round (the store first), a kill would leave a check changed after the build with no trace of it.
- **After an amendment.** The store is merged (`merged_store`): a settled scenario of a criterion the amendment did not affect stays as it was settled.
  One of an affected criterion is replaced by the second writer's, and its id is not arbitrated again in this run.

A person can read `scenarios.json`, `results-review-N.json` and
`results-ship.json` (with the reason for each failure) and the holdout session's
log in `<holdout_dir>/<slug>/`. The store is outside the build repo and, with the
sandbox on, masked from every process a build starts (see [Sandbox](sandbox.md)). The holdout
session's transcript is never persisted.

## Which trees a change run judges the scenarios on

One rule for a run that changes an existing project (`factory change`):

- **The base side is the owner's project as it was**: `state["change"]["target_tree"]`, the files at their original paths and none of the factory's (set up
  with the survey's `setup_cmd`, which that tree has no file for). It is what `change.discriminate` runs a new scenario and the regression suite on after the
  holdout node. A scenario of a criterion that passes there is `green_at_base` (it shows nothing); a `KEEP-` or regression scenario that fails there is
  dropped. A failure is an assertion that ran and was false: a scenario that timed out, could not be started, was ended by a service's fault or whose
  command exited 126 or 127 is `unknown_at_base`, never discriminating (it stays in the store, a `KEEP-` is not dropped for it), and if it passes later it
  still does not confirm its criterion; the report lists its ids. A scenario whose id starts with `US-` is never dropped as existing behaviour.
- **The "now" side at ship is the clean tree**, the one that is delivered (`change.ship` runs the store once more on it, set up with the work branch's
  contract). `holdout.passed_ids` is what passes there, and a scenario that passed on the work branch and fails on the clean tree is a partial reason
  (`holdout.not_on_clean`, bench code `clean_scenarios`): the delivered tree does not have what it checks.
- **Mid-run checks** (the per-issue hint, the review rounds) judge the work branch's HEAD: they steer the work and decide nothing. The outcome is decided at ship.
- A scenario that reads a file of the factory's (`docs/PRD.md`, `docs/SURVEY.md`) is absent on both sides and shows nothing.
- Ids: every scenario of a change run is a criterion's id (`US-1.2`), that id and a suffix (`US-1.2-a`; a single lowercase letter, `US-1.2a`, is read the
  same way) or `KEEP-<n>`; the store of a run whose writer used another id is refused and the writer asked again.
- The paths a change run's nodes write are `docs/IDEA.md`, `docs/PRD.md`, `docs/SURVEY.md`, `docs/FACTORY-REPORT.md`, `docs/review-<N>.md`, `issues/**` and
  `.factory/**`; every other file of the owner's, `docs/decisions.md` and `docs/research.md` included, is delivered when the change touches it.

**A scenario that keeps failing after a fix.** A scenario that failed in the previous round's run as well, and for which an issue was filed (`state["hidden_fix"]`) that is
now `done` or `blocked`, is arbitrated in the review round without a dispute (the reviewer may be unable to run the program). It goes to the same arbiter with the
same caps, once per id; the arbiter is told in a fixed sentence that a fix was attempted and the scenario still fails, and shown the implement session's own last
summary as untrusted text. A rewrite is accepted on the same rules (fails without the behaviour, passes on HEAD, never for kept behaviour); the blocked fix issue is then
withdrawn (`state["withdrawn"]`, in no count) and none is filed again, when the orchestrator made it for that check alone; one made from a finding the review wrote stays counted until a review round judges it (docs/pipeline.md, "A corrected hidden check"). `code` is recorded and the issue is filed as before. The report's section "Hidden checks settled
after a dispute" says which were settled because they kept failing after a fix.

**Many failing at once.** When more than five hidden scenarios fail in a review round (`MAX_FILED_FAILURES`), the orchestrator does not file one issue for each: it files one for each PRD story (`US-<n>`), each listing its failing checks (ids and titles), carrying all their ids in `holdout_ids`, with a fixed paragraph that says they fail together and to look for one cause they share, starting from the PRD's own examples. If the groups together do not fit the budget (the guard counts what will really be filed), it files one issue for all. The next round treats what still fails as always (one finding each, the arbitration after a fix, the caps). The ids the arbiter's cap left out are listed in the report.
