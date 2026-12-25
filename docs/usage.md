# Usage

The commands, the gates, and the skills and agents a run uses.

```bash
./bin/factory new "idea text"                 # builds in <builds_dir>/<slug> (config.toml)
./bin/factory new @idea.md --slug my-app      # idea from a file
./bin/factory new --profile cheap "..."       # haiku everywhere, $4 cap, up to 4 review rounds: plumbing check
./bin/factory new --budget 40 "..."           # override the USD cap
./bin/factory new --pause-after plan_review "..."   # stop after plan review until you approve (see "Gates")
./bin/factory change "add a --json flag" [PATH]   # one change in an existing project, delivered as a branch factory/<slug> (see "Change runs")
./bin/factory deliver my-change [--as factory/NAME]   # put a finished change run's branch into the project (after --no-deliver or a refusal)
./bin/factory status my-app
./bin/factory approve my-app                  # continue a run that is paused at a gate (edit docs/PRD.md first if you like)
./bin/factory reject my-app --feedback "..."  # at the plan gate: send the PRD back to its author with this feedback
./bin/factory another-round my-app            # at the ship gate: one more review round, then the gate again
./bin/factory stop my-app                     # at the ship gate: end the run with no release tag (exit 4, not a failure)
./bin/factory resume my-app                   # after Ctrl-C / crash
./bin/factory resume my-app --retry           # after FAILED (fix cause first)
./bin/factory resume my-app --retry --budget 40   # after running out of budget
./bin/factory stats [slug ...] [--csv] [--backfill]   # cost, outcomes and friction across every run
./bin/factory lessons signals [--min-runs 5]          # what recurs across runs (no model call)
./bin/factory lessons propose <lesson id>             # a patch + a patched copy for a bench variant (one capped session; applies nothing)
./bin/factory lessons check-patch <file>              # is a patch in scope and does it apply cleanly (no model call)
./bin/factory lessons record <lesson id> --decision accepted|rejected|deferred [--sweep S --variant V] [--note ...]   # append to docs/lessons-log.md
./bin/factory bench run [--ideas a,b] [--trials N] [--profile P] [--variant NAME ...] [--max-spend USD]   # build the owner's ideas, grade them
./bin/factory bench run --changes [a,b] [--trials N] [--profile P] [--max-spend USD]   # deliver a ticket case's tickets as a queue, grade the branch with the owner's checkers
./bin/factory bench resume <sweep>   # finish a sweep that was stopped or crashed
./bin/factory bench report <sweep> [--csv] [--out DIR]   # success rates with intervals, cost, agreement, variant comparison
```

Exit codes of `new`, `resume`, `approve`, `reject`, `another-round` and `stop`: 0 a complete build, 2 a partial build (it
shipped, see below), 3 paused at a gate (waiting for the operator), 4 stopped by the operator at a gate (nothing shipped, nothing
failed), 1 failed or not finished.

`factory status` prints the cost beside the run's own cap (`cost: $1.71 of $10.00`; a `--budget` raise included). When a session ended without reporting its cost (it hung, say), the line, like the `Cost:` line of the report, adds `of which $X is assumed`: that session is charged its whole budget, which counts against the cap but prices no later session. A build ends as
`SHIPPED <tag>` and a change run as `CHANGE READY <branch>`, each with `(partial)` when a reason holds. `factory resume` of a run that waits at a
gate does not move it: it prints the wait, one line naming `approve`, `reject --feedback` and `another-round`, and exits 3.

| | sandbox on (the default) | sandbox off |
|---|---|---|
| `events.jsonl` | `<state_dir>/<slug>/run/events.jsonl` | `<workspace>/.factory/events.jsonl` |
| `logs/` (session transcripts, `run.log`) | `<state_dir>/<slug>/run/logs/` | `<workspace>/.factory/logs/` |

## Change runs

`factory change "<request>" [PATH]` makes one change to a project that already exists: a bug fix, a feature or a refactoring. The project is the
owner's own, or one the factory built earlier. The change is delivered as a new branch, `factory/<slug>`, in the project's repository. Use
`factory new` when there is no project yet. Use `factory change` when there is one, and the request is one change to it, not a new product. The
size of a change is bounded: at most `change_max_issues` issues (4), a change PRD of at most `change_max_criteria` criteria (15) and
`change_budget_usd` (10) for the run. They are read from `config.toml` each time the run goes on.

```bash
./bin/factory change "the date parser rejects 29 February" ~/code/my-project   # one change; the branch is delivered at the end
./bin/factory change @request.md --from v1.4 --slug leap-day                    # request from a file, from a tag, with a name
./bin/factory change --red-baseline "make the failing tests in tests/test_dates.py pass"
./bin/factory deliver leap-day                                                  # deliver a finished change (after --no-deliver, or a refusal)
```

### The command

`request` is the text, or `@path/to/file.md`. `PATH` is the project; without it the project is the repository the current directory is in.

| option | meaning |
|---|---|
| `--from REV` | The commit to start from. Default: the project's `HEAD`. |
| `--slug SLUG` | The run's name: its workspace is `<builds_dir>/<slug>` and the branch is `factory/<slug>`. Letters, digits, `-` and `_`, at most 48, starting with a letter or digit. Default: made from the request. |
| `--budget USD` | The run's cap. Default: `change_budget_usd`. |
| `--profile NAME` | A configuration profile, as for `new`. |
| `--pause-after plan_review` | Stop after the plan review until `factory approve <slug>`. |
| `--pause-if-changes` | Stop after the plan review, with the entries listed, only when the PRD alters behaviour the project already has. `after_plan_review = "pause_if_changes"` in `config.toml` does the same. |
| `--red-baseline` | The request is to fix failing tests: the project's tests may fail at the start, and the run's first green gate is the one that makes them pass. |
| `--test-cmd CMD` | The project's test command, one line, used instead of the survey's. The survey document says so. Use it for a suite the survey cannot find, or one that is slow or needs a service. |
| `--bug` | The request reports a bug: it is reproduced as a failing test, and its cause is found, before anything is planned. Not with `--queue`, `--revise` or `--refresh`. See "Bugs" |
| `--no-deliver` | Do not put the finished change into the project's repository. `factory deliver <slug>` does it later. |

By default a change run does not stop after the plan review: the plan review alone approves what the change may alter (the PRD's `Changes:` line; the
hidden checks of behaviour it names are retired only on that approval). What `Changes:` names is always recorded and shown: `factory status` prints it
(`alters:`), and so does the end of a run. `--pause-after plan_review` stops the run there always; `--pause-if-changes` only when the change alters
existing behaviour. `factory resume`, `approve`, `reject` and `status` work as for a build. Exit codes are those of `new`: 0 complete, 2 partial,
3 paused, 1 failed or not finished.

The command is refused, before anything is read from the project or spent, when:

- `[sandbox] mode` is not `bwrap`: the project's own tests and setup run, and the sandbox contains them;
- the request is empty or longer than 20000 characters, `--budget` is not above 0, or `--test-cmd` is empty, longer than 1000 characters or not one line;
- `PATH` is not a plain git checkout: a linked worktree, a submodule and a repository whose git directory is elsewhere are refused, because they share
  objects, refs and hooks with another repository;
- `--from` names no commit;
- the project is a shallow clone, or a partial one (`git clone --filter`): fetch the history with `git fetch --unshallow`, or clone again without
  `--filter`;
- the slug is not allowed, or names a workspace, a run directory or a hidden-scenario store that exists;
- the commit holds a submodule or nested repository, a file over 100 MiB or a path past the depth or length limit (the paths are named);
- the commit holds source code under a top-level `issues/` directory (the factory uses that name; other files there are set aside);
- the project has a branch named `factory` and the change is to be delivered (git cannot hold it and `factory/<slug>`).

### What a run does

