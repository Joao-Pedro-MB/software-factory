# Change runs: one feature, fix or task in an existing project

The owner's goal (2026-12-17): the factory delivers complete work whether the request is a whole product or a single
feature or task. Until now the only way in was `factory new`. This is the design of `factory change`; it was worked out
against the code as it is, and the stages at the end are the order it is built in.

The bar: one command, run inside any repository with a request in plain words and no setup; the work goes on its own
branch and never disturbs the owner's checkout; it goes on unattended until the request is met or a cap is reached,
waiting out usage limits and outages; and, what an unattended loop does not give, the work is checked by gates, hidden
scenarios and review, and `complete` is said only when deserved.

## 0. Decisions

- **Syntax.** `factory change "<request>" [PATH]`; without PATH the target is `git rev-parse --show-toplevel` of the
  current directory. Options: `--from REV` (default the target's HEAD), `--slug`, `--budget`, `--profile`,
  `--pause-after plan_review`, `--red-baseline`, `--test-cmd "<cmd>"`, `--no-deliver`.
- **Where the work happens.** Always a new clone, `<builds_dir>/<slug>`, at one named commit; also for a project the
  factory built. Clone with `--no-hardlinks`, no submodules, no LFS filters, no global config, `origin` removed. The
  owner's checkout is never written; an old workspace and its END state are never changed. Several runs on one target
  can go at once (own clone, slug, lock). A git worktree of the owner's repository is rejected: it shares objects, refs,
  config and hooks, and the orchestrator's git would write into the owner's `.git`.
- **Factory files.** They stay where the code expects them (`docs/IDEA.md`, `docs/PRD.md`, `issues/`, `.factory/`), on a
  *work branch* of the clone. The owner gets a second, *clean* branch built mechanically: the target commit's tree, plus
  the work branch's diff from the intake commit, minus factory paths. Relocating the paths is rejected (about 150
  hard-coded uses in `factory/*.py`, 20 prompt files, `treecheck.ORCHESTRATOR_DIRS`, `nodes.MUTATION_NEUTRAL`,
  `nodes.review_paper`, the gates, stats and bench: high risk to product builds for no gain to the owner).
- **Delivery.** At ship only, the orchestrator fetches the clean branch into the owner's repository as a new ref:
  `git -C <target> -c core.hooksPath=/dev/null fetch --no-tags --no-write-fetch-head --no-recurse-submodules <ws>
  refs/heads/change/<slug>:refs/heads/factory/<slug>[-partial]`. No `+` (a non-fast-forward is refused); refused when
  the ref exists and is not the SHA recorded in `state["change"]["delivered"]`; git refuses the checked-out branch; no
  working tree and no HEAD is touched. `-partial` mirrors the release tag's suffix. A refusal is not a failure: the
  outcome stands, `delivery_refused` is recorded, `factory status` shows the command, `factory deliver <slug> [--as REF]`
  retries. Work the review has not judged is not put into the owner's repository (an opt-in `--publish-progress` to
  `refs/factory/<slug>/progress` is a later stage).

## 1. What assumes "built from nothing", and what a change run does instead

All change state is under `state["change"]`: `kind` ("A" a finished factory run exists for the target, "A-lite" a
factory-built tree without run state, "B" anything else), `target`, `target_rev`, `target_tree`, `from_run`,
`intake_commit`, `set_aside`, `moved`, `test_paths`, `bash_extra`, `base_tests`, `base_tree`, `red_baseline`, `narrowed`,
`first_story`, `supersedes`, `kind_of_change`, `regression_ids`, `retired`, `green_at_base`, `dropped_at_base`, `branch`,
`result_commit`, `delivered`, `delivery_refused`.

- `nodes.intake` → a node `change.intake`: the clone is made by the CLI before the graph runs; intake sets aside the
  owner's files (below), writes `docs/IDEA.md` = the request, writes ignore lines to `.git/info/exclude` and never to
  `.gitignore` (when `git check-ignore --no-index` says a factory path would be ignored it appends anchored negations
  `!/docs/`, `!/issues/`, `!/.factory/` to `.gitignore` and checks again; still ignored → `MachineStopped` before any
  session), resets the new store, sets the release cutoff to `max(now − days, commit time of target_rev)` (a lock file
  the owner committed must install), commits `chore(factory): change intake`, records `intake_commit`.
