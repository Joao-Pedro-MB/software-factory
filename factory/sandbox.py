"""OS-level sandbox: every process the orchestrator starts for a build runs inside `bwrap`.

The filesystem is read-only except the workspace and a short list of writable paths; denied paths
are masked with an empty tmpfs (or /dev/null for a file). This module only builds argv and
policies; callers decide when to wrap. Never log the argv: it names the holdout store.
"""
from __future__ import annotations

import dataclasses
import errno
import hashlib
import json
import ctypes
import math
import os
import platform
import re
import shutil
import signal
import sys
import stat
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

from . import egress, safefs, treecheck
from .graph import MachineStopped, NodeError
from .safefs import MAX_READ, covers as _covers

ROOT = Path(__file__).resolve().parent.parent
SESSION_ENV_KEEP = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")
MODES = ("off", "bwrap")
DEFAULT_STATE_DIR = "~/.local/state/software-factory/sandbox"
_SECRET_WORDS = ("TOKEN", "SECRET", "PASSWORD", "CREDENTIAL")
_ALWAYS_DROPPED = ("SSH_AUTH_SOCK", "DBUS_SESSION_BUS_ADDRESS", "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "DOCKER_CERT_PATH")
_REMOVED_KEYS = ("session_writable", "command_writable")
DNS_DIR = Path("/run/systemd/resolve")
REAL_CREDENTIALS = Path.home() / ".claude" / ".credentials.json"


LOGIN_MARGIN_S = 300   # a session is not started with a stored login that expires within its timeout plus this


class LoginExpiring(MachineStopped):
    """The stored login is expired or would expire while a session runs; see `login_problem`. `waitable`: the run may wait the lapse
    out and renew the login (`loginwait`) instead of stopping. `valid_for`: the seconds the refused session (or the node's sessions, for a
    preflight) needed the login to outlast: the wait is bounded by it, not by the graph node's own timeout."""
    waitable = True

    def __init__(self, *args: object, valid_for: float | None = None):
        super().__init__(*args)
        self.valid_for = valid_for


class _Sink:
    def write(self, _: str) -> int:
        return 0


def read_login(real: Path | None = None) -> dict | None:
    """The top-level JSON object of the credentials file (`real`, default `REAL_CREDENTIALS`), or None when it is
    missing, not a regular file, larger than `MAX_READ`, not JSON, nested so deeply that the parser gives up or
    that it cannot be written back (RecursionError), or not an object: the same "unknown" as an unreadable file. At most `MAX_READ + 1` bytes are
    read, and a FIFO is never waited on. A link is followed (dotfile managers make it one)."""
    path = REAL_CREDENTIALS if real is None else real
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            data = os.read(fd, MAX_READ + 1)
        finally:
            os.close(fd)
        if len(data) > MAX_READ:
            return None
        top = json.loads(data)
        if isinstance(top, dict):   # exactly what `prepare_session_home` writes: a login that cannot be is unknown too
            json.dump({"claudeAiOauth": top.get("claudeAiOauth")}, _Sink())
    except (OSError, ValueError, RecursionError):
        return None
    return top if isinstance(top, dict) else None


def login_expiry(real: Path | None = None) -> float | None:
    """When the stored login lapses, in seconds since the epoch (`claudeAiOauth.expiresAt` is milliseconds), or None when there is no usable one."""
    oauth = (read_login(real) or {}).get("claudeAiOauth")
    exp = oauth.get("expiresAt") if isinstance(oauth, dict) else None
    if isinstance(exp, bool) or not isinstance(exp, (int, float)):
        return None
    try:   # a 400-digit integer is no float: OverflowError (an ArithmeticError), as is NaN's and inf's isfinite below
        return exp / 1000 if math.isfinite(exp) else None
    except (ArithmeticError, ValueError):
        return None


def login_problem(real: Path | None = None, *, within: float,
                  now: Callable[[], float] | None = None) -> str | None:
    """None, or a one-line refusal, when the stored login (`claudeAiOauth.expiresAt`, milliseconds since the epoch, in
    the credentials file `real`) expires within `within` seconds from `now()` or has expired. A session that starts
    with such a login refreshes it inside its own home, which rotates the refresh token and is then thrown away:
    every later session and the operator's own CLI are left with a dead one. A missing, unreadable or unparseable
    file, or no usable `expiresAt`, is not a problem here (the other checks report a missing login). No token value
    is ever read into the message."""
    exp = login_expiry(real)
    if exp is None:
        return None
    try:
        left = exp - (now or time.time)()
    except (ArithmeticError, ValueError):
        return None
    if left > within:
        return None
    mins = round(abs(left) / 60)
    unit = f"{mins} minute{'' if mins == 1 else 's'}"
    when = f"expires in {unit}" if left > 0 else f"expired {unit} ago"
    return (f"the stored Claude login {when}, and a session can run up to {round(within / 60)} minutes: run `claude` "
            "once outside the factory to refresh it, or set CLAUDE_CODE_OAUTH_TOKEN (from `claude setup-token`)")


@dataclass(frozen=True)
class Policy:
    home: Path | None                # private directory bound over the real $HOME; None: an empty tmpfs home
    home_readable: tuple[Path, ...]  # real paths re-exposed read-only (toolchains, the claude binary, the plugin)
    deny_read: tuple[Path, ...]      # extra masks, for paths outside $HOME
    writable: tuple[Path, ...]       # extra read-write binds
    network: bool
    ephemeral: bool = False          # workspace and home become tmp-overlays: nothing written survives
    home_cache: tuple[tuple[Path, str], ...] = ()   # (source in the private home, destination relative to $HOME), read-only
    git_writable: bool = False       # the workspace's .git stays writable (the orchestrator's own git must write it)
    session_config: Path | None = None   # a per-session directory the orchestrator owns: its `.claude` and `claude.json` are bound over ~/.claude and ~/.claude.json
    git_dir: Path | None = None      # an export's `.git`: this directory (the workspace's own), bound read-only over `<cwd>/.git`
    mask: tuple[Path, ...] = ()      # directories hidden by an empty tmpfs before anything else is mounted: what a bind or
                                     # an overlay needs below them (the cwd, the export root's writable bind) is mounted over it
    extra_env: tuple[tuple[str, str], ...] = ()   # variables the orchestrator sets (the release-age cut-off): they win over the caller's
    toolbox_bin: Path | None = None  # the `bin` of a stack's toolbox: first on PATH, whatever else is there (the toolbox itself is in
                                     # `home_readable`, so it is bound read-only). The command and session policies of a run that has one
    overlays: tuple[Path, ...] = ()   # directories mounted at their own paths as a throwaway overlay: the process sees what is in them and
                                     # writes to a layer of its own, gone with it (the mutation check's shared build cache, one layer per change)
    bind_over: tuple[tuple[Path, str], ...] = ()   # (a file outside, a path relative to the workspace): that file is bound read-only over the
                                     # workspace's file of that name, after the workspace is mounted (the mutation check runs a changed copy of one
                                     # source file this way, and the export itself is never written)
    binds: tuple[tuple[Path, str], ...] = ()   # (a directory outside, an absolute path inside): bound read-only right after the `/run` tmpfs
                                     # (a service's socket directory: `services.Running.bind`); a source reached through a link is refused
    memory_max: int = 0              # bytes: the most memory everything one wrapped command starts may hold together (0: no ceiling). See `memory_wrapped`
    egress: tuple[str, ...] = ()     # a session's allow-list of destination hosts (`[sandbox] egress`, canonical `host:port` entries): the session gets a network namespace of its own
                                     # and reaches only these through the orchestrator's proxy (`llm.claude_runner`, `factory/egress.py`). Empty: the host's network, as it always was
    stack_run: bool = False          # a command or a session of a build that has a stack: the operator's own variables that load code or change what a tool
                                     # runs (`stacks.env_dropped`) are not passed on, with or without a service, and a build without a service gets none of
                                     # the orchestrator's service variables either. Off: the environment is what it always was
    session_state: tuple[tuple[Path, str], ...] = ()   # (a directory the orchestrator made for this session, a path relative to $HOME): bound read-write there, over whatever the
                                     # private home holds at that name (a non-Claude CLI's configuration, credentials and history: `harnesses.Launch.state`)
    workspace_ro: bool = False       # the workspace itself is bound read-only (a session that may only read it, on a CLI whose own limits are not what is trusted); a `writable`
                                     # path inside it stays writable. No meaning with `ephemeral`, whose writes die with the process
    ca_cert_file: Path | None = None   # optional host CA bundle PEM file bound read-only into networked sandboxes (`/run/factory-ca.pem`) for corporate TLS proxies


CA_CERT_INSIDE = "/run/factory-ca.pem"
_CA_ENV_VARS = ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "PIP_CERT", "NODE_EXTRA_CA_CERTS", "GIT_SSL_CAINFO")