1. **Clone.** The work happens in a clone of the project at one commit, `<builds_dir>/<slug>`, on the branch `work/<slug>`. The clone shares no object with
   the project (`--no-hardlinks`), has no `origin`, runs no hook and reads no configuration of the project or the user's (but see the commit identity below).
2. **Intake** (no session; commit `chore(factory): change intake`). Files of the project at a path the factory writes are moved to `.factory/base/<path>`
   (see "Files set aside"). `CLAUDE.md`, `AGENTS.md`, `.claude/`, `.mcp.json` and the files and directories of other coding-agent CLIs (`.opencode/`, `.pi/`, `.hermes/`, `.agents/`, `.cursor/`, `opencode.json`, `opencode.jsonc`, `GEMINI.md`, `.cursorrules`, `AGENTS.override.md`, `.hermes.md`, `HERMES.md`; they come back on the clean branch), bytecode and links that leave the tree are removed from the work tree, so
   a session never loads a foreign instruction file. A `CONVENTIONS.md` of the project stays (see "Files set aside"). The request is written as `docs/IDEA.md`. The factory's run files and build directories (`.venv`,
   `node_modules`, `__pycache__`, ...) are ignored through `.git/info/exclude`, never the project's `.gitignore`. Only when that file hides a path the
   factory writes (a rule for `docs/`) does the intake add exceptions to it, and it stops the run before any session when they do not help.
   A foreign project (one without a stack) is run with the tools the sandbox can see: a Gradle or other toolchain installed under your home directory is hidden
   unless its directory is listed in `[sandbox] home_readable`.
3. **Survey and baseline test run.** One session (`prompts/survey.md`) reads the project and writes `.factory/contract.json` (how it is set up and tested,
   in the contract's own keys; no `stack`, no `services`) and `docs/SURVEY.md` (layout, commands, the interface as commands, where the tests live,
   conventions). It may write nothing else, except new test files when the project has none (characterization tests that pass on the code as it is;
   they are delivered). Any other change is discarded and the step tried again. A project the factory built, whose finished run is on this machine and whose
   contract is green, gets its survey from its own PRD with no session. The gate then runs the project's tests on the tree as it stands, and they must be
   green before anything changes. The survey is committed (`chore(factory): survey the project and pin its test command`) and that commit is the run's
   baseline. A gate that is red because the setup failed, no count could be read or no test ran is a survey that is tried again. A gate that is red
   because tests ran and failed stops the run before any PRD is paid for: "the project's own tests fail at <sha>; fix them first, or run again with
   `--red-baseline` ..., or `--test-cmd`". With `--red-baseline` such a baseline is committed red and the contract pinned. Only the operator narrows a
   suite that is slow or needs a service (`--test-cmd`). The survey's `test_cmd` and `setup_cmd` are added to the Bash allow-lists of the implement
   and review sessions as they stand (a command with a `*` or a bracket is not), because a project's own `make` or `./gradlew` is on no default list.
   If the contract has a `run_cmd` that is a plain command prefix (up to six plain words, no shell operator, quote or glob, no shell or command runner
   as the program, an interpreter followed by `-m name` or a script), the sessions that change and review the project may run the program with it
   (`Bash(<prefix>)` and `Bash(<prefix> *)`) and are told so. They run in the sandbox, whose only writable place is the workspace.
   The tests run without network (the setup has it): when a red baseline shows a failed connection or download, the message says so, and `--test-cmd` can
   leave those tests out. A command that runs out of its time (`test_timeout_s` for the tests, `setup_timeout_s` for the setup, top-level keys of
   `config.toml` or `config.local.toml`, 600 seconds by default) is reported as stopped, never as failing tests: raise the setting or give a narrower
   `--test-cmd`. That holds for `--red-baseline` and `--bug` too.
