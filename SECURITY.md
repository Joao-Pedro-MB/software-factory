# Security

## What this tool does to your machine

software-factory runs code that a language model wrote, on your machine, and it spends money on your Claude account.
Every build starts Claude Code sessions with your login, installs packages chosen by an agent, and runs the resulting
program and its tests. Read this file before you run it, and read [docs/sandbox.md](docs/sandbox.md) for the details.

## What the sandbox is meant to guarantee

With `[sandbox] mode = "bwrap"` (the default in `config.toml`), everything a build runs is wrapped in bubblewrap: each
`claude -p` session, the tests, the setup command, each hidden acceptance scenario, and the orchestrator's own git calls
on a build's workspace. The intended guarantees are:

- **Containment.** Your real home directory is invisible; a private home per build is bound over it. The rest of the
  filesystem is read-only. Only the build workspace is writable, and its `.git` is read-only, so an agent cannot plant
  git hooks or configuration. The Docker socket and the user session sockets do not exist inside. Credential-looking
  environment variables are removed. `bin/factory sandbox-check` probes these properties.
- **Commits.** Agents cannot commit, tag or push. Every commit is made by the orchestrator, from a git tree that was
  checked as data first (no protected names such as `.claude/` or `CLAUDE.md`, no nested repositories, no links that leave
  the tree, no oversized files).
- **Gate.** A test result is the outcome of the pinned contract's test command, run offline in a fresh overlay of an
  export of exactly one git tree. Judging sessions and hidden scenarios see an export, not the workspace.
- **State.** Run state, the hidden-scenario store and a session's result cannot be forged from inside a sandbox, with the
  residuals documented in the manual.
- **Budget.** The total budget cap holds however a session ends, with one documented residual.
- **Services.** The Postgres container is started by the orchestrator, has no network, and is reachable from a build only
  through one read-only-bound Unix socket. No sandboxed process can reach Docker.

These guarantees apply only with the sandbox on. With `mode = "off"`, nothing is contained and the guarantees that rest
on the sandbox do not hold. Services are refused in that mode.

## What it does not protect against

- A session holds your Claude token and has network access, so a session could exfiltrate the token. Only commands the
  orchestrator runs (tests, scenarios) are offline. For unattended runs, prefer a token from `claude setup-token`.
- The setup command is chosen by an agent and runs with the network on. Its text is pinned and visible in the diff, but
  what it downloads is not checked. A release-age cut-off (7 days by default) applies to `uv`, `pip` and `npm` only; it
  does not apply to Gradle or Go modules.
- Tests an agent wrote can be weak or dishonest. Only the review and the hidden scenarios check that.
- A result forged by a child process that a session hands its own output to is a known residual, reproduced only with a
  stand-in for `claude`, never with the real one.
- Sessions share the host network namespace, so services listening on 127.0.0.1 are reachable from a session.
- It is Linux only. The Docker daemon itself runs as root, and a user who runs services is in the `docker` group; the
  design only ensures that nothing the factory sandboxes inherits that access.

## Reporting a vulnerability

Please do not open a public issue for a vulnerability. Use the private vulnerability reporting of the hosting platform
for this repository (on GitHub, the "Report a vulnerability" button on the repository's Security tab). Describe what you
found, how to reproduce it, and which guarantee above it breaks. If private reporting is not available on the repository,
open an issue that asks for a private channel and contains no details of the vulnerability.
