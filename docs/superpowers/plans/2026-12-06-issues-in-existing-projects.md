# Issues in existing projects (`factory change`)

Design record, 2026-12-06. Until now a run always began with an empty repository and an idea. This adds a second way
to start one: a repository that already exists and an issue from its tracker (GitHub, GitLab or Jira). The run
implements the issue on top of the project's base branch and ends with a draft pull or merge request. Nothing here
changes what `factory new` does.

Claims are labelled **[read]** (read in the code), **[reasoned]** (argued, not run) or **[measured]** (run).

## What was decided, and why

1. **One repository, a second mode.** The sandbox, the gate on exports, orchestrator-owned git, the budget caps, the
   checkpoints and the review loop are what make a result trustworthy, and an existing-project run needs all of
   them unchanged. A separate repository would have to copy them or depend on them as a library the factory is not.
   The new code is kept in its own modules (`factory/tracker.py`, `factory/change.py`, `prompts/change/`), so it can
   be lifted out later.
2. **One run per tracker issue, one draft request per run.** A label, a JQL query or a Jira board selects several
   issues; they are run one after another, each in its own workspace, on its own branch.
3. **The project's own checks are the gate.** No stack applies: a stack is the factory's own layout for a project it
   created. An `onboard` session reads the project (CI configuration, contributing guide, linter and formatter
   configuration, existing tests) and writes the contract: the project's formatter check, linter, type checker and
   build chained before its tests in `test_cmd`, the form `prompts/scaffold.md` already uses. The base commit must
   pass that contract before any work starts, and the contract is pinned from then on.
4. **The factory's files never reach the project.** The run branch in the workspace holds the project's changes and
   the factory's planning files. The branch that is pushed is derived from it: the same tree with the factory's
   paths removed, as one commit on the base commit. That derived tree is also what every gate judges.
5. **Only the orchestrator talks to the outside.** It alone clones, calls the tracker and pushes, with the operator's
   credentials, outside every sandbox. No session sees a token. It never force-pushes, never marks a request ready
   and never merges.
6. **The sandbox is required.** With `[sandbox] mode = "off"` a session inherits the whole environment, tokens
   included **[read: `llm.session_env(None)`]**, so `factory change` refuses to start.

## The graph

```
intake → onboard → prd ⇄ plan_review → (holdout) → issues → implement ⟲ → review → ship → deliver → END
```