4. **The change spec.** The PRD is written with `prompts/prd_change.md`. It starts with two lines, `Kind: feature|fix|refactor|chore` and
   `Changes: <ids or names> | none`. For a project the factory built, `Changes:` names criterion ids of its earlier PRD (`.factory/base/docs/PRD.md`)
   that the request alters, and each must exist. For any other project it names, by a short phrase and no id, the documented behaviours the request
   alters. The criteria are only the new or changed behaviour, numbered from the story after the project's last one (story 1 for a project without a
   factory PRD), at most `change_max_criteria` of them. "What exists keeps working" is the pinned test command's job at every gate. The implement and review sessions are told that pinned command is the one way to run the tests (a README's or Makefile's `make test` is on no allow-list of a project without a stack; only the exact pinned command is). A refactoring's review answers `behaviour_changed` for each finding, and a `yes` makes the outcome partial. A PRD that is wrong
   in these ways is sent back to its author before it is committed. One with no criterion at all after the retries stops the run ("the request could
   not be made into checkable criteria").
5. **Plan review** (`prompts/plan_review_change.md`). A PRD the plan review still rejects at `change_max_plan_revisions` (4; a build's `max_plan_revisions` is not read) stops the run with the same message, which ends with what you can do: edit `docs/PRD.md` in the workspace and `factory resume <slug> --retry` (the edit is committed as yours and the plan is reviewed once more), or rephrase the request.
   Then the gate on the plan applies (see "Gates" and `--pause-if-changes` above).
6. **Hidden checks** (when `use_holdouts` is true, the default). A writer session (`prompts/holdout_change.md`) is given the change PRD, the survey, the
   request and the contract, and no code. It writes `US-` scenarios that must fail on the project as it was and `KEEP-` scenarios that must pass on it.
   The scenarios are kept outside the workspace, as in a build. After the store is saved, every new scenario runs on the owner's project as it was
   (its tree at the target commit, with none of the factory's files, set up with the survey's `setup_cmd`). A change scenario that passes there is
   `green_at_base`: it shows nothing about the change. A `KEEP-` or regression scenario that fails there is dropped, because it says something that is
   not true of the project. A scenario that timed out, could not be started, was ended by a service's fault or exited 126 or 127 is `unknown_at_base`:
   it stays, shows nothing, and the report lists its ids. Scenario ids are a criterion's id (`US-1.2`), that id and a suffix (`US-1.2-a`) or `KEEP-<n>`;
   a store with other ids is refused and the writer asked again. For a project the factory built, the orchestrator also reads the old run's store
   (never a session): scenarios of criteria that `Changes:` names are retired, the rest are merged in as the regression suite. The rules for the
   trees are in [hidden scenarios](hidden-scenarios.md).
7. **Issues.** A PRD of at most 5 criteria gets its one issue from the orchestrator with no session. It covers every criterion; `kind` is the PRD's
   `Kind:`; `revises: [base]` when `Changes:` is not `none`. A larger PRD gets the issues session, with at most `change_max_issues` issues.
8. **Implement.** As in a build, with the project's own tests held as they were (see "Kept tests"). From the survey on, a gate refuses a tree that
   changes anything under `.factory/`, `docs/IDEA.md` or `docs/SURVEY.md` (reason `reserved`): the clean branch leaves the factory's paths out, so such
   an edit would be missing from what is delivered.
9. **Review.** Scoped from its first round to `git diff <survey commit>..HEAD`. A blocker or major finding that cites only the owner's unchanged files
   (and names no failing hidden check) is kept as minor, files no issue, and is listed in the report under "Noticed outside the change". The implement
   and review prompts name `docs/SURVEY.md`. The review also says which criteria it confirmed (`criteria_confirmed`) and answers for each edited test of
   altered behaviour (`altered_verdicts`). A spec conflict, a withdrawn finding and a disputed hidden scenario go as in a build; see
   [the pipeline](pipeline.md) and [hidden scenarios](hidden-scenarios.md).
10. **Ship** (no session). The final gate and the hidden scenarios judge HEAD as in a build. The orchestrator builds the clean branch, `change/<slug>` in
    the workspace, mechanically and never by an agent: the project's tree at the target commit plus what the work branch changed after the intake, minus
    every factory path, one commit for each commit of the work. The branch is checked from git's objects (a single line of commits from the target commit,
    no commit differing from the owner's tree at a factory path, no new tree-check problem). The project's own test command runs on its tree, and the
    hidden scenarios run once more on it, because that tree is what the owner gets. The report, `docs/FACTORY-REPORT.md` on the work branch, has a
    section "The change" (the commit, the kind, what it alters, the tests before and after, what the intake set aside, the test command, where the change
    goes and the command to fetch it by hand). If the final gate is red the step is run again, up to `max_node_retries` times, and then the run fails
    (`factory resume <slug> --retry` after the cause is fixed). When it was red and then green on the same tree, the report names an unstable test.
    Otherwise the delivery follows.

### Bugs

With `--bug` (`factory change`, `factory solve`; on by itself for an issue whose labels say `bug`, `kind/bug`, `type: regression`, `defect` and the like; not `docs bug` or `not a bug`) a step called `diagnose` runs
between the survey and the PRD. Its session makes the bug happen, finds the cause and writes one to five new test files that fail because of it. The
orchestrator then checks what the session says:

- only new test files may have changed, and with them the project's test command must fail, twice, with the failure text the session named in the output. A test that
  passes today, or that fails to compile or import, sends the step back.
- the tests are then taken out of the tree and held under `.factory/repro/`, a path no session can change, with the cause in `.factory/DIAGNOSIS.md`. Every commit of the
  run stays green.
- when the last allowed try reproduces the bug and the factory cannot prove it (the test command never reads the new file, or the file is not loaded while the
  project is green without it), the run goes on with no held test. It says `not proven by a test that failed before it` and can never end `complete`: it is
  `partial` (exit status 2), and `--open-pr` opens nothing. A test that the command reads and that passes has not shown the bug, and the run stops.
- files that a test run of the survey or of this step leaves behind (`.coverage`, a report) are removed and logged: any new file that is no test and no
  protected or factory path. A changed or deleted file of the project still fails the step.
- the PRD must be `Kind: fix`. The implementer copies the held tests into the project. The attempt that would finish the last issue is red until they are there and, as they
  were written, pass together with the project's own. They must really be run: the project's tests are run once more without them and fewer must pass, and none of them may be skipped that was not skipped
  before the fix (a command that ends at the first failure does not show that). Where the count cannot show it (a runner that counts packages), the files must be read by the test command and still fail on the code before the fix, under the change's own test configuration. A test that an ignore
  list or a filter keeps out is red. Ship checks it again on what is delivered, and a run that fails there is `partial`; when no attempt ever passed the held test,
  the reason says that either the fix or the test may be wrong.

A bug that two tries cannot reproduce ends the run before the plan is paid for, with what was tried. Nothing is delivered: add what is missing to the report, or
run it without `--bug`. With `--red-baseline` the project's failing tests are the reproduction, and the session only finds the cause.

### Issues and pull requests: `factory solve`

`factory solve [PATH] --issue 123` (`gh` or `glab` reads the issue), `--request TEXT` or `@file`, and any number of `--ref FILE` become one change run, with the
project's conventions (its test and lint commands, its commit style) added to the request. Your own text is never cut: a `--request` or `--ref` that does not fit
(6000 characters for a `--ref` file, 19800 for the whole request) is refused before anything is spent. An issue's description or comment that is too long is cut,
with a line in the request that says how much was left out (for the description also printed). An issue URL of another repository than `origin` stays `owner/repo#5` in the pull request. At the end the branch is checked for merging: factory files that leaked, `wip`
commits, sign-offs where the project asks for them (added under your name, and said), and conflicts with the base as it is then. The lines of lockfiles (`package-lock.json`,
`uv.lock`, `go.sum` and the like) do not count towards the size limit of the diff.

The delivered commits are renamed from the ticket: the subject is the issue's title (or, when the change has several issues, each one's title), in the project's
style (`fix:`/`feat:`, `area:` when the changed files share one that recent subjects use, or plain), at most 72 characters; trees, authors and dates stay.

Before anything is spent, `solve` prints the sentences of the project's files that speak of AI-written contributions (contributing file, pull request template,
`AGENTS.md`, the README's contributing section, `AI_POLICY.md` and the like); with `--open-pr` it then stops unless you pass `--ai-rules-read`. It does not judge
what they mean. An `AGENTS.md` is written to agents, so naming them there is no rule: a sentence counts only if it speaks of contributions, disclosure or policy, of AI-made
work, or forbids AI. In a queue there is no such flag: once you have read the rules, put `ai_rules_read: true` in the spec, or run the queue without `--open-pr`,
which takes a spec up again that was held only for them. A closed issue is refused unless `--closed-ok`; an assignee or a linked pull request is a warning. The issue's last five comments go in with their
authors; images are not read. `--dry-run` also lists what the run would refuse of the repository (submodules, a shallow clone, a linked worktree, an oversized
file, source under `issues/`, a branch named `factory`).

The issue is read from, and the pull request goes to, the repository the issue's URL names; with a bare number or `--request`, the remote `upstream` when
there is one, else `origin`. `solve` names it to `gh`/`glab` in every call and prints it before anything is spent. With `upstream`, `origin` must be its
fork (the same name): the branch is pushed to `origin`. For an issue URL with no remote for its repository `--open-pr` stops and names the `git remote add`
to run.

Words of the ticket and of the sessions cannot act on the forge: a reference after a closing word and an `@name` are put in backticks (in a commit message
such a reference is spelled `no. 12`), trailers are left out. The only closing line is the one for your issue.

The pull request says that the change was prepared with an AI coding tool and what was checked. The project's template is quoted as not filled in, without lines
by which an author would state that no AI was used.

`--open-pr` contacts `origin`: at the start, so that a remote that cannot be reached, or commits of the base that its branch lacks, cost nothing, and at the end, to push the branch and open a draft (`--ready`: not a
draft). It opens nothing when the run is partial, when the branch conflicts with the remote's base, or when the pull request would also publish commits of yours that you
have not pushed. The text says what was changed, how it was tested and, for a bug, its cause; it has no costs and nothing of the hidden checks. What is left to do is kept with the
run: `factory resume <slug>` after a failure, or after a problem with the forge, ends in the same pull request, and never in a second one.

### Kept tests

The project's own tests are held as they were. With a stack the frozen-tests check does it, and what the project had before the change has the
provenance `base`. Without one, an attempt that modified or deleted a test file the project had (the survey's `test_paths`) is run once more with those
files put back. It is red (stage `kept_tests`) when the project's tests no longer pass. Adding tests is always fine.

### Test-first check

`[quality] red_check` (on by default) also applies to a change run, which has no stack: after a green attempt the orchestrator checks that the tests it added
or changed fail without its code, as a build with a stack does (`docs/stacks.md`, "The red check and issue `kind`": the same outcomes, the same retry
text, the `kind` exemptions, with the one difference that the issues session may not exempt an issue that lists `covers:` unless the PRD itself is a refactor or a chore, the same record in `state["red_checks"]` and the report). What the survey recorded stands in for the stack: the
tests are the paths its `test_paths` matches, the setup and the command are the contract's `setup_cmd` and `test_cmd`, and the count is read as the gate
reads it (`test_count_regex`). The whole suite runs on the last commit plus the attempt's test files, so no test has to be runnable on its own. The check is
`skipped` (the attempt is not failed) when the project's own tests are red at the base (`--red-baseline`: the run would be red
whatever the new tests check), `test_paths` matches none of the project's test files (tests inside code files, such as Rust's), the test command counted no new test
(it names fixed targets, so it does not run the new file, whether the test was added in a new file or an existing one), every file the attempt changed is a manifest, lock file, CI, container or prose documentation file (a short fixed list, `change.NON_BEHAVIOUR`; any other
file, such as a `.tsx`, `.sql`, template or rules YAML, stays checked; this holds whatever the issue's kind says), or, as a defence that is not expected, the contract cannot be read; the reason is in the report's "Test-first checks" block and in the "How it was
verified" section of `.factory/CHANGE-REVIEW.md` (`skipped because <reason>: <n>`), and in the `red_check` event (`skipped`). `red_check = false` turns it off.

`Kind: chore` is for a change that is configuration, a dependency version, CI, a Dockerfile or documentation, with no behaviour a test could show: the PRD step may
choose it and the plan review checks it fits (it rejects a chore that needs a source code file). Its issues may be `kind: chore` (exempt: the report says `exempt`), but a
`chore` attempt that changes a source code file (`leftovers.CODE`, which includes `.tsx` and `.jsx`) is checked as a feature, so an exemption is no way to ship untested code; a
file of neither kind (a rules YAML, SQL, a template) under an approved chore stays exempt on the sessions' judgement, and the hidden checks and the review still run. Known limit: tests inside
source files (doctests, Rust inline tests) cannot be told apart by path, so the check is skipped for a project whose `test_paths` match no test file; for such a project set
`[quality] red_check = false` or give a `test_paths` expression that names the tests. A review finding of a change run has a `kind`
too (`fix`, or `refactor` for duplication, dead code or a misplaced function that keeps behaviour: its issue is `kind: refactor`, exempt). A change run planned before
the check was told to its planner (no `state["change"]["red_told"]`) is not checked at all: its report says the check did not apply.

An issue the planner marked `revises: [base]` may change what an old test expects, in a run whose PRD has a non-empty `Changes:` line. The grant does not
switch the check off: the old versions of the edited test files are still put back and the tests run once. When that is red, the edit stands (the issue
may change what an old test expects) and the files are recorded as tests of altered behaviour. The review is asked for each path (`altered_verdicts`:
`sound` when the edit follows a behaviour `Changes:` lists, `weakened` when it does not), and a path without `sound` is a partial reason. Either way the
edited files are listed for the review. With `--red-baseline`, the criterion that the project's tests pass is answered by the gate only when the change
did not modify or delete any test file of the project; otherwise it needs a hidden check or the review's confirmation like any other criterion.

### What the owner's repository gets

The delivery is the one write a change run makes in your repository: a `git fetch` of the clean branch into the ref `refs/heads/factory/<slug>`
(`factory/<slug>-partial` when the outcome is partial). It writes objects and that one ref. It never touches your working tree, index, `HEAD` or any
other ref. It uses no hook and no program named by your configuration, no `FETCH_HEAD`, no prune and no tag, and the `GIT_*` variables of your
environment are ignored by every git call that reads your repository. It never forces: an existing ref is replaced only by the commit that was
delivered before, as a fast-forward.

`factory status <slug>` and the end of `factory change` print where the change went: `delivered:`, `look:` (`git log --oneline <start>..factory/<slug>`
in your repository) and `merge:` (`git merge factory/<slug>`, from the branch you want it on; your checkout is untouched until you do). Nothing is
delivered, and the status says why, when the change makes no difference outside the factory's own files, when the clean branch is not sound or red, or
with `--no-deliver`.

The commits are made under the `user.name` and `user.email` that git has in your repository (its own configuration, else the global one), read once when
the run starts.

A project that tracks files under `build/` but no source code there has the whole directory ignored: a new file in it is not part of the change, and the
run's log names it.

Uncommitted work in the project is not part of the run. The run starts from the named commit. `factory change` says so once when it starts (how many
paths, and that none of that work is in the change or the tests), and the report repeats it.

### Files set aside

A file of the project at a path the factory writes is moved to `.factory/base/<path>`: `docs/IDEA.md`, `docs/PRD.md`, `docs/SURVEY.md`,
`docs/FACTORY-REPORT.md`, `docs/review-<N>.md`, `issues/**` and `.factory/**` (for a project the factory built, its contract stays in place). Every
other file, `docs/decisions.md` and `docs/research.md` included, is the project's like any other, and a change to it is delivered. On the clean branch
every set-aside file is as the owner had it. A run cannot change a set-aside file: the PRD prompt lists them, and a request that needs one changed
says so in a PRD section `## Files this run cannot change`, which the report repeats under "Files of the owner's this run could not change". An edit
to one that the run's nodes did not write is a partial reason.

A `CONVENTIONS.md` the project has is not set aside: none of the CLIs the factory runs loads it by itself, so it stays in the work tree, where the
project's tests and the sessions can read it. A run cannot change, move or delete it, or add another (the gate and every commit refuse that), so a request to change that file cannot be met. One below
a directory that is removed (`.claude/`), under `issues/` or `.factory/`, or a link that leaves the tree, is removed as before.

### Complete or partial

A change run is `complete` when none of the reasons below holds, and `partial` when one does. A partial change is delivered as `factory/<slug>-partial`,
and `factory status` and `docs/FACTORY-REPORT.md` print each reason. The outcome only reports. A criterion of the change is shown by a hidden scenario
of its own that failed on the project as it was and passes now, or by the review's `criteria_confirmed` entry with a `path:line` of a file changed since
the survey commit, which counts only for a criterion that has no scenario of its own or for a `Kind: refactor` PRD. A run without hidden scenarios
shows a criterion only by that confirmation. The reasons a change run can give are those of a build (the first rows) and its own (the rest):

| reason as printed | what it means | what to do |
|---|---|---|
| `N serious finding(s) of the review left unfixed: [blocker] title; [major] title; and N more` | The review found these defects and the run ends with them still there: never filed (round cap or budget, or an issue answered "not closed" that was filed again as often as it may be), or filed and the issue not finished. Always the first reason. | Read "Serious findings left unfixed" in the report and fix them before merging. |
| `N claim(s) that the PRD disagrees with the idea were not settled: ...` (new builds) | The review said a PRD line says otherwise than a sentence of the idea, and no amendment decided it (given up, no amendment or budget left, or `max_prd_amendments = 0`). | Compare the named PRD line with the quoted sentence; the code and tests follow the PRD. |
| `N contradiction(s) inside the PRD found by the review were not repaired: ...` (new builds) | Two PRD lines the review says cannot both hold were decided by no amendment (given up, or none or no budget left). With `max_prd_amendments = 0` there is no such record: the finding is filed as an ordinary issue. | Read the lines; fix the PRD and the behaviour. |
| `N statement(s) of the idea that the PRD contradicts were left open: ...` (new builds) | The fidelity check of the plan stage judged the PRD to contradict the idea, and no decided claim is about it. | Check the built behaviour against the quoted statement. |
| `N holdout scenario(s) fail: ids` (`(K disputed by the reviewer)`) | A hidden check fails on the final tree. | Read the reason of each failure in `results-ship.json` in the hidden store, then judge whether the scenario or the change is wrong. |
| `holdout scenarios were switched on but none ran (skipped)` | The writer produced no valid file. | Review the change by hand, or run again. |
| `N amended criteria have no hidden check: ids` | A PRD amendment changed criteria whose hidden checks could not be written again. | Review those criteria by hand. |
| `N issue(s) blocked`, `open` or `deferred` | Planned work did not finish. | Read the blocked sections of the report. |
| `N acceptance criteria claimed by no issue: ids` | No issue builds those criteria. | Check them in the branch, or run a new change for them. |
| `N issue(s) blocked by a claimed spec conflict` (`(K refuted by the reviewer)`) | An implementer claimed two places of the PRD cannot both hold, and no issue filed again delivered the work. | Read the conflict sections of the report. |
| `N issue(s) blocked by a dependency` | An issue waited for one that was blocked. | As above. |
| `the review ended at its round cap with a blocker or major finding` | The last review round still found a serious defect. | Read the last `docs/review-N.md` on the work branch before merging. |
| `the review stopped for budget before sending work back to be built: ...` | The budget could not pay for another round. | Read the findings in that round's review document before merging; a new change can cover them. |
| `N attempt(s) whose earlier tests could not all be run again were never judged by the review` | A stack's frozen-tests check could not run old tests. | Read the report's section on earlier tests. |
| `N change criteria have no hidden check that failed on the base and passes now: ids` | No scenario shows these criteria, and the review did not confirm them with a `path:line`. It adds `(the hidden scenarios were skipped: none ran)` or `(the hidden scenarios are switched off for this run)`, and the ids of scenarios that could not be run on the project as it was. With the default `use_holdouts = true` only a skipped writer gives the first. | Check those criteria by hand in the branch. |
| `N hidden scenario(s) pass on the work branch and fail on the delivered tree, which does not have what they check: ids` | Something the checks need is only on the work branch, for example a file at a factory path. | Check the branch; the change may lack a file. |
| `the change keeps behaviour but nothing checked that it does` | A `Kind: refactor` PRD on a project with no tests, and no regression or `KEEP-` scenario passes. | Test the refactoring yourself before merging. |
| `N test file(s) of the project were edited for altered behaviour and the review did not find the edit sound: paths` | An issue with `revises: [base]` edited an old test and the review did not say `sound`. | Read the edits of those tests. |
| `the delivered tree is not sound: <problem>` | The clean branch failed its check against git's objects. Nothing is delivered. | Read the problem; the work branch in the workspace is intact. |
| `the delivered tree does not pass the project's tests (<first line>)` | The project's test command is red on the clean tree, which has none of the factory's files. Nothing is delivered. | As above. |
| `N change(s) to files of the owner's that this run cannot deliver: paths` | A session edited a set-aside file, and the clean branch leaves it out. | Make that change yourself. |

### The write-up for whoever decides on the merge

Every change run ends with `.factory/CHANGE-REVIEW.md` in its workspace (`builds/<slug>/`), committed on the work branch beside the report in the same commit.
It is a factory path: it is never part of the delivered branch, so the owner's repository gets nothing it did not ask for. `factory status` and the lines
the command ends with print its path (`review:`). The orchestrator writes it from the state, git and the review documents; no session is used. A `partial`
outcome opens it, with every reason, before anything else. It has: the request as given and the branch; what changed (files with insertions and deletions
from git, then by issue with each issue's summary); how it was verified (the project's tests at the base and now, the test command, the gates that ran,
each hidden check by id, title, what it said on the project as it was and on the change, and the red-check results); what each review round found and
what became of the issues made from the findings; what is not verified or was left (the reasons, criteria with no hidden check, plan problems left
open, findings the review took back); and the exact git commands to look at, merge or throw away the local branch (nothing is pushed). A hidden check
appears by id, title and pass or fail only, never by its command, fixtures or expectations.

### A queue of tickets: `factory change --queue DIR [PATH]`

`factory change --queue DIR [PATH]` runs the tickets of DIR one after another against the same repository (`PATH`, default the repository the current
directory is in). A ticket is a file ending in `.md`, `.markdown` or `.txt` (no front matter; name order, so `01-...`, `02-...`); its whole text is the
request, and its title in the queue is the first heading, else the first line. Each ticket is an ordinary change run (workspace `<queue>-<NN>`, branch
`factory/<queue>-<NN>`), started on top of the commit the previous ticket delivered, and **only when that one ended `complete` and was delivered**: a partial
branch has known gaps, and work stacked on it would hide them under the later tickets, so the queue stops there and leaves the decision to you. The last
lines say which ticket and the exact command that goes on; `--continue-on-partial` is that decision: the next ticket starts from the last complete branch
(or the commit the queue began at, `--from`) instead, and the partial branch stays a branch of its own. A ticket that delivers nothing stops the queue the same way. One
ticket runs at a time; nothing is merged into your branches and nothing is pushed: the result is a chain of local branches.

`--max-spend USD` is a ceiling on what the queue spends in all (default: every ticket's budget, `--budget` or `change_budget_usd`, in full). It is stated before
anything starts, and a ticket is started only when its whole budget still fits in what is left, so the ceiling is never passed; when it does not fit, the
queue stops and prints the command with the ceiling that lets that ticket start. A ticket whose file changed after its run began is refused (a hash is kept);
`--rerun-changed` runs it and the tickets after it again, each as a run of its own (`<queue>-<NN>r1`), and what the set-aside runs cost still counts. A
ticket that has not begun takes its file as it is when the queue goes on, and a file added later runs after the ones that began. `--slug`, `--no-deliver`,
`--pause-after` and `--pause-if-changes` do not fit a queue and are refused; an empty or missing DIR is a usage error.

The record is `<builds_dir>/queues/<queue>/queue.json` (what the queue reads again: it goes on at the ticket in hand) and `SUMMARY.md` (what you read: each ticket with its
state, outcome, branch, cost and the path of its `.factory/CHANGE-REVIEW.md`, then the git commands to look at, merge or drop the chain). `factory status
<queue>` (the queue's name, printed first, or the tickets' directory) shows each ticket as `done complete`, `stopped partial`, `running` or `waiting`, with its
branch. The exit status is 0 when every ticket was delivered complete, 2 when the queue stopped or left a ticket out for you to decide, and 1 when a ticket's
run failed or was refused.

### Continuing a delivered change: `--revise` and `--refresh`

`factory change --revise RUN_OR_BRANCH "<feedback>" [PATH]` is for what you want changed after you read the delivered branch ("rename the flag", "this misses the empty
file"). `RUN_OR_BRANCH` is the slug of the finished run or the branch it delivered (`factory/x`, or the `-partial` one); the feedback is text or `@path/to/file.md`.
It is an ordinary change run whose request is the feedback and whose base is the **tip of that branch**, so the run's commits are added to the same branch: the
delivery is a fast-forward (the factory's one write is that ref), no delivered commit is rewritten, and your own branch is never touched. The budget, the gates, the
review and the outcome rules are those of any change run (`--budget`, `--profile`, `--test-cmd`, `--no-deliver` and `factory deliver <slug>` work as they do there; `--from` and
`--queue` do not fit and are refused). The run is named `<first run>-rev<N>`; revising the branch again finds the last revision by the branch name.

What carries over: the earlier change's criteria are put after the project's own PRD in `.factory/base/docs/PRD.md` (the PRD writer is told the earlier request), so the
new criteria are numbered after them and `Changes:` names the ones the feedback makes false; every hidden check of the earlier run (also one that failed at its ship) runs again as
regression, except those whose criterion `Changes:` names, which are retired through the plan review as in any change; the fidelity units are the feedback's statements.
The write-up (`.factory/CHANGE-REVIEW.md`, and `docs/changes/<slug>/CHANGE.md` for a project the factory built) says it is revision N of the change, with the earlier request
and the feedback. A revision that ends **partial** is not added to the branch: it goes to its own `<branch>-rev<N>-partial` branch and the delivered one stays as it was.

Refused, with a sentence and nothing spent: a run that has not finished or delivered nothing; a branch that no longer exists; a branch that is not at the commit the
factory delivered (you or someone committed on it: `--accept-tip` builds on the branch as it is and keeps those commits; a branch that no longer contains the delivered
commit, rewritten, is refused whatever the flag); a feedback that is empty; a PATH that is not the repository the change was made on. The chain's record is
`state["change"]["revises"]` in the run's state. A revision needs the earlier run's workspace and hidden-check store on this machine (they are read, never written).

`factory change --refresh RUN_OR_BRANCH [PATH]` is for a base that moved after delivery. The base (the project's HEAD, or `--from REV`, which must be on a branch) is **merged**
into the delivered tip in the run's own clone: a merge commit whose first parent is the tip, so nothing delivered is rewritten and nothing is forced. The tests, gates and hidden
checks of the earlier change then run on that merged tree, and the run is delivered to the same branch as a fast-forward. A conflict is not resolved by code: the merge commit keeps the
conflict markers (as `git commit` in a conflicted merge would), the project's tests are red there, and the run is a red-baseline run whose request carries the conflicted files and
each side's log, so the implement session resolves them and the normal review follows. The same happens when a clean merge turns the tests or a check red. A merge that is clean
and green needs no edit and the merge commit itself is delivered once the final gate and the checks pass on it. The first criterion of a refresh is the gate's (the merged tree's
tests pass, `US-<n>.1`); the outcome is `complete` only when everything passes on the merged tree and no conflict marker is left in a file the merge conflicted in. A branch that already
The PRD writer is told that criterion in its words on every writing, a revision included, and the plan review is told it is not a plan problem. The brief-to-spec check of the request is not run for a refresh (the request is the factory's own text; `--revise` keeps it). contains the base is refused ("nothing to bring in"). Where this stops: the merge-commit history keeps the conflicted commit before the fix (as any merge with conflicts committed does),
and only one base is brought in per run.

The bench codes of the change reasons are `undiscriminated`, `clean_scenarios`, `no_regression_suite`, `clean_red` and `clean_unsound`.

### A refused delivery, and `factory deliver`

A delivery is refused, and the run is not failed and its outcome stands, when: the ref is not under `refs/heads/factory/` or `refs/factory/`; the path is
not the top level of a git repository (a bare repository is accepted) or the repository does not use sha1 names; the ref exists and is neither the
commit being delivered (then delivery is simply ok) nor the commit delivered before; the delivery would not be a fast-forward of that; or the ref is
checked out in the work tree or a linked worktree. The refusal and its one-line reason are recorded: `factory status <slug>` prints `delivery:  REFUSED`
with the reason, a `retry:` line and the `by hand:` command, which does the same fetch yourself.

`factory deliver <slug> [--as REF]` delivers the clean branch of a finished change run: after `--no-deliver`, or after a refusal. `--as` names the
branch to make, under `factory/` (`factory/leap-day-2`; the default is the one the run chose). Nothing is delivered for a run that did not end, a clean
tree that was not verified, or a ref outside the factory's names. It exits 0 when the change is delivered and 1 otherwise, and a refusal is recorded
too. When the change is to a project the factory built and its outcome is complete, delivering it writes the store for the next change (below).

### A kill and a resume

`factory resume <slug>` goes on from where the run stopped, and the limits are read from `config.toml` again. The intake and the survey each survive a
kill between their commit and their checkpoint. Ship can be run again: the gate and the scenarios are judged again, the clean branch is rebuilt to the
same commits, and a ref already at the delivered commit is ok. The commit a delivery means to make is written to the state before the fetch; a resume
passes it as the commit the ref may already be at, so a kill after the fetch is resumed without the delivery refusing itself. A resume delivers under the
name the run began with (`factory/<slug>` or `-partial`), even when its outcome would now choose the other, and the report says so. `resume --retry`
continues a failed run once its cause is fixed.

### Changes to a project the factory built

A project the factory built is recognised by its `.factory/contract.json` and `docs/PRD.md` (kind `A` when its finished run is on this machine, `A-lite`
when only the files are). It differs in four ways.

- The survey of an `A` project is its own PRD, with no session, when its contract is green.
- Criterion ids number on from its PRD (story after the last), and `Changes:` names ids of that PRD.
- The regression suite is its old run's hidden store (kind `A` only): scenarios of the criteria `Changes:` names are retired, and the rest run on the
  project as it was and, at ship, on the delivered tree.
- The clean branch ends with one record commit: `docs/changes/<slug>/PRD.md` (the change PRD) and `docs/changes/<slug>/CHANGE.md` (the request, the
  kind, what it alters, the criteria, the ids of the hidden checks and the files of the change). Nothing in it depends on time or cost, so the commit
  is the same every time ship runs. The run's own measures stay in `docs/FACTORY-REPORT.md` on the work branch. The project's own `docs/PRD.md` is as it was.

**The store for the next change.** When such a change is delivered and its outcome is complete, the scenarios that passed at ship (the old store's kept
ones plus this run's own) become the store the next change reads. The old store is moved aside to `<name>.before-<slug>` in the same directory, never
deleted. A partial change writes nothing, because its passing scenarios may describe behaviour you will not merge. With `--no-deliver` or a refused
delivery nothing is written until `factory deliver` succeeds for a complete run.

### What a change costs

A change is a smaller run than a build, and its cap is `change_budget_usd` unless `--budget` says otherwise. In this project's own trial runs, small
changes on small projects have cost cents to tens of cents on the `cheap` profile. That is what was seen, not a promise. This repository documents no measured
cost for other changes, and the cap is what bounds the spend.

## Unattended: the watch queue

`factory watch DIR` runs every `.md` or `.txt` file of a directory, in name order, one at a time, and then waits for more (`--once`: ends). A file is the idea of a new
project, or, when it begins with these lines, work on a project you have:

```markdown
---
kind: bug                # new, feature or bug
repo: ~/code/shop        # the project; `--repo PATH` names it for every spec that does not
budget: 4                # dollars; optional, as are base, test_cmd, red_baseline, issue (a number or a URL),
                         # ai_rules_read (true: you read the project's rules about AI) and stack (new projects)
---
The total is wrong when a cart has two coupons: ...
```

Each spec of a project starts from that project's own branch, not from the spec before it, and ends in a branch of its own (`--open-pr`: and a draft pull request). For tickets that
build on each other use `factory change --queue`.

What happens while nobody looks:

- **The outcome is kept** in `DIR/.watch-state.json`: `ok`, `partial`, `failed` or `blocked`, the reason, the branch and the cost. A spec is judged once. A change that was not delivered as a branch is `partial`. `--retry-failed` takes a failed
  one up where its run stopped, at most `--max-attempts` times (3); a partial one, or a bug that could not be reproduced, is yours to decide. A run that used up its budget
  is not taken up by it: `factory resume SLUG --retry --budget N` gives it more. `--rerun-changed` runs a file again
  when its text has changed; a spec that was refused before anything was spent runs again after an edit without that flag.
- **A crash or a reboot** loses nothing: started again, the queue finishes the run that was cut off. Until then all that run may cost counts for the ceiling. A spec
  during which the queue itself was killed five times is set aside as `blocked` (`--retry-failed` takes it up again); Ctrl-C and SIGTERM do not count.
- **An unexpected error** in a run is recorded with what it had spent: an error of the operating system (a full disk) is a fault of the machine, anything else a failure
  of the spec. When the queue's own record cannot be written, the queue stops and leaves the record as it was.
- **A fault of the machine is not a failure of the spec**: a login that has expired, a sandbox that does not start, a configuration that is refused, a remote that is down,
  a clone that fails on a full disk, commits of yours that `--open-pr` needs pushed, also when only the pull request is left to open. The spec stays, and the queue waits a
  minute, then two, up to half an hour, and goes on. With `--once` each spec is tried at most once: the pass goes on to the next spec, ends after such a fault on two specs
  in a row (a change that only lacks its pull request does not count), and exits with status 75 if any spec had one, also beside a failed spec. A supervising queue sets a spec that
  has such a fault five times, with another spec run between each two, aside as `blocked` (`--retry-failed` takes it up again); an outage of the whole machine sets
  nothing aside, and a single pass sets nothing aside for faults.
- **`--max-spend USD`** is a ceiling on everything the record says was spent: a spec starts only when its whole budget still fits (exit status 4 when one does not).
- No gate pauses a run. `notify_cmd` and `notify_webhook` work as for any run, and the webhook is also told of a spec that never became one.

The exit status of `--once` is 75 when a spec had a fault of the machine; else 0 when all are complete, 2 when one is partial, 1 when one failed or is blocked; and 130
when it was interrupted.

## Gates

A gate is a named place in the graph where a run may stop for the operator. There are two, `after_plan_review` and
`before_ship` (below). The first:
after the plan reviewer has approved the PRD (or the revisions ran out) and before the scaffold, the issues and the hidden
scenarios, which are written from that PRD. A wrong specification is the one failure the scenarios cannot catch.

    [gates]
    after_plan_review = "auto"      # "auto" (default), "pause", "pause_if_changes" (a change run only) or "shadow"

`factory new --pause-after plan_review` sets `pause` for one run (it is kept in the run state as `gates`; the run's own
setting wins over `config.toml`). A paused run writes `paused` (`gate`, `next`, `at`) into `state.json`, checkpoints,
releases its lock and exits 3; the run log and `events.jsonl` (`gate_pause`) say so. `factory status <slug>` then says what is
waiting, the files to read (`docs/PRD.md`, `docs/decisions.md`, `docs/research.md`) and the command to continue. It prints
nothing from the holdout store (the writer has not run yet). `factory resume` of a paused run does not continue it: it says
the run is waiting and exits 3. `factory approve <slug>` takes the run lock, reads the pause again from the run state and
continues at the node after the gate (plan review is not repeated); it is recorded as an `approve` intervention (in
`interventions` and as an `intervention` event, so `factory stats` counts it). Approving a run that is not paused does nothing
(exit 1); approving while a run is active is refused by the lock, like a second `resume`.

At the plan gate the operator may also change the plan. Both decisions below are made in the one place a pause ends
(`cli.leave_gate`, under the run lock, after the run state is read again), so each is taken once.

- **Edit, then `factory approve <slug>`.** Edit `docs/PRD.md` in the workspace. On approve the workspace is compared with
  HEAD. If exactly `docs/PRD.md` differs, it must be a regular file (not a link), not deleted, not empty, not over the size
  limit, still carry an acceptance-criterion id (`US-<story>.<n>`, read by the criterion reader the issues are written from)
  when the committed PRD had one, and pass the tree check (G2); the orchestrator then commits it with the subject
  `docs(factory): operator edit of the PRD at the plan gate` and a `commit` event with `by = operator`, which no commit of
  the orchestrator's own has. Any other difference (a changed, added or deleted file, tracked or untracked, ignored files
  too, a name the tree check would refuse) refuses the approve with `refused: ...` naming up to five paths; the run stays
  paused and nothing in the workspace or the index has been touched, so undo it and approve again. The PRD's content is the
  operator's and is not judged; only the check around it is. After an edit the plan review runs once more, on the committed
  edit. It is not a revision: `plan_revisions` and `max_plan_revisions` are not touched. If it passes, the run goes on
  without a second pause. If it asks for changes, nothing routes to the PRD author: its problems (at most 10 lines of 300
  characters) are kept as `plan_edit_problems` and shown by `factory status`, and the run pauses at the gate again for you
  to edit again (another single review, started by you), approve as it stands (no new review) or reject. There is no
  automatic loop, and every review spends from the run's total budget cap (G6).
- **`factory reject <slug> --feedback "..."`.** Needs a workspace identical to HEAD (otherwise refused, naming the paths; to
  keep an edit of the PRD, approve it instead). Sends the run back to the `prd` node with the text in its prompt, inside a
  code fence its own backticks cannot close; control characters are dropped and the text is at most 2000 characters and
  not empty. The PRD is reviewed again as usual and the run pauses again at the gate. A reject is not a revision either:
  each one is the operator's act. The record keeps one line of the text (`feedback`, 100 characters) and its length.
  Both `approve` and `reject` are `intervention`s in `state.json` and `events.jsonl`; an approve after an edit also records
  `edited` and the number of `criteria`.

### The ship gate

    [gates]
    before_ship = "auto"            # "auto" (default), "pause", "pause_if_partial" or "shadow"

`before_ship` sits between the last review and the ship session. `pause` always stops there; `pause_if_partial` stops only
when the build would be partial and lets a complete build straight through. Whether it would stop, and why, is worked out
before the ship session by `gates.evaluate` (a pure step: it changes nothing and writes no event), from
`nodes.reasons_before_ship`, which calls the same `partial_reasons` as `ship`, on the issues as HEAD has them and the hidden
scenarios' figures from the last review. So the reasons shown at the pause are the list the factory report later prints (a
test checks they agree; the ship session's own re-run of the scenarios is the only thing that could change it). They hold
ids, titles and counts only, as the report does: `factory status` prints them and nothing else from the holdout store (G4). The
pause record keeps them (`paused.reasons`) and the `gate_pause` event carries them. A gate that cannot work them out pauses
with that as its reason rather than letting the build through.

At the pause the operator chooses, again through `cli.leave_gate` (under the run lock, after the state is read again):

- `factory approve <slug>` ships the build as it is. The ship session works out the outcome afresh, so approving a partial
  build ships it as partial exactly as without the gate (tag with `-partial`, exit 2, the reasons in the report): approval never
  turns partial into complete.
- `factory another-round <slug>` is an operator-granted exception to `max_review_rounds`: it allows exactly one review round
  beyond the rounds already done (`review_extra_rounds`, recorded as an `another_round` intervention and event with the rounds
  done and the new limit), runs the review again, and after it evaluates the gate again, so a build that is still partial
  pauses again and each further choice grants one more round. It spends from the total budget cap like every round (G6: out
  of budget, the run fails as it always does). The `review_rounds` bound is hit again only if a round ends at the new limit
  with a serious finding; a clean extra round makes the build complete.
- `factory stop <slug>` ends the run: no release tag, nothing committed, exit 4. The state is `STOPPED` (with `stopped`: gate,
  time and the reasons), the final event is `verdict` with `result = stopped`, and `factory stats` shows the outcome `stopped`.
  `factory status` says it was stopped by you, lists the reasons and that nothing is to retry; `factory resume` prints the same
  and exits 4 without running anything (`--retry` does not apply: it is not a failure); `approve`, `another-round` and `stop`
  find nothing waiting. To try again, start a new run.

`approve` and `another-round` need a workspace identical to HEAD (nothing is committed at this gate; otherwise refused, naming the
paths); `stop` does not. `reject` is the plan gate's, and `another-round` and `stop` are refused at it. There is no `--pause-after` flag
for the ship gate: set it in `config.toml`. `factory bench` forces both gates to `auto` for every trial, and a variant may not
set `gates`. A state or a configuration from before the ship gate runs as it did. This touches G4 (above), G6 (the extra
round is one round per choice and inside the budget cap; stop ends the run early and spends nothing) and G2 (nothing is committed
at the gate); an approve cannot soften the verdict.

### Notifications

    [gates]
    notify_cmd = ["notify-send", "factory"]   # optional; absent means nobody is told

`notify_cmd` is an argument list the orchestrator runs on the host when a run pauses at a gate (`paused`), ships complete
(`shipped`), ships partial (`partial`) or fails (`failed`). It is run directly, never through a shell, by the orchestrator
itself, so outside every sandbox, with no input, its output thrown away and a 10-second timeout (a hang is killed with its
process group). It gets the environment `factory` has plus two variables, `FACTORY_SLUG` and `FACTORY_EVENT`, and nothing
else: no argument is added and no text a session wrote (no PRD, finding, reason or error) reaches it. Both values are
checked first, the event against the four names above and the slug against `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`; a value that
fails the check is not passed and nothing runs. A run the operator stops with `factory stop` does not notify: they did it. A
string instead of a list, an empty list, an empty or non-string argument, or more than 32 arguments is refused when the
configuration is loaded; `config.toml` ships without the key. The setting is the operator's alone: it is read from
`config.toml` only (not from the run state and not from `--pause-after`).

Whatever it does, the run does not notice: a missing binary, a non-zero exit, a hang or any exception leaves the outcome, the
exit code and the state as they were and writes only a `notify` event (`ok = false`, `reason` one of `not found`, `exit N`,
`timeout`, or the exception's type name) and one `warning:` line in the run log. A `factory bench` trial never notifies (the
bench replaces `[gates]` for every trial, so a sweep does not page you per trial) and a variant may not set `gates`. This touches
G4 and G5 (nothing from a scenario or a session reaches a command outside the sandbox; it never runs inside one) and G6 (it
costs no budget and cannot change a verdict). A configuration from before this has no `notify_cmd` and runs as it did.

### Shadow mode

Any gate accepts `shadow`: `after_plan_review = "shadow"` or `before_ship = "shadow"` (config only, not `--pause-after`). A
shadow gate is evaluated where the real one would be (`gates.shadow`, the same pure evaluation: it changes no state) and the
runner writes one `gate_shadow` event, `{gate, would_pause, n_reasons, reasons}`, then goes on. It is exactly as silent as
`auto` for the run: no pause, no `paused` record, no intervention, no change of exit code or routing; the event is the only
difference. Shadow `before_ship` answers as `pause_if_partial` would (it would pause when the build would be partial), and
shadow `after_plan_review` as `pause` (always would). The reasons are the ones the ship report prints: ids, counts, the titles of serious findings left unfixed, and the quoted sentences of the idea that a claim or a fidelity unit is about (G4:
nothing of a scenario's command is in the event). A gate that cannot be worked out is recorded as would-pause and never stops
the run. `factory stats` ends its table with one line per gate that ran in shadow, `shadow gate before_ship: N would have
paused, M would not`, summed over the runs listed (the CSV is unchanged). A bench trial may not stop, so it may not shadow
either: the bench forces every gate to `auto` (so it writes no `gate_shadow` event) and a variant may not set `gates`. A
configuration or state from before shadow has no such value and behaves as before.

Only the operator causes or clears a pause. The setting is `config.toml` or the `new` command line; the record is in the run
state, which with the sandbox on lives under `[sandbox] state_dir` where no sandboxed process can read or write it (G5, tested
with real bwrap); and the only code that reads either is the graph runner (enters) and `approve` (leaves). A file in the
workspace, a session's result, an issue or the PRD cannot cause or clear it, and a malformed value in the state is no pause.
With `[sandbox] mode = "off"` the state is in `.factory/` of the workspace, as for everything else (G5 does not apply). A
`factory bench` trial never stops: the bench forces every gate to `auto` for each trial, and a variant may not set `gates`.
A `state.json` from before gates has no `paused` and resumes as it always did. This touches G4 (nothing of a scenario is
printed; the writer runs only after approval) and G6 (a paused run holds no lock and spends nothing). Operator edits touch G2
(an edited PRD is committed only after the tree check and never with anything else), G4 (the review after an edit sees the
plain export of the new HEAD, as every review does) and G6 (the extra review is one per operator edit; the feedback is bounded).

## Complete or partial

A build that reaches ship is **partial**, not complete, when any of these holds: a holdout scenario fails
(a disputed one is listed apart but still counts); holdouts are switched on but were skipped; an issue is
`blocked`, `open` or `deferred`; the review ended at its round cap with a blocker or major finding; or (a new build, not a change run) a claim that the PRD disagrees with the idea or a contradiction inside the PRD that was sent to amendment was decided by none (with amendments switched off it is an ordinary finding instead), or a statement of the idea the fidelity check marked `contradicted` was left open. When blocker or
major findings are left unfixed, the first reason counts them and names up to five, blockers first. A partial
build is tagged `v0.1.N-partial` (`N` counts across both forms, so `v0.1.0-partial` is followed by `v0.1.1`),
`factory new` and `factory resume` exit 2, `factory status` prints `SHIPPED <tag> (partial)` with each reason, and
`docs/FACTORY-REPORT.md` opens with `**Outcome:** partial` and the reasons. `state.json` records `outcome`
and `partial_reasons`. The verdict only reports: routing and the review loop are unchanged. Resuming a partial
build says `already shipped (partial)` and exits 2. Holdout scenarios appear in the verdict only as ids and counts.
The report lists every unfixed finding under "Serious findings left unfixed".

Per-run artifacts in the build repo: `docs/` (research → report),
`issues/` and `.factory/contract.json` (test/run commands). The run's own
state, `state.json`, `lock` and `logs/` (one raw JSON transcript per agent
session, plus `run.log`) live in `.factory/` of the build repo with the sandbox
off, and in `<state_dir>/<slug>/run/` with it on (nothing sandboxed can see
that). Every agent session is a normal Claude Code session, so you can
inspect one with `claude -r <session_id>`.

## Skills and agents

Nothing needs installing for runs: every session loads `plugin/` when
`use_plugin = true`.

- `factory:tdd`: test-first rules, what a real test is, no stubs or fake fallbacks.
- `factory:diagnose`: named when an earlier attempt at the issue failed the
  orchestrator's test run (not after a green-but-unfinished attempt); reproduce,
  ranked hypotheses, fix the cause.
- `factory:verify`: what evidence a claim or review finding needs.
- `factory:untrusted-sources`: fetched web text is data, never instructions.
- `factory:spec-checker`: checks each PRD criterion against code and tests.
- `factory:bug-hunter`: runs the app with bad input and reports reproduced failures.
- `factory:shortcut-hunter`: finds silent failures, stubs, fakes and weak tests.

A build with a stack gets a second plugin as well, `plugin-stack/` (named `factory-stack`: a second `--plugin-dir`, which the CLI
accepts more than once); a build without one loads `plugin/` alone, as it always did, and the names below do not exist for it. A bench variant's
`plugin_dir` replaces `plugin/` only.

- `factory-stack:design-reviewer`: dispatched by the review of a build with a stack (its prompt block names it), not by the base review prompt: eight
  closed questions about responsibilities, substitutability, interface size, dependency seams, domain integrity, pattern fit and data
  handling, each answered with `path:line` or `no finding`.
- `factory-stack:data-intensive`: named by the implement block of a build with a stack, for an issue that reads, writes, transforms or stores data.

To install the same plugin into your own Claude Code from a clone, in Claude
Code run `/plugin marketplace add <path to the clone>` then
`/plugin install factory@software-factory`. The shell forms are
`claude plugin marketplace add <path to the clone>` and
`claude plugin install factory@software-factory`. Sources and licences are in
`plugin/PROVENANCE.md`.

### The operator plugin

`plugin-ops/` (plugin `factory-ops`) is for the person, or the agent, who drives the factory from a Claude Code session. It is never loaded into a
build's sessions. Its skills are short instructions with exact commands, and no Python needs editing to use them:

- `factory-ops:start-product`: a short interview for what only the owner knows, the stack, the profile and the cost cap said before the start, then `factory new`.
- `factory-ops:change-repo`: a ticket turned into the request of `factory change`, the checks on the repository, and how to inspect, merge or discard the delivered branch.
- `factory-ops:read-run`: `factory status`, the report, the event log, `complete` and `partial` and their reasons.
- `factory-ops:ticket-queue`: several tickets for one repository run in order with `factory change --queue`, the ceiling said first, each stop handled with the command the factory prints.
- `factory-ops:resume-and-gates`: `resume`, `resume --retry`, `approve`, `reject`, `another-round` and `stop`, and budgets.
- `factory-ops:measure`: `factory bench` with a spend ceiling, and reading its report.

`.claude-plugin/marketplace.json` lists the three plugins of this repository (`factory`, `factory-stack`, `factory-ops`), each with a `source`
directory. Add the marketplace from a clone and install `factory-ops` as the paragraph above does for `factory`
(`/plugin marketplace add <path to the clone>`, then `/plugin install factory-ops@software-factory`); Claude Code's own documentation has the rest.
Every skill says that real builds cost money and names the cap, that the factory pushes nothing, and that the hidden-check store and the
bench scenarios are never to be read. A test (`PluginOpsFiles`) parses every `factory` command in a fenced block of these skills with the real
argument parser, so a skill cannot name a command or a flag the CLI lacks.