KEYCTL_NR = {"x86_64": 250, "aarch64": 219}   # the keyctl syscall number per machine type
KEYCTL_JOIN_SESSION_KEYRING = 1
PR_SET_PDEATHSIG = 1


def preexec(then=None):
    """A `preexec_fn` for every sandboxed Popen: the child leaves the orchestrator's session keyring for a new, empty
    anonymous one (`keyctl(KEYCTL_JOIN_SESSION_KEYRING, NULL)`), so nothing a process stores there can be read by a
    later one. `--unshare-ipc` does not cover keyrings. libc is loaded here, in the parent. RuntimeError when this
    machine type has no known syscall number (the sandbox then cannot be used); in the child a failed join raises,
    so the process never starts without it. `then`, if given, runs afterwards in the child."""
    nr = KEYCTL_NR.get(platform.machine())
    if nr is None:
        raise RuntimeError(f"no keyring isolation for machine type {platform.machine()!r}")
    libc = ctypes.CDLL(None, use_errno=True)
    syscall, prctl = libc.syscall, libc.prctl
    # Declared here, once, in the parent: ctypes would pass an undeclared integer as a C `int` and read the result as one. `syscall` is variadic
    # (`long syscall(long number, ...)`), so only the arguments this call passes are declared (the keyctl operation, and the NULL a `keyctl` join
    # takes as its second argument); `prctl` has a fixed signature. Setting these makes no call and takes no lock in the child.
    syscall.argtypes = [ctypes.c_long, ctypes.c_long, ctypes.c_void_p]
    syscall.restype = ctypes.c_long
    prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
    prctl.restype = ctypes.c_int
    parent = os.getpid()

    def child() -> None:
        if syscall(nr, KEYCTL_JOIN_SESSION_KEYRING, None) < 0:
            raise OSError(ctypes.get_errno(), "cannot join a new session keyring")
        # The child dies when the orchestrator does, however that happens (kill -9, the kernel's killer, a crash): `bwrap --die-with-parent` only ties bwrap to
        # its direct parent, which with a memory scope is a `sh` that would otherwise outlive the orchestrator. The setting is kept across the exec of
        # systemd-run, sh and bwrap (none is set-uid here; a set-uid or capability-raising program would clear it, and then only bwrap's own tie is left)
        # and is tied to the parent thread: the orchestrator starts its commands from one thread. A parent that died before this ran is seen by its pid.
        if prctl(PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0) < 0:
            raise OSError(ctypes.get_errno(), "cannot ask to die with the parent")
        if os.getppid() != parent:
            raise OSError(errno.ESRCH, "the orchestrator is gone")
        if then is not None:
            then()
    return child


ADD_KEY_NR = {"x86_64": 248, "aarch64": 217}


def seed_keyring():
    """For `sandbox-check` only: a function that, run in a child before `preexec()`'s, joins a named session keyring of
    its own and puts a key in it, so that a probe can tell whether the sandboxed process really got an empty one."""
    libc = ctypes.CDLL(None, use_errno=True)
    machine = platform.machine()

    def child() -> None:
        libc.syscall(KEYCTL_NR[machine], KEYCTL_JOIN_SESSION_KEYRING, b"factory-sandbox-check")
        libc.syscall(ADD_KEY_NR[machine], b"user", b"factory-sandbox-check", b"seed", 4, -3)
    return child


YAMA_PTRACE_SCOPE = Path("/proc/sys/kernel/yama/ptrace_scope")


def ptrace_scope_problem(path: Path = YAMA_PTRACE_SCOPE) -> str | None:
    """None when the kernel stops a process from attaching to one that is not its descendant (`ptrace_scope` is 1 or
    more), otherwise why not. Without it a tool process a session starts can ptrace the session's own process (or
    read `/proc/<pid>/mem`, `pidfd_getfd` its output) and replace the result it prints. A missing file (no Yama)
    counts as a problem."""
    try:
        scope = int(path.read_text().strip())
    except (OSError, ValueError):
        return "kernel.yama.ptrace_scope cannot be read (no Yama)"
    return None if scope >= 1 else f"kernel.yama.ptrace_scope is {scope}"


def _existing(paths) -> list[Path]:
    # a path that does not exist cannot be a bwrap mount point; skip it
    return [p for p in dict.fromkeys(q.resolve() for q in paths) if p.exists()]


def _no_symlinks(*paths: Path) -> None:
    """A bind source or destination must not pass through a symlink: the agent may have planted it, and bwrap
    would bind whatever it points at. The message names no path (the target can be outside the workspace)."""
    for p in paths:
        if p.resolve() != Path(os.path.abspath(p)):
            raise ValueError("writable path is reached through a symlink")


