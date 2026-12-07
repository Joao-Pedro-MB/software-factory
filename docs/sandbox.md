# Sandbox

What the OS sandbox contains, and the guarantees the factory claims.

With `[sandbox] mode = "bwrap"` (the default in `config.toml`) every process that
runs an agent or a build's code runs inside `bwrap` (bubblewrap): each
`claude -p` session, the contract's setup and test commands, and each holdout scenario.
The toolchain probes at intake (`python3 --version` and the like) run on the host, from `/`, and execute no project code.
A deny-list over the real home cannot be made complete, so each build gets a
**private home**: a directory under `state_dir` is bound over your real `$HOME`,
and nothing else in `~` is visible. The rest of the filesystem is read-only, with
these exceptions:

- the build workspace is writable, but its `.git` is read-only (an agent cannot
  plant `core.fsmonitor` or hooks that the orchestrator's git would run);
- `home_readable` lists real paths under `~` that are re-exposed read-only
  (toolchains, the `claude` binary, `~/.gitconfig`), plus the factory's own
  `plugin/` and `mcp/`; a toolchain living elsewhere in `~` must be added there;
- `extra_writable` lists further writable paths (none by default);
- `/tmp` and `/run` are fresh tmpfs, so `/run/docker.sock` and the user session
  sockets do not exist (only `/run/systemd/resolve` is shown, for DNS, when the
  process has network);
- `deny_read` masks extra paths outside `~`; the holdout directory is always
  masked, even when `use_holdouts` is off.

The environment is scrubbed of variables that look like credentials (`*TOKEN*`,
`*SECRET*`, `*PASSWORD*`, `*CREDENTIAL*`, `*_KEY`, `AWS_*`), `SSH_AUTH_SOCK` and
`DBUS_SESSION_BUS_ADDRESS`; `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` and
`CLAUDE_CODE_OAUTH_TOKEN` are kept for sessions only.

Every sandboxed process also gets its own **IPC, UTS and cgroup namespaces** (SysV shared
memory and message queues, the hostname) and a **fresh, empty session keyring**
(`keyctl(KEYCTL_JOIN_SESSION_KEYRING, NULL)` in the child before bwrap starts; `--unshare-ipc` alone leaves the
keyring open). Without them, the app a scenario runs could leave the scenario's `cmd`, `stdin` and fixture files in
shared memory or the inherited keyring for a later process to read. The syscall number is known for x86_64 and
aarch64; on any other machine type, or where `keyctl` is refused (some container seccomp profiles), the sandbox is
reported unavailable and the run fails closed.

The policies:

- **Session**: network on (it must reach the API). Before each session the
  orchestrator makes a fresh directory of its own next to the private home
  (`<state_dir>/<slug>/claude-cfg-*`), holding a copy of only the
  `claudeAiOauth` login (nothing, if a token is in the environment) and an empty
  `claude.json`, and binds them over `~/.claude` and `~/.claude.json` inside the
  sandbox. After the session the directory is removed by its own path, so tests,
  scenarios and later sessions never see the login or any transcript, and the
  orchestrator never opens a path inside the agent-writable home to do it (a
  session that replaced `~/.claude` by a symlink to your real one cannot make the
  cleanup follow it). Only the mount points in the private home are checked: a
  link or file where `~/.claude` belongs is unlinked as itself.
- **Command** (tests, scenarios): `command_network = false` by default, and an
  **empty home**: nothing a session or an earlier test run left in a home (shell
  rc files, git config, a Python user site, shims) reaches a test run. Toolchains
  still come from `home_readable`. `PATH` entries under `~` are dropped unless
  they are inside a `home_readable` path, and every sandboxed process gets
  `PYTHONNOUSERSITE=1` and no global or system git config. They run with
  `PYTHONDONTWRITEBYTECODE=1` and `PYTHONPYCACHEPREFIX` on the sandbox's private `/tmp` (a temporary directory
  deleted afterwards when the sandbox is off), so no bytecode is written next to the sources or read from there.
  Python start-up is slower for it: the standard library is compiled on every run. Scenarios run through a
  throwaway overlay of the export: whatever they write there is gone afterwards; only `$HOLDOUT_TMP` persists.