- `treecheck.problems` refuses protected names (CLAUDE.md, AGENTS.md, `.claude/`, `.mcp.json`) at any depth, gitlinks,
  bytecode, files over 100 MiB and links leaving the tree, on every commit and gate, and `review` refuses such a HEAD.
  So: a pure `treecheck.offending(entries) -> [(path, reason)]`; intake **removes** protected-name paths, bytecode and
  outward links in the intake commit (they come back on the clean branch by construction, and a foreign `.claude/` or
  `.mcp.json` never loads into a session); gitlinks, files over 100 MiB and paths past the depth, length or `safefs`
  limits are **refused** before any spend, with the list (otherwise `gitops.stage_all` would commit their deletion).
- Owner files at the factory's paths (B) and the old build's own (A) are **moved** to `.factory/base/<path>` in the
  intake commit: readable by sessions, restored on the clean branch. Exception: `.factory/contract.json` of an A or
  A-lite target stays, it is the contract. This also keeps old `done` issues from eating `max_issues`, old `covers` from
  being checked against the new PRD, old blocked issues from being counted, and `docs/review-1.md`/`docs/IDEA.md` from
  being overwritten. A gate check for change runs only: a tree that changes `.factory/**` (other than by the
  orchestrator), `docs/IDEA.md` or `docs/SURVEY.md` against HEAD is red, reason `reserved` (such an edit would be
  committed on the work branch and silently dropped from the clean one).
- `state["baseline"]`, `contract_sha`, `committed_test_count`: set by `survey` after the baseline gate is green.
- `research`, `decide` are never reached (start node `change.intake`); `scaffold` is skipped through `Graph.skip`
  (`change.skipped(s, "scaffold")`), so the `after_plan_review` gate's edge still fires.
- Stacks pin a layout (root config files, `src/app/` only, a setup command), so a foreign repository is **stackless**:
  no red check, frozen tests or mutation check there (they need `state["stack"]`); `kept_tests` (2.6) stands in for
  frozen tests. For A with a stack: copy `stack`, `stack_def`, `stack_files`, `services`, `service_images`,
  `service_specs` from the old run's state (re-pinning from today's `stacks/` could make the base tree red).
- Stackless sessions' Bash has no `make`, `./gradlew`, `mvn`: the orchestrator adds `Bash(<test_cmd>)` and
  `Bash(<setup_cmd>)` verbatim to `code_bash` and `review_bash` for the run (`state["change"]["bash_extra"]`).
- Frozen tests: `gate_mod.BASE_ORIGIN = "base"`; in a change run `frozen_rebuild` stamps it, and `issue_revises`,
  `revises_problem`, `review_revises` accept `base`, only for an issue whose `covers` holds a criterion in the change
  PRD's `Changes:` list.
- Criterion ids: `docs/PRD.md` is the change PRD, so every reader works unchanged. For A, ids start at story
  `first_story = max(old story) + 1` (from `.factory/base/docs/PRD.md`); `prd` refuses lower ids.
- Holdout store: the new one is `holdout_dir/<slug>`. A's old store is read by the orchestrator only.
- The scenario writer's tree: not HEAD (the whole code base) but `docs/PRD.md`, `docs/SURVEY.md`,
  `.factory/contract.json` and for A `.factory/base/docs/PRD.md`.
- Review scope: round 1 of a change is scoped to `baseline..HEAD` (`state["review_commit"] = baseline` at survey;
  `review_scope` treats round 1 as scoped when `state.get("change")`; `scope_text` gets a change variant), or the
  reviewer files findings against code the change never touched and the run never ends.
- `ship` → `change.ship`, no session: the gate on HEAD, the hidden scenarios, `partial_reasons` plus the change reasons,
  the report, the clean branch, the gate's test command on the clean tree (red → nothing delivered, partial "the
  delivered tree does not pass the project's tests"), delivery. No tag in B. For A the clean branch also carries
  `docs/changes/<slug>/PRD.md` and `FACTORY-REPORT.md`.
- `factory stats`, bench rows: a `kind` column (`product`/`change`). Lock and state: unchanged, keyed by the clone's
  name; the CLI refuses a slug that collides with a workspace, run directory or store, or starts with `bench.`.
- Sandbox: unchanged for the clone. `factory change` refuses `[sandbox] mode = "off"` (CLI only): B runs a foreign
  repository's tests and setup.

## 2. The run

    change.intake → survey → prd ⇄ plan_review → [scaffold skipped] → holdout → issues → implement ⟲ → review → (implement | amend) → ship

Wiring in `nodes.build_graph(kind)`, logic in a new `factory/change.py`.