def wrap(cmd: list[str], *, cwd: Path, policy: Policy, extra_writable: tuple[Path, ...] = ()) -> list[str]:
    _no_symlinks(cwd, *policy.writable, *extra_writable, *([policy.session_config] if policy.session_config else []),
                 *([policy.git_dir] if policy.git_dir else []))
    cwd = cwd.resolve()
    real_home = Path.home().resolve()
    home = None
    if policy.home is not None:
        policy.home.mkdir(parents=True, exist_ok=True, mode=0o700)
        home = policy.home.resolve()
    deny = _existing(policy.deny_read)
    writable = _existing((*policy.writable, *extra_writable))
    if home is not None and _covers(cwd, home):
        raise ValueError(f"the private home {home} is inside the workspace {cwd}")
    for d in deny:
        if _covers(d, cwd):
            raise ValueError(f"deny_read path {d} covers the workspace {cwd}")
        if home is not None and _covers(d, home):
            raise ValueError(f"deny_read path {d} covers the private home {home}")
        for w in writable:
            if _covers(d, w):
                raise ValueError(f"deny_read path {d} covers the writable path {w}")
    for r in policy.home_readable:
        if home is not None and _covers(r.expanduser().resolve(), home):
            raise ValueError(f"home_readable path {r} covers the private home {home}")
    if policy.toolbox_bin is not None:   # no fallback to a tool of the same name that the host happens to have
        if not policy.toolbox_bin.is_dir():
            raise ValueError("the stack's toolbox is missing: install it with `bin/factory stacks install <stack>`")
        if any(_covers(d, policy.toolbox_bin.resolve()) for d in deny):
            raise ValueError("a deny_read path covers the stack's toolbox")

    argv = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
            "--tmpfs", "/tmp", "--tmpfs", "/run"]   # /run holds docker.sock and the user's session sockets
    for src, dest in policy.binds:   # after the /run tmpfs, so that a destination below it survives
        _no_symlinks(src)
        if not os.path.isabs(dest) or not src.is_dir():
            raise ValueError("a bind must be a directory bound at an absolute path")
        argv += ["--ro-bind", str(src), dest]
    if policy.network and DNS_DIR.exists():
        argv += ["--ro-bind", str(DNS_DIR), str(DNS_DIR)]
    if (policy.network or policy.egress) and policy.ca_cert_file is not None:
        src = policy.ca_cert_file.resolve()
        if not src.is_file():
            raise ValueError("ca_cert_file does not exist or is not a regular file")
        argv += ["--ro-bind", str(src), CA_CERT_INSIDE]
    for m in _existing(policy.mask):   # not where the home mount, /tmp or /run already hide it; everything bound later is layered over it
        if m.is_dir() and not any(_covers(h, m) for h in (real_home, Path("/tmp"), Path("/run"))):
            argv += ["--tmpfs", str(m)]
    if home is None:
        argv += ["--tmpfs", str(real_home)]   # an empty home that vanishes
    elif policy.ephemeral:
        argv += ["--overlay-src", str(home), "--tmp-overlay", str(real_home)]
    else:
        argv += ["--bind", str(home), str(real_home)]
    if policy.session_config is not None:   # after the home, so they cover whatever the private home holds at these names
        cfg = policy.session_config.resolve()
        argv += ["--bind", str(cfg / ".claude"), str(real_home / ".claude"),
                 "--bind", str(cfg / "claude.json"), str(real_home / ".claude.json")]
    for src, rel in policy.session_state:   # before `home_readable`, which shows the CLI's own program again below it
        _no_symlinks(src)
        argv += ["--bind", str(src), str(real_home / rel)]
    for src, rel in policy.home_cache:   # a session-filled cache, readable but never writable; it must really live in the home
        s, depth = src.resolve(), len(Path(rel).parts)
        if s.exists() and len(src.parents) >= depth and _covers(src.parents[depth - 1].resolve(), s):
            argv += ["--ro-bind", str(s), str(real_home / rel)]
    for p in dict.fromkeys(policy.home_readable):   # destination keeps the path as written; source follows links
        if p.exists():
            argv += ["--ro-bind", str(p.resolve()), os.path.abspath(p)]
    outer = [p for p in writable if not _covers(cwd, p)]
    inner = [p for p in writable if _covers(cwd, p)]
    for p in outer:   # after /tmp and the home, so a writable path under either survives
        argv += ["--bind", str(p), str(p)]
    for p in policy.overlays:   # likewise: read what is there, write nothing that outlives the process
        d = p.resolve()
        argv += ["--overlay-src", str(d), "--tmp-overlay", str(d)]
    git_dir = policy.git_dir.resolve() if policy.git_dir is not None and policy.git_dir.exists() else None
    if policy.ephemeral:
        argv += ["--overlay-src", str(cwd), "--tmp-overlay", str(cwd)]
        if git_dir is not None:   # after the overlay: the export's empty `.git` becomes the workspace's, read-only
            argv += ["--ro-bind", str(git_dir), str(cwd / ".git")]
    else:
        argv += ["--ro-bind" if policy.workspace_ro else "--bind", str(cwd), str(cwd)]
        if git_dir is not None:
            argv += ["--ro-bind", str(git_dir), str(cwd / ".git")]
        elif (cwd / ".git").exists() and not policy.git_writable:   # agent code must not plant hooks or core.fsmonitor for the orchestrator's git
            argv += ["--ro-bind", str(cwd / ".git"), str(cwd / ".git")]
        elif policy.git_writable:   # the orchestrator's git: hooks and config are what the operator's own later git would run
            for sub in ("hooks", "config"):
                g = cwd / ".git" / sub
                if g.exists() and not g.is_symlink():
                    argv += ["--ro-bind", str(g), str(g)]
    for src, rel in policy.bind_over:   # after the workspace mount, so that it is the overlay's file that is covered
        target = cwd / rel
        _no_symlinks(target, src)
        if not stat.S_ISREG(os.lstat(target).st_mode):
            raise ValueError("a bind_over target must be a regular file of the workspace")
        argv += ["--ro-bind", str(src), str(target)]
    for p in inner:   # a writable path inside the workspace must come after the workspace mount
        argv += ["--bind", str(p), str(p)]
    for p in deny:               # last, so a denied path nested in a writable one is still hidden
        if _covers(real_home, p):   # the home mount already hides it; masking would break once the agent replaced its parent
            continue
        argv += ["--tmpfs", str(p)] if p.is_dir() else ["--ro-bind", "/dev/null", str(p)]
    if not policy.network:
        argv.append("--unshare-net")
    return memory_wrapped(policy.memory_max, argv + ["--unshare-pid", "--unshare-ipc", "--unshare-uts", "--unshare-cgroup-try", "--die-with-parent", "--chdir", str(cwd), "--", *cmd])