- **Setup** (`setup_cmd`): the command policy with the network on and a home of its own that is empty at the start of
  each run and deleted at its end (see `setup_cmd`), the workspace masked, the workspace's `.git` read-only; it runs in the
  export itself, not in an overlay.
- **Git** (the orchestrator's own git calls): the command policy with a writable `.git` (`.git/hooks` and
  `.git/config` read-only), no network and an empty home; see below.

The holdout, plan_review and review sessions run with `--no-session-persistence` (also with
the sandbox off) and, sandboxed, in a home of their own that is deleted
afterwards, so no later session can read their transcript and nothing planted in
a home (a git config, a shell rc file) can blind the reviewer. Sandboxed, the
holdout session runs in a throwaway overlay of an export of `HEAD` with only that
export's `.factory/holdout/` written for real, so it cannot leave anything but its
scenario file; the export is deleted once the file is read (best effort: its marker is removed first, so a
failed deletion never leaves an export that is reused).

For unattended use set `CLAUDE_CODE_OAUTH_TOKEN` (from `claude setup-token`):
a login refreshed inside a session lives in that session's home and is
discarded with it, while a token in the environment never needs refreshing.
Nothing a session writes goes back to your real `~/.claude`, so the stored login is never
used when it is about to expire: without a token in the environment, a session is not started
(and `new`/`resume` refuse to begin) when `claudeAiOauth.expiresAt` in `~/.claude/.credentials.json` is
within the session's timeout plus 300 s. The refusal costs nothing, launches nothing, and names the
minutes left (or since it expired): run `claude` once outside the factory to refresh the login, or set
`CLAUDE_CODE_OAUTH_TOKEN`, then `factory resume <slug> --retry`. Mid-run it stops the run at once (`FAILED` at that node).
No node retry is spent, and `implement` makes the same check before it counts an implement run or an issue attempt, so
any number of refusals and resumes leaves both counters as they were. `review` makes the check first, before the gate and the
holdout scenarios run, so a refusal there runs nothing. The only thing a refusal uses is one step of the step limit. Content in that file that cannot be read as a login (too large, nested so deeply that the `claudeAiOauth` value cannot be written to a session's copy, an absurd number) is
treated like an unreadable file. A missing or unreadable credentials file, or one without `expiresAt`, is not checked.

A session's output travels over a socket, not a pipe: a process the session starts cannot reopen it through
`/proc/<pid>/fd/1` to read or replace the result (it gets `ENXIO`), and with `kernel.yama.ptrace_scope` of 1 or more it
cannot attach to the session process either (`sandbox-check` fails, and a run warns, when the setting is 0 or absent).
As a last line a result is believed only when the wrapped process exited 0, stdout is exactly one JSON document and its
`total_cost_usd` is a finite number above zero. Anything else (a kill, a timeout, output that is not JSON) fails the
session as untrusted. A cost the session reported is charged only when it ended by itself with exit status 0 or
1 (claude's own success and error exits); after a signal (a negative status, or 128 and more through the sandbox
wrapper) or any other status the document may have been written by a tool process that then killed the session,
so the session's whole budget cap is charged, since that is the most it could have spent; every cost is clamped
to `[0, budget]` before it is added to the run's total, so the total budget is enforced however a session ends,
except in the residual case under "Limits this does not close" (a session process that hands its own output to a
child): that child can write a forged small cost and then make the session exit with status 1, which is believed;
the spend is then still bounded by the number of steps times the node budget, not by the total budget. A
holdout writer that never started or ended untrustworthy fails the run (after the usual retries); only a writer that
ran and whose own output was invalid is skipped (`holdout_skipped`).

## Exports and guarantees

The workspace is only a place where writer sessions edit; judgements are made of git objects and of fresh exports of
them: tests, scenarios and judging sessions never read the working directory, they read exports of git trees, and
every commit is of a tree that was checked as data.

| Runs | Where | Trust |
|---|---|---|
| Writer sessions: research, decide, prd, scaffold, issues, implement, ship | the workspace `ws` | untrusted; may leave anything in `ws` |
| Judging sessions: plan_review, holdout writer, review | overlay of the plain export of `HEAD` (no `setup_cmd` run in it); the review of a build with a stack: the export as the setup left it, the one the scenarios run in | must not be influenced by anything untracked (the setup's outputs are what the committed lock makes them) |
| Orchestrator commands: `setup_cmd`, `test_cmd`, scenario commands | the export (setup) / overlays of it (tests, scenarios) | run untrusted code, sandboxed |

After a code-producing node (scaffold, implement, ship) the orchestrator does this:

1. It makes the workspace stageable (hygiene, best effort, for availability only): FIFOs, sockets and devices are
   removed, directories are opened up to their owner, regular files are made owner-readable and writable,
   `user.overlay.*`/`trusted.overlay.*` extended attributes are stripped, nested repositories are deleted (their config
   could run code), and entries nested deeper than 64 levels or whose path below the workspace is longer than
   1,024 bytes are deleted, as are regular files over 100 MB that `git add -A` would hash (untracked and not ignored,
   or tracked and changed). Then `git add -A` and `git write-tree` give the tree id. When staging fails for any reason (git refuses a name, a
   timeout), the gate is red with the reason `staging failed: <git's message>` and the attempt counts; `research`,
   `decide`, `prd`, `issues` and `review` reset the working tree to `HEAD` and fail retryably, and `scaffold` does the same
   after its red gate.
2. It checks that tree as data (`treecheck.problems`: no file system, no subprocess; names, modes, sizes and link
   texts only). A tree is refused for: a protected name at any depth (`.claude/`, `CLAUDE.md`, `CLAUDE.local.md`,
   `AGENTS.md`, `.mcp.json`; names are compared case-insensitively, NFKC-normalised, with format characters such as a zero-width
   space ignored: `claude.md` and `.Claude/` count); a `__pycache__` directory or a name ending `.pyc` or `.pyo`; a
   gitlink (a submodule or nested repository); a file over 100 MB; a path over 1,024 bytes or 64 levels;
   `.factory/contract.json` that is not a regular, non-executable file; a top-level `docs`, `issues` or `.factory` that is
   not a directory (the three paths the orchestrator itself writes into after an agent has run); a link whose text is absolute or longer than
   4,096 bytes, or whose resolution (component by component against the tree's own entries, following other links in
   it, at most 40) leaves the tree. A link to a path the tree does not hold, that stays inside, is allowed. A refused
   tree is a red gate with the reason `not committable: ...` (at most 10 reasons, one line each): nothing more is deleted,
   the agent is told, the attempt counts.
3. It reads the contract from that tree (`git cat-file`), and, once scaffold has gone green and pinned one, compares
   its SHA-256 with the pinned one.
4. It prepares the export of that tree (below), which includes running the contract's `setup_cmd` in it when there is one.
5. It runs `test_cmd` in a throwaway view of the export, with the command policy.
6. When the gate is green, the commit (`nodes.commit`) stages the workspace again, checks that tree again, and refuses
   unless the only paths that differ from the gated tree are ones the orchestrator itself wrote (the status it has just
   set in `issues/`, which it makes exactly HEAD's again before the gate); it also refuses when the tree it is about to commit is not the one it checked. Every other
   commit a node makes (planning documents, review documents, issues) is checked the same way, gated or not; a refusal
   empties the index, and an attempt no gate has seen is discarded.

**The guarantees** (the only ones this document claims, and the only ones a review grades):

- **G1 Containment.** The `sandbox-check` probes hold (how many there are depends on the configuration).
- **G2 Commits.** Every commit the orchestrator makes has a tree for which `treecheck.problems` is empty.
- **G3 Gate.** A gate result is the outcome of the pinned contract's `test_cmd` run offline in a fresh overlay of an
  export of exactly one tree, after that contract's `setup_cmd`; a commit recorded as green differs from that tree only
  in paths the orchestrator itself wrote.
- **G4 Judges.** Judging sessions see only the plain export of `HEAD` (plus read-only `.git`), except the review of a build with a stack, which sees the
  export as `setup_cmd` left it (it has to run the program and the stage commands: see "The review and ship sessions of a build with a stack"); hidden scenarios see an
  export of `HEAD` as `setup_cmd` left it (plus read-only `.git`). Neither sees the workspace.
- **G5 State.** Run state, the holdout store and a session's result cannot be forged from inside a sandbox (with the
  documented residuals).
- **G6 Budget.** The total budget is enforced however a session ends, with the documented residual.

These hold with `[sandbox] mode = "bwrap"`. "Offline" in G3 is `command_network = false`, the default. With
`mode = "off"` nothing is contained (G1 does not apply), and the parts of G4 and G5 that rest on the sandbox are not
enforced: judges still start in an export of `HEAD`, but they can read the workspace by its path, run state lives in
`.factory/` of the workspace, and a gate runs in an export used once and deleted, not in an overlay, with the network and
the environment of whoever started the run.

**In a change run** (`factory change`, a clone of an existing project: see [existing-projects.md](existing-projects.md))
two of them are stated differently and the sessions are started differently, because the tree is mostly someone
else's:

- **G2** is about what the run did. The project may already hold a `CLAUDE.md`, a submodule or bytecode, and a
  whole-tree check would refuse every commit. So the per-entry rules of `treecheck.problems` are applied to the
  entries that differ from the tree of the project's base commit: a run may not add, change or delete a protected
  name, and may not add or change a gitlink, bytecode, an oversized file or an over-long path. The link rule is
  applied to every link, changed or not, because a changed entry can make an unchanged link resolve outside the
  tree; only a link that already left the tree in the base is exempt. The rules about the orchestrator's own
  directories and the contract file apply to the whole tree as before.
- **G3**: the tree that is exported, set up and tested is the *delivery tree*, the run's tree without the factory's
  own paths (`.factory/`, `issues/` and its files under `docs/`). The contract is still read from the run's tree and
  compared with the pinned one, and `.factory/project.md` is pinned with it. Hidden scenarios run on the delivery
  tree too. The commit that is pushed has the tree the last gate judged: `deliver` compares the two and refuses a
  difference.
- **Sessions** are started with `--setting-sources user` in place of `project`. In a new build the tree check
  keeps `.claude/` out of the workspace, so the project source is empty; a cloned project may hold a
  `.claude/settings.json` with hooks, permissions and environment, and a `CLAUDE.md`, and neither is loaded.

A change run also has host-side steps that no other run has: the clone, the tracker and forge API calls, and the
push are made by the orchestrator outside the sandbox, with the operator's credentials. The push is made from a
scratch repository that borrows the workspace's objects, so no configuration a session could have influenced is read
by a networked git call, and the clone's remote is removed from the workspace before any session starts. Because a
session inherits the operator's environment with `mode = "off"`, a change run refuses to start without the sandbox.

How G4 is achieved. The directory a judging session runs in is the *plain export*: `HEAD`'s tree written by git, never
touched by `setup_cmd` or anything else, and not copied from the workspace. Scenarios (and the gate's tests, for the tree it
judges) run in the export after `setup_cmd` has run in it. Sandboxed, it is a throwaway overlay (whatever is written there is gone with the process),
the workspace is added to the paths denied to it (an empty directory where the workspace is, unless the private home
mount already hides it), and the export's empty `.git` has the workspace's own `.git` bound over it read-only, so
`git log`, `git diff <baseline>..HEAD` and tools such as setuptools-scm work. The holdout writer and `plan_review` run in
the plain export, and so does the `review` of a build without a stack; the scenarios, and the `review` of a build with a stack, run in one that had `setup_cmd` run in it (in a plain one when it failed: the gate has said so).

**`setup_cmd`.** The contract may name an optional `setup_cmd` that installs what the tests need (`python3 -m venv .venv
&& .venv/bin/pip install -r requirements.txt`, `npm ci`). It is chosen by the scaffold agent, so it is agent-chosen code.
With the sandbox on it runs once per distinct tree and command, in the export itself (not in an overlay), with network
and a private home of its own (`<state_dir>/<slug>/setup-home`) that is empty when the run starts and deleted when it ends,
whether it succeeds, fails or times out (a home found there at intake or before a run is wiped), so nothing is cached between setups, with the timeout `setup_timeout_s`
(600 s when `config.toml` does not set it). It must install into the project directory, which is its working directory:
what it puts there is what `test_cmd` finds, and anything outside it (`~`, a global install) is not there when the
tests run. A failing or timed-out setup leaves nothing cached and is a red gate with the reason `setup failed` and
the tail of its output. With the sandbox off it runs as a plain shell command.
Where `python3 -m venv` does not work (Debian without `python3-venv`), the toolchain text the agents are given says so and
suggests `uv`: `uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt`, with `~/.local/bin` and
`~/.local/share/uv/python` in `home_readable`. The only contract keys are `test_cmd`, `run_cmd`, `install_cmd` (README text, never run: a red test run of a contract that has one and no `setup_cmd` says so,
and the factory report notes that nothing was installed in the checkout), `setup_cmd` and `test_count_regex` (and `stack`, only when `[quality] stacks` is not empty: without stacks `stack` is an unknown key like any other, with the message a contract got before stacks existed); a contract with any other key is a red gate that names it (for a build made by an
earlier version with such a key, every later gate is red with that message: `review` passes it to the reviewer and carries on, and `ship` fails with it).

**Static checks.** The scaffold prompt asks for the toolchain's linter and type checker (ruff and mypy, eslint and `tsc`),
installed by `setup_cmd` and chained with `&&` before the tests in `test_cmd`, for example `ruff check . && mypy . && python3 -m
pytest -q`. The contract is pinned at scaffold, so no later session can drop them, and there is no new contract key. The
prompt tells the agent not to ask for a package version published in the last week (the release-age cut-off applies to the linter
too). This touches G3: the pass count is still how the gate knows tests ran, so the generic `N passed` pattern only
matches a summary line that starts with the number (or `=== `, or other counts such as `1 failed, `), and a linter that
prints "All 7 checks passed" is not a test count. A red linter or type checker stops the chain: the gate is red with `test
command exited N before any test result was printed: a linter or type checker chained before the tests probably failed (fix
what it reports), or the tests could not start`, and the output tail holds the linter's own report. Whether the checks help
is a variant for `factory bench` (E9), not assumed.

**Release-age cut-off** (`[supply_chain] min_release_age_days`, default 7, 0 switches it off). Installs run with the network on
and agents choose what is installed, so a package registered a day ago (a hallucinated or squatted name) must not resolve.
`intake` fixes one UTC cut-off date, that many days before the run began, in `state["release_cutoff"]`, and probes the
installed package managers once, recording the variables to set in `state["release_env"]`; a resumed run applies the
recorded ones, never a new date, and a state from before the setting applies nothing. The sandbox puts the variables into the
environment of sessions and of the `setup_cmd`, after everything the caller's environment holds, and not into the offline test commands, git
or judges. Only a manager whose probed version supports a cut-off date gets a variable (none is set for an older one, so it
works as before). Spellings and first versions, taken from each tool's own help and release notes:
`uv` `UV_EXCLUDE_NEWER` (uv 0.4.0), `pip` `PIP_UPLOADED_PRIOR_TO` (pip 26.0, `--uploaded-prior-to`), `npm` `npm_config_before`
(the `before` setting, an absolute date; used from npm 11.10.0, which added `min-release-age`, a relative window that would
move on resume). pnpm and Bun are not covered: their settings were not verified here. The toolchain text tells agents the rule, and a red
`setup failed` gate adds the cut-off date and says a package that was not found is newer than it or misspelt, and to pick an older
version, but only when the rule is applied, and, for a build with a stack, only when the stack's `tools` name `uv`, `pip` or `npm` whose variable is set (`nodes.release_reaches`: a Go or Kotlin setup is not held to the date, and its failure carries no note about it): with `[sandbox] mode = "off"` nothing is passed to a session or a `setup_cmd`, so the
date is still recorded but neither text says anything about it. This touches G3 (the setup that precedes the offline `test_cmd`) and G1 (the environment a sandboxed process gets): the
environment beats a `uv.toml`, `pyproject.toml`, `pip.conf` or `.npmrc` the workspace holds (checked for uv, pip and npm), so
a session cannot loosen it by editing project files. Residual: a `setup_cmd` is a shell command the scaffold agent writes and
can set the variable itself; a session's own Bash can too (the cut-off protects the orchestrator's installs and the sessions' defaults, not against an agent
that sets its own variable). With `[sandbox] mode = "off"` nothing is passed.

**Where exports live.** With the sandbox on, in `<state_dir>/<slug>/export/`, named by tree id (`<tree>-s` with a
`setup_cmd`, `<tree>-p` without) with a completion marker beside it holding the SHA-256 of the export format version and the setup command: an
export is reused only with its marker, a directory without one (a run killed halfway) is deleted and rebuilt, and an
export of another tree is deleted when the next one is prepared. With the sandbox off nothing is cached: every use
(a gate run, a scenario batch, a judging session) builds its own export in `<system temp dir>/factory-export-<hash of the workspace's path>` (a directory of mode 0700 that must be ours: it is refused when it exists and is not),
runs the `setup_cmd` in it when the use calls for one, and deletes it afterwards; the export's `.git` is a symbolic link to the workspace's, so
`git` works in it, and there are no overlays, so what a test writes in an export dies with that export.

**A build from before the exports.** If its `HEAD` tracks a protected path or bytecode (`CLAUDE.md`, `AGENTS.md`, `.claude/`,
`__pycache__`, `*.pyc`, ...), the tree check judges the whole tree, so every commit the orchestrator would make on top of
it is refused, and `review` refuses `HEAD` itself on every retry. The `review` error names the paths and says to remove
them from the repository by hand (`git rm` in the workspace, then commit the removal) before
`factory resume <slug> --retry`; the refusals of other nodes name the paths too, without that advice. Nothing repairs it
for you.

Also on the orchestrator's side, with the sandbox on or off: git runs with
`core.fsmonitor=false`, `core.hooksPath=/dev/null`, literal pathspecs,
`--ignore-submodules=all` on `status` and `diff` (the comparison of the gated tree with the tree about to be committed
uses `=none`, so a gitlink difference shows) and `--attr-source=<empty tree>` (a committed
`.gitattributes` with `filter=`, `working-tree-encoding=` or `eol=` is ignored by
every orchestrator git call; needs git 2.40+), and a 300 s timeout per call (the
process group is killed; the node fails and is retried, except that a staging timeout inside a gate is a red gate, as above). Every read, write, delete
and listing the orchestrator does on the workspace or the private home goes through
`factory/safefs.py`, which never follows a symlink in any path component below its
root, decides a size refusal from `fstat` before reading, and treats a missing path
as nothing to do. Discarding work removes every top-level entry of the workspace except `.git` by its own
name, descriptor to descriptor (whatever its path length or permissions), then runs
`git reset --hard`; with the sandbox off the orchestrator's own `.factory/lock`,
`state.json`, `state.tmp`, `errors.log`, `events.jsonl` and `logs/` are the only things that stay.
An issue file that is a symlink, not a regular file or over 2 MB is skipped
(logged once; the final report lists it under "Ignored issue files"). A node that raises
an unexpected exception is retried like a `NodeError` and then fails cleanly with a checkpoint.

With the sandbox on, the orchestrator's own git calls on a workspace (commit,
diff, clean, tag, ...) run inside bwrap as well: the command policy with a
writable `.git` (except `.git/hooks` and `.git/config`, which are read-only once they
exist, so nothing git is tricked into running can plant what your own later `git`
would run), no network and an empty home. The per-trick defences above stay;
this is the containment under them, so whatever git can still be tricked into
executing (a hook, a filter, `core.fsmonitor`, a nested repository's config) has
no more power than the agent already has. Only the call that writes an export has the export root writable. The commit identity is the operator's
global `user.name`/`user.email`, read once on the host and passed with `-c`
(`software-factory` / `factory@localhost` when unset); with `mode = "bwrap"` a
workspace git call made without a configured policy raises instead of running
unsandboxed.

The run's own state (`state.json`, the lock, `logs/`) lives in
`<state_dir>/<slug>/run/`, which no sandboxed process can see, so test code
cannot forge it. Wherever `state_dir` is (outside `$HOME` too), every policy hides
`<state_dir>` (this build's directory and every other build's) under an empty tmpfs and mounts over it only what that process is meant to see (its own
home, its own export). A build started with the sandbox off cannot be resumed with it
on: resume it with `mode = "off"` or start a new build. The private home is wiped when a build
starts.

Keys: `mode` (`bwrap` or `off`), `state_dir`, `home_readable`, `deny_read`,
`extra_writable`, `command_network`, `command_cache`. `session_writable` and `command_writable`
no longer exist and are rejected. With no `[sandbox]` table, or `mode = "off"`,
nothing is wrapped and the environment is inherited as before.

It fails closed: with `mode = "bwrap"`, a missing or non-working `bwrap` (the
probe includes tmp-overlay), or a denied path that covers the workspace, the
private home or a writable path, stops the run at startup. `mode = "off"` is the
explicit opt-out. `bin/factory sandbox-check` probes the real wrapper under the
session, command and setup policies (real home invisible, no `docker.sock`, denied paths hidden, `.git`
read-only, writes outside refused, writes inside and under `~` work, ephemeral
writes do not persist, command network unreachable, command home empty,
orchestrator state invisible and unforgeable, no private-home entries on `PATH`,
the orchestrator's git sandboxed (a planted `core.fsmonitor` script runs but cannot write outside),
`.git/hooks` and `.git/config` read-only for it, an export's `.git` the workspace's own and read-only, writes in an export not persisting, the session's `~/.claude` bound from the orchestrator's directory,
a private IPC namespace, an empty session keyring, for a `setup_cmd` network, an empty home that is not the real one, the workspace hidden and `.git` read-only, a session output no spawned process can reopen and `ptrace_scope` >= 1;
a missing `python3` is a FAIL), prints one `ok`/`FAIL` line each, never a configured path, and exits 1 if
any failed.

Claude Code's built-in sandbox is not used: on this machine (Ubuntu 26.04,
`kernel.apparmor_restrict_unprivileged_userns=1`) enabling it makes every Bash
call die with `apply-seccomp: write /proc/self/setgroups`, which only a root
AppArmor change fixes. Wrapping from outside also covers the Read/Grep/Glob
tools, hooks, MCP servers and subagents.

