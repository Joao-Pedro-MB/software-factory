# Sandboxing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Enforce at the OS level what the factory today only asks for: agent sessions, the test gate and holdout scenarios cannot read the holdout store or the operator's credentials, and cannot write outside the build workspace.

**Architecture:** The orchestrator wraps every process it starts for a build (each `claude -p` session, the contract's test command, each holdout scenario) in `bwrap`. The filesystem is mounted read-only, the workspace and a short list of cache paths are bound writable, and denied paths are masked with an empty tmpfs. Orchestrator-run commands (tests, scenarios) also lose the network. A new pure module builds the `bwrap` argv; `llm.py`, `gate.py` and `holdout.py` take an optional policy and stay unchanged when it is `None`.

**Tech Stack:** Python 3.11+ standard library, `bwrap` (bubblewrap 0.11.1 is installed), git, the `claude` CLI.

**Spec:** `reports/Claude autonomous development state of art.md`, section "What this means for a graph runner built on `claude -p`" (sandbox recommendation), and the "Secrecy is by placement, not by sandbox" limit in `README.md` and in `docs/superpowers/plans/2026-11-15-holdout-scenarios.md`.

## Design decisions

- **Wrap from outside; do not use Claude Code's built-in sandbox.** Measured on this machine (Ubuntu 26.04, `kernel.apparmor_restrict_unprivileged_userns=1`, Claude Code 2.1.323): with `--settings '{"sandbox":{"enabled":true,"failIfUnavailable":true}}'` every Bash call dies with `apply-seccomp: write /proc/self/setgroups (nested userns is capability-restricted ...)`. Fixing that needs a root AppArmor change. Plain `bwrap` works here, and a `claude -p` session started inside `bwrap` authenticated and answered normally. The outer wrap is also wider: it covers the Read/Grep/Glob tools, hooks, MCP servers and subagents, which the built-in sandbox does not.
- **Fail closed.** With `[sandbox] mode = "bwrap"`, a missing or non-working `bwrap` stops the run at startup with a message. There is no silent unsandboxed fallback. `mode = "off"` is the explicit opt-out.
- **Two policies.** *Session* policy: network on (the session must reach the API), `~/.claude` and `~/.claude.json` writable. *Command* policy (tests, scenarios): network off by default, no Claude paths writable.
- **Masks win.** Masks are emitted after binds, so a denied path nested inside a writable one is still hidden. A denied path that contains the workspace or a writable path is a config error.
- **Environment is scrubbed** of variables that look like credentials, and of `SSH_AUTH_SOCK` and `DBUS_SESSION_BUS_ADDRESS`; `$XDG_RUNTIME_DIR` (agent and keyring sockets) is masked.

## Known limits this plan does not close

*(Revised for the private-home design of Revision 2.)*

- A session holds the Claude OAuth token (it needs it to log in) and has network, so exfiltration by a session is still possible; only orchestrator-run commands are offline.
- `/proc/1/cmdline` inside the sandbox shows the mount paths, including the holdout directory's path (not its contents).
- Linux only. On another OS, set `mode = "off"`.
- A toolchain living elsewhere in `~` is invisible until added to `home_readable`.
- *(Revision 3.)* Tests that need a home-directory dependency cache must list it in `command_cache`; it is mounted read-only and its contents are trusted.
- *(Revision 3.)* A login refreshed inside a session is discarded with that session's home; use `CLAUDE_CODE_OAUTH_TOKEN` for unattended runs.
- *(Revision 3.)* Orchestrator state lives under `state_dir`, not in the build repo.

## Global Constraints

- Standard library only; no new dependencies.
- Tests use `unittest` and the existing `FakeLLM`; no test invokes the real `claude` binary. Run all: `python3 -m unittest discover -s tests 2>&1 | tail -20` (118 tests pass before this plan). Do not use `pytest` from the repo root; it collects `runs/`.
- Tests that execute `bwrap` are decorated `@unittest.skipUnless(sandbox.available() is None, "bwrap not usable here")`. Tests of `wrap()` itself are pure and never skipped.
- Work on a branch `feat/sandboxing` cut from `main`. Stage files by name; never stage `config.toml` as a whole (it carries an unrelated uncommitted `builds_dir` edit — stage only this plan's hunks), `reports/` or `research_notes/`. Push nothing.
- Conventional commits ending with a `Co-Authored-By:` line for the model doing the work.
- A config without a `[sandbox]` table behaves as `mode = "off"`, and every new parameter defaults to `None`, so existing tests and an existing `state.json` keep working.
- The holdout store path must still never appear in `state.json`, a prompt, or a workspace log. The `bwrap` argv (which contains it) is never logged.

## Review Focus

1. **A denied path that is a symlink.** `~/.ssh` linked elsewhere: the link target must be masked too, or the mask is bypassed. Paths are resolved before use. Test in Task 1.
2. **A denied or writable path that does not exist.** `bwrap` aborts on a missing mount point; such paths are skipped, not passed. Test in Task 1.
3. **Workspace under a denied path** (e.g. `builds_dir` inside `holdout_dir`, or `deny_read = ["~"]`). Must be rejected at startup with a clear message, not produce a sandbox where the build cannot see its own repo. Test in Task 1.
4. **Timeout inside the sandbox.** Killing the process group must also kill the test or scenario processes inside the namespace; nothing may outlive the run. Test in Task 3.
5. **`HOLDOUT_TMP` under `/tmp`.** `/tmp` is a fresh tmpfs inside the sandbox, so the scenario's fixture directory must be bound in explicitly or every scenario with `files` fails. Test in Task 3.

## File Structure

| File | Change | Responsibility |
|---|---|---|
| `factory/sandbox.py` | create | `Policy`, `wrap`, `scrub_env`, `available`, `policies` (config → policies, validation) |
| `factory/llm.py` | modify | `claude_runner` accepts a policy and wraps its command |
| `factory/gate.py` | modify | `run_cmd` / `run_gate` accept a policy |
| `factory/holdout.py` | modify | `_exec` / `run_scenarios` accept a policy; bind the fixture dir |
| `factory/cli.py` | modify | `Ctx.session_sandbox`, `Ctx.command_sandbox`; startup check; `sandbox-check` subcommand |
| `factory/nodes.py` | modify | pass the policies through `call()`, `gate()`, `run_holdouts()` |
| `config.toml` | modify | `[sandbox]` table |
| `README.md` | modify | replace the "not a sandbox" / "by placement" caveats; document limits |
| `tests/test_factory.py` | modify | tests for all of the above |

---

### Task 1: The sandbox module

**Files:**
- Create: `factory/sandbox.py`
- Test: `tests/test_factory.py` (new `SandboxTests` class)

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Policy: deny_read: tuple[Path, ...]; writable: tuple[Path, ...]; network: bool`
  - `wrap(cmd: list[str], *, cwd: Path, policy: Policy, extra_writable: tuple[Path, ...] = ()) -> list[str]`
  - `scrub_env(env: dict[str, str], *, keep: tuple[str, ...] = ()) -> dict[str, str]`
  - `available() -> str | None` (None when usable, otherwise the reason)
  - `policies(cfg: dict, ws: Path) -> tuple[Policy | None, Policy | None]` → `(session, command)`; `(None, None)` when mode is off; raises `ValueError` on a bad config
  - `SESSION_ENV_KEEP = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")`

- [ ] **Step 1: Write the failing tests for `wrap`** (pure; build paths under a `tempfile.TemporaryDirectory()`)

```python
def test_wrap_layout(self):
    ws, secret, cache = self.d / "ws", self.d / "secret", self.d / "cache"
    for p in (ws, secret, cache): p.mkdir()
    keyfile = self.d / "netrc"; keyfile.write_text("x")
    pol = sandbox.Policy(deny_read=(secret, keyfile, self.d / "missing"),
                         writable=(cache, self.d / "nope"), network=False)
    argv = sandbox.wrap(["sh", "-c", "true"], cwd=ws, policy=pol)
    s = " ".join(argv)
    self.assertEqual(argv[0], "bwrap")
    self.assertEqual(argv[-4:], ["--", "sh", "-c", "true"])
    self.assertIn("--ro-bind / /", s)
    self.assertIn(f"--bind {ws} {ws}", s)
    self.assertIn(f"--bind {cache} {cache}", s)
    self.assertIn(f"--tmpfs {secret}", s)                 # directory mask
    self.assertIn(f"--ro-bind /dev/null {keyfile}", s)    # file mask
    self.assertNotIn("missing", s); self.assertNotIn("nope", s)
    self.assertIn("--unshare-net", s)
    self.assertIn("--die-with-parent", s); self.assertIn("--unshare-pid", s)
    self.assertLess(s.index(f"--bind {cache}"), s.index(f"--tmpfs {secret}"))  # masks last
    self.assertLess(s.index("--tmpfs /tmp"), s.index(f"--bind {ws}"))

def test_wrap_keeps_network_for_sessions(self):
    argv = sandbox.wrap(["true"], cwd=self.ws, policy=sandbox.Policy((), (), True))
    self.assertNotIn("--unshare-net", argv)

def test_wrap_masks_symlink_target(self):
    real = self.d / "real"; real.mkdir(); link = self.d / "link"; link.symlink_to(real)
    argv = sandbox.wrap(["true"], cwd=self.ws, policy=sandbox.Policy((link,), (), True))
    self.assertIn(str(real), argv)

def test_wrap_rejects_deny_covering_workspace(self):
    with self.assertRaisesRegex(ValueError, "workspace"):
        sandbox.wrap(["true"], cwd=self.ws, policy=sandbox.Policy((self.ws.parent,), (), True))

def test_wrap_extra_writable_bound_after_tmp(self):
    fx = self.d / "fx"; fx.mkdir()
    s = " ".join(sandbox.wrap(["true"], cwd=self.ws, policy=sandbox.Policy((), (), False),
                              extra_writable=(fx,)))
    self.assertLess(s.index("--tmpfs /tmp"), s.index(f"--bind {fx} {fx}"))
```

- [ ] **Step 2: Run to verify they fail**

Run: `python3 -m unittest tests.test_factory.SandboxTests -v 2>&1 | tail -15`
Expected: errors, `module 'factory' has no attribute 'sandbox'` (or ImportError).

- [ ] **Step 3: Implement `Policy` and `wrap`**

Argv order, exactly: `bwrap --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp`, then `--bind p p` for each existing `policy.writable`, each existing `extra_writable`, then `cwd`; then masks for each existing `deny_read` (`--tmpfs p` for a directory, `--ro-bind /dev/null p` for a file); then `--unshare-net` when `network` is false; then `--unshare-pid --die-with-parent --chdir cwd -- *cmd`. Every path is `Path.resolve()`d first. Raise `ValueError("deny_read path <p> covers the workspace <cwd>")` when a resolved deny path equals or is a parent of `cwd`, and the same with "writable path" for any writable path it equals or contains.

- [ ] **Step 4: Tests for `scrub_env`, `available`, `policies`**

```python
def test_scrub_env(self):
    env = {"PATH": "/bin", "HOME": "/h", "GITHUB_TOKEN": "a", "AWS_SECRET_ACCESS_KEY": "b",
           "AWS_PROFILE": "p", "NPM_TOKEN": "c", "DB_PASSWORD": "d", "OPENAI_API_KEY": "e",
           "ANTHROPIC_API_KEY": "f", "SSH_AUTH_SOCK": "/s", "DBUS_SESSION_BUS_ADDRESS": "x",
           "MONKEY": "1"}
    self.assertEqual(set(sandbox.scrub_env(env)), {"PATH", "HOME", "MONKEY"})
    self.assertIn("ANTHROPIC_API_KEY", sandbox.scrub_env(env, keep=sandbox.SESSION_ENV_KEEP))

def test_policies_off_by_default(self):
    self.assertEqual(sandbox.policies({}, self.ws), (None, None))
    self.assertEqual(sandbox.policies({"sandbox": {"mode": "off"}}, self.ws), (None, None))

def test_policies_from_config(self):
    cfg = {"use_holdouts": True, "holdout_dir": str(self.d / "hold"),
           "sandbox": {"mode": "bwrap", "deny_read": ["~/.ssh"], "session_writable": ["~/.claude"],
                       "command_writable": ["~/.cache"], "command_network": False}}
    session, command = sandbox.policies(cfg, self.ws)
    self.assertIn((self.d / "hold").resolve(), session.deny_read)   # store always denied
    self.assertIn(Path("~/.ssh").expanduser(), session.deny_read)
    self.assertTrue(session.network); self.assertFalse(command.network)
    self.assertIn(Path("~/.claude").expanduser(), session.writable)
    self.assertNotIn(Path("~/.claude").expanduser(), command.writable)
    self.assertIn(Path("~/.cache").expanduser(), session.writable)  # command paths are also session paths

def test_policies_reject_bad_mode(self):
    with self.assertRaisesRegex(ValueError, "mode"):
        sandbox.policies({"sandbox": {"mode": "docker"}}, self.ws)

@unittest.skipUnless(sandbox.available() is None, "bwrap not usable here")
def test_real_bwrap_enforces(self):
    secret = self.d / "secret"; secret.mkdir(); (secret / "s").write_text("TOP")
    pol = sandbox.Policy((secret,), (), False)
    def run(sh):
        return subprocess.run(sandbox.wrap(["sh", "-c", sh], cwd=self.ws, policy=pol),
                              capture_output=True, text=True)
    self.assertNotEqual(run(f"cat {secret}/s").returncode, 0)
    self.assertNotEqual(run(f"touch {self.d}/outside").returncode, 0)
    self.assertFalse((self.d / "outside").exists())
    self.assertEqual(run("touch inside").returncode, 0)
    self.assertTrue((self.ws / "inside").exists())
    self.assertNotEqual(run("python3 -c \"import socket;socket.create_connection(('1.1.1.1',53),2)\"").returncode, 0)
```

- [ ] **Step 5: Implement them**

`scrub_env` drops a name when it is `SSH_AUTH_SOCK` or `DBUS_SESSION_BUS_ADDRESS`, starts with `AWS_`, or (uppercased) contains `TOKEN`, `SECRET`, `PASSWORD`, `CREDENTIAL`, or ends with `_KEY`; names in `keep` survive. `available()` returns `"bwrap not found on PATH"` or, when `bwrap --ro-bind / / --unshare-net --unshare-pid true` exits non-zero, its stderr tail. `policies` expands `~`, always appends the resolved `holdout_dir` (when `use_holdouts`) and `$XDG_RUNTIME_DIR` (when set) to `deny_read`, and builds session `writable` = `session_writable + command_writable`, command `writable` = `command_writable`, command `network` = `command_network` (default `False`). `mode` must be `"off"` or `"bwrap"`.

- [ ] **Step 6: Run the class, then the whole suite**

Run: `python3 -m unittest tests.test_factory.SandboxTests -v 2>&1 | tail -20` → all pass (real-bwrap test passes or is reported skipped; say which in the commit body).
Run: `python3 -m unittest discover -s tests 2>&1 | tail -4` → OK.

- [ ] **Step 7: Commit**

```bash
git add factory/sandbox.py tests/test_factory.py
git commit -m "feat: bubblewrap sandbox policy and command wrapper"
```

---

### Task 2: Sandbox agent sessions

**Files:**
- Modify: `factory/llm.py` (`claude_runner`), `factory/cli.py` (`Ctx`, `load_config`, run startup), `factory/nodes.py` (`call`), `config.toml`
- Test: `tests/test_factory.py`

**Interfaces:**
- Consumes: `sandbox.Policy`, `sandbox.wrap`, `sandbox.scrub_env`, `sandbox.SESSION_ENV_KEEP`, `sandbox.available`, `sandbox.policies`
- Produces:
  - `claude_runner(..., sandbox: Policy | None = None)`
  - `llm.session_argv(cmd: list[str], cwd: Path, policy: Policy | None) -> list[str]` and `llm.session_env(policy: Policy | None) -> dict | None` (pure helpers; `None` env means inherit)
  - `Ctx.session_sandbox` and `Ctx.command_sandbox` properties (`Policy | None`), computed once from `sandbox.policies(self.cfg, self.ws)`
  - `ctx.llm(...)` is now also called with `sandbox=ctx.session_sandbox`

- [ ] **Step 1: Write the failing tests**

```python
def test_session_argv_and_env(self):
    cmd = ["claude", "-p"]
    self.assertEqual(llm.session_argv(cmd, self.ws, None), cmd)
    self.assertIsNone(llm.session_env(None))
    pol = sandbox.Policy((), (), True)
    self.assertEqual(llm.session_argv(cmd, self.ws, pol), sandbox.wrap(cmd, cwd=self.ws, policy=pol))
    with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "x", "ANTHROPIC_API_KEY": "k"}):
        env = llm.session_env(pol)
    self.assertNotIn("GITHUB_TOKEN", env); self.assertEqual(env["ANTHROPIC_API_KEY"], "k")

def test_call_passes_session_sandbox(self):      # in the existing nodes test class
    # ctx with cfg["sandbox"] = {"mode": "bwrap", ...}; FakeLLM records kwargs
    nodes.call(ctx, state, "research", "research", schema, ["Read"])
    self.assertIs(fake.calls[-1]["sandbox"], ctx.session_sandbox)
    self.assertTrue(ctx.session_sandbox.network)

def test_load_config_rejects_bad_sandbox(self):
    # config file with [sandbox] mode = "docker" → SystemExit mentioning "sandbox"
```

Make `FakeLLM` accept and record a `sandbox` keyword if it does not already take `**kwargs`.

- [ ] **Step 2: Run to verify they fail**

Run: `python3 -m unittest discover -s tests 2>&1 | tail -15` → the three new tests fail (`session_argv` missing; `sandbox` key missing; no SystemExit).

- [ ] **Step 3: Implement**

- `llm.py`: add the two helpers; `claude_runner` uses them for `Popen(argv, env=env, ...)`. The log file and error strings must not contain the argv.
- `cli.py`: `load_config` calls `sandbox.policies(cfg, Path("/"))` wrapped to `sys.exit(f"[sandbox] {e}")` on `ValueError`. Where a run starts (new and resume), when `cfg["sandbox"]["mode"] == "bwrap"` and `sandbox.available()` returns a reason, `sys.exit(f"sandbox mode is 'bwrap' but bwrap is not usable: {reason}. Fix it or set [sandbox] mode = \"off\".")`. Also `sys.exit` on the `ValueError` from the workspace-covering check, raised by calling `sandbox.wrap(["true"], cwd=ws, policy=p)` once for each policy at startup.
- `nodes.call`: pass `sandbox=ctx.session_sandbox`.
- `config.toml`, after the `use_plugin` block:

```toml
# OS-level sandbox for everything a build runs (agent sessions, tests, holdout scenarios).
#   bwrap  read-only filesystem, writable workspace, masked secrets; the run refuses to start if bwrap is unusable
#   off    no sandbox
[sandbox]
mode = "bwrap"
deny_read = ["~/.ssh", "~/.aws", "~/.gnupg", "~/.docker", "~/.kube", "~/.netrc", "~/.git-credentials", "~/.config/gh", "~/.config/gcloud"]
session_writable = ["~/.claude", "~/.claude.json"]       # the session's login and transcripts
command_writable = ["~/.cache", "~/.npm", "~/.cargo", "~/go", "~/.local/share/uv"]   # toolchain caches
command_network = false                                  # tests and holdout scenarios run offline
```

- [ ] **Step 4: Run the suite**

Run: `python3 -m unittest discover -s tests 2>&1 | tail -4` → OK.

- [ ] **Step 5: Commit** (stage only this plan's `config.toml` hunk)

```bash
git add factory/llm.py factory/cli.py factory/nodes.py tests/test_factory.py
git commit -m "feat: run agent sessions inside the sandbox"
```

---

### Task 3: Sandbox the test gate and holdout scenarios

**Files:**
- Modify: `factory/gate.py` (`run_cmd`, `run_gate`), `factory/holdout.py` (`_exec`, `_run_one`, `run_scenarios`), `factory/nodes.py` (`gate`, `run_holdouts`)
- Test: `tests/test_factory.py`

**Interfaces:**
- Consumes: `sandbox.Policy`, `sandbox.wrap`, `sandbox.scrub_env`, `Ctx.command_sandbox`
- Produces:
  - `gate.run_cmd(cmd: str, ws: Path, timeout: int, sandbox: Policy | None = None) -> tuple[int, str]`
  - `gate.run_gate(ws, *, min_count, timeout, contract_sha=None, sandbox: Policy | None = None)`
  - `holdout.run_scenarios(ws, scenarios, timeout, sandbox: Policy | None = None)`

With a policy, the command runs as `sandbox.wrap(["sh", "-c", cmd], ...)` with `shell=False` and `env=sandbox.scrub_env(...)` plus the variables each runner already adds (`CI`, `NO_COLOR`, `FORCE_COLOR`, `HOLDOUT_TMP`). Without one, behaviour is byte-for-byte what it is today.

- [ ] **Step 1: Write the failing tests** (all `skipUnless` bwrap is usable, except the last)

```python
def test_gate_cmd_sandboxed(self):
    secret = self.d / "secret"; secret.mkdir(); (secret / "s").write_text("TOP")
    pol = sandbox.Policy((secret,), (), False)
    code, out = gate.run_cmd(f"cat {secret}/s; touch {self.d}/escaped; echo done", self.ws, 20, sandbox=pol)
    self.assertNotIn("TOP", out); self.assertFalse((self.d / "escaped").exists())
    self.assertEqual(gate.run_cmd("echo $GITHUB_TOKEN-x", self.ws, 20, sandbox=pol)[1].strip(), "-x")  # with GITHUB_TOKEN patched into os.environ

def test_gate_timeout_kills_sandboxed_children(self):
    marker = self.ws / "alive"
    code, out = gate.run_cmd(f"(sleep 3; touch {marker}) & sleep 60", self.ws, 1, sandbox=pol)
    self.assertEqual(code, 124); time.sleep(4); self.assertFalse(marker.exists())

def test_scenario_files_visible_in_sandbox(self):
    sc = valid_scenario(cmd="cat $HOLDOUT_TMP/in.txt", files={"in.txt": "hello"},
                        expect={"exit_code": 0, "stdout": "hello"})
    res = holdout.run_scenarios(self.ws, [sc], 20, sandbox=pol)
    self.assertTrue(res[0]["passed"])

def test_scenario_cannot_read_store_or_use_network(self):
    # pol denies a fake store dir holding scenarios.json; scenario cmd `cat <store>/scenarios.json` exits non-zero;
    # scenario cmd opening a socket to 1.1.1.1:53 exits non-zero

def test_gate_and_holdouts_receive_command_sandbox(self):   # not skipped; patch gate.run_gate / holdout.run_scenarios
    # nodes.gate(ctx, state) and nodes.run_holdouts(ctx, state, "review") pass sandbox=ctx.command_sandbox
```

Use the scenario-building helper the holdout tests already have in place of `valid_scenario`.

- [ ] **Step 2: Run to verify they fail**

Run: `python3 -m unittest discover -s tests 2>&1 | tail -15` → `TypeError: ... unexpected keyword argument 'sandbox'`.

- [ ] **Step 3: Implement**

`holdout._run_one` passes its fixture directory as `extra_writable=(tmp,)`. Keep the existing output caps, `RLIMIT_FSIZE`, and `killpg` in `finally`. A `ValueError` from `wrap` is not caught here (startup already validated the policy).

- [ ] **Step 4: Run the suite**

Run: `python3 -m unittest discover -s tests 2>&1 | tail -4` → OK, with the count of skipped tests stated.

- [ ] **Step 5: Commit**

```bash
git add factory/gate.py factory/holdout.py factory/nodes.py tests/test_factory.py
git commit -m "feat: run the test gate and holdout scenarios inside the sandbox"
```

---

### Task 4: `sandbox-check`, README, and a real tracer build

**Files:**
- Modify: `factory/cli.py` (subcommand), `README.md`
- Test: `tests/test_factory.py`

**Interfaces:**
- Consumes: `sandbox.policies`, `sandbox.wrap`, `sandbox.available`
- Produces: `cli.sandbox_check(cfg: dict, ws: Path) -> list[tuple[str, bool]]` and the command `bin/factory sandbox-check`, which prints one `ok`/`FAIL` line per probe and exits 1 if any failed.

Probes, each run through the real wrapper in a temporary workspace: session policy — every existing `deny_read` path lists as empty or unreadable; write outside the workspace fails; write inside succeeds. Command policy — the same three, plus a TCP connect to `1.1.1.1:53` fails when `command_network` is false.

- [ ] **Step 1: Failing test**

```python
@unittest.skipUnless(sandbox.available() is None, "bwrap not usable here")
def test_sandbox_check_all_ok(self):
    cfg = {"use_holdouts": True, "holdout_dir": str(self.d / "hold"),
           "sandbox": {"mode": "bwrap", "deny_read": [str(self.d / "secret")],
                       "session_writable": [], "command_writable": [], "command_network": False}}
    (self.d / "hold").mkdir(); (self.d / "secret").mkdir(); (self.d / "secret" / "s").write_text("x")
    results = cli.sandbox_check(cfg, self.ws)
    self.assertTrue(results); self.assertTrue(all(ok for _, ok in results), results)

def test_sandbox_check_off(self):
    self.assertEqual(cli.sandbox_check({"sandbox": {"mode": "off"}}, self.ws), [])
```

- [ ] **Step 2: Run to verify it fails** → `AttributeError: ... sandbox_check`.

- [ ] **Step 3: Implement the function and subcommand; run the suite** → OK.

- [ ] **Step 4: README**

Replace the "not a sandbox" paragraph (near line 84) and the "Secrecy is by placement" sentence (near line 110) with a "Sandbox" section: what is wrapped, the two policies, the `[sandbox]` keys, `bin/factory sandbox-check`, the fail-closed rule, and the three known limits from the top of this plan, verbatim in meaning. State why the built-in Claude Code sandbox is not used (the measured failure above).

- [ ] **Step 5: Commit**

```bash
git add factory/cli.py README.md tests/test_factory.py
git commit -m "feat: sandbox-check command and sandbox documentation"
```

- [ ] **Step 6: Verify on the real machine** (operator, outside any nested sandbox)

Run: `./bin/factory sandbox-check` → every line `ok`, exit 0.
Run: `./bin/factory new --profile cheap --slug tracer-sandbox "a CLI that converts CSV to JSON"`.
Expected: SHIPPED. Then confirm: the report's holdout line shows scenarios ran; `grep -c "Read-only file system\|Permission denied\|No such file" runs/tracer-sandbox/.factory/logs/*` and the `denials` list in `state.json` are reviewed for toolchain paths that need adding to `command_writable`; no file was created outside `runs/tracer-sandbox`, the holdout store and the writable cache paths.
If the build fails because a toolchain needs a path, add it to `command_writable`, record it in the README, and rerun. Record the outcome (cost, pass rate, any paths added) in the commit body of a final `docs:` commit.

---

## Revision 2: fixes from the independent review

The review of Tasks 1–4 confirmed escapes through orchestrator-run git, `/run` sockets, the operator's writable `~/.claude` and caches, Claude Code's own transcripts, symlinked issue files, and unmasked credentials elsewhere in `$HOME`. A deny-list over the real home cannot be made complete, so the design changes to **a private home per run**. Measured on this machine: `bwrap --overlay-src X --tmp-overlay X` works; a `claude -p` session with a private directory bound over `$HOME`, `/run` hidden except `/run/systemd/resolve`, `.git` read-only, `--no-session-persistence`, and a copied credentials file logged in and ran tools.

### Design (supersedes the two-list design above)

`Policy` becomes:

```python
@dataclass(frozen=True)
class Policy:
    home: Path                      # private directory bound over the real $HOME
    home_readable: tuple[Path, ...] # real paths re-exposed read-only (toolchains, the claude binary, the factory plugin)
    deny_read: tuple[Path, ...]     # extra masks, for paths outside $HOME
    writable: tuple[Path, ...]      # extra read-write binds (default none)
    network: bool
    ephemeral: bool = False         # workspace and home become tmp-overlays: nothing written survives
```

`wrap` argv order, exactly:
1. `bwrap --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp --tmpfs /run`; when `network` and `/run/systemd/resolve` exists, `--ro-bind` it onto itself (DNS).
2. Home: `--bind <home> <real $HOME>`; when `ephemeral`, `--overlay-src <home> --tmp-overlay <real $HOME>` instead.
3. `--ro-bind p p` for each existing `home_readable`.
4. `--bind p p` for each existing `writable` and `extra_writable`.
5. Workspace: `--bind ws ws`, then `--ro-bind ws/.git ws/.git` when it exists; when `ephemeral`, `--overlay-src ws --tmp-overlay ws` instead.
6. Masks for each existing `deny_read` (as today).
7. `--unshare-net` unless `network`; `--unshare-pid --die-with-parent --chdir ws -- cmd`.

`ValueError` when a deny path covers the workspace, the private home, or a writable path; and when the private home is inside the workspace.

`available()` must also prove tmp-overlay works (add `--overlay-src /usr --tmp-overlay /mnt`-style probe on a temp dir); otherwise it returns the reason.

`policies(cfg, ws)`:
- private home = `<state_dir>/<ws.name>/home` (`state_dir` from `[sandbox]`, default `~/.local/state/software-factory/sandbox`).
- `home_readable` = config list + `ROOT/"plugin"` + `ROOT/"mcp"`.
- `deny_read` = config list + `holdout_dir` **always** (even when `use_holdouts` is false).
- session: `network=True`; command: `network=command_network`.
- Config keys `session_writable` and `command_writable` are removed. New `config.toml` block:

```toml
[sandbox]
mode = "bwrap"
state_dir = "~/.local/state/software-factory/sandbox"   # one private home per build lives here
# Real paths under your home that a build may read (never write). Everything else in ~ is invisible.
home_readable = ["~/.local/bin", "~/.local/share/claude", "~/.nvm", "~/.cargo/bin", "~/.rustup", "~/.pyenv", "~/.bun", "~/.deno", "~/go/bin", "~/.local/share/uv/python", "~/.gitconfig"]
deny_read = []            # extra paths outside ~ to hide
extra_writable = []       # extra paths a build may write
command_network = false   # tests and holdout scenarios run offline
```

### Task R1: private home, `/run`, read-only `.git`, overlay (factory/sandbox.py, config.toml, tests)

- Rewrite `Policy`, `wrap`, `available`, `policies` as above; update every existing sandbox test to the new shape.
- Add `SESSION_ENV_KEEP = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")`.
- **Fixtures for enforcement tests live under the real home**, not `/tmp` (which the sandbox replaces): `tempfile.mkdtemp(dir=Path.home() / ".cache")`, removed in `addCleanup`. Required real-bwrap tests, each of which must fail when its argv piece is removed (verify by temporarily removing the piece; report each):
  - a file in the real home (outside `home_readable`) is not visible; a `home_readable` file is readable and not writable;
  - a write under `~` lands in the private home, not the real one;
  - `ls /run` shows no `docker.sock` and no `user/`;
  - `git config core.fsmonitor x` and `touch .git/hooks/post-commit` fail inside the workspace; a normal workspace write succeeds;
  - with `ephemeral=True`, a workspace write and a home write succeed inside and are absent afterwards on the host; `extra_writable` content does persist;
  - network: a TCP connect fails without `network`.
- Commit: `fix: private home, hidden /run, read-only .git and overlay mode for the sandbox`.

### Task R2: session home lifecycle and holdout isolation (factory/llm.py, factory/nodes.py, factory/sandbox.py)

- `sandbox.prepare_session_home(home: Path, env: dict) -> None`: remove `home/.claude` and `home/.claude.json`; create `home/.claude` (0700); unless `env` has one of `SESSION_ENV_KEEP`, write `home/.claude/.credentials.json` (0600) containing **only the `claudeAiOauth` key** of the real `~/.claude/.credentials.json` (never `mcpOAuth`); raise `ValueError("no Claude login found: ...")` if neither exists.
- `sandbox.clear_session_home(home: Path) -> None`: remove `home/.claude` and `home/.claude.json`.
- `claude_runner` with a policy: prepare before, clear in `finally`. So tests, scenarios and later sessions never see credentials or transcripts.
- `build_cmd(..., persist: bool = True)`: adds `--no-session-persistence` when false. `nodes.call(..., private: bool = False)`: when true passes `persist=False` and, when sandboxed, a policy whose `home` is a fresh `tempfile.mkdtemp(dir=<state_dir>/<slug>)` deleted afterwards. The `holdout` node calls with `private=True` (so nothing the holdout session wrote to its home or transcript is ever visible to a later session; this also closes the transcript leak with `mode = "off"`).
- Tests: prepared file has only `claudeAiOauth`; env token → no file; clear runs even when the session raises/times out (patch `subprocess.Popen`); holdout call gets `persist=False` and a home different from `ctx.session_sandbox.home` that no longer exists after the call; `build_cmd(persist=False)` contains the flag.
- Commit: `fix: per-session Claude home and isolated holdout sessions`.

### Task R3: scenarios run ephemeral; gate unchanged in shape (factory/holdout.py)

- `run_scenarios(..., sandbox=pol)` runs each scenario under `dataclasses.replace(pol, ephemeral=True)` with the fixture dir as `extra_writable`.
- Tests (real bwrap): a scenario whose command writes `node_modules/.leak` (gitignored) and `~/.cache/leak` leaves neither on the host; `files` expectations in `$HOLDOUT_TMP` still pass; the timeout test starts its survivor with `setsid sh -c '...' &` and asserts it is dead.
- Add to `prompts/holdout.md`: scenario commands run against a throwaway copy of the workspace; anything a scenario must inspect afterwards has to be written under `$HOLDOUT_TMP`.
- Commit: `fix: run holdout scenarios against a throwaway overlay`.

### Task R4: orchestrator-side hardening (factory/gitops.py, factory/gate.py, factory/nodes.py)

- `gitops.git` always passes `-c core.fsmonitor=false -c core.hooksPath=/dev/null` (applies with the sandbox off too). Test: a workspace whose `.git/config` sets `core.fsmonitor` to a script and has a `post-commit` hook → after `gitops.changed_files` and `gitops.commit`, neither ran (marker file absent).
- `gate.escaping_symlinks(ws) -> list[str]`: symlinks under `ws` (skipping `PRUNE` dirs) whose resolved target is outside `ws`. `gate.tampered` reports them as tamper (`"symlink leaves the workspace: ..."`), so the attempt is discarded. Test with a link to a file outside and a harmless in-workspace link.
- Orchestrator reads/writes of agent-controlled paths refuse symlinks and anything resolving outside the workspace: `list_issues`, `set_status`, `require`, and the holdout node's read of `scenarios.json`, via one helper `nodes.inside(ws, path) -> Path` raising `NodeError`. Test: `issues/002-x.md` symlinked to an outside file is neither read into a prompt nor written through.
- Commit: `fix: neutralise git hooks and refuse symlinks leaving the workspace`.

### Task R5: sandbox-check, README, fail-closed tests (factory/cli.py, README.md)

- `sandbox_check` probes the new guarantees (real-home marker invisible, `/run/docker.sock` absent, `.git` write refused, write outside refused, workspace write ok, command network refused — and a missing `python3` counts as FAIL, not ok; ephemeral write does not persist). It prints probe names only, never the holdout store path.
- Tests for `check_sandbox` exits with `sandbox.available` patched to return a reason, and with a workspace under a denied path.
- README "Sandbox" section and this plan's "Known limits" rewritten for the private-home design. Remaining limits to state: a session holds the Claude OAuth token and has network; `/proc/1/cmdline` shows mount paths; Linux only; a toolchain living elsewhere in `~` must be added to `home_readable`.
- Commit: `fix: sandbox-check and docs for the private-home sandbox`.

---

## Revision 3: fixes from the second review

The second review confirmed the eight earlier escapes are closed (one partially) and found one blocker and two majors, all of one kind: **state the agent can write that something more trusted later reads or runs without it being visible in the repo**. The rule for this revision: the gate, the scenarios and the reviewer depend only on the committed workspace and read-only toolchains; the orchestrator's own state lives where no sandboxed process can see it.

### Decisions

- **Orchestrator state leaves the workspace when the sandbox is on.** `Ctx.run_dir` = `<state_dir>/<slug>/run` (sandbox on) or `ws/.factory` (sandbox off, unchanged). `state.json`, its tmp file, the lock and `logs/` all derive from `run_dir`. It sits under the real home, so no sandboxed process can see or forge it. With the sandbox on, `resume` of a build whose `run_dir` has no `state.json` but whose workspace has `.factory/state.json` exits with: `this build was started without the sandbox; resume it with [sandbox] mode = "off" or start a new build`. `.factory/contract.json` and `.factory/holdout/` stay in the workspace (agent-written, already hash-pinned / moved out).
- **`Policy.home` becomes `Path | None`.** `None` means `--tmpfs <real $HOME>`: an empty home that vanishes. The command policy (gate and scenarios) uses `None`, so nothing a session or an earlier test run planted in a home can reach a test run. Toolchains still come from `home_readable`.
- **`command_cache`** (new `[sandbox]` key, default `[]`): paths relative to the home, e.g. `".cargo/registry"`. Each one that exists in the build's private home is bound **read-only** into the command sandbox's home. Documented trade-off: offline tests can use a dependency cache a session filled, at the cost of trusting its contents.
- **`PATH` is filtered** for every sandboxed process: an entry under the real home is dropped unless it is inside a `home_readable` path. Sandboxed processes also get `PYTHONNOUSERSITE=1` and `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_SYSTEM=/dev/null`.
- **The reviewer gets a fresh home** (`private=True`), like the holdout session, so a planted `~/.config/git/config` or `~/.bashrc` cannot blind it.
- **The private home is wiped at `intake`**, alongside the holdout store reset.
- **The holdout session cannot leave anything in the workspace except its scenario file**: it runs with the workspace as a tmp-overlay and only `.factory/holdout/` bound writable (`Policy.ephemeral=True` plus an `extra_writable` under the workspace, which `wrap` must bind *after* the workspace mount).
- **Nested git repositories are tamper.** Any `.git` entry below the top level is removed before the orchestrator runs git, and reported as tamper by the gate when outside the pruned directories.

### Task S1: sandbox module (factory/sandbox.py, config.toml)

- `Policy.home: Path | None`; `wrap` emits `--tmpfs <real home>` for `None`. New field `home_cache: tuple[tuple[Path, str], ...] = ()` (source in the private home, relative destination) emitted as `--ro-bind src <real home>/<rel>` after the home mount, only for existing sources.
- `extra_writable`/`writable` paths under the workspace are bound after the workspace mount; others stay where they are.
- Deny masks for paths under the real home are skipped (the home mount already hides them). Test: after `mv`-ing the parent of the store path inside the private home and replacing it with a file, the next `wrap`ped command still starts, and its output does not contain the store path.
- `sandbox.env(policy, base, *, keep=()) -> dict`: `scrub_env` + PATH filter + the three variables above. `llm.session_env`, `gate.run_cmd`, `holdout._exec` use it.
- `policies`: command policy has `home=None` and `home_cache` built from `command_cache`; session policy as before. Reject absolute or `..` entries in `command_cache`.
- Real-bwrap tests, each mutation-checked: a file written to `~` by a session-policy command is not visible to a command-policy command; a `command_cache` path is visible and read-only there; a shim `python3` in a private-home directory that is on `PATH` is not what `python3` resolves to in either policy; a `zz.pth` in the private home's user site does not run under the command policy; `git config --global diff.external /bin/true` under the session policy does not change `git diff` output in a later session-policy command (`GIT_CONFIG_GLOBAL`).
- Commit: `fix: empty home for tests and scenarios, filtered PATH, safe git and python env`.

### Task S2: orchestrator state out of the workspace (factory/cli.py, factory/nodes.py, README paths)

- `Ctx.run_dir` as decided; `state_path`, `log_dir`, the lock, `run.log` derive from it. `status`/`report`/any command that reads state uses `run_dir`. The resume refusal above.
- `intake` wipes `<state_dir>/<slug>/home`.
- `sandbox.write_confined` and `nodes.inside`: open with `O_NOFOLLOW | O_NONBLOCK` and require `S_ISREG` (a FIFO, device or directory at the path is refused with `NodeError`/skipped, never opened blocking). `list_issues` ignores non-regular files and logs them once.
- Tests: with the sandbox on, a sandboxed command cannot see or write `state.json` (real bwrap); a workspace `.factory/state.json` planted by "the agent" is ignored on resume; the resume refusal message; FIFO at `issues/003-x.md` does not hang (run the call under a 5 s alarm); **the `is_symlink()` check in `inside()` now has a test that fails when the check is removed** (mutation-verify).
- Commit: `fix: keep orchestrator state outside the sandboxed workspace`.

### Task S3: session homes (factory/llm.py, factory/nodes.py, factory/sandbox.py)

- `review` calls with `private=True`.
- Holdout session: workspace overlay with only `.factory/holdout/` writable (create the directory before the session). Test (real bwrap, FakeLLM replaced by a callable that runs a shell command under the policy it was given): a file the "holdout session" writes to `node_modules/x` or `notes.txt` is absent afterwards; `.factory/holdout/scenarios.json` is present.
- `prepare_session_home` / `clear_session_home`: removal chmods and retries on `PermissionError`; any `OSError` from prepare becomes a failed `LLMResult` (not a crash); clear failing is logged and retried at the next prepare, and the credentials file is removed first, on its own, before the rest of the tree.
- README: recommend `CLAUDE_CODE_OAUTH_TOKEN` (from `claude setup-token`) for unattended use, and say why (a token refreshed inside a session is discarded with the session home).
- Commit: `fix: fresh home for the reviewer and a write-confined holdout session`.

### Task S4: nested repositories and venv links (factory/gitops.py, factory/gate.py)

- `gitops.nested_repos(ws) -> list[str]`: every `.git` file or directory below the top level (full walk, top-level `.git` excluded). `gitops.strip_nested(ws)` removes them; `gitops.git` passes `-c diff.ignoreSubmodules=all`; `commit`, `discard_uncommitted`, `added_lines`, `changed_files`, `modified_test_files` strip first. `gate.tampered` reports nested repos outside `PRUNE` as tamper (`"nested git repository: ..."`) and strips all.
- Test, reproducing the review's exploit without bwrap: a nested repo with a committed file, `* filter=pwn` in its `.gitattributes`, `filter.pwn.clean` writing a marker, file modified → after `gitops.added_lines`, `gitops.commit` and a gate run, the marker does not exist and the nested `.git` is gone; an empty nested repo does not make `git add -A` raise.
- `gate.escaping_symlinks` skips directories containing `pyvenv.cfg`. Test: after `python3 -m venv venv` the gate is not tamper.
- Commit: `fix: remove nested git repositories and allow virtualenv links`.

### Task S5: sandbox-check, README, known limits

- `sandbox-check` adds probes: command home is empty; orchestrator state invisible; PATH has no private-home entries.
- README and this plan's "Known limits": add that tests needing a home-directory dependency cache must list it in `command_cache`; rotating OAuth refresh; state now lives under `state_dir`.
- Commit: `docs: sandbox revision 3`.

## Revision 4: the orchestrator's git runs sandboxed

Four review rounds kept finding the same class of problem: the orchestrator's own git ran unsandboxed on a tree
the agent controls (hooks, fsmonitor, nested-repo clean filters, `.gitmodules`, pathspec magic in names), and each
instance was patched on its own. The patches stay (`-c core.fsmonitor=false`, `core.hooksPath=/dev/null`,
`--literal-pathspecs`, `--ignore-submodules=all`, `strip_nested`, `sweep`); this revision adds containment underneath.

- `sandbox.Policy.git_writable` and `sandbox.git_policy(command)`: the command policy with `.git` writable, no
  network, an empty tmpfs home and no cache. `Ctx.git_sandbox` exposes it; `cli.run` calls `gitops.configure(policy,
  required=mode == "bwrap")` after the sandbox check, and `gitops.git` wraps its argv and uses `sandbox.env` when a
  policy is set. With none set the argv is byte-identical to before; with `required` and none set it raises
  `RuntimeError` (a node turns that into a retryable `NodeError`).
- Identity: the empty home hides the operator's global config, so `user.name`/`user.email` are read once on the host
  (`git config --global --get`, `cwd="/"`) and passed as `-c` on every sandboxed call, with the old fallbacks.
- `wrap` errors from a policy that does not fit surface as a generic `RuntimeError`; `bwrap:` stderr lines are
  dropped from git error messages.
- `gate.tampered` opens directories (chmod only, `gitops.open_directories`) before the contract check, so a mode-000
  `.factory` cannot hide it; removal of FIFOs and the like stays after it.
- `sandbox-check` probes that raw git under the git policy, with a planted `core.fsmonitor` script, cannot write
  outside its repository.

## Revision 5: mechanisms, not cases

Five review rounds kept finding two classes of bug and every point fix caused a regression, so this revision
fixes the mechanism. **Class A**: orchestrator file operations in agent-writable trees (the workspace, the private
home) followed agent-made symlinks or choked on agent-made entries. **Class B**: agent-controlled bytes or files
raised an uncaught exception in the orchestrator, sometimes before a cleanup that enforces a guarantee, sometimes
permanently (every resume hit it again).

- `factory/safefs.py` is the only way the orchestrator reads, writes, deletes, lists or stats below a trusted root
  that an agent can write: every component is opened with `O_NOFOLLOW | O_DIRECTORY` fds, `remove` unlinks links
  themselves and uses fd-based `rmtree` (opening up read-only directories and retrying), `read` refuses non-regular
  files and decides the size refusal from `fstat` before reading (never more than cap+1 bytes), `write` replaces a
  link/FIFO/directory instead of writing through it. `text`/`fsname` make any name safe for a UTF-8 sink; raw names
  stay raw wherever they address a file. `sandbox.read_regular_bytes`, `write_confined`, `_remove`, `_rmtree` and
  `nodes`' own readers are gone (thin `nodes.inside`/`read_regular`/`put` wrap it for `NodeError`).
- The Claude config no longer lives in the persistent private home. `prepare_session_home` makes a fresh directory the
  orchestrator owns (`<state_dir>/<slug>/claude-cfg-*`: `.claude/` with the login copy and an empty `claude.json`);
  `Policy.session_config` makes `wrap` bind them over `~/.claude` and `~/.claude.json`; `clear_session_home` removes
  that directory by its own path. The home only gets its mount points made real (lstat + unlink of the entry itself).
  Leftover `claude-cfg-*` from a crashed run are removed at the next prepare.
- Sanitising at the source and the sinks: `ctx.log`, prompt construction, `failure_signature`, gate reasons and
  checkpoints use `text`; `gate.run_cmd`, session output and holdout output decode with `backslashreplace`.
- Guarantee-enforcing cleanup first and unskippable: `gate.purge` (sweep, protected paths, escaping links, oversized
  files, nested repos; de-duplicated, tolerant, first error raised after all were tried) runs before any logging in
  `nodes.gate` and `nodes.discard`, and again in a `finally`.
- `graph.Graph.run` treats any `Exception` from a node as a bounded retry (then a clean FAILED with a checkpoint);
  `KeyboardInterrupt` checkpoints and propagates.
- Bad issue files (symlink, non-regular, over the cap) are skipped, logged once and listed in the report.
- Orchestrator git passes `--attr-source=<empty tree>`. Verified on this machine's git 2.53: with a committed
  `.gitattributes` (`working-tree-encoding=UTF-16`, `filter=`, `eol=crlf`) `add`, `commit`, `diff`, `status`,
  `reset --hard`, `ls-files` all ignore it, so no tamper rule for `.gitattributes` is needed. Every call has a 300 s
  timeout with a process-group kill; oversized files (> 100 MB by `st_size`) are tamper.
- One commit helper (`nodes.commit`) runs the protected-path / escaping-link / nested-repo / size check before every
  commit a node makes and refuses (discard + `NodeError`). Allow patterns (`issues/*.md`) match a single path segment.
- `fresh_holdout_dir` removes `.factory/holdout` entirely. The git policy binds `.git/hooks` and `.git/config`
  read-only once they exist. `holdout._check` reads `$HOLDOUT_TMP` files through `safefs`.
- Not changed: files the orchestrator owns outright (holdout store, run_dir under `state_dir`, `config.toml`, prompts,
  sandbox-check scratch dirs) are still read and written with plain `pathlib`; `os.walk` in the gate never follows
  links and its raw names are only sanitised where they become text.
- Known risk: `~/.claude.json` is now a bind-mounted single file, so a program that replaces it by rename gets
  `EBUSY`; not verifiable without running the real `claude`.

## Revisions 6-8

- Round 6: the review fix loop survives ignored plants; holdouts are never skipped because setup failed, only for a
  writer that actually ran; the run cap discards red work instead of committing it.
- Round 7: every sandboxed process gets a private IPC namespace and a fresh, empty session keyring.
- Round 8: the gate and scenarios never run stale bytecode (caches cleared, no new bytecode written); tree removal is
  linear in depth; sweep strips overlay xattrs and opens closed files.
- A session result is believed only when untampered: exit 0, one JSON document, a finite cost above zero.
- Budget rule: a session is charged the cost it reported (clamped to [0, budget]) even when it failed; the whole
  budget only when no trustworthy cost exists (timeout, non-JSON, several documents, missing or invalid cost).
- The implement node lists open issues after discarding red work at the run cap.

### Superseded: tamper detection (Revisions 5-8)

The tamper-detection parts of Revisions 5-8 (the workspace walks for protected paths, escaping links and oversized
files, `gate.purge`, the staged check, the bytecode purge, the ignored-file listing and the `.gitignore` rules) are
superseded by `2026-11-14-clean-export-verification.md`: the gate and every judge run on exports of git trees that are
checked as data, and those functions no longer exist. What those revisions say about `safefs`, session homes, the IPC
namespace and keyring, result and budget rules still stands.