# ---------------------------------------------------------------- a wrapper that could not start the command
# What bwrap prints is `bwrap: <what>[: <strerror>]` from `die`/`die_with_error`, and every one of its messages is about setting up the sandbox (a
# namespace, a mount, `execvp <command>`) before the command runs; it prints nothing when the command ends, whatever its status. The one message that
# can come while the command runs is `read signalfd` (its pid 1 failing to wait for the command), which says nothing about whether the command started.
# The memory scope's own line (`MEMORY_MARK`) is the build's memory kill: it is not a `bwrap:` line, so a failure that carries it is never this. A failure
# of `systemd-run` to create the scope is not recognised (its exact wording under load is not established).
_AFTER_START = "bwrap: read signalfd"
WRAPPER_PAUSES = (0.5, 2.0)   # seconds before the 2nd and the 3rd try of a command the wrapper could not start
NOTE_LIMIT = 600   # characters of the wrapper's message that are recorded
_note = None   # where the wrapper's own message goes (the run's errors.log); never into an exception, a prompt, a report or an event
_sleep = time.sleep   # tests replace it


class EnvironmentFailed(NodeError):
    """A sandbox wrapper that could not start a command, after the tries: the machine's failure, not the build's. The graph counts it with the outages
    (`transient`, `fault` "sandbox"): the attempt the node charged is handed back, the node is tried again within `max_infra_retries`, and if it persists
    the run stops resumable, as the machine's. The message never holds the wrapper's own text (it names mounts)."""
    transient = True
    fault = "sandbox"


def machine_line(e: BaseException) -> str:
    """The one line a command line says when the wrapper could not start a command and nothing was changed (no wrapper text: it names mounts)."""
    return ("the machine's failure, not the build's: the sandbox wrapper could not start a command (" + " ".join(str(e).split())[:200]
            + "). Nothing was changed; run the command again (the wrapper's own message is in the run's errors.log)")


def set_wrapper_note(note) -> None:
    """`note(text)` receives the wrapper's message of every failed try (None: nowhere)."""
    global _note
    _note = note


# The set-up failures bwrap reports at run time (not its option errors, which are a bug of the factory's argv and the same every time), from the strings of
# bubblewrap 0.11.1: a namespace, a mount, the uid and gid maps, the new root, a capability, the exec of the command. A `bwrap:` line of another form is not
# retried (it fails as it always did) but is noted (`wrapper_unknown`), so that this list can grow from evidence.
_SETUP = re.compile(r"bwrap: (?:Can't |can't |Creating |execvp |setting up |Setting |unshare |Unable |unable |Failed to |No permissions |capset|error writing |"
                    r"read eventfd|Write to info_fd|Unexpected |creating )")


def _bwrap_lines(stderr: str) -> list[str] | None:
    """The non-blank lines of `stderr` when every one of them is a `bwrap:` line (and none is of the form that can come after the command started), else None."""
    kept = [l for l in stderr.splitlines() if l.strip()]
    return kept if kept and all(l.startswith("bwrap:") for l in kept) and not any(l.startswith(_AFTER_START) for l in kept) else None


def wrapper_failed(code: int, stderr: str, stdout: str = "", argv: list[str] | None = None) -> bool:
    """True when a command that ended with status 1 (what bwrap's `die` exits with, and the memory scope's shell passes on) never ran: its stderr holds `bwrap:` lines
    and nothing else (blank lines apart), the first of a known set-up form (`_SETUP`), none of the form that can come after the command started, and what
    it printed on stdout (`stdout`; pass "" where the runner merges the two streams into `stderr`) is nothing. A command that ran and printed such a line
    among other output is not this. `argv` (what was run): systemd-run's own failure counts only when it is a memory scope's argv."""
    if code != 1 or stdout.strip():
        return False
    if scope_failed(code, stderr, stdout, argv):
        return True
    lines = _bwrap_lines(stderr)
    return lines is not None and _SETUP.match(lines[0]) is not None


# `systemd-run --user --scope` that could not create the scope (the user manager is gone: a logout without lingering, a bus that is not there) exits 1 with
# its own lines on stderr and never starts the command. Only these forms count, and only when they are all of stderr and stdout is empty (a command that
# printed one of them among other output ran).
_SYSTEMD_FORM = re.compile(r"(?:Failed to (?:connect to (?:the )?(?:user )?(?:scope )?bus|create bus connection|start transient (?:scope|service) unit|"
                           r"allocate transient unit|get (?:user )?bus|open (?:user )?bus|connect to user scope bus)|Call to StartTransientUnit failed)(?:[: ].*)?")


def scope_failed(code: int, stderr: str, stdout: str = "", argv: list[str] | None = None) -> bool:
    """True when a status-1 failure with an empty stdout is `systemd-run`'s own failure to create the memory scope: `argv` is the scope's (`_SCOPE`; without it
    nothing is) and every non-blank line of stderr is, whole, of a form it prints for that (`_SYSTEMD_FORM`: never a bare strerror text, which a command's own
    error can be), so the wrapped command never started and a retry is safe."""
    if code != 1 or stdout.strip() or not argv or argv[:len(_SCOPE)] != _SCOPE:
        return False
    lines = [l.strip() for l in stderr.splitlines() if l.strip()]
    return bool(lines) and all(_SYSTEMD_FORM.fullmatch(l) for l in lines)


def wrapper_unknown(what: str, code: int, stderr: str, stdout: str = "") -> None:
    """Note a failure that looks like the wrapper's (only `bwrap:` lines, nothing on stdout) but is not `wrapper_failed`'s form: it is not retried."""
    if code > 0 and not stdout.strip() and _bwrap_lines(stderr) is not None and not wrapper_failed(code, stderr, stdout) and _note is not None:
        try:
            _note(f"{what}: a failure with only bwrap lines that is not a known set-up form (exit status {code}), not retried: "
                  + " | ".join(l.strip() for l in stderr.splitlines() if l.strip())[:NOTE_LIMIT])
        except Exception:
            pass


def wrapper_try(what: str, attempt: int, code: int, stderr: str) -> bool:
    """Record one failed try of `what` in the operator's note and pause before the next. True: tried again; False: the tries are spent."""
    tries = len(WRAPPER_PAUSES) + 1
    if _note is not None:
        try:
            _note(f"{what}: the sandbox wrapper could not start the command (try {attempt}/{tries}, exit status {code}): "
                  + " | ".join(l.strip() for l in stderr.splitlines() if l.strip())[:NOTE_LIMIT])
        except Exception:   # the log is not worth a failed call
            pass
    if attempt >= tries:
        return False
    _sleep(WRAPPER_PAUSES[attempt - 1])
    return True


# ---------------------------------------------------------------- the memory ceiling
# A program a build produced (or a session ran) that allocates without end must be killed, and nothing else. The one mechanism, applied where the sandbox's
# argv is built (`wrap`): a transient systemd scope with `MemoryMax` and no swap, so the kernel's own limit on that group of processes kills the biggest of
# them, and the machine's killer never fires. Where that is not available the best per-process limit that does not break a Go or a JVM program is
# RLIMIT_DATA (private writable memory: what a program that allocates grows; address space that is only reserved is not counted, which is why RLIMIT_AS is not
# used); where `prlimit` is not there either, nothing limits memory and the run says so.