Limits this does not close:

- Tests the agent wrote can be weak or dishonest in tracked files: a test that asserts nothing, or code that
  recognises the test. The reviewer and the hidden scenarios are the check.
- `setup_cmd` is agent-chosen code with network access. Its text is pinned by the contract hash and visible in
  the diff; what it downloads or does with the network is not checked.
- Sessions hold the Claude token and have network.
- A writer session can sabotage its own later sessions through what it leaves in the workspace.
- The hygiene before `git add` is best effort: a tree git refuses or that makes git time out fails the node
  (after the workspace is reset, for planning nodes and review: retryable) or is a red gate (`staging failed`); it cannot
  make a bad tree pass.
- A session's result can still be forged by a child that the session process itself hands its stdout to (a
  tool that inherits it), and on a machine with `kernel.yama.ptrace_scope = 0` by any tool process that attaches to
  the session process. The result checks (clean exit, one JSON document, a real cost) stop only the simple version.
  A forged small cost followed by exit status 1 is believed (claude's own error exits report their real cost, so
  status 1 is trusted), so there the total budget is bounded only by the steps times the node budget.
  This was reproduced only with a stand-in for `claude`, never the real one. `main` has the same weakness.
- Sandboxed Python starts about three times slower, because bytecode is never reused.
- A session holds the Claude OAuth token and has network, so a session could
  still exfiltrate it. Only orchestrator-run commands are offline.
- `/proc/1/cmdline` inside the sandbox shows the mount paths, including the
  holdout directory's path (not its contents).
- Sessions share the host network namespace, so services listening on
  127.0.0.1 are reachable from a session.
- Linux only. On another OS, set `mode = "off"`.
- A toolchain installed elsewhere in `~` is invisible until it is added to
  `home_readable`.
- Tests that need a dependency cache from the home (for example
  `.cargo/registry`) must list it in `command_cache`; it is mounted read-only
  into the test sandbox, and what a session put there is trusted.
- If you log in with `claude` instead of a token, an OAuth refresh that happens
  inside a session is discarded with that session's home (and would rotate the refresh
  token, leaving your own login dead), so a stored login that expires within the
  session's timeout plus 300 s is refused instead (see above); use
  `CLAUDE_CODE_OAUTH_TOKEN` for long unattended runs.
- Orchestrator state now lives under `state_dir`, not in the build repo: back it
  up and move it together with the builds.