**2.1 The clean branch** (`change.clean_branch`, at ship): for each commit of `intake_commit..HEAD` in order, take
`changes_between(prev_tree, c.tree)`, drop factory paths (`docs/{IDEA,PRD,SURVEY,decisions,research,open-plan-problems,
FACTORY-REPORT}.md`, `docs/review-N.md`, `issues/**`, `.factory/**`) and intake's `.gitignore` change, apply the rest
with `gitops.tree_taking` onto the previous clean tree starting from `target_tree`; commit the non-empty ones with
`commit-tree` (the clone's index and worktree untouched), original subject and body, `wip:` folded into the next
`feat:`. The base of the diff is the intake commit, so tests the survey adds are delivered and set-aside files are
intact.

**2.2 Survey** (one session, prompt `prompts/survey.md`, code tools; must write `.factory/contract.json` and
`docs/SURVEY.md`): layout; how to install, test and run; the program's interface as commands (the scenario writer needs
it); where tests live; conventions; the file and line the test command was taken from. Output `{test_paths (regex),
has_tests, summary}`, checked by the orchestrator and kept in state, not in the contract. The prompt carries the hard
facts: setup runs with the network in the checkout, tests run offline with an empty home, so everything goes under the
checkout (`.venv`; `GRADLE_USER_HOME=.gradle-home` and `--offline`; `go mod vendor` and `-mod=vendor`); the command must
keep its exit status and print a count the gate can read. A with a green inherited contract: no session, `SURVEY.md` is
rendered from the old PRD's interface section and the contract. `--test-cmd` overrides and is recorded as `narrowed`.

**2.3 Baseline rule** (in `survey`, after the session): `nodes.gate` on the survey's tree before anything changes.
Green → commit, set `baseline`, `contract_sha`, `committed_test_count`, `base_tests`, `base_tree`. Red with a suspect
contract (setup failed, no count, zero tests) → retried with the reason. Red and genuine after the retries →
`RunStopped` before any PRD spend: "the project's own tests fail at <sha> (<reason>); fix them first, or run again with
`--red-baseline` if the request is to fix them, or `--test-cmd` to name the suite yourself". `--red-baseline`: the
contract is pinned red, the PRD must hold `US-<s>.1: the project's test command exits 0 with at least N tests`, and the
first green gate is that criterion. A slow or service-bound suite stops the same way; only the operator narrows the
suite, and the report says so. No tests at all: the survey must add characterization tests for the area the request
touches, green on the base; they are delivered.

**2.4 Request → criteria.** `prd` with `prompts/prd_change.md`: the PRD starts with `Kind: feature|fix|refactor` and
`Changes: US-a.b, … | none` (old criteria (A) or documented behaviours (B) the request alters). Criteria are only the
new or changed behaviour; "what exists keeps working" is enforced by the pinned test command at every gate, the
kept-tests check, `committed_test_count` and the regression scenarios. Checked: ids ≥ `first_story`, every `Changes:`
id exists, the count is within `change_max_criteria`, the `--red-baseline` criterion is present.
`plan_review_change.md` judges: each `Changes:` entry is required by the request's words, every criterion is checkable
by a shell scenario or the gate (a refactor criterion may be the review's to confirm by id), nothing beyond the
request. A regression scenario is retired iff its id checks a criterion in `Changes:`, after plan review approved (gate
mode `after_plan_review = "pause_if_changes"` lets the operator decide). A request that cannot become criteria (zero
criteria, or rejected at the revision cap) → `RunStopped` "the request could not be made into checkable criteria".
Open-ended requests: "fix every failing test" is `--red-baseline`; "refactor Y" is `Kind: refactor` (complete needs a
non-empty regression suite still green and the review confirming each structural criterion by id with a `path:line` in
`baseline..HEAD`); "improve coverage of X" needs a measure (a later stage) and is otherwise partial unless confirmed.

**2.5 Hidden scenarios.** Writer prompt `holdout_change.md`, in the plan view (no code). Ids `US-x.y[-suffix]` for
change criteria, `KEEP-<n>` for existing behaviour around the change. **Discrimination**: after saving, the orchestrator
runs every scenario on `base_tree`: a change scenario that passes on the base goes to `green_at_base` (no evidence for
its criterion); a `KEEP-*` or regression scenario that fails on the base is dropped (`dropped_at_base`). Only ids enter
state. A's old store: read by the orchestrator, retired ids removed, run on the base, merged in; after ship a store for
the next change is written under the new slug.

**2.6 Kept tests** (stackless; in `implement` after a green gate): list the base test files (`test_paths`) the attempt
modified or deleted against `base_tree`; if any, run `test_cmd` on the attempt's tree with the base versions of those
files put back; red → the attempt is red, stage `kept_tests`, unless the issue has `revises: [base]`; the files are
listed in `state["test_edits"]` for the review either way.

**2.7 Outcome.** Extra partial reasons for change runs: "N change criteria have no hidden check that failed on the base
and passes now: ids" (`undiscriminated`; satisfied per criterion by a passing scenario not in `green_at_base`, or by the
review's `criteria_confirmed: [{id, evidence}]` with `path:line` evidence in `baseline..HEAD`, only for a criterion the
writer left uncovered or of a refactor); "the change keeps behaviour but nothing checked that it does"
(`no_regression_suite`, a refactor with no base tests and no regression scenario). Report lines only: delivery refused,
the operator narrowed the test command.