MEMORY_MARK = "[factory] killed: it used more memory than the limit of "   # the line the scope's wrapper prints when the kernel killed something in it
MEMORY_FLOOR, MEMORY_CAP = 2 * 2**30, 6 * 2**30
_SIZE = re.compile(r"(\d+(?:\.\d+)?)\s*([kmgt]?)i?b?", re.I)
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%")
_SCRIPT = ('lim=$1; shift; "$@"; rc=$?; f=/sys/fs/cgroup$(sed -n "s/^0:://p" /proc/self/cgroup)/memory.events; '
           'if [ "$rc" -ne 0 ] && grep -q "^oom_kill [1-9]" "$f" 2>/dev/null; then echo "' + MEMORY_MARK + '$lim" >&2; fi; exit $rc')


def machine_memory() -> int:
    """The machine's RAM in bytes (0 when it cannot be read)."""
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError):
        return 0


def format_size(n: int) -> str:
    return f"{n / 2**30:.1f}g".replace(".0g", "g") if n >= 2**30 else f"{n // 2**20}m"


def memory_limit(sb: dict, ram: int | None = None) -> int:
    """The memory ceiling in bytes for `[sandbox] memory_max` of `sb` (0: none). A size (`"4g"`, `"512m"`), a fraction of the machine's RAM (`"40%"`), or
    `"off"`/`"0"`. Absent: the smaller of half the RAM and 6 GiB, never under 2 GiB (a Gradle build with its Kotlin daemon needs two to three). A value is
    never under 256 MiB. ValueError for anything else."""
    ram = machine_memory() if ram is None else ram
    raw = sb.get("memory_max")
    if raw is None or (isinstance(raw, str) and raw.strip().lower() == "auto"):
        return max(MEMORY_FLOOR, min(ram // 2, MEMORY_CAP)) if ram else MEMORY_CAP
    if isinstance(raw, bool) or not isinstance(raw, (str, int)):
        raise ValueError(f"[sandbox] memory_max must be a size such as \"4g\", a share of the RAM such as \"40%\", or \"off\" (got {raw!r})")
    text = str(raw).strip()
    if text.lower() in ("off", "0", "none"):
        return 0
    if m := _PERCENT.fullmatch(text):
        if not ram:
            raise ValueError("[sandbox] memory_max as a share needs the machine's RAM, which cannot be read here: give a size")
        n = int(ram * float(m.group(1)) / 100)
    elif m := _SIZE.fullmatch(text):
        n = int(float(m.group(1)) * 1024 ** ("bkmgt".index(m.group(2).lower() or "b")))
    else:
        raise ValueError(f"[sandbox] memory_max must be a size such as \"4g\", a share of the RAM such as \"40%\", or \"off\" (got {text[:40]!r})")
    if n < 256 * 2**20:
        raise ValueError("[sandbox] memory_max is under 256 MiB: nothing could run")
    return n


_MECHANISM: tuple[str, str] | None = None
_DOLLARS: str | None = None
_SCOPE = ["systemd-run", "--user", "--scope", "--quiet", "--collect"]


def scope_dollars() -> str:
    """How `systemd-run` treats a `$` in the command it is given, found once by asking it (not from a version string): "switch" when it has
    `--expand-environment=no` (nothing is expanded then), "double" when it reads `$$` as `$` and `${NAME}` as a variable and has no switch (each `$` is
    doubled), "none" when it expands nothing (before systemd 254): the words are given as they are."""
    global _DOLLARS
    if _DOLLARS is None:
        def asked(*opts: str) -> str | None:
            try:
                r = subprocess.run([*_SCOPE, *opts, "--", "printf", "%s", "$$x"], capture_output=True, text=True, timeout=30)
            except (OSError, subprocess.TimeoutExpired):
                return None
            return r.stdout if r.returncode == 0 else None
        if asked("--expand-environment=no") == "$$x":
            _DOLLARS = "switch"
        else:
            _DOLLARS = "double" if asked() == "$x" else "none"
    return _DOLLARS


def _scope_words(words: list[str]) -> tuple[list[str], list[str]]:
    """(options to put before `--`, the words) for systemd-run, by `scope_dollars`."""
    mode = scope_dollars()
    if mode == "switch":
        return ["--expand-environment=no"], words
    return [], [w.replace("$", "$$") for w in words] if mode == "double" else words


def memory_mechanism(refresh: bool = False) -> tuple[str, str]:
    """(kind, detail) of what limits memory here, probed once per process and kept: ("scope", ...) when a transient systemd scope with `MemoryMax` kills a
    program that allocates past it (really tried, with a small allocator), ("rlimit", ...) when only `prlimit` is there, ("none", why) otherwise."""
    global _MECHANISM
    if _MECHANISM is not None and not refresh:
        return _MECHANISM
    why = ""
    if shutil.which("systemd-run"):
        probe = "x = b'x' * (192 * 2**20); print(len(x))"
        try:
            opts, words = _scope_words(["sh", "-c", _SCRIPT, "sh", "64m", sys.executable, "-c", probe])
            r = subprocess.run([*_SCOPE, *opts, "-p", "MemoryMax=64M", "-p", "MemorySwapMax=0", "-p", "OOMPolicy=continue", "--", *words], capture_output=True, text=True, timeout=30,
                               env={k: v for k, v in os.environ.items() if k != "DBUS_SESSION_BUS_ADDRESS"})   # the environment a wrapped command is started from
            if r.returncode != 0 and MEMORY_MARK in r.stderr:
                _MECHANISM = ("scope", "a systemd scope with MemoryMax and no swap")
                return _MECHANISM
            why = ("the allocator was not stopped by a scope's limit" if r.returncode == 0 else
                   f"a systemd scope could not be used here (systemd-run exited {r.returncode}: no user manager, or the memory controller is not delegated)")
        except (OSError, subprocess.TimeoutExpired) as e:
            why = f"systemd-run: {type(e).__name__}"
    else:
        why = "systemd-run is not installed"
    if shutil.which("prlimit"):
        _MECHANISM = ("rlimit", f"a per-process data limit (prlimit); no scope: {why}")
    else:
        _MECHANISM = ("none", f"no scope ({why}) and no prlimit")
    return _MECHANISM


def memory_wrapped(limit: int, argv: list[str]) -> list[str]:
    """`argv` run under the memory ceiling `limit` (bytes; 0: none) by the mechanism this machine has (`memory_mechanism`)."""
    if not limit:
        return argv
    kind = memory_mechanism()[0]
    if kind == "none" and _LOST:   # a scope that worked in this process is gone and nothing replaces it: not a command without the ceiling the configuration asks for
        raise EnvironmentFailed(_LOST_WORDS)
    if kind == "scope":
        # systemd-run from version 254 reads `$$` as `$` and `${NAME}` as an environment variable in every word of the command it is given (a command that
        # said `DO $$ ...` reached the program as `DO $ ...`): `--expand-environment=no` where it exists, else each `$` doubled, and older ones are left alone
        opts, words = _scope_words(["sh", "-c", _SCRIPT, "sh", format_size(limit), *argv])
        return [*_SCOPE, *opts, "-p", f"MemoryMax={limit}", "-p", "MemorySwapMax=0", "-p", "OOMPolicy=continue", "--", *words]
    if kind == "rlimit":
        return ["prlimit", f"--data={limit}", "--", *argv]
    return argv


_LOST = False   # set once a scope that had been chosen failed to start in this process (`scope_lost`)
_LOST_WORDS = ("the user's systemd manager can no longer start a memory scope and `prlimit` is not available: no command is run without the memory ceiling "
               "(log in again or enable lingering with `loginctl enable-linger`, then resume the run)")


def scope_lost() -> str:
    """The memory mechanism after a scope failed to start: probed again (`memory_mechanism(refresh=True)`). "scope" when it works again, "rlimit" when
    `prlimit` takes over (said once in the operator's note), "none" when nothing limits memory (`memory_wrapped` then refuses)."""
    global _LOST
    before = _MECHANISM[0] if _MECHANISM else ""
    _LOST = True
    kind = memory_mechanism(refresh=True)[0]
    if kind != "scope" and before == "scope" and _note is not None:
        try:
            _note(f"the user's systemd manager stopped starting memory scopes: memory is limited by {_MECHANISM[1] if kind == 'rlimit' else 'nothing'} from here on")
        except Exception:
            pass
    if kind == "scope":
        _LOST = False
    return kind


def retry_argv(argv: list[str], attempt: int, code: int, stderr: str) -> list[str]:
    """The argv for the try after a failed `attempt` that `wrapper_try` said to repeat. Unchanged, except when `systemd-run` could not create the scope
    and the tries before the last are spent: the mechanism is then probed again, and the command goes on under `prlimit` (the same ceiling per process)
    or under a scope that works again. EnvironmentFailed when neither is there: never a command with no ceiling."""
    if not scope_failed(code, stderr, argv=argv) or attempt < len(WRAPPER_PAUSES):
        return argv
    kind = scope_lost()
    if kind == "scope":
        return argv
    if kind == "none":
        raise EnvironmentFailed(_LOST_WORDS)
    j = argv.index("--")
    words = argv[j + 1:]
    inner = words[5:]   # sh -c SCRIPT sh LIMIT, then the command
    if scope_dollars() == "double":
        inner = [w.replace("$$", "$") for w in inner]
    limit = next((a.split("=", 1)[1] for a in argv[:j] if a.startswith("MemoryMax=")), "0")
    return ["prlimit", f"--data={limit}", "--", *inner]


def memory_note(text: str) -> str:
    """The sentence a command's output carries when the kernel killed something in its memory scope ("" when it does not)."""
    i = (text or "").find(MEMORY_MARK)
    return text[i + len("[factory] "):].split("\n", 1)[0][:200] if i >= 0 else ""


SERVICE_ENV_PREFIXES = ("PG", "DATABASE_URL", "JDBC_DATABASE_URL", "FACTORY_SERVICES", "FACTORY_PG_TIMEZONE")   # what the orchestrator sets for a service (`stacks.ENV_REFUSED_PREFIXES` too)


def service_free(env: dict[str, str], extra: Mapping[str, str] | None) -> dict[str, str]:
    """`env` without the operator's own `PG*`, `DATABASE_URL`, `JDBC_DATABASE_URL` and `FACTORY_SERVICES`, when `extra` is a service's variables
    (it holds `FACTORY_SERVICES`; a stack cannot set that name): the service is what the build's commands reach, and a `PGTZ` or a `PGSERVICE`
    of the operator's shell would change the engine's answers. `env` itself, unchanged, for any other `extra`: a build without a service has
    the environment it always had."""
    if not extra or "FACTORY_SERVICES" not in extra:
        return env
    return {k: v for k, v in env.items() if not k.startswith(SERVICE_ENV_PREFIXES)}


def scrub_env(env: dict[str, str], *, keep: tuple[str, ...] = ()) -> dict[str, str]:
    def secret(name: str) -> bool:
        n = name.upper()
        return (name in _ALWAYS_DROPPED or n.startswith("AWS_") or n.startswith("DOCKER_") or n.endswith("_KEY")
                or any(w in n for w in _SECRET_WORDS))
    return {k: v for k, v in env.items() if k in keep or not secret(k)}


def env(policy: Policy, base: dict[str, str], *, keep: tuple[str, ...] = ()) -> dict[str, str]:
    """The environment for a sandboxed process: secrets scrubbed, PATH without entries under the real home
    that the process could not trust (anything the agent can write), user site and global git config off."""
    out = scrub_env(base, keep=keep)
    if policy.binds:   # a service's socket directory is bound: the operator's own PG* variables are not the build's to have
        out = service_free(out, {"FACTORY_SERVICES": ""})
    if policy.stack_run:   # a stack build is judged by what the stack says, not by the operator's shell
        from . import stacks   # (stacks imports services, which imports this module)
        out = {k: v for k, v in out.items() if not stacks.env_dropped(k)}
        if not policy.binds:
            out = {k: v for k, v in out.items() if k not in ("FACTORY_SERVICES", "FACTORY_PG_TIMEZONE")}
    if "PATH" in out:
        real = Path.home().resolve()
        trusted = [r.expanduser().resolve() for r in policy.home_readable]

        def ok(entry: str) -> bool:
            if not entry or not os.path.isabs(entry):   # "" and "." mean the workspace: agent-writable
                return False
            p = Path(os.path.abspath(entry))
            q = p.resolve()
            if not (_covers(real, p) or _covers(real, q)):
                return True
            return any(_covers(t, p) or _covers(t, q) for t in trusted)
        out["PATH"] = ":".join(e for e in out["PATH"].split(":") if ok(e))
    if policy.toolbox_bin is not None:   # first, whatever the environment or the project says: nothing it holds can get ahead of it
        first = str(policy.toolbox_bin)
        out["PATH"] = ":".join([first, *(e for e in out.get("PATH", "").split(":") if e and e != first)])
    out.update(PYTHONNOUSERSITE="1", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
    if (policy.network or policy.egress) and policy.ca_cert_file is not None:
        for var in _CA_ENV_VARS:
            out[var] = CA_CERT_INSIDE
    out.update((k, v) for k, v in policy.extra_env if not k.startswith("DOCKER_"))   # last: nothing in the caller's environment loosens it, and no stack's `env` brings Docker back
    return out


HELP_PAGE = "docs/getting-started.md, \"The sandbox does not start\""


def _bwrap_help(problem: str) -> str:
    """`problem`, with what to do about it when it is one a first run meets."""
    if "nknown option" in problem:
        return f"{problem} (this bubblewrap is too old: 0.11 or later is needed; {HELP_PAGE})"
    if "uid map" in problem or "namespace" in problem.lower():
        return f"{problem} (this system does not let bubblewrap make user namespaces; {HELP_PAGE})"
    return problem


def available() -> str | None:
    """None when bwrap works here (including tmp-overlay) and a process can get a private session keyring,
    otherwise why not."""
    try:
        pre = preexec()
    except RuntimeError as e:
        return str(e)
    try:
        with tempfile.TemporaryDirectory(prefix="bwrap-probe-") as src, \
             tempfile.TemporaryDirectory(prefix="bwrap-probe-") as dst:
            r = subprocess.run(["bwrap", "--ro-bind", "/", "/", "--unshare-net", "--unshare-pid",
                                "--unshare-ipc", "--unshare-uts", "--unshare-cgroup-try", "--overlay-src", src, "--tmp-overlay", dst, "true"],
                               capture_output=True, text=True, timeout=20, preexec_fn=pre)
    except FileNotFoundError:
        return f"bwrap not found on PATH: install bubblewrap 0.11 or later ({HELP_PAGE})"
    except subprocess.TimeoutExpired:
        return "bwrap timed out"
    except subprocess.SubprocessError:
        return "a private session keyring cannot be created here (keyctl is not permitted)"
    return None if r.returncode == 0 else _bwrap_help(r.stderr.strip()[-300:] or f"bwrap exited {r.returncode}")


def _paths(raw: object, key: str) -> list[Path]:
    if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
        raise ValueError(f"{key} must be a list of paths")
    return [Path(x).expanduser() for x in raw]


def bench_path(cfg: dict) -> Path:
    """The bench directory (`bench_dir`; relative to the factory's own directory): the owner's ideas and grading scenarios."""
    return (ROOT / Path(cfg.get("bench_dir", "bench")).expanduser()).resolve()


def policies(cfg: dict, ws: Path) -> tuple[Policy | None, Policy | None]:
    """(session, command) policies from the config; (None, None) when the sandbox is off."""
    sb = cfg.get("sandbox") or {}
    mode = sb.get("mode", "off")
    if mode not in MODES:
        raise ValueError(f"mode must be one of: {', '.join(MODES)} (got {mode!r})")
    hosts = egress.check_config(sb, mode)   # a list that is not one, an entry that is no host name pattern, or a list with the sandbox off: refused at load
    if mode == "off":
        return None, None
    if old := [k for k in _REMOVED_KEYS if k in sb]:
        raise ValueError(f"{', '.join(old)} no longer exist: a build now gets a private home; "
                         "use home_readable (read-only) or extra_writable")
    state_dir = Path(sb.get("state_dir", DEFAULT_STATE_DIR)).expanduser()
    home = state_dir / ws.name / "home"
    readable = _paths(sb.get("home_readable", []), "home_readable") + [ROOT / "plugin", ROOT / "mcp"]   # `plugin-stack/` only for a run that has a stack: `cli.Ctx.session_sandbox`
    if cfg.get("plugin_dir"):   # a bench variant's plugin (variants.py has checked the directory)
        readable.append(Path(cfg["plugin_dir"]))
    deny = _paths(sb.get("deny_read", []), "deny_read")
    if hd := cfg.get("holdout_dir"):   # always denied, even when use_holdouts is off
        deny.append(Path(hd).expanduser().resolve())
    deny.append(bench_path(cfg))   # the owner's grading scenarios: as secret as the holdouts, whatever the run is
    writable = _paths(sb.get("extra_writable", []), "extra_writable")
    cache = []
    if not isinstance(sb.get("command_cache", []), list):
        raise ValueError("command_cache must be a list of relative paths")
    for rel in sb.get("command_cache", []):
        if not isinstance(rel, str) or not rel or Path(rel).is_absolute() or ".." in Path(rel).parts:
            raise ValueError(f"command_cache entries must be relative paths inside the home without '..' (got {rel!r})")
        cache.append((home / rel, rel))
    mask = (state_dir,)   # every build's run directory, homes, exports and setup home (this build's and any other's): wherever state_dir is
    memory = memory_limit(sb)
    ca_cert = _ca_cert_path(sb.get("ca_cert_file"))
    return (Policy(home, tuple(readable), tuple(deny), tuple(writable), True, mask=mask, memory_max=memory, egress=hosts, ca_cert_file=ca_cert),
            Policy(None, tuple(readable), tuple(deny), tuple(writable), bool(sb.get("command_network", False)),
                   home_cache=tuple(cache), mask=mask, memory_max=memory, ca_cert_file=ca_cert))


def _ca_cert_path(raw: object) -> Path | None:
    """Resolve optional `[sandbox] ca_cert_file`: `"auto"` reads host `SSL_CERT_FILE` when it is an existing file;
    a path string must point to an existing regular file."""
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str):
        raise ValueError("ca_cert_file must be a file path or \"auto\"")
    if raw == "auto":
        env_ca = os.environ.get("SSL_CERT_FILE", "").strip()
        p = Path(env_ca) if env_ca else None
        return p.resolve() if p is not None and p.is_file() else None
    p = Path(raw).expanduser()
    if not p.is_file():
        raise ValueError(f"ca_cert_file does not exist or is not a file: {raw!r}")
    return p.resolve()


def git_policy(command: Policy) -> Policy:
    """The policy the orchestrator's own git runs under: the command policy, with a writable `.git`, no network
    and an empty home. Whatever git can be tricked into executing then has no more power than the agent has."""
    return dataclasses.replace(command, git_writable=True, network=False, home=None, home_cache=(), session_config=None, memory_max=0)   # the orchestrator's git runs no build code: no scope for each call


def _state_root(cfg: dict, ws: Path) -> Path:
    return Path((cfg.get("sandbox") or {}).get("state_dir", DEFAULT_STATE_DIR)).expanduser() / ws.name


def export_root(cfg: dict, ws: Path) -> Path:
    """Where the exports of a build's trees live: under state_dir with the sandbox on (no sandbox sees it), a
    directory of the system's temporary directory with it off."""
    if (cfg.get("sandbox") or {}).get("mode", "off") == "bwrap":
        return _state_root(cfg, ws) / "export"
    key = hashlib.sha256(os.fsencode(os.path.abspath(ws.resolve()))).hexdigest()[:16]   # not the basename: builds that share one must not share exports
    return Path(tempfile.gettempdir()) / f"factory-export-{key}"


def setup_home(cfg: dict, ws: Path) -> Path:
    """Where the home of a `setup_cmd` run is made (`export.prepared`: empty before the run, deleted after it, wiped
    whenever it is found: a killed run or the persistent home of an earlier version leave nothing that is used)."""
    return _state_root(cfg, ws) / "setup-home"


def setup_policy(command: Policy) -> Policy:
    """The command policy for a build's `setup_cmd`: with network. Its home is the caller's (a fresh one per run)."""
    return dataclasses.replace(command, network=True)


def run_dir(cfg: dict, ws: Path) -> Path:
    """Where the orchestrator keeps state.json, the lock and the logs: under state_dir when sandboxed (no
    sandboxed process can see it), otherwise in the workspace as before."""
    sb = cfg.get("sandbox") or {}
    if sb.get("mode", "off") != "bwrap":
        return ws / ".factory"
    return Path(sb.get("state_dir", DEFAULT_STATE_DIR)).expanduser() / ws.name / "run"


def wipe_home(home: Path) -> None:
    """Delete everything in a private home (a new build starts from nothing)."""
    safefs.remove_tree(home)


CONFIG_PREFIX = "claude-cfg-"


def clear_session_home(config: Path) -> None:
    """Remove a session's config directory (its login copy and transcripts) by its own path. Nothing inside the
    private home is touched: the agent can have replaced anything in there with a link to the operator's files."""
    safefs.remove_tree(config)


def clear_mount_parents(home: Path, policy: Policy, cwd: Path | None) -> None:
    """A session can replace a directory inside its private home with a file or a link; bwrap then cannot create
    the mount points below it ("Can't mkdir parents"). Remove every non-directory on the way to each mount
    destination under the real home (the workspace, readable paths, caches, writable paths). Each entry is
    inspected and removed as itself, never through a link."""
    homes = [Path.home().resolve(), Path.home()]
    dests: list[tuple[Path, bool]] = [] if cwd is None else [(cwd.resolve(), True)]
    dests += [(Path(os.path.abspath(p)), p.is_dir()) for p in (*policy.home_readable, *policy.writable)]
    dests += [(homes[0] / rel, True) for _, rel in (*policy.home_cache, *policy.session_state)]
    dests += [(Path(os.path.abspath(p)), True) for p in policy.overlays]
    for dest, is_dir in dests:
        base = next((h for h in homes if _covers(h, dest) and dest != h), None)
        if base is None:
            continue
        parts = dest.relative_to(base).parts
        for i in range(len(parts)):
            if i == len(parts) - 1 and not is_dir:
                break
            try:
                st = safefs.lstat(home, Path(*parts[:i + 1]))
                if st is None:
                    break
                if not stat.S_ISDIR(st.st_mode):
                    safefs.remove(home, Path(*parts[:i + 1]))
                    break
            except OSError:
                break


# Sources a coding-agent CLI loads from a directory and its ancestors (Claude Code reads `AGENTS.md` when it finds no
# `CLAUDE.md`): the names the tree check refuses, so that what a build may not leave is also what a session may not inherit.
INSTRUCTION_NAMES = treecheck.PROTECTED_FILE_NAMES
INSTRUCTION_DIRS = treecheck.PROTECTED_DIR_NAMES
HARNESS_STATE_DIRS = (".claude",)   # in the root of a session's home this is a mount point the orchestrator manages: never removed there


def clear_instruction_files(home: Path, cwd: Path | None) -> None:
    """A session can write `CLAUDE.md` and friends into its private home, or into a directory above its workspace
    (which is a directory of the private home too); the next session, which may be a less confined one, must not
    inherit them. Removed, each by its own name and never through a link, from the home's root and from every
    ancestor of the workspace as it appears inside the home. The root's `.claude` is the mount point the
    orchestrator manages (what is in it is hidden by the bind), so it stays; every other name is removed there too: a session of
    another CLI is given its state directories fresh (`Policy.session_state`), never what an earlier one left."""
    places: list[Path] = [Path()]
    if cwd is not None:
        for base in (Path.home().resolve(), Path.home()):
            if safefs.covers(base, cwd.resolve()) and cwd.resolve() != base:
                parts = cwd.resolve().relative_to(base).parts
                places += [Path(*parts[:i]) for i in range(1, len(parts))]
                break
    for place in places:
        for name in (*INSTRUCTION_NAMES, *(d for d in INSTRUCTION_DIRS if place != Path() or d not in HARNESS_STATE_DIRS)):
            safefs.remove(home, place / name)


def _ensure_mount_points(home: Path) -> None:
    """`~/.claude` must be a real directory and `~/.claude.json` a regular file in the private home, so that the
    session's own copies can be bound over them. A link or anything else there is unlinked as itself (it may point
    at the operator's real files); what a directory or file holds is hidden by the bind and never touched."""
    st = safefs.lstat(home, ".claude")
    if st is not None and not stat.S_ISDIR(st.st_mode):
        safefs.remove(home, ".claude")
        st = None
    if st is None:
        safefs.ensure_dir(home, ".claude")
    st = safefs.lstat(home, ".claude.json")
    if st is not None and not stat.S_ISREG(st.st_mode):
        safefs.remove(home, ".claude.json")
        st = None
    if st is None:
        safefs.write(home, ".claude.json", b"")


def require_login(env: dict, real: Path | None = None, *, valid_for: float,
                  now: Callable[[], float] | None = None) -> None:
    """`LoginExpiring` unless a session started now with the environment `env` would have a login that outlasts
    `valid_for` seconds: a token in the environment never needs the stored login, so it is not looked at. The one
    check `prepare_session_home` makes before it builds anything, also made by a node before it counts an attempt."""
    if not any(k in env for k in SESSION_ENV_KEEP) and (problem := login_problem(real, within=valid_for, now=now)):
        raise LoginExpiring(problem, valid_for=valid_for)


def prepare_session_home(home: Path, env: dict, real: Path | None = None, *,
                         policy: Policy | None = None, cwd: Path | None = None, valid_for: float = 0.0,
                         now: Callable[[], float] | None = None, require_claude_login: bool = True) -> Path:
    """A fresh per-session config directory the orchestrator owns, next to the private home (`<home.parent>`):
    `.claude/` holding a copy of only the `claudeAiOauth` login (never `mcpOAuth` or anything else) from `real`
    unless the environment carries a token or `require_claude_login` is False (non-Claude harness), and an empty
    `claude.json`. `wrap` binds them over the home's `.claude` and `.claude.json`; they are removed by their own
    path afterwards (`clear_session_home`)."""
    real = REAL_CREDENTIALS if real is None else real
    if require_claude_login:
        require_login(env, real, valid_for=valid_for, now=now)
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name, _ in safefs.listdir(home.parent):   # a crashed run's leftovers (they hold a login copy)
        if name.startswith(CONFIG_PREFIX):
            safefs.remove(home.parent, name)
    if policy is not None:
        clear_mount_parents(home, policy, cwd)
    clear_instruction_files(home, cwd)
    _ensure_mount_points(home)
    if not require_claude_login or any(k in env for k in SESSION_ENV_KEEP):
        creds = None
    else:
        creds = (read_login(real) or {}).get("claudeAiOauth")
        if not creds:
            raise ValueError(f"no Claude login found: log in with `claude`, or set one of {', '.join(SESSION_ENV_KEEP)}")
    config = Path(tempfile.mkdtemp(prefix=CONFIG_PREFIX, dir=home.parent))
    try:
        d = config / ".claude"
        d.mkdir(mode=0o700)
        d.chmod(0o700)
        fd = os.open(config / "claude.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
        if creds is not None:
            fd = os.open(d / ".credentials.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump({"claudeAiOauth": creds}, f)
    except BaseException:
        clear_session_home(config)
        raise
    return config
