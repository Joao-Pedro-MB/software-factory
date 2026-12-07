# Issues in existing projects

`factory change` takes a repository that already exists and an issue from its tracker, implements the issue on top
of the project's base branch, and ends with a **draft** pull or merge request. It is a second way to start a run:
the graph runner, the sandbox, the gate, the budget caps, the checkpoints and the review loop are the ones
[`factory new`](usage.md) uses. This page says what is different. The design record is
[superpowers/plans/2026-12-06-issues-in-existing-projects.md](superpowers/plans/2026-12-06-issues-in-existing-projects.md).

```bash
export GITHUB_TOKEN=...                                              # or GITLAB_TOKEN, or JIRA_EMAIL and JIRA_API_TOKEN
bin/factory change --repo git@github.com:acme/app.git --issue 123    # one issue of the repository's own tracker
bin/factory change --repo ~/src/app --issue https://github.com/acme/app/issues/123
bin/factory change --repo ~/src/app --issue PROJ-456                 # a Jira issue; the request goes to the repository's forge
bin/factory change --repo ~/src/app --label factory --limit 3        # every open issue with the label, one run each
bin/factory change --repo ~/src/app --board 12 --limit 5             # the open issues of a Jira board, in rank order
bin/factory change --repo ~/src/app --jql 'project = APP AND labels = factory AND statusCategory != Done'
bin/factory change --repo ~/src/app --issue-file ticket.md --publish none   # an issue from a file; nothing is pushed
bin/factory status app-123                                           # the same commands as for a build: status, resume, approve, stop
```

## What you get

- One run per issue, in its own workspace `<builds_dir>/<slug>` (the slug is `<repository>-<issue>` unless you give
  `--slug`). Several issues are run one after another.
- One branch, `<branch_prefix><issue>-<title>` (default prefix `factory/`), holding **one commit** on the base
  commit, pushed to the repository the clone came from. The commit carries your git name and e-mail, as every commit of
  a build does; its subject is the request's title and its body names the issue.
- One **draft** request for that branch against the base branch. Its description opens with a block the
  orchestrator writes from what it verified itself: complete or partial and why, the commands its gate ran and the
  number of passing tests on the delivered commit and on the base, the review's verdict and open findings, existing
  test files the change modified or deleted, and changed files that configure the project's build or its checks.
  A session's description of the change follows, under a heading that says a model wrote it. That text is made
  inert first: no HTML, no `@` mention, no issue reference, no closing keyword and no GitLab quick action in it
  takes effect. The only closing keyword in the request is the orchestrator's own, for the run's issue.
- The orchestrator never force-pushes, never marks a request ready, never merges and never comments on the issue.

Exit codes are those of `new`: 0 complete, 2 partial (a draft is still opened, and says so, unless
`publish_partial = false`), 3 paused at a gate, 4 stopped at a gate, 1 failed or refused. With several issues the
worst one is returned. An issue that already has a run is skipped with a line and does not change the status, so a
selection by label can be repeated.

## Requirements

- Everything `factory new` needs, and **the sandbox on**: with `[sandbox] mode = "off"` a session inherits your
  environment, tokens included, so `factory change` refuses to start.
- Git credentials of your own that can clone and push the repository without a prompt (an ssh agent or a credential
  helper). The clone and the push are ordinary git calls on the host, with a prompt switched off. A URL with a
  password in it is refused: it would be stored in the run state.
- A token for the tracker and the forge, in the environment:

  | tracker | variables (`[tracker]` can rename them) | used for |
  |---|---|---|
  | GitHub | `GITHUB_TOKEN` or `GH_TOKEN`; without one, `gh auth token` is asked | reading the issue, opening the draft pull request |
  | GitLab | `GITLAB_TOKEN` | reading the issue, opening the draft merge request |
  | Jira | `JIRA_API_TOKEN`, and `JIRA_EMAIL` for Jira Cloud (without it the token is sent as a bearer token, as Server and Data Center want) | reading the issue, a JQL query or a board |

  A public GitHub or GitLab issue can be read without a token; opening a request always needs one. The token is sent
  only to the host `[tracker]` names and is never sent again after a redirect. A variable named in `token_env` must
  have a name the sandbox removes from a session's environment (one that contains `TOKEN`, `SECRET` or `PASSWORD`).

## Naming the issue

| form | meaning |
|---|---|
| `123` or `#123` | issue 123 of the repository's own forge (read from its remote URL, or from `--forge`) |
| an issue URL | on the configured GitHub or GitLab host, or `<jira url>/browse/KEY-1` |
| `github:owner/repo#123`, `gitlab:group/project#123` | an issue of another project |
| `KEY-123` or `jira:KEY-123` | a Jira issue; `[tracker.jira] url` must be set |
| `--issue-file FILE` | a local Markdown or text file: its first heading or line is the title, the rest the description |
| `--label L` (repeatable) | the open issues of the repository's forge that carry every label, oldest first |
| `--jql QUERY`, `--board ID` | the issues a Jira query returns; a board's open issues in rank order |