**2.8 Size.** `change_max_issues = 4`, `change_max_criteria = 15`, `change_budget_usd = 10` (unless `--budget`). A change
PRD of at most 5 criteria gets its one issue from the orchestrator, no session (covers all criteria; `kind` from
`Kind:`; `revises: [base]` when `Changes:` is not `none`). The floor for a tiny change is survey (none for A), prd,
plan review, holdout, implement, review: five or six sessions.

**2.9** Resume, limits, outages, budgets, gates, `factory status` (target, base, delivered ref or the refusal, the fetch
command), `factory stats`: as for a build.

**2.10 Notes across sessions.** What exists: the retry note and attempt report, factory notes in issue files, the issue
list, commit bodies read with `git log`, the review documents and follow-ups. A change run adds `docs/SURVEY.md`, the
map of an unfamiliar repository, named in the implement, review and PRD prompts. A notes file sessions write to each
other is rejected: an unjudged channel between sessions.

## 3. Risks and guards

- Vacuous scenarios → base discrimination and `undiscriminated`. Uncheckable criteria → the change reason, confirmation
  tied to a `path:line` in scope. Weakened existing tests → `kept_tests`, frozen with origin `base`, the test count
  floor, skip markers, `test_edits` to the review. A narrow survey test command → SURVEY.md cites its source, only the
  operator narrows. Regression scenarios silently retired → only against plan-reviewed `Changes:`, ids in the report.
  The clean branch differing from what was judged → built mechanically, and the test command must pass on it.
- The owner's repository: the only write is one fetch to a new ref, hooks off, no force. No shared objects. Set-aside
  paths restored by construction; over-limit files refused at the start.
- Hidden scenarios: the old store read by the orchestrator only; the clean branch has no `.factory/` and none of the
  factory's documents; the writer sees no code.
- Foreign instructions and code: `.claude/`, CLAUDE.md, AGENTS.md removed from the work tree at intake; sandbox off is
  refused; tests run offline.
- Spend: `change_budget_usd`, per-session caps, the survey's retries, a red baseline stops before the PRD, a request
  that cannot become criteria stops after it, the review is scoped from round 1, the usual loop bounds.

## 4. Stages (one commit each, tests first, in `tests/test_change.py`)

1a. `treecheck.offending`; `change.FACTORY_PATHS`, `is_factory_path`, `set_aside_plan(entries, kind)`. Pure.
1b. `gitops.clone_at`, `commit_tree`, `deliver`. Real git in a temporary directory.
2.  CLI `change`, `change.detect`, `change.prepare`, node `change.intake`, `build_graph(kind)`, config keys.
3.  `survey` and the baseline rule; `bash_extra`; the reserved-path gate.
4.  Change PRD and plan review, the one-issue shortcut, the review scoped from round 1, `pause_if_changes`.
5.  `change.ship`, the clean branch, delivery, `factory deliver`, status. First usable `factory change`.
6.  Hidden scenarios for a change: the plan view, discrimination, A's regression store.   (beside 7)
7.  Kept tests and the `base` origin.                                                      (beside 6)
8.  Outcome: the change partial reasons, `criteria_confirmed`.
9.  Stats and bench (`kind`, a bench change idea: a base snapshot, a request, owner scenarios with `keep-*`).
10. Documentation.
11. Later: a stackless red check; `measure` criteria; `--publish-progress`.

**As built: blockers in a change run.** `nodes.hold_to_scope(..., blockers_anywhere=False)`: the rule that a cited blocker is never set aside is a build's; in a change run a blocker citing only unchanged files is held like a major and reported under "Noticed outside the change".
