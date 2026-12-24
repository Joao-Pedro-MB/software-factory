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

A session on another CLI (`opencode`, `hermes`, `pi`: docs/settings.md, "Other coding CLIs and models") holds none of those three. It holds the key of its own provider, in its environment,
and what it runs can read that key as a Claude session's tools can read the login. Its CLI's configuration, login and history are a directory made for that session beside the private home,
which no other session is shown and which is removed after it; the CLI's program files are shown read-only; and a session that is only to read has its workspace mounted read-only, because
the CLI's own limits on its tools are not relied on.

Every sandboxed process also gets its own **IPC, UTS and cgroup namespaces** (SysV shared
memory and message queues, the hostname) and a **fresh, empty session keyring**
(`keyctl(KEYCTL_JOIN_SESSION_KEYRING, NULL)` in the child before bwrap starts; `--unshare-ipc` alone leaves the
keyring open). Without them, the app a scenario runs could leave the scenario's `cmd`, `stdin` and fixture files in
shared memory or the inherited keyring for a later process to read. The syscall number is known for x86_64 and
aarch64; on any other machine type, or where `keyctl` is refused (some container seccomp profiles), the sandbox is
reported unavailable and the run fails closed.

The policies:

- **Session**: network on (it must reach the API; with `[sandbox] egress` set, only the listed hosts, see "Egress allow-list"). Before each session the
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
holdout scenarios run, so a refusal there runs nothing. The nodes that run more than one session one after the other ask for a login that outlasts all of them (and the margin once) before they pay for anything, so the wait (`login_wait`, see [settings](settings.md)) happens before the gate, the hidden checks or the first session, never after: `review` asks for the review session and, where hidden checks can be arbitrated (a store, and not the round that only judges), the first arbiter session after it (a later session of the node asks for its own), `plan_review` for its session and the first of the brief check, `amend` for the amendment and the judge, `holdout` for the rewrite after an amendment and its second session. A node whose sessions are checkpointed one by one (the batches of the hidden-check writer, the second attempt at the issue plan, the issue judge) asks for the next session only: a rerun goes on from where it stopped. In the rare case that a lapse still falls inside a node (a node that runs more arbiter or fix sessions than the one asked for), the run waits and renews as above and the node runs again from its start. The only thing a refusal uses is one step of the step limit. Content in that file that cannot be read as a login (too large, nested so deeply that the `claudeAiOauth` value cannot be written to a session's copy, an absurd number) is
treated like an unreadable file. A missing or unreadable credentials file, or one without `expiresAt`, is not checked.

A session's output travels over a socket, not a pipe: a process the session starts cannot reopen it through
`/proc/<pid>/fd/1` to read or replace the result (it gets `ENXIO`), and with `kernel.yama.ptrace_scope` of 1 or more it
cannot attach to the session process either (`sandbox-check` fails, and a run warns, when the setting is 0 or absent).
As a last line a result is believed only when the wrapped process exited 0, stdout is exactly one JSON document and its
`total_cost_usd` is a finite number above zero. Anything else (a kill, a timeout, output that is not JSON) fails the
session as untrusted. A cost the session reported is charged only when it ended by itself with exit status 0 or
1 (claude's own success and error exits); after a signal (a negative status, or 128 and more through the sandbox
wrapper) or any other status the document may have been written by a tool process that then killed the session,
so the session's whole budget cap is charged, since that is the most it could have spent (a session that
failed within one second of its start and printed nothing is charged nothing: at most one request was sent, and `max_infra_retries` bounds how often it is tried); every cost is clamped
to `[0, budget]` before it is added to the run's total (not for the other CLIs, which do not stop at a budget: what they
report is charged whole, and at least the budget after a signal or a timeout), so the total budget is enforced however a session ends,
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
| Judging sessions: plan_review, amend_judge, holdout writer, review | overlay of the plain export of `HEAD` (no `setup_cmd` run in it); the review of a build with a stack: the export as the setup left it, the one the scenarios run in | must not be influenced by anything untracked (the setup's outputs are what the committed lock makes them) |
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
   `AGENTS.md`, `.mcp.json`, and the names of other coding-agent CLIs: `.opencode/`, `.pi/`, `.hermes/`, `opencode.json`,
   `opencode.jsonc`, `CONVENTIONS.md`, `GEMINI.md`, `.cursorrules`, `AGENTS.override.md`, `.hermes.md`, `HERMES.md`, and the directories `.agents/` and `.cursor/`; names are compared case-insensitively, NFKC-normalised, with format characters such as a zero-width
   space ignored: `claude.md` and `.Claude/` count; the one exception is a `CONVENTIONS.md` that a change run's project
   already had, which may be there exactly as it was and is refused when changed or missing); a `__pycache__` directory or a name ending `.pyc` or `.pyo`; a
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
- **G2 Commits.** Every commit the orchestrator makes has a tree for which `treecheck.problems` is empty (in a change
  run, given the project's own `CONVENTIONS.md` files of step 2).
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

How G4 is achieved. The directory a judging session runs in is the *plain export*: `HEAD`'s tree written by git, never
touched by `setup_cmd` or anything else, and not copied from the workspace. Scenarios (and the gate's tests, for the tree it
judges) run in the export after `setup_cmd` has run in it. Sandboxed, it is a throwaway overlay (whatever is written there is gone with the process),
the workspace is added to the paths denied to it (an empty directory where the workspace is, unless the private home
mount already hides it), and the export's empty `.git` has the workspace's own `.git` bound over it read-only, so
`git log`, `git diff <baseline>..HEAD` and tools such as setuptools-scm work. The holdout writer, `plan_review`, `amend` and `amend_judge` run in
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

A git call whose wrapper could not start it is not a failed git call. When it ends with a non-zero status and its stderr holds only `bwrap:` lines
(bubblewrap names why it could not set up the sandbox, say "Resource temporarily unavailable" while a test suite is starting many sandboxed
processes), git never ran and nothing was changed, so the call is tried again, up to twice more, after 0.5 and 2 seconds. That holds for every git
command; bwrap prints only before it starts the command (the one exception, `bwrap: read signalfd`, can come while it runs and is never retried), and
a timeout, a signal, or any line that is git's own (or the memory ceiling's) is not retried. The wrapper's own message names mounts, so it is not in
the error (which can reach a session's prompt); it is one line per failed try in the run's `errors.log`, with the command and the try number. A wrapper
that fails all three times is the environment's failure, not the build's: the node is tried again as for an outage (`max_infra_retries`, the issue's
attempt handed back), and if it persists the run stops resumable (`factory resume <slug> --retry`) with a message that says the sandbox wrapper could
not start a command. The same rule covers the gate's stages (and the red check, the setup, the run preparation and the tool probes, which use the same runner) and the hidden
scenarios: a command that ends with a positive status and whose output is only `bwrap:` lines (for a scenario, nothing on stdout and only those lines
on stderr) never ran, so it is tried again twice, each failed try is a line in `errors.log`, and if all three fail the node stops as the environment's
failure just described, with the issue's attempt handed back. It is never a red gate, never a failing hidden check (no hint, fix issue or arbiter) and
never an inconclusive one: a scenario run with no result judges nothing, so the review and the ship gate cannot pass on a check that never ran. A
command that ran and printed a `bwrap:` line among other output, a timeout, a signal, and the memory ceiling's `[factory] killed` line are as before.
The rule is one definition (`sandbox.wrapper_failed`): exit status 1 (what bwrap's `die` exits with), only `bwrap:` lines, the first of a known set-up form (`Can't …`, `execvp …`, `Creating new namespace`, `setting up uid map`, `No permissions …`, `Unable …` and the like, taken from the strings of bubblewrap 0.11.1), and nothing on stdout where the runner keeps it apart. A stage's output has the two streams merged, so a stage whose entire output is such a line and that exits 1 is read as a wrapper failure. A `bwrap:` line of another form, or another status, is not retried (it fails as it always did) but is written to `errors.log` as "not a known set-up form", so that the list can grow from evidence.

The failure is raised by `gitops.git` itself (`sandbox.EnvironmentFailed`, a `NodeError` and not a `RuntimeError`, so no `except RuntimeError` can take it for git's own answer), and the handlers that turn a `NodeError` into a result (staging, the arbiter's re-run of a corrected scenario and its probes, the frozen-test provenance, an operator's edit of the PRD, a change run's second scenario writer, the bench's grading) let it through: staging does not become a red gate or a discarded workspace, a corrected scenario is not refused, and a bench trial whose grading could not run is a `stopped` row that `bench resume` grades again, not a product that scores zero.
The commands run by `docker` for a service are not wrapped by bwrap and are not covered.

`systemd-run` failing to create the memory scope is covered the same way (`sandbox.scope_failed`, part of `wrapper_failed`): status 1, nothing on stdout,
the argv a memory scope's (`systemd-run --user --scope ...`; under `prlimit`, bwrap alone or no ceiling it never counts), and every line of stderr, whole, one of its own forms
(`Failed to connect to bus: ...`, `Failed to start transient scope unit: ...`; never a bare strerror text such as `Connection refused`, which a build's own client prints),
which is what a user manager
that stopped mid-run (a logout without lingering) prints for every later command. The command never started, so it is tried again with the same pauses.
Before the last try the mechanism is probed again (`sandbox.scope_lost`): a scope that works again is used; otherwise `prlimit` takes over for the rest
of the process (one line in `errors.log`, said once), and where `prlimit` is not there either the call raises `EnvironmentFailed` (the attempt is handed
back and the run stops resumable) and every later wrapped command is refused: a command is never run bare when a ceiling is configured. A session whose
scope could not be made is the same failure (`LLMResult.env`): nothing was spent and nothing is charged.

The run's own state (`state.json`, the lock, `logs/`) lives in
`<state_dir>/<slug>/run/`, which no sandboxed process can see, so test code
cannot forge it. Wherever `state_dir` is (outside `$HOME` too), every policy hides
`<state_dir>` (this build's directory and every other build's) under an empty tmpfs and mounts over it only what that process is meant to see (its own
home, its own export). A build started with the sandbox off cannot be resumed with it
on: resume it with `mode = "off"` or start a new build. The private home is wiped when a build
starts.

A survey-written `run_cmd` becomes `Bash(<prefix>)` and `Bash(<prefix> *)` entries for the sessions that write code and review, after `change.run_cmd_problem` has refused a shell, a launcher, a wrapper that runs another program, the dynamic loader, an interpreter with `-c` and the like (judged for a bare name or an absolute path; a program inside the workspace is the project's own). That check narrows what sessions are permitted; it is not a security boundary: a session can write any file of its workspace, and the sandbox is what holds.

**Memory.** Everything the factory runs in the sandbox (sessions, the gate and stage commands, the red check, hidden scenarios and probes, the
survey, setup and test commands of a change run, bench grading) runs under one memory ceiling, `[sandbox] memory_max`: a size (`"4g"`), a share of
the RAM (`"40%"`), `"off"`, or `"auto"` (the default: the smaller of half the RAM and 6 GiB, never under 2 GiB, because a Gradle build with its Kotlin
daemon needs two to three). The ceiling is a transient systemd user scope with `MemoryMax` and no swap, put in front of the sandbox's argv where it is
built (`sandbox.wrap`): the kernel ends the biggest process of that scope when it goes over, nothing outside the scope is touched, and the caller
reads "killed: it used more memory than the limit of N" in the gate's reason, a scenario's reason or a session's error (a killed session is a failed
attempt, like a timeout; it is not a fault of the machine: it is never an outage waited out and tried again, it counts as the attempt, and the next attempt's prompt says
the previous one was killed for using more memory than the limit). The mechanism is probed once per run with a small allocator, not assumed. Where there is no
systemd user manager or the memory controller is not delegated (a container, a bare cron job), the fallback is `prlimit --data`, a limit on each
process's private writable memory (address space that is only reserved is not counted, so Go and JVM programs run; `RLIMIT_AS` would stop both); with
neither the run prints a one-line warning and memory is not limited. `factory sandbox-check` reports which of the three is in force and runs the probe.

Keys: `mode` (`bwrap` or `off`), `state_dir`, `home_readable`, `deny_read`,
`extra_writable`, `command_network`, `command_cache`, `memory_max`, `egress`. `session_writable` and `command_writable`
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
  still exfiltrate it. Only orchestrator-run commands are offline. With `[sandbox] egress` it can send it only to the listed hosts
  (the model API's own host is on the list, so this narrows where it can go, it does not stop a session that uses that host's API).
- `/proc/1/cmdline` inside the sandbox shows the mount paths, including the
  holdout directory's path (not its contents).
- Sessions share the host network namespace, so services listening on
  127.0.0.1 are reachable from a session (not with `[sandbox] egress`: then a session has a namespace of its own).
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

## Egress allow-list

Which sandboxed commands have the network, and why: the **sessions** (`claude -p`: the model API), the contract's **`setup_cmd`** (it installs
dependencies; the `setup` policy) and `factory stacks install` (on the host, outside the sandbox: a toolbox is installed with the network on). Everything else
runs with `--unshare-net`: the gate's stage and test commands, hidden scenarios, the orchestrator's git, a service's container (`--network none`; its
only way in is a Unix socket directory), unless `command_network = true`. The allow-list changes only the sessions; the setup, the stacks install and the
service are as they were.

```toml
[sandbox]
mode = "bwrap"
egress = ["api.anthropic.com"]   # hosts a session may reach; absent or empty: the host's network, as before
```

An entry is a host name, `host:port` (443 when there is no port), `*.example.com` (the subdomains, not `example.com` itself; at least two labels) or an IP
literal (`10.0.0.5:8080`, `[::1]:80`). It is refused at load when the sandbox is off (nothing could enforce it) or an entry is not one of these.
Nothing about the list is put into a prompt.

With a list, a session runs in a network namespace of its own: nothing inside it can open a connection out. The orchestrator starts, for the session only, a
small HTTP `CONNECT` proxy as a child process (`factory/egress.py`, standard library) that listens on a Unix socket in a directory bound read-only into the
sandbox. In front of the session's command a launcher (`python3 -I -c <that file>`, so it needs no path inside the sandbox) starts a relay on
127.0.0.1 in the session's namespace that forwards each connection to the socket, sets `HTTPS_PROXY`, `HTTP_PROXY`, `ALL_PROXY` (and the lowercase names) and
`NODE_USE_ENV_PROXY=1` to it, sets `NO_PROXY` to `localhost,127.0.0.1,::1` (replacing the operator's value; this departs from clearing it, because without it a session's own loopback traffic, such as a server it started and a test run against it, would go to the host proxy and be refused; it is sound because the namespace has no route out, so the bypass reaches only the session's own loopback), and becomes the command. The relay has no stdin, stdout or stderr of the session's and ends with the
sandbox's process namespace; the proxy is ended (and its directory removed) when the session ends, however it ends: success, failure, timeout, a memory kill
or an error of the orchestrator's (a proxy of an orchestrator that was killed ends within a second).

The proxy carries `CONNECT host:port` only. It compares the NAME asked for and the port with the list (an IP literal is allowed only when the list names that
literal, so an allowed name's address is not allowed), resolves on the host, and tunnels the bytes; plain `http://` through the proxy, a malformed request and
every host not on the list is refused (`405`, `400`, `403`) and counted. A name that matches a `*.` entry is connected only to a public address, because
anyone can register a subdomain and point it at `127.0.0.1` or `169.254.169.254`; a name listed exactly is trusted to resolve where it does (`localhost`
works for a test).

What was refused is recorded: `egress_refused` in `state.json` (host:port to count, for the whole run), an `egress_refused` event and a line in the run's log
for each session that was refused something (the line says when the session also failed: a host it needed is missing from the list), the file
`logs/<step>-<node>-egress.json` next to the session's log, and the report's Run metrics (`Egress allow-list: N connections refused to ...`). A proxy or relay
that cannot start is the environment's failure (`EnvironmentFailed`: the node is tried again, the attempt handed back), never the build's.

What a session needs: `api.anthropic.com`. The CLI may also contact its telemetry, update and login-refresh hosts; whether it needs any of them was not
verified here, so start with the one host and add what the refusal record names. A session that installs packages itself needs the package hosts too
(`pypi.org`, `files.pythonhosted.org`, `registry.npmjs.org`, ...); the `setup_cmd` does not, it has the network. Not covered: DNS and UDP (a tool that does
not use the proxy variables has no network at all), and the host being allowed is trusted with whatever a session sends it.

## `rm` in a session

With the sandbox on, the sessions that write code in the workspace (scaffold, implement, including the session that tidies leftover files, and ship) may run `rm`,
plain files and the `-r`/`-f` forms: the entry `Bash(rm *)` is added to their allowlist when `[sandbox] mode = "bwrap"` (`nodes.rm_allowed`, `factory/llm.py` `RM_ALLOW`).
No other session gets it: not the review, a judge, the arbiter, the survey of a change run or any session with read-only tools, and with the sandbox off nobody does.
They could delete files already (`find … -delete`, `python3 -c "import os; os.remove(…)"`), so the old refusal added no protection, only refused calls and workarounds.

What bounds it is the sandbox, not the allowlist: a session's writable places are the workspace, its private home, `/tmp` (a tmpfs inside it) and the operator's
`[sandbox] extra_writable`; the workspace's `.git` is a read-only bind (`rm -rf .git` fails), the real home, the factory's own directories and every other path are
hidden or read-only. The command line keeps `Bash(rm -rf /*)` denied for every session, and adds `Bash(rm *.git)`, `Bash(rm *.git *)` and `Bash(rm *.git/*)` (`.git` and what is under it; `rm .gitignore` and `rm -r .github` are allowed) for those that may `rm`.
What the workspace itself holds that must not change is judged by the orchestrator after the session, whichever tool made the change: the gate refuses a removed or
changed test of an earlier issue, and the tree check refuses files that must not be committed. Under the `deny_list_shell` experiment (bare `Bash`) the deny rules of
that experiment stay as they were, `rm -r` included. A leftover-files retry says `rm <path>` when the sandbox is on and names the `python3` and `find` forms when it is off.