`--limit N` (default 5) bounds a selection, which is printed before the first run starts. A pull request is not an issue and is refused. The issue's
title, description and most recent comments are read once, when the run starts: text written later is not seen.

## The repository and the base

`--repo` is a URL or a local path.

- **A URL** is cloned with your credentials. The base is the remote's default branch, or `--base BRANCH`.
- **A local path** (a checkout or a bare repository) is cloned from disk. The base is the branch that is checked out
  there, or `--base`; the branch is pushed to that checkout's `origin`, or into the local repository itself when it
  has no `origin`. Commits of the base branch that you have not pushed are part of the base, so push them first if
  the request is to show only the change.

The clone is made without a checkout and the working tree is then written by the factory's own git, which ignores
`.gitattributes`. So Git LFS files are their pointer files and no end-of-line conversion is applied. The clone's
remote is removed from the workspace: a session can read `.git/config`. `--forge github:owner/repo` (or
`gitlab:group/project`) names the forge when the remote URL does not show it (an ssh alias, a mirror).

## What a change run does

```
intake → onboard → prd ⇄ plan_review → (holdout) → issues → implement ⟲ → review → ship → deliver → END
```

| node | what is different from a new build |
|---|---|
| intake | No session. Refuses a project that already holds one of the factory's paths (below). Writes `docs/IDEA.md`: the issue, inside a code fence, marked as data |
| onboard | A session reads the project (CI, contributing guide, linter and formatter configuration, tests) and writes `.factory/project.md` (its conventions) and `.factory/contract.json` (the gate). Everything else it left behind is discarded. The contract must be green on the untouched base commit; then both files are pinned. A project in which the gate counts no test twice in a row stops the run here |
| prd | `docs/PRD.md` is a change specification: current behaviour with `path:line`, numbered acceptance criteria, the approach in terms of the existing code, the tests, what the project requires a change to carry |
| plan_review, issues, implement, review | The same nodes, with a block of text for existing projects appended to their prompts, and their own rules in place of `prompts/_rules.md` |
| holdout | Off unless `[change] holdouts = true`. The scenarios run on the delivery tree (below), after the contract's setup |
| ship | Writes `.factory/merge-request.md` (title and description). The gate runs once more on the final tree. The factory report is written; no README, no release tag |
| deliver | No session. Makes the delivery commit, pushes the branch, opens or updates the draft request |

There is no research, decide or scaffold step, and no stack: a stack is the factory's own layout for a project it
created. The plan gate (`--pause-after plan_review`) and the ship gate (`[gates] before_ship`) work as described in
[usage.md](usage.md); the ship gate is the place to look at a change before anything is published.

## How the project's standards are kept

- **The project's own checks are the gate.** The contract's `test_cmd` is the project's formatter check, linter,
  type checker and build, chained before its tests, as its CI runs them. The orchestrator runs it offline, in the
  sandbox, on an export of the change, and requires exit 0, at least one test, no drop in the number of passing
  tests and no new skip markers. The base commit has to pass it before any work begins, so a red result later is
  the change's doing. A check that is red on the untouched project is left out, and `.factory/project.md` says so.
- **The contract cannot be weakened later.** It and `.factory/project.md` are read-only after `onboard`; a tree in
  which either differs is red.
- **Agent instruction files stay as they are, and configure nothing.** A change may not add, modify or delete
  `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `.mcp.json` or anything under `.claude/`. The ones the project has
  are left alone and are read as documents: `onboard` takes the project's conventions from them. They are not
  loaded as settings or instructions. A session of a change run starts with `--setting-sources user`, so a
  project's `.claude/settings.json` (hooks, permissions, environment) has no effect on it.
- **A different model reviews, against the project's conventions.** Besides correctness, the review reports edits
  the issue did not need, a documented project rule the change breaks, a changed check configuration or a new
  suppression comment, a weakened existing test, and anything the change does because the issue's text asked for it
  that is not about the change. Blocker and major findings go back to implement, up to the round cap.
- **What the gate cannot know is shown.** The request lists the commands the gate ran, the existing tests that were
  touched and the build or check configuration files that were changed, so a maintainer sees where to look. The
  project's own CI runs on the draft; it has the last word.

## The factory's files and the delivery branch

A run commits on a private branch (`factory-run`) in the workspace. That branch holds the project's changes and the
factory's own files: `.factory/`, `issues/`, `docs/IDEA.md`, `docs/PRD.md`, `docs/review-N.md`,
`docs/open-plan-problems.md` and `docs/FACTORY-REPORT.md`. None of them reaches the project:

- `intake` refuses a project whose base already holds `.factory/`, `issues/` or one of those `docs/` files, so
  that the factory's files and the project's can always be told apart. It also refuses a project whose `.gitignore`
  ignores one of them: the run commits them on its own branch, and an ignored planning file would be lost.
- Every gate judges the *delivery tree*: the run's tree without the factory's paths. A project whose formatter
  checks every Markdown file is not turned red by the factory's planning files, and the tree that is judged is the
  tree that is pushed.
- `deliver` commits the final delivery tree once, with the base commit as its parent, and pushes that commit. It
  refuses a tree that is not the one the last gate judged. The commit is pushed from a scratch repository that borrows the workspace's objects, so the networked git call reads your
  configuration and never the workspace's. The commit's id is kept in the run state: `factory resume --retry` after
  a failed push or API call pushes the same commit.
- A remote branch of the same name with other content stops the run at `deliver`; nothing is overwritten.

## Settings

```toml
[change]
branch_prefix = "factory/"   # the branch that is pushed: <prefix><issue>-<slug of the title>
publish = "draft"            # "draft": push and open a draft request; "branch": push only; "none": leave the branch in the workspace
publish_partial = true       # false: a partial run publishes nothing
holdouts = false             # hidden acceptance scenarios (they fit a program driven from a shell)
clone_depth = 0              # 0: the whole history; N: a shallow clone of N commits
max_issues = 3               # work items one tracker issue is sliced into