| node | session | what it does |
|---|---|---|
| intake | none | The command has already cloned the project (host git, no checkout), resolved the base and fetched the issue. The node refuses a base that collides with the factory's paths, writes the working tree with the factory's own git, writes `docs/IDEA.md` (the issue, fenced as data) and commits on the run branch. `baseline` is the project's base commit |
| onboard | sonnet | Writes `.factory/contract.json` and `.factory/project.md` (the project's conventions). Everything else it left in the workspace is discarded. The gate must be green on the base (the baseline); the contract and the conventions file are pinned |
| prd | opus | `docs/PRD.md`: a change specification for the issue, with numbered, testable acceptance criteria, in terms of the code that is there |
| plan_review | sonnet | As before, with the change-mode block |
| holdout | opus | Off unless `[change] holdouts = true`: hidden scenarios fit a program driven from a shell, not every project |
| issues, implement, review | as before | With the change-mode block: follow the conventions file, keep the change small, leave the project's checks and their configuration alone |
| ship | haiku | Writes `.factory/merge-request.md` (title and description). The orchestrator runs the gate once more on the final tree, works out complete or partial and writes the factory report. No README, no changelog entry of its own, no release tag |
| deliver | none | Builds the delivery commit, pushes the branch, opens (or updates) the draft request |

`plan_review` still routes to `scaffold`; in a change run that node is skipped by the graph's skip hook, so the
edge `plan_review → scaffold` exists and the plan gate works as it does for a new build **[read: `gates.evaluate`
matches the exact edge; `Graph._skip` crosses the following edge]**. The ship gate (`before_ship`) sits before `ship`
as before, and is the operator's chance to look before anything is published.

## What changes in the shared code

The audits of the git layer, the plain gate and the session plumbing found what assumes that every file in the
workspace was written by an agent. Each is listed with what is done about it.

| finding | decision |
|---|---|
| `treecheck.problems` judges the whole tree: a project that holds `CLAUDE.md`, `AGENTS.md`, `.claude/`, a submodule, an absolute link, committed bytecode or a file over 100 MiB can never be committed **[read]** | `problems(entries, changed)`: in a change run only entries that differ from the base tree are judged; a run may not add, change or delete a protected name. G2 is restated below |
| The factory's git ignores every `.gitattributes` (`--attr-source` with the empty tree), so a checkout made by an ordinary clone (LFS smudge, end-of-line conversion) would be staged back as raw content **[read]** | Clone with `--no-checkout`; the working tree is written by the factory's git. LFS files stay pointers: a project whose tests need LFS content is not supported |
| No branch is made: commits would land on the default branch **[read]** | The command makes a run branch at the base commit and removes the clone's remote (a session can read `.git/config`) |
| `issues/*.md` of the project would be read as factory issues; the factory writes into `docs/` **[read]** | `intake` refuses a base tree that holds `issues/`, `.factory/` or one of the factory's `docs/` files |
| The contract is pinned only by `scaffold` **[read]** | `onboard` pins it after the green baseline, and pins `.factory/project.md` too |
| `test_count_regex` with no capture group, or one that does not compile, takes the node down **[read]** | A pattern without a group counts its matches (so `go test -v` can be counted); the contract check refuses one that does not compile |
| Without the sandbox a session inherits tokens **[read]** | Required sandbox. `[tracker]` refuses a token variable whose name the sandbox would not scrub |
| No code runs git with the network **[read]** | `gitops.host_git`, used only for clone, `ls-remote` and push |
| `ship` writes a README and tags `v0.1.N` in the project's tag namespace **[read]** | Change runs have their own `ship` and no tag |
| `workspace_changes` counts ignored files, so `factory approve` at the plan gate would refuse once dependencies are installed in the workspace **[read]** | In a change run ignored files are not counted |
| `discard` removes ignored files (`.venv`, `node_modules`) and rewrites the tree **[read]** | Unchanged: a failed attempt costs a reinstall in the workspace. Listed under limits |
| The default test-path pattern misses `__tests__/`, `spec/`, `FooTest.java` **[read]** | `gitops.WIDE_TEST_PATH` for change runs |

## The delivery branch

The factory's paths are `.factory/`, `issues/`, `docs/IDEA.md`, `docs/PRD.md`, `docs/research.md`,
`docs/decisions.md`, `docs/open-plan-problems.md`, `docs/review-N.md` and `docs/FACTORY-REPORT.md`. Because `intake`
refused a base that holds any of them, removing them from a run tree leaves the base's own entries plus the
project changes: the *delivery tree* (`gitops.tree_without`).

- Every gate of a change run exports the delivery tree, not the run tree. A project whose formatter checks every
  Markdown file must not turn red on the factory's planning files, and the tree that is judged is the tree that is
  pushed. The contract is still read from the run tree. This restates G3 for change runs: a gate result is the
  outcome of the pinned contract's `test_cmd` on an export of the delivery tree of exactly one run tree.
- `deliver` makes one commit of the final delivery tree with the base commit as its parent
  (`gitops.commit_tree`), names it `<branch_prefix><issue>-<slug of the title>` and pushes it from a scratch bare
  repository that borrows the workspace's objects, so the networked git call reads the operator's configuration and
  never the workspace's. The sha is kept in the run state, so a retry pushes the same commit. A remote branch of
  that name with other content is a refusal, never a forced push.
- The request is a draft (GitHub `draft: true`; GitLab a `Draft:` title). When one is already open for the branch it
  is updated. The description is the session's text (bounded) followed by a block the orchestrator writes from the
  run state: the outcome and its reasons, the issue, the commands the gate ran and the passing-test count on the
  delivered commit and on the base, the review's verdict and open findings, existing test files that were modified
  or deleted, and changed files that configure the project's build or checks.
- An empty delivery (the run changed nothing in the project) publishes nothing and the run is partial.

## Trust

- **Issue text is written by strangers.** It is cleaned (control and format characters dropped), bounded and put in
  `docs/IDEA.md` inside a code fence its own backticks cannot close, under a notice that it is data. `state["idea"]`,
  which every prompt quotes on one line, holds only the issue's reference and its one-line title.
- **The project's own instruction files** (`CLAUDE.md`, `AGENTS.md`) are the maintainers' and may be read; a run may
  not change them.
- **The contract is written by a session.** It is judged by the baseline (it must be green on the base), pinned, and
  shown in the request, where the project's own CI then runs: that CI, not the factory's gate, is the last word.
- **Tokens** come from the environment variables `[tracker]` names (or `gh auth token`), are sent only to the
  configured API host, and are never followed across a redirect. A URL with a password in it is refused as a
  clone source, because it would be stored in the run state.

## Guarantees touched

- **G2** For a change run: every commit the orchestrator makes has a tree for which `treecheck.problems` is empty
  *for the entries that differ from the project's base tree*; the base's own entries are the project's.
- **G3** As restated above. The contract and the conventions file are read-only after `onboard`.
- **G4** Judges see an export of `HEAD` of the run branch, as before.
- **G5** Unchanged; the sandbox is required.
- **G6** `deliver` runs no session. A failed push or API call fails the run at `deliver` (or is retried as an outage
  when it is one) and `factory resume --retry` repeats only that node.
- New, outside G1 to G6: what leaves the machine is one branch and one draft request, made by the orchestrator from
  objects it committed itself.

## Limits (version 1)

- Sized for small and medium projects: each new tree is a full export and a cold setup.
- The project's tests must run offline after `setup_cmd`, with an empty home, from tracked files. Tests that need
  Docker, a database or the network fail the baseline. Caches a toolchain keeps in `~` must be put inside the
  project by `setup_cmd`, or made readable with `[sandbox] command_cache`.
- A base whose own checks are red, or whose passing-test count varies from run to run, is refused at `onboard`.
- No Git LFS content, no submodule content, no SHA-256 repositories, no fork workflow (the branch is pushed to the
  repository the clone came from).
- The red check, frozen tests and the mutation check are a stack's and do not run. Test-first is asked for in the
  prompt and judged by the review only.
- A project that already has `issues/`, `.factory/` or one of the factory's `docs/` files cannot be run.

## Testing

Everything is tested on the machine: local bare repositories stand in for the remote, and an HTTP server on
127.0.0.1 stands in for GitHub, GitLab and Jira. No test and no step of this work pushes or calls a hosted service.

## As built (2026-12-07)

Built on `4d82e63` in the worktree branch `worktree-factory-quality-gates`, in this order: the tracker client
(`56e4100`), the git layer (`5cf05ce`), this record and the prompts (`87dc694`), fixes after the first review
(`03fe49c`), the mode itself (`04dcbb2`), fixes after the second review (`92af602`). Two independent reviews were
run, one of the two layers and one of the mode, each confirming its findings by running code.

Where the code is: `factory/change.py` holds the mode (settings, the host-side start, `intake`, `onboard`, `prd`,
`ship`, `deliver`, the request's text); `factory/tracker.py` the trackers and forges; the end of `factory/gitops.py`
the host-side git. The shared code has hooks that do nothing unless the run's state says `mode = "change"`:
`nodes.tree_problems`, the delivery tree in `_gate` and `run_scenarios`, `nodes.isolation_of`, `mode_block`,
`mode_bash`, `build_graph(state)`, `gates.reads`, and in `cli.run` the change configuration, `Ctx.base_tree` and
the sandbox requirement. Tests: `tests/test_change.py`, `tests/test_change_git.py`, `tests/test_tracker.py`.

What differs from the plan above:

- **The request's text.** The plan put the session's description first. As built, the orchestrator's verification
  block comes first and the session's text follows under a heading that says a model wrote it, made inert
  (`change.inert_markdown`, `inert_title`): a session could otherwise hide the block with an HTML comment, mention
  people, close other issues, and on GitLab run quick actions such as `/ready` under the operator's token.
- **Sessions do not load the project's settings.** A cloned project may hold `.claude/settings.json` (hooks,
  permissions, environment) and `CLAUDE.md`; `--setting-sources project` loads both. A change run's sessions use
  `--setting-sources user`. Checked with two real sessions: under `project` a project hook ran and the project's
  `CLAUDE.md` was obeyed, under `user` neither.
- **G2, links.** The tree check judges every link, changed or not, against the base's own listing: a changed entry
  could otherwise make an unchanged link of the project resolve outside the tree.
- **G3, enforced.** `ship` records the delivery tree its gate judged and `deliver` refuses any other. Hidden
  scenarios run on the delivery tree with the contract's setup.
- **No release-age cut-off and no experiment flag** on a change run. A lock file made without the cut-off fails its
  own check under it; the flags were built to measure new builds, and several would switch off what a cloned
  project needs.
- **Factory paths.** `docs/research.md` and `docs/decisions.md` are the project's in a change run (no node of it
  writes them). A project whose `.gitignore` hides one of the factory's files is refused at `intake`, by staging
  placeholders with the factory's own git.
- **The push.** It names the base commit to the remote (`push.negotiate`), so only the delivery is sent, and it
  works from a shallow clone. A push counts as "the branch exists with other content" only for git's own
  `[rejected]` line.
- **Forges.** A GitLab title always carries one `Draft: ` (GitLab no longer reads `WIP:` as a draft marker). A
  request from a fork with the same branch name is never taken for the run's own. An http(s) source with any user
  name, query or fragment is refused, because a token can be the user name.
- **A custom `test_count_regex`** runs in a child process with a time limit and may not match the empty string: a
  session writes both the pattern and the output it is run on.
- **`onboard` and tests.** A project in which the gate counts no test is given one more attempt (the count rule may
  be wrong) and then stops the run, in place of three paid attempts.
- **Not built:** selection of several issues runs them one after another in one command, with no queue or
  scheduling; nothing is written back to the tracker; no fork workflow.

Limits found and left, with their place in `docs/next-steps.md` (section 6): no run against a real forge or a
real Jira; the review's own shell allowlist is the shared one, so it cannot run compound commands against the
project (the first proof run's review was denied two); a page of GitLab notes can be mostly system notes; the
built-in test-count patterns can still fail on an absurdly long number in the output.