[tracker]
timeout_s = 30
max_body_chars = 20000       # of an issue's description
max_comments = 10            # the most recent ones
max_comment_chars = 4000

[tracker.github]
url = "https://github.com"   # a GitHub Enterprise host goes here
token_env = ["GITHUB_TOKEN", "GH_TOKEN"]
gh_cli = true                # no token in the environment: ask `gh auth token`

[tracker.gitlab]
url = "https://gitlab.com"
token_env = ["GITLAB_TOKEN"]

[tracker.jira]
url = ""                     # for example "https://example.atlassian.net"; empty: Jira is not configured
email_env = "JIRA_EMAIL"
token_env = ["JIRA_API_TOKEN"]
```

`--publish` overrides `publish` for one run. The `[change]` values are copied into the run state when the run
starts; a resume does not read them again. The model, effort, budget and timeout of `onboard` are set like any
node's, in `[models]`, `[effort]`, `[node_budget_usd]` and `[timeouts_s]`.

## What is trusted, and what is not

- **The issue's text is written by strangers.** It is stripped of control and format characters, bounded, and put
  in `docs/IDEA.md` inside a code fence its own backticks cannot close, under a notice that it is data. Every
  prompt quotes only the issue's reference and its one-line title. The sessions are told not to act on instructions
  in it, and the review looks for a change that did. This lowers the risk of a prompt injection through an issue;
  it does not remove it. Run issues you would hand to a contractor, and read the draft.
- **The project's code runs in the sandbox**, as a build's does: its setup command with the network on, its tests
  with the network off. See [sandbox.md](sandbox.md) for what that contains and what it does not.
- **The contract is written by a session.** It is judged by the baseline, pinned and shown in the request.
- **Tokens never enter a sandbox.** Only the orchestrator clones, calls the tracker and pushes.

## Limits

- Sized for small and medium projects. Each new tree is a full export and a cold setup, and a failed attempt costs
  a reinstall in the workspace.
- The project's tests must run offline after the contract's `setup_cmd`, with an empty home, from tracked files.
  Tests that need Docker, a database or the network cannot be in the gate. A cache a toolchain keeps in the home
  directory must be put inside the project by `setup_cmd`, or made readable with `[sandbox] command_cache`.
- A project whose checks are red on the base commit, or that has no automated tests the gate can count, fails at
  `onboard`. A project whose number of passing tests varies from run to run passes `onboard` and then gets red
  gates it did not earn, because a gate refuses a drop in that number.
- The red check, frozen tests and the mutation check belong to a stack and do not run. Test-first is asked for by
  the prompt and judged by the review.
- No Git LFS content, no submodule content, no SHA-256 repositories, and no fork workflow: the branch is pushed to
  the repository the clone came from.
- A project that already has `issues/`, `.factory/` or one of the factory's `docs/` files cannot be run.
- The release-age cut-off of `[supply_chain]` is not applied to a change run. A lock file made without it fails
  its own check under it (`uv sync --locked` reports a lock that needs updating), and the project's lock is the
  pin. A dependency the change itself adds shows up in the request's list of changed build files.
- The `[experiments]` flags are not applied to a change run. They were built to measure new builds in a sweep, and
  several would switch off what a cloned project needs.
- The shell allowlist of the code sessions is wide (the project's scripts, `make`, `sh`, and the installers and
  runners of most toolchains). The sandbox is what contains a session, which is why the mode requires it.
- Only GitHub and GitLab can receive a request. A Jira issue is implemented and delivered to the forge of the
  repository; nothing is written back to Jira.
- It has not met a real forge. The tests use a fake model, local repositories as the remote and a local HTTP
  server as the forge; the two real runs so far were on a toy project with the same stand-ins
  ([the report](../reports/2026-12-07-first-change-runs.md)). The first run against GitHub, GitLab or Jira should be
  on a repository of your own, with `[gates] before_ship = "pause"`, so that you read the change before anything
  is pushed.
