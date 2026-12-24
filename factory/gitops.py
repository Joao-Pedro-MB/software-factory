"""Git operations. Only the orchestrator commits, resets and tags."""
from __future__ import annotations

import contextlib
import errno
import functools
import os
import re
import signal
import stat
import subprocess
import tempfile
from pathlib import Path
from typing import NamedTuple

from . import safefs
from . import sandbox
from . import treecheck
from .graph import NodeError


EnvironmentFailed = sandbox.EnvironmentFailed   # what `git` raises when the wrapper could not start it (a NodeError, so no `except RuntimeError` takes it for git's own answer)


_policy: sandbox.Policy | None = None
_required = False
_identity: tuple[str, str] = ("software-factory", "factory@localhost")
_owner: tuple[str, str] | None = None   # a change run's: beats `_identity` while one of its nodes runs (`owner_identity`)
DEFAULT_IDENTITY = ("software-factory", "factory@localhost")
GIT_TIMEOUT = 300   # seconds one git call may take (a huge file an agent left makes add/diff crawl)
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"   # git's well-known empty tree: no attributes at all


def _host_identity() -> tuple[str, str]:
    """The operator's global git identity, read on the host from `/` (never from a workspace an agent controls);
    what `init` falls back to when it is unset."""
    def get(key: str, default: str) -> str:
        r = subprocess.run(["git", "config", "--global", "--get", key], cwd="/", capture_output=True)
        return r.stdout.decode("utf-8", "replace").strip() or default
    return get("user.name", DEFAULT_IDENTITY[0]), get("user.email", DEFAULT_IDENTITY[1])


def repo_identity(repo: Path) -> tuple[str, str]:
    """`user.name` and `user.email` as git has them in the owner's repository `repo` (its own config, then the global one), the factory's for one
    that is unset. Only for a repository no session can write; reading these two keys runs nothing."""
    where = ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM")   # which files the operator's own config is; no other `GIT_*` steers the read
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") or k in where}

    def get(key: str, default: str) -> str:
        try:
            r = subprocess.run(["git", "config", "--get", key], cwd=repo, env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return default
        return safefs.text(r.stdout.decode("utf-8", "replace").strip())[:200] or default
    return get("user.name", DEFAULT_IDENTITY[0]), get("user.email", DEFAULT_IDENTITY[1])


@contextlib.contextmanager
def owner_identity(identity: object):
    """Commit as `identity` (name, email: read from a state file, so taken only when it is two plain lines) for the block; anything else
    changes nothing. What was there is put back, so one run's identity never reaches the next."""
    global _owner
    before = _owner
    if isinstance(identity, (list, tuple)) and len(identity) == 2 and all(isinstance(v, str) and v and all(ord(c) >= 32 for c in v) for v in identity):
        _owner = (identity[0], identity[1])
    try:
        yield
    finally:
        _owner = before


def configure(policy: sandbox.Policy | None, *, required: bool = False, note=None) -> None:
    """Run every workspace git call under `policy` (None: unsandboxed, as before). With `required`, a call made
    while no policy is set raises instead of running unsandboxed (the sandbox is on and something went wrong). `note(text)` receives the
    wrapper's own message when it could not start a command (see `git`)."""
    global _policy, _required, _identity
    _policy, _required = policy, required
    sandbox.set_wrapper_note(note)
    if policy is not None:   # the sandboxed home is empty: carry the operator's identity in explicitly
        _identity = _host_identity()


def _argv(args: tuple[str, ...]) -> list[str]:
    """The per-trick defences: an agent can write .git/config, hooks and .gitmodules (whose `ignore = none` beats
    the config key), and none of them may make the orchestrator's own git run its code. `--attr-source` with the
    empty tree makes git ignore every working-tree `.gitattributes` (filters, eol, working-tree-encoding, ident)."""
    i = 0
    while args[i:i + 1] == ("-c",):   # `-c key=value` options before the subcommand (the diff of `_added_by_diff` pins some)
        i += 2
    if args[i:i + 1] and args[i] in ("status", "diff"):
        args = (*args[:i + 1], "--ignore-submodules=all", *args[i + 1:])
    return ["git", "--literal-pathspecs", f"--attr-source={EMPTY_TREE}", "-c", "core.quotepath=off", "-c", "core.fsmonitor=false",
            "-c", "core.hooksPath=/dev/null", "-c", "diff.ignoreSubmodules=all",
            "-c", "gc.auto=0", "-c", "maintenance.auto=false", *args]   # a commit starts no `git maintenance --detach`: it would go on writing in `.git/objects` after the command (and the run) ended


def _kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)   # git and whatever it started (a filter, a fsmonitor, bwrap)
    except (ProcessLookupError, PermissionError):
        proc.kill()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    for f in (proc.stdin, proc.stdout, proc.stderr):
        try:
            f and f.close()
        except OSError:
            pass


def clear_index_lock(ws: Path) -> None:
    """Remove `.git/index.lock` of the workspace (best effort). The orchestrator runs one git call at a time, so a lock
    that is there when it looks is one a killed git (a timeout, a crashed run) left behind. That is safe because the
    orchestrator holds the build lock and is the only writer of `.git`: sessions and commands see `.git` read-only."""
    try:
        safefs.remove(ws, ".git/index.lock")
    except OSError:
        pass


def git(ws: Path, *args: str, check: bool = True, stdin: str | bytes | None = None, strip: bool = True,
        raw: bool = False, timeout: float | None = None,
        env: dict[str, str] | None = None, writable: tuple[Path, ...] = ()) -> str | bytes:
    """Text is decoded with backslashreplace so it is safe for any UTF-8 sink; `raw=True` returns stdout as the
    exact bytes (for names that go back to git). With a policy configured the call runs inside bwrap as well
    (containment under the per-trick defences in `_argv`). A call that takes longer than `timeout` seconds
    (default GIT_TIMEOUT) is killed with its whole process group and raises RuntimeError. With `check`, a non-zero exit
    status raises.
    `env` is added to the process environment (`GIT_INDEX_FILE` for a temporary index). `writable`: directories this one
    call may write besides the workspace (only `export_tree` is given one: the policy of every other call has none)."""
    if _required and _policy is None:
        raise RuntimeError("the sandbox is on but no git policy is configured; refusing to run git unsandboxed")
    argv, penv = _argv(args), None
    if _policy is not None or _owner:
        name, email = _owner or _identity
        argv[1:1] = ["-c", f"user.name={name}", "-c", f"user.email={email}"]
    if _policy is not None:
        try:
            argv = sandbox.wrap(argv, cwd=ws, policy=_policy, extra_writable=writable)
        except ValueError:   # the message may name a denied path; say nothing about it
            raise RuntimeError("the sandbox policy does not fit this workspace") from None
        penv = sandbox.env(_policy, dict(os.environ))
    if env:
        penv = {**(os.environ if penv is None else penv), **env}
    limit = GIT_TIMEOUT if timeout is None else timeout
    data = stdin.encode("utf-8") if isinstance(stdin, str) else stdin
    dec = lambda b: b.decode("utf-8", "backslashreplace") if isinstance(b, bytes) else b   # any byte may be in a name
    for attempt in range(1, len(sandbox.WRAPPER_PAUSES) + 2):
        proc = subprocess.Popen(argv, cwd=ws, env=penv, stdin=subprocess.PIPE if data is not None else subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                                preexec_fn=sandbox.preexec() if _policy is not None else None)
        try:
            out, err = proc.communicate(data, timeout=limit)
        except subprocess.TimeoutExpired:
            _kill_group(proc)
            clear_index_lock(ws)   # a killed `git add` leaves its lock, which would fail every later call
            raise RuntimeError(f"git {args[0] if args else ''} timed out after {limit:g}s") from None
        except BaseException:   # Ctrl-C and the like: nothing git started may outlive the orchestrator
            try:
                _kill_group(proc)
            finally:
                clear_index_lock(ws)   # nor the lock it held: see `clear_index_lock`
            raise
        text = dec(err)
        lines = text.splitlines()
        if not sandbox.wrapper_failed(proc.returncode, text, dec(out), argv):   # git said something, or ran: see there for what a wrapper that could not start it prints
            sandbox.wrapper_unknown(f"git {args[0] if args else ''}", proc.returncode, text, dec(out))
            break
        # the message names mounts, so it goes to the operator's log and not into the error, which can reach a session's prompt
        if not sandbox.wrapper_try(f"git {args[0] if args else ''}", attempt, proc.returncode, text):
            raise EnvironmentFailed(f"git {args[0] if args else ''}: the sandbox wrapper could not start the command ({attempt} tries; exit status {proc.returncode})")
        argv = sandbox.retry_argv(argv, attempt, proc.returncode, text)   # a scope that cannot be made any more: the next try runs under prlimit, or the run stops
    if check and proc.returncode != 0:
        err_text = "\n".join(l for l in lines if not l.startswith("bwrap:")).strip()   # bwrap lines name mounts
        if not err_text:   # nothing of git's own to say: a process that was killed (a signal is a negative status) or a wrapper that could not start git
            err_text = f"exit status {proc.returncode}" + (" (the sandbox wrapper's own message is not shown)" if any(l.startswith("bwrap:") for l in lines) else "")
        if full := _FULL_RE.search(err_text):
            raise DiskFull(errno.ENOSPC if full[1] else errno.EDQUOT, full[1] or full[2])
        raise RuntimeError(f"git {' '.join(args)} failed: {err_text}")
    if raw:
        return out
    return dec(out).strip() if strip else dec(out)


FULL_DISK = (errno.ENOSPC, errno.EDQUOT)
# git's own words for them, at the end of one of its lines (a path that holds them is followed by the rest of the sentence)
_FULL_RE = re.compile(r"(?:: |\()(?:(No space left on device)|(Disk quota exceeded))\)?$", re.MULTILINE)


class DiskFull(OSError):
    """git could not write because the disk, or the quota, is full."""


def disk_full(e: BaseException) -> bool:
    """Whether `e` is an error of the orchestrator's own writes or git calls on a full disk: the machine's, and no reason to run a session again."""
    return isinstance(e, OSError) and e.errno in FULL_DISK


def orchestrated(fn):
    """A git or file-system failure in an operation a node runs is a retryable NodeError, not a crash."""
    @functools.wraps(fn)
    def inner(*a, **k):
        try:
            return fn(*a, **k)
        except (RuntimeError, OSError) as e:
            if disk_full(e):
                raise
            raise NodeError(f"{fn.__name__} failed: {str(e)[:300]}") from None
    return inner


def _walk_dirs(ws: Path, visit, visit_dir=None) -> list[str]:
    """Call `visit(dir, entry)` for every non-directory, non-link entry below the workspace (and `visit_dir(dir)` for
    every directory, the workspace included); see `safefs.walk`: each directory is opened up to its owner (a mode-000
    one cannot be listed), nothing is ever followed, no absolute path is built, and an error is raised, not
    skipped. The top-level `.git` is not entered. Returns the relative paths of the entries that break the
    structural limit (`safefs.MAX_DEPTH`, `safefs.MAX_REL_BYTES`): they are not entered or visited."""
    over: list[str] = []
    for d in safefs.walk(ws):
        over += map(os.fsdecode, d.over)
        if d.depth == 0:
            d.descend[:] = [n for n in d.descend if n != b".git"]
        if visit_dir is not None:
            visit_dir(d)
        if visit is not None:
            over_here = set(d.over)   # a set: a directory of tens of thousands of entries is one pass, not a quadratic one
            for e in d.entries:
                if not e.is_symlink() and not e.is_dir() and d.path(e.name) not in over_here:
                    visit(d, e)
    return over


OVERLAY_XATTRS = ("user.overlay.", "trusted.overlay.")   # what overlayfs reads as its own bookkeeping


def _pinned(name: bytes, dir_fd: int, fn) -> None:
    """Call `fn(proc_path, st)` on the entry `name` of the directory `dir_fd` itself: it is pinned with O_PATH and
    never followed (a symlink is skipped), and `fn` reaches it through /proc/self/fd, so nothing it does can land on a
    link's target."""
    fd = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dir_fd)
    try:
        st = os.fstat(fd)
        if not stat.S_ISLNK(st.st_mode):
            fn(f"/proc/self/fd/{fd}", st)
    finally:
        os.close(fd)


def _strip_overlay_xattrs_of(proc: str) -> None:
    """Remove every `user.overlay.*` / `trusted.overlay.*` attribute of the entry behind `proc` (a /proc/self/fd
    path). A file that carries one (say `user.overlay.metacopy`) is unreadable (EPERM) inside a tmp-overlay of its
    directory, and git does not see it."""
    try:
        names = os.listxattr(proc)
    except OSError as e:
        if e.errno in (errno.ENOTSUP, errno.ENODATA):
            return
        raise
    for n in names:
        if n.startswith(OVERLAY_XATTRS):
            try:
                os.removexattr(proc, n)
            except OSError as e:
                if e.errno not in (errno.ENOTSUP, errno.ENODATA):
                    raise


def _own_file(name: bytes, dir_fd: int) -> None:
    """Give a regular file owner read and write (a mode-000 file makes git fail on every attempt)."""
    def fix(proc: str, st: os.stat_result) -> None:
        if stat.S_ISREG(st.st_mode) and st.st_mode & 0o600 != 0o600:
            os.chmod(proc, stat.S_IMODE(st.st_mode) | 0o600)
    _pinned(name, dir_fd, fix)


def sweep(ws: Path) -> list[str]:
    """Remove what git cannot handle and an agent can leave: FIFOs, sockets and devices (never symlinks or
    regular files), open up directories without owner rwx so that `git clean` can remove them, give regular
    files owner read/write, and strip overlayfs attributes from files and directories (links are never followed).
    Returns the relative paths of entries that break the structural limit (see `safefs.walk`); they are left
    alone for the caller to report and remove (`remove_overlimit`)."""
    def visit(d: safefs.Dir, e: safefs.Entry) -> None:
        mode = e.lstat().st_mode
        if stat.S_ISREG(mode):
            _own_file(e.name, d.fd)
            _pinned(e.name, d.fd, lambda proc, st: _strip_overlay_xattrs_of(proc))
        else:
            safefs.remove_at(d.fd, e.name)
    return _walk_dirs(ws, visit, lambda d: _strip_overlay_xattrs_of(f"/proc/self/fd/{d.fd}"))


def remove_overlimit(ws: Path) -> list[str]:
    """Remove every entry that breaks the structural limit (and what is below it), each by its own name through
    descriptors: git cannot see such a tree (or fails on it), so `reset` and `clean` leave it. Returns what went."""
    gone = []
    for rel in sweep(ws):
        if safefs.remove(ws, rel):
            gone.append(rel)
    return gone


def nested_repos(ws: Path) -> list[str]:
    """Relative paths of every `.git` file or directory below the top level. A nested repository carries its
    own config and attributes (clean filters, fsmonitor) that the orchestrator's git would run."""
    found = []
    for d in safefs.walk(ws):
        if d.depth > 0 and any(e.name == b".git" for e in d.entries):
            found.append(os.fsdecode(d.path(b".git")))
        d.descend[:] = [n for n in d.descend if n != b".git"]
    return found


def strip_nested(ws: Path, *, swept: bool = False) -> list[str]:
    """Delete every nested repository (see `nested_repos`); returns what was removed. `swept`: the caller has just
    run `sweep`."""
    if not swept:
        sweep(ws)
    gone = nested_repos(ws)
    for rel in gone:
        safefs.remove(ws, rel)
    return gone


@orchestrated
def oversized(ws: Path) -> list[str]:
    """Relative paths of the regular files that `git add -A` is about to hash and that are larger than
    `treecheck.MAX_FILE_BYTES` by `st_size` (a sparse file counts by its apparent size): the untracked ones git does
    not ignore, and the tracked ones that have changed. Ignored files are not looked at (git never reads them), links
    are not followed. Hygiene only: the tree check refuses such a file in a tree whatever this did."""
    found = []
    for listing in (("--others", "--exclude-standard"), ("-m",)):
        raw = git(ws, "ls-files", "-z", *listing, strip=False, raw=True)
        for name in dict.fromkeys(n for n in raw.split(b"\0") if n and not n.endswith(b"/")):
            st = safefs.lstat(ws, name)
            if st is not None and stat.S_ISREG(st.st_mode) and st.st_size > treecheck.MAX_FILE_BYTES:
                found.append(os.fsdecode(name))
    return found


def init(ws: Path) -> None:
    if not (ws / ".git").exists():
        git(ws, "init", "-q", "-b", "main")
    if not git(ws, "config", "user.email", check=False):
        git(ws, "config", "user.email", "factory@localhost")
        git(ws, "config", "user.name", "software-factory")
    exclude(ws, ".factory/events.jsonl")


def exclude(ws: Path, pattern: str) -> None:
    """Keep `pattern` out of what `git add -A` stages, for the orchestrator's own files (`.git/info/exclude`: it is
    not part of any tree, so no ignore file an agent writes can lift it). Idempotent; never fatal."""
    try:
        safefs.ensure_dir(ws, ".git/info")
        try:
            current = safefs.read(ws, ".git/info/exclude", 1024 * 1024).decode("utf-8", "replace")
        except (FileNotFoundError, safefs.NotRegular):
            current = ""
        if pattern not in current.splitlines():
            safefs.write(ws, ".git/info/exclude", current + ("" if current.endswith("\n") or not current else "\n") + pattern + "\n")
    except (OSError, ValueError, safefs.Unsafe):
        pass


def head_tree(ws: Path) -> str:
    """The tree id of HEAD; the empty tree before the first commit."""
    out = git(ws, "rev-parse", "--verify", "-q", "HEAD^{tree}", check=False)
    return out if re.fullmatch(r"[0-9a-f]{40}", out) else EMPTY_TREE


@orchestrated
def stage_all(ws: Path) -> str:
    """Make the workspace stageable (availability hygiene only: what git cannot handle is removed, nothing is judged),
    stage all of it, and return the id of the tree that is now the index. Every judgement is made of that tree."""
    clear_index_lock(ws)   # one a killed run (Ctrl-C during `git add`) left would fail this staging and every retry of it
    remove_overlimit(ws)   # runs `sweep` as well
    strip_nested(ws, swept=True)
    for rel in oversized(ws):
        safefs.remove(ws, rel)
    git(ws, "add", "-A")
    return git(ws, "write-tree")


@orchestrated
def status_paths(ws: Path) -> list[str]:
    """Every path in which the workspace differs from HEAD, as git sees it and without changing a file of the
    workspace: modified, deleted, added, untracked (each file, not just its directory) and ignored ones (an ignored
    directory as `dir/`). Used to compare a workspace an operator has touched with what the orchestrator committed."""
    raw = git(ws, "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all",
              "--ignored=matching", strip=False, raw=True)
    return [os.fsdecode(rec[3:]) for rec in raw.split(b"\0") if len(rec) > 3]


LINK_TEXT_MAX = 4096


@orchestrated
def tree_entries(ws: Path, tree: str) -> list[treecheck.Entry]:
    """The recursive listing of `tree` (directories included) with the size of every blob and the text of every
    link. Link texts come from one `cat-file --batch`; one longer than LINK_TEXT_MAX is cut at LINK_TEXT_MAX + 1 bytes,
    which `treecheck.problems` rejects."""
    raw = git(ws, "ls-tree", "-r", "-t", "-l", "-z", "--full-tree", tree, strip=False, raw=True)
    rows: list[tuple[int, bytes | None, bytes, bytes]] = []   # mode, size, object id, path
    for rec in raw.split(b"\0"):
        if not rec:
            continue
        meta, path = rec.split(b"\t", 1)
        mode, _, oid, size = meta.split()
        rows.append((int(mode, 8), None if size == b"-" else int(size), oid, path))
    ids = list(dict.fromkeys(oid for mode, _, oid, _ in rows if mode == treecheck.LINK))
    texts: dict[bytes, bytes] = {}
    if ids:
        out = git(ws, "cat-file", "--batch", stdin=b"\n".join(ids) + b"\n", strip=False, raw=True)
        pos = 0
        for oid in ids:
            nl = out.index(b"\n", pos)
            head_line = out[pos:nl].split()
            if len(head_line) != 3 or head_line[1] != b"blob":
                raise RuntimeError("git cat-file --batch gave an unexpected answer for a link")
            n = int(head_line[2])
            texts[oid] = out[nl + 1:nl + 1 + min(n, LINK_TEXT_MAX + 1)]
            pos = nl + 1 + n + 1
    return [treecheck.Entry(path, mode, size, texts.get(oid) if mode == treecheck.LINK else None, oid.decode())
            for mode, size, oid, path in rows]


@orchestrated
def blob_id(ws: Path, data: bytes) -> str:
    """The id git gives a blob of exactly `data` in the repository `ws` (its object format decides the hash; nothing is
    written, no filter is applied)."""
    return git(ws, "hash-object", "--stdin", stdin=data)


@orchestrated
def tree_blob_ids(ws: Path, tree: str, paths: list[str]) -> dict[str, tuple[int, str]]:
    """{path: (git mode, object id)} of those `paths` that `tree` has as an entry (a blob or a link; a path that is a
    directory in the tree is left out, as is one the tree does not have)."""
    found: dict[str, tuple[int, str]] = {}
    for start in range(0, len(paths), 200):
        raw = git(ws, "ls-tree", "-z", "--full-tree", tree, "--", *paths[start:start + 200], strip=False, raw=True)
        for rec in raw.split(b"\0"):
            if not rec:
                continue
            meta, path = rec.split(b"\t", 1)
            mode, kind, oid = meta.split()
            if kind == b"blob":
                found[os.fsdecode(path)] = (int(mode, 8), oid.decode())
    return found


def _batch_blob(out: bytes, pos: int, oid: bytes | str) -> tuple[bytes, int]:
    """(the bytes of the blob `oid`, the offset after it) read from the `git cat-file --batch` output `out` at `pos`. The header must be
    `<oid> blob <size>` with a numeric size and the data and the newline that ends it must be there; anything else (`<oid> missing`
    for an object the repository lacks, another type, a cut-off answer) is a RuntimeError that names the object and what git said, not an
    IndexError or ValueError from the middle of a parse."""
    name = oid.decode(errors="replace") if isinstance(oid, bytes) else oid
    nl = out.find(b"\n", pos)
    head = out[pos:nl] if nl >= 0 else out[pos:pos + 200]
    fields = head.split()
    if nl < 0 or len(fields) != 3 or fields[1] != b"blob" or not fields[2].isdigit():
        said = head[:120].decode("utf-8", "replace")
        raise RuntimeError(f"git cat-file --batch gave an unexpected answer for object {name}: {said!r}")
    n = int(fields[2])
    end = nl + 1 + n
    if len(out) < end + 1 or out[end:end + 1] != b"\n":
        raise RuntimeError(f"git cat-file --batch gave an incomplete answer for object {name}: {n} bytes announced")
    return out[nl + 1:end], end + 1


@orchestrated
def tree_dir_blobs(ws: Path, tree: str, directory: str, suffix: str) -> list[tuple[str, int, bytes | None]]:
    """(name, mode, content) of every entry of `directory` (a top-level directory) in `tree` whose name ends in `suffix`,
    read from git's objects. The content is None unless the entry is a regular blob of at most `safefs.MAX_READ` bytes.
    Empty when `tree` has no such directory."""
    if git(ws, "cat-file", "-t", f"{tree}:{directory}", check=False) != "tree":
        return []
    raw = git(ws, "ls-tree", "-z", "-l", tree, f"{directory}/", strip=False, raw=True)
    rows = []
    for rec in raw.split(b"\0"):
        if not rec:
            continue
        meta, path = rec.split(b"\t", 1)
        mode, kind, oid, size = meta.split()
        name = os.fsdecode(path.rsplit(b"/", 1)[-1])
        if name.endswith(suffix):
            if kind == b"blob" and not size.isdigit():   # `ls-tree -l` prints `BAD` for an object the repository lacks
                raise RuntimeError(f"git ls-tree gave no size for the object {oid.decode(errors='replace')} of {name!r} ({size[:20].decode(errors='replace')!r})")
            rows.append((name, int(mode, 8), oid, kind == b"blob" and int(mode, 8) in (treecheck.REG, treecheck.EXEC)
                         and int(size) <= safefs.MAX_READ))
    want = [oid for _, _, oid, ok in rows if ok]
    data: dict[bytes, bytes] = {}
    if want:
        out = git(ws, "cat-file", "--batch", stdin=b"\n".join(dict.fromkeys(want)) + b"\n", strip=False, raw=True)
        pos = 0
        for oid in dict.fromkeys(want):
            data[oid], pos = _batch_blob(out, pos, oid)
    return [(name, mode, data.get(oid) if ok else None) for name, mode, oid, ok in rows]


@orchestrated
def changed_between(ws: Path, a: str, b: str) -> list[bytes]:
    """The paths whose entry differs between tree `a` and tree `b` (files; a directory is its files)."""
    out = git(ws, "diff-tree", "-r", "-z", "--name-only", "--no-renames", "--ignore-submodules=none", a, b,
              strip=False, raw=True)
    return [n for n in out.split(b"\0") if n]


@orchestrated
def paths_since(ws: Path, since: object, head: str) -> list[str] | None:
    """The files that differ between the commit `since` and the commit `head` (a rename is the old path and the new one, a deletion the
    deleted path), or None when `since` is not a commit id that `head` has in its history: anything else (a state from before, text of
    a damaged file, a branch or a tree name, an option) is not a range. Read from git's objects, never from the working tree."""
    if not isinstance(since, str) or not re.fullmatch(r"[0-9a-f]{40}", since) or git(ws, "cat-file", "-t", since, check=False) != "commit":
        return None
    try:
        git(ws, "merge-base", "--is-ancestor", since, head)   # exit 1: not an ancestor
    except RuntimeError:
        return None
    return [os.fsdecode(n) for n in changed_between(ws, since, head)]


class Unscanned(str):
    """The one "line" `added_between` reports for a blob it did not read (see `MAX_SCAN_BYTES`). A class of its own, so that
    no line of a file, whatever it says, can be mistaken for it."""


MAX_SCAN_BYTES = 32 * 1024 * 1024   # a build with a stack: a blob over this (new, or the old one it is compared with) is not read line by line
# A build without a stack reads every blob the tree check lets in (`treecheck.MAX_FILE_BYTES`), as it did before stacks existed.
UNSCANNED = Unscanned("<file too large to scan for markers>")
_BATCH_BYTES = 64 * 1024 * 1024     # blob bytes held in memory by one `cat-file --batch` call


def _decode(raw: bytes, old: bool) -> str:
    """UTF-8 with U+FFFD for what is not (a marker is ASCII and survives); `old` (a build without a stack): as the text of
    `git diff` was decoded at a086af8, with `backslashreplace`."""
    return raw.decode("utf-8", "backslashreplace" if old else "replace")


_BREAKS = re.compile("[\r\x0b\x0c\x1c-\x1e\x85\u2028\u2029]")   # what `str.splitlines` ends a line at, besides LF


def _a086af8_lines(line: str) -> list[str]:
    """The added lines `git diff-tree -p` text gave `line` (one LF-terminated row of a diff, without its `+`) when it was cut with
    `str.splitlines()`, as `added_between` did at commit a086af8 and still does for a build without a stack: the part before the
    first line-break character, and each later part only when it begins with `+` (the old parser took it for another added row;
    a part that does not begin with it was no row at all, so a marker written after a form feed was never read). A line with no such
    character is itself."""
    if _BREAKS.search(line) is None:
        return [line]
    parts = ("+" + line).splitlines()
    return [parts[0][1:], *(p[1:] for p in parts[1:] if p.startswith("+") and not p.startswith("+++ "))]


def _lines(data: bytes, old: bool = False) -> list[str]:
    """The lines of a blob, which is what `added_between` means by a line: the bytes up to each LF (a last line without one
    counts; an empty blob has none), a CR before the LF dropped (CRLF), each decoded as UTF-8 with U+FFFD for what is not
    (a marker is ASCII and survives). Nothing else ends a line here (a form feed, a NUL, U+2028 stay inside it), so that a
    character a text tool treats as a line break cannot split a line and hide the rest of it. `old`: see `_decode`; the line
    breaks of `_a086af8_lines` are the caller's."""
    parts = data.split(b"\n")
    if parts[-1] == b"":
        parts.pop()
    return [_decode(p[:-1] if p.endswith(b"\r") else p, old) for p in parts]


def _at_lone_cr(line: str) -> list[str]:
    """`line` split at each CR that is left in it (a file with CR line endings is one line to git): "a\\rb\\r" is "a", "b"."""
    parts = line.split("\r")
    if len(parts) > 1 and parts[-1] == "":
        parts.pop()
    return parts


def _sizes(ws: Path, oids: list[str], limit: int | None = None) -> dict[str, int | None]:
    """{object id: its size} for each of `oids` (one `cat-file --batch-check` call); None for what is not a blob or is over
    `limit` (MAX_SCAN_BYTES unless given), which is not read."""
    wanted = list(dict.fromkeys(oids))
    if not wanted:
        return {}
    head = git(ws, "cat-file", "--batch-check=%(objectname) %(objecttype) %(objectsize)", stdin=b"\n".join(o.encode() for o in wanted) + b"\n",
               strip=False, raw=True).split(b"\n")
    sizes: dict[str, int | None] = {}
    for oid, row in zip(wanted, head, strict=False):   # the batch output ends in an empty element
        fields = row.split()
        sizes[oid] = int(fields[2]) if len(fields) == 3 and fields[1] == b"blob" and int(fields[2]) <= (MAX_SCAN_BYTES if limit is None else limit) else None
    return sizes


def _blobs(ws: Path, oids: list[str], limit: int | None = None) -> dict[str, bytes | None]:
    """{object id: its bytes} for each of `oids`, read from git's objects in a few `cat-file --batch` calls; None for a blob
    over `limit` (MAX_SCAN_BYTES unless given; or one that is not there), which is not read."""
    wanted = list(dict.fromkeys(oids))
    sizes = _sizes(ws, wanted, limit)
    if not wanted:
        return {}
    found: dict[str, bytes | None] = {oid: None for oid in wanted}
    batch: list[str] = []
    held = 0

    def read() -> None:
        nonlocal batch, held
        if not batch:
            return
        out = git(ws, "cat-file", "--batch", stdin=b"\n".join(o.encode() for o in batch) + b"\n", strip=False, raw=True)
        pos = 0
        for oid in batch:
            found[oid], pos = _batch_blob(out, pos, oid)
        batch, held = [], 0
    for oid in wanted:
        n = sizes[oid]
        if n is None:
            continue
        if held + n > _BATCH_BYTES:
            read()
        batch.append(oid)
        held += n
    read()
    return found


@orchestrated
def line_counts(ws: Path, tree: str, paths: list[str]) -> dict[str, int]:
    """{path: its number of lines} for those `paths` that `tree` has as a regular file (mode 100644 or 100755: not a link, a
    directory or a submodule), read from git's objects one blob at a time (a blob that two paths share is read once). A line is
    what an editor or grep numbers: the bytes are not decoded, a line ends at LF, and a last line with no LF counts. A path the
    tree does not have as such, and a blob over `MAX_SCAN_BYTES` (not read), is left out."""
    regular = {p: oid for p, (mode, oid) in tree_blob_ids(ws, tree, paths).items()
               if p in paths and mode in (treecheck.REG, treecheck.EXEC)}   # ls-tree also lists what lies below a directory path
    sizes = _sizes(ws, list(regular.values()))
    counts: dict[str, int] = {}
    for oid in dict.fromkeys(regular.values()):
        if sizes[oid] is not None:
            data = git(ws, "cat-file", "blob", oid, raw=True, strip=False)
            counts[oid] = data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
    return {p: counts[oid] for p, oid in regular.items() if oid in counts}


BINARY_PROBE = 8000   # git's own rule (xdiff `buffer_is_binary`): a NUL in the first 8000 bytes of a blob makes it binary
_HUNK = re.compile(rb"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_DIFF_FLAGS = ("-c", "core.bigFileThreshold=1g", "-c", "diff.interHunkContext=0", "diff", "-U0", "--inter-hunk-context=0", "--no-color",
               "--no-ext-diff", "--no-textconv", "--no-renames", "--diff-algorithm=myers")
# what the repository's own config or attributes would change is pinned: see `_added_by_diff`. Besides the binary threshold, the diff
# algorithm and the attributes, `diff.interHunkContext` is a key that changes what `-U0` prints: two hunks closer than it are joined into
# one, with the lines between them as context rows, which the parser takes for output that is not what git writes (ODD).
BINARY, ODD = "binary", "odd"   # why `_added_by_diff` has no lines: git calls a blob binary, or the diff is not what git writes


def _split(raw: bytes, old: bool = False) -> list[str]:
    """One line of a diff body as the lines of the scan: a CR before the end dropped, invalid UTF-8 replaced, and a lone CR that is
    left in it splitting it further (a file with CR line endings is one line to git and several to Python). `old` (a build
    without a stack): the line as `a086af8` cut it (`_a086af8_lines`)."""
    line = _decode(raw[:-1] if raw.endswith(b"\r") else raw, old)
    return _a086af8_lines(line) if old else _at_lone_cr(line)


def _added_by_diff(ws: Path, old: str, new: str, text: bool, a086af8: bool = False) -> tuple[list[str], str]:
    """(the lines blob `new` adds to blob `old`, "") from git's own diff of the two blob ids; positions count: a line that moved
    was removed and added, and a copy of an old line is added. `-U0`, no textconv, no external diff, the myers algorithm and a
    binary threshold of 1 GiB are on the command line, so that nothing in the repository's config or attribute files
    (`core.bigFileThreshold=1`, `* -diff`, `diff.<driver>.command`) changes what is read. Each hunk is consumed by the counts of its
    `@@ -a,b +c,d @@` header: b removed lines, then d added ones, each LF-terminated (a `\\ No newline at end of file` row belongs to
    neither), so no line of content is ever read as a header, and no path is taken from the patch text. `text`: read a binary file
    like any other (`--text`). `a086af8`: the lines are cut as a build without a stack has them cut (`_split`). ([], BINARY) for a blob git calls binary, ([], ODD) for output that is not what git writes (a count
    that runs past it): the caller cannot say what was added."""
    out = git(ws, *_DIFF_FLAGS, *(["--text"] if text else []), old, new, raw=True, strip=False)
    rows = out.split(b"\n")
    if rows and rows[-1] == b"":
        rows.pop()
    i, added = 0, []
    while i < len(rows) and not rows[i].startswith(b"@@ "):   # the header git writes before the first hunk
        if rows[i].startswith(b"Binary files "):
            return [], BINARY
        i += 1
    while i < len(rows):
        m = _HUNK.match(rows[i])
        if m is None:
            return [], ODD
        minus, plus = int(m.group(2) if m.group(2) is not None else 1), int(m.group(4) if m.group(4) is not None else 1)
        i += 1
        while minus or plus:
            if i >= len(rows):
                return [], ODD
            row = rows[i]
            if row.startswith(b"-") and minus:
                minus -= 1
            elif row.startswith(b"+") and plus and not minus:
                plus -= 1
                added.extend(_split(row[1:], a086af8))
            else:
                return [], ODD
            i += 1
            if i < len(rows) and rows[i].startswith(b"\\"):   # `\ No newline at end of file`
                i += 1
    return added, ""


@orchestrated
def blob_texts(ws: Path, oids: list[str], limit: int) -> dict[str, str | None]:
    """{object id: its text (UTF-8, undecodable bytes replaced)} for each of `oids`, read from git's objects; None for one that is
    not a blob or is over `limit` bytes."""
    return {oid: None if data is None else data.decode("utf-8", "replace") for oid, data in _blobs(ws, oids, limit).items()}


@orchestrated
def added_between(ws: Path, a: str, b: str, text: bool = False) -> list[tuple[str, str]]:
    """(file, line) for every line that tree `b` adds to tree `a`, read from git's objects (the working tree is not looked at).
    The paths come from `git diff-tree -z` (NUL-separated, never quoted); the lines of a file that was added are all the lines of its
    blob, and the lines of a modified file come from git's own diff of the old and the new blob (`_added_by_diff`: by position, so a
    marker moved from one test to another is an added line again). No diff text is parsed for a name, and no content of a file can
    be read as a header. A line is LF-terminated, a CR before the LF dropped, a lone CR splits further, invalid UTF-8 decodes with
    replacement (a build with a stack; without one the lines are cut as `a086af8` cut them, with `str.splitlines()`, and invalid UTF-8
    is decoded with `backslashreplace`: see `_a086af8_lines`). A deleted file, a mode change and a gitlink have no added line. A binary file (a NUL in its first BINARY_PROBE bytes)
    adds no line, as `git diff -p` always reported it, unless `text` is set (a build with a stack: its markers are read in any file).
    A blob over MAX_SCAN_BYTES (a build with a stack; without one, `treecheck.MAX_FILE_BYTES`, the size the tree check lets in, so that
    a marker in a file of 40 MB is read as it was), or a modified file that git's diff gives no lines for, is reported as one `UNSCANNED`
    pseudo-line, which a build with a stack treats as a hit and a build without one ignores."""
    raw = [r for r in _raw_changes(ws, a, b) if r.new_mode in (treecheck.REG, treecheck.EXEC, treecheck.LINK)]
    limit = MAX_SCAN_BYTES if text else treecheck.MAX_FILE_BYTES   # without a stack: every blob the tree check lets in, as before stacks
    sizes = _sizes(ws, [oid for r in raw for oid in (r.new_oid, r.old_oid if r.compares else "") if oid], limit)
    texts = _blobs(ws, [r.new_oid for r in raw if not r.compares and sizes[r.new_oid] is not None], limit)   # an added file: every line is added
    out: list[tuple[str, str]] = []
    for r in raw:
        path = r.path.decode("utf-8", "backslashreplace")
        if sizes[r.new_oid] is None or (r.compares and sizes[r.old_oid] is None):
            out.append((path, UNSCANNED))
        elif not r.compares:
            data = texts[r.new_oid] or b""
            if text or b"\0" not in data[:BINARY_PROBE]:
                if text:
                    out.extend((path, part) for line in _lines(data) for part in _at_lone_cr(line))
                else:
                    out.extend((path, part) for line in _lines(data, True) for part in _a086af8_lines(line))
        elif r.old_oid != r.new_oid:   # the same blob under another mode adds nothing
            lines, why = _added_by_diff(ws, r.old_oid, r.new_oid, text, not text)
            if why == ODD or (why == BINARY and text):
                out.append((path, UNSCANNED))
            out.extend((path, line) for line in lines)
    return out


@orchestrated
def added_at(ws: Path, a: str, b: str, wanted: re.Pattern | None = None) -> list[tuple[str, list[str], list[int], list[str]]]:
    """(file, its lines, the numbers (from 1) of the lines `b` adds to `a`, the lines it removes) for each changed file, with the lines and
    the files that `added_between` reads for a build without a stack (not a binary file, not one over `treecheck.MAX_FILE_BYTES`). `wanted`: a file
    that adds no line in which it is found is still named, with no lines (its blobs are not read): it is looked for in git's own rows, so it may not
    be anchored nor look behind."""
    raw = [r for r in _raw_changes(ws, a, b) if r.new_mode in (treecheck.REG, treecheck.EXEC, treecheck.LINK) and r.old_oid != r.new_oid]
    sizes = _sizes(ws, [oid for r in raw for oid in (r.new_oid, r.old_oid if r.compares else "") if oid], treecheck.MAX_FILE_BYTES)
    whole = _blobs(ws, [r.new_oid for r in raw if not r.compares], treecheck.MAX_FILE_BYTES)
    out = []
    for r in raw:
        if sizes[r.new_oid] is None or (r.compares and sizes[r.old_oid] is None) or (not r.compares and b"\0" in whole[r.new_oid][:BINARY_PROBE]):
            continue
        path = r.path.decode("utf-8", "backslashreplace")
        rows = git(ws, *_DIFF_FLAGS, r.old_oid, r.new_oid, raw=True, strip=False).split(b"\n") if r.compares else []
        if wanted and not (any(wanted.search(_decode(row, True)) for row in rows if row.startswith(b"+")) if r.compares else wanted.search(_decode(whole[r.new_oid], True))):
            out.append((path, [], [], []))
            continue
        blobs = _blobs(ws, [r.old_oid, r.new_oid], treecheck.MAX_FILE_BYTES) if r.compares else whole
        lines, before = _lines(blobs[r.new_oid], True), _lines(blobs[r.old_oid], True) if r.compares else []
        added, removed = [] if r.compares else list(range(1, len(lines) + 1)), []
        for row in rows:
            if m := _HUNK.match(row):   # a row of content starts with `+`, `-` or `\`, never with `@`
                was, gone, now, came = (int(n) if n is not None else 1 for n in m.groups())
                removed += before[was - 1:was - 1 + gone]
                added += range(now, now + came)
        out.append((path, lines, added, removed))
    return out


class RawChange(NamedTuple):
    status: str       # git's letter: A added, M modified (content or mode), D deleted, T type changed
    old_mode: int
    new_mode: int
    old_oid: str
    new_oid: str
    path: bytes

    @property
    def compares(self) -> bool:
        """Whether the old blob is what the new one is compared with: both are blobs of one kind (a file, or a link)."""
        return self.status == "M" and (self.old_mode == treecheck.LINK) == (self.new_mode == treecheck.LINK) \
            and self.old_mode in (treecheck.REG, treecheck.EXEC, treecheck.LINK)


def _raw_changes(ws: Path, a: str, b: str) -> list[RawChange]:
    """`git diff-tree -r -z` of the two trees, parsed: every path whose entry differs, with the modes and object ids on both
    sides (no rename detection; gitlinks are reported, not ignored). Paths are the exact bytes: NUL-separated, never quoted."""
    raw = git(ws, "diff-tree", "-r", "-z", "--no-renames", "--ignore-submodules=none", a, b, strip=False, raw=True)
    tokens, out, i = raw.split(b"\0"), [], 0
    while i + 1 < len(tokens):
        if not tokens[i].startswith(b":"):   # a record is `:<old mode> <new mode> <old id> <new id> <status>` NUL path NUL
            i += 1
            continue
        old_mode, new_mode, old_id, new_id, status = tokens[i][1:].split()[:5]
        out.append(RawChange(status.decode()[:1], int(old_mode, 8), int(new_mode, 8), old_id.decode(), new_id.decode(), tokens[i + 1]))
        i += 2
    return out


class TreeChange(NamedTuple):
    path: str     # as the file system names it (`os.fsdecode`: `os.fsencode` gives git's bytes back)
    status: str   # git's letter: A added, M modified (content or mode), D deleted, T type changed
    mode: int     # the mode and object id in tree `b` (zeros for a deleted path)
    oid: str


@orchestrated
def changes_between(ws: Path, a: str, b: str) -> list[TreeChange]:
    """Every file whose entry differs between tree `a` and tree `b`, with its status and its mode and object id in `b` (no
    rename detection: a rename is a deletion and an addition). Read from git's objects; the working tree is not looked at."""
    return [TreeChange(os.fsdecode(r.path), r.status, r.new_mode, r.new_oid) for r in _raw_changes(ws, a, b)]


@orchestrated
def tree_taking(ws: Path, base: str, entries: list[TreeChange], scratch: Path) -> str:
    """The id of the tree that is `base` with each of `entries` (their paths, with the mode and object id they carry) set,
    built with git plumbing through a temporary index file in the directory `scratch`: the workspace, its index and its HEAD
    are not touched, and nothing is read from its working tree. The objects must exist (they come from a tree of this repository)."""
    scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
    index = scratch / f".index-taking-{os.getpid()}"
    index_lock = index.with_name(index.name + ".lock")
    safefs.remove_tree(index)
    safefs.remove_tree(index_lock)
    extra, root = {"GIT_INDEX_FILE": str(index)}, (scratch,)
    try:
        git(ws, "read-tree", base, env=extra, writable=root)
        if entries:
            records = b"".join(b"%o %s\t%s\0" % (e.mode, e.oid.encode(), os.fsencode(e.path)) for e in entries)
            git(ws, "update-index", "-z", "--index-info", stdin=records, env=extra, writable=root)
        return git(ws, "write-tree", env=extra, writable=root)
    finally:
        safefs.remove_tree(index)
        safefs.remove_tree(index_lock)


@orchestrated
def modified_test_files_between(ws: Path, a: str, b: str, is_test: re.Pattern | None = None) -> list[str]:
    """Test files that tree `b` edited or deleted relative to tree `a` (new test files do not count). `is_test` is what says a path is one: a
    build with a stack passes the stack's `test_paths`, so that a fake or a helper the stack counts as test code is listed as well; without it,
    the general idea of one (`TEST_PATH`)."""
    out = git(ws, "diff-tree", "-r", "-z", "--name-only", "--no-renames", "--diff-filter=MD", a, b, strip=False).split("\0")
    match = is_test or TEST_PATH
    return [f for f in out if f and match.search(f)]


@orchestrated
def commit_staged(ws: Path, tree: str, message: str) -> bool:
    """Commit the index, which must still be exactly `tree` (NodeError when it is not: the workspace moved under us).
    False, and nothing committed, when `tree` is what HEAD already has."""
    if git(ws, "write-tree") != tree:
        raise NodeError("the index no longer matches the tree that was judged")
    if tree == head_tree(ws):
        return False
    git(ws, "commit", "-q", "--no-verify", "-m", safefs.text(message).replace("\0", ""))
    return True


class Refused(RuntimeError):
    """A git operation that was refused on purpose (a source that is not what it must be, a ref that may not be written): the message is one
    line and says why."""


HOST_GIT_TIMEOUT = 900   # seconds one host git call may take (a clone of a large repository)
MAX_COMMIT_MESSAGE = 16 * 1024   # bytes of a commit message `commit_tree` writes
_SHA1 = re.compile(r"[0-9a-f]{40}")


def host_git(cwd: Path, *args: str, stdin: bytes | None = None, timeout: float | None = None,
             overrides: tuple[str, ...] = ()) -> tuple[int, bytes, str]:
    """One git call about a repository the factory does not own (the operator's checkout a change run reads and delivers into), run
    on the host and never under the workspace's sandbox policy. Returns (exit status, stdout bytes, one-line stderr).
    It has the defences of `_argv` and these: every `GIT_*` variable of the process is dropped (`GIT_DIR`, `GIT_SSH_COMMAND`,
    `GIT_EXTERNAL_DIFF` and the rest cannot steer it), no global or system config is read (`GIT_CONFIG_GLOBAL=/dev/null`,
    `GIT_CONFIG_NOSYSTEM`, and a `HOME` that is an empty directory made for the call, so there is no `~/.config/git` either), only
    the `file` protocol may be used (`GIT_ALLOW_PROTOCOL`: an `url.*.insteadOf` in the repository cannot turn a path into an ssh or
    ext transport), nothing is asked of a terminal, no optional lock is taken (a read never rewrites an index) and no LFS filter
    runs. `overrides` are `key=value` config pairs given on the command line, which beat the repository's own config. A call
    that takes longer than `timeout` is killed with its process group."""
    home = tempfile.mkdtemp(prefix="sf-git-home-")
    try:
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update({"HOME": home, "XDG_CONFIG_HOME": home, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_ALLOW_PROTOCOL": "file", "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "GIT_LFS_SKIP_SMUDGE": "1",
                    "GIT_ASKPASS": "true", "LC_ALL": "C"})
        argv = _argv((*(x for kv in overrides for x in ("-c", kv)), *args))
        proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        limit = HOST_GIT_TIMEOUT if timeout is None else timeout
        try:
            out, err = proc.communicate(stdin, timeout=limit)
        except subprocess.TimeoutExpired:
            _kill_group(proc)
            raise RuntimeError(f"git {args[0] if args else ''} timed out after {limit:g}s") from None
        except BaseException:
            _kill_group(proc)
            raise
        lines = [l.strip() for l in err.decode("utf-8", "backslashreplace").splitlines() if l.strip()]
        return proc.returncode, out, " ".join(lines)[:300]
    finally:
        safefs.remove_tree(Path(home))


def _host_ok(cwd: Path, *args: str, overrides: tuple[str, ...] = ()) -> str:
    """`host_git` that must succeed; its stdout as stripped text."""
    rc, out, err = host_git(cwd, *args, overrides=overrides)
    if rc != 0:
        raise RuntimeError(f"git {args[0]} failed: {err or f'exit status {rc}'}")
    return out.decode("utf-8", "backslashreplace").strip()


# What the source's own config could otherwise run while its objects are read (upload-pack runs in it): `core.alternateRefsCommand` names a
# program the repository's own config chooses. The command line beats the repository's config, and reaches the child process.
SOURCE_OVERRIDES = ("core.alternateRefsCommand=true",)


def clone_at(src: Path, dest: Path, rev: str) -> str:
    """A clone of the repository whose top level is `src`, checked out at the commit `rev` names (a sha, a branch, a tag, `HEAD~2`: read
    in `src`) as the branch `main`, in the new (or empty) directory `dest`; returns the commit's full sha.
    The clone owns every object (`--no-local`: they travel through upload-pack, so nothing is hard-linked and no alternate of the source
    is carried over; `--no-hardlinks` as well), has no submodule and no LFS content (the files are the blobs the tree names, no filter,
    eol or `.gitattributes` conversion is applied), no tags, no `origin`, no other branch, no hook and none of the source's config, and
    the factory's identity as `init` sets it. No global or system config is read (see `host_git`). `src` is only read: no file under it
    is written (no `FETCH_HEAD`, no index refresh).
    Refused (`Refused`, one line, `dest` left as it was): `src` is not the top level of a repository with a work tree (a subdirectory,
    a bare repository, a work tree whose git directory says another one), is shallow (its history is not whole), is not sha1, `rev` names
    no commit of it, or a commit that no branch of it reaches; `dest` is not empty or lies inside `src`. A `.git` file (a linked worktree,
    a submodule checkout) is cloned like any other: the clone has its own `.git` directory and shares nothing with it.
    A clone that fails or a git call that times out is a plain RuntimeError, not `Refused`: nothing is wrong with what was asked."""
    src, dest = Path(os.path.abspath(src)), Path(os.path.abspath(dest))
    if not isinstance(rev, str) or not rev or rev.startswith("-") or any(c in rev for c in "\0\n\r"):
        raise Refused("the revision is not a name git can resolve to a commit")
    if not src.is_dir():
        raise Refused("the source is not a directory")
    if safefs.covers(src, dest):
        raise Refused("the clone cannot be made inside the source")
    existed = dest.is_dir() and not dest.is_symlink()
    if dest.exists() or dest.is_symlink():
        if not existed or any(dest.iterdir()):
            raise Refused("the destination exists and is not an empty directory")
    try:
        try:
            top = host_git(src, "rev-parse", "--show-toplevel")
            if top[0] != 0 or os.path.realpath(os.fsdecode(top[1].strip())) != os.path.realpath(src):
                raise Refused("the source is not the top level of a repository with a work tree (a subdirectory, a bare repository or not a repository)")
            if _host_ok(src, "rev-parse", "--show-object-format") != "sha1":
                raise Refused("the source repository does not use sha1 object names")
            if _host_ok(src, "rev-parse", "--is-shallow-repository") != "false":
                raise Refused("the source repository is shallow: its history is not whole (git fetch --unshallow)")
            rc, out, _ = host_git(src, "config", "--local", "--get-regexp", r"^(extensions\.partialclone|remote\..*\.promisor)$")
            if rc == 0 and any(l.split(None, 1)[-1].strip().lower() not in ("false", "no", "off", "0") for l in out.decode("utf-8", "replace").splitlines()):
                raise Refused("the source repository is a partial clone (made with --filter): not all of its objects are in it "
                              "(clone it again without --filter and run on that clone)")
            rc, out, _ = host_git(src, "rev-parse", "--verify", "-q", "--end-of-options", f"{rev}^{{commit}}")
            sha = out.decode().strip()
            if rc != 0 or not _SHA1.fullmatch(sha):
                raise Refused("the revision does not name a commit of the source repository")
        except RuntimeError as e:
            if isinstance(e, Refused) or "timed out" in str(e):   # a timeout says nothing of the source
                raise
            raise Refused(f"the source repository cannot be read: {str(e)[:200]}") from None
        dest.parent.mkdir(parents=True, exist_ok=True)
        rc, _, err = host_git(dest.parent, "clone", "--quiet", "--no-local", "--no-hardlinks", "--no-checkout", "--no-tags",
                              "--no-recurse-submodules", "--reject-shallow", "--template=", "--", str(src), str(dest), overrides=SOURCE_OVERRIDES)
        if rc != 0:
            raise RuntimeError(f"the clone failed: {err[:200]}")
        if host_git(dest, "cat-file", "-e", f"{sha}^{{commit}}")[0] != 0:
            raise Refused("the commit is reachable from no branch of the source, so a clone does not have it")
        for gone in ("objects/info/alternates", "shallow"):
            if (dest / ".git" / gone).exists():
                raise Refused(f"the clone is not self-contained (.git/{gone})")
        _host_ok(dest, "checkout", "--quiet", "--force", "-B", "main", sha)   # the empty index of `--no-checkout` is thrown away, not merged
        _host_ok(dest, "remote", "remove", "origin")
        for ref in _host_ok(dest, "for-each-ref", "--format=%(refname)").splitlines():
            if ref != "refs/heads/main":
                _host_ok(dest, "update-ref", "-d", ref)
        _host_ok(dest, "config", "user.email", DEFAULT_IDENTITY[1])
        _host_ok(dest, "config", "user.name", DEFAULT_IDENTITY[0])
        exclude(dest, ".factory/events.jsonl")
        if _host_ok(dest, "rev-parse", "HEAD") != sha:
            raise Refused("the clone is not at the commit that was asked for")
        return sha
    except BaseException:
        safefs.remove_tree(dest)
        if existed:
            dest.mkdir(exist_ok=True)
        raise


@orchestrated
def commit_tree(ws: Path, tree: str, parents: list[str] | tuple[str, ...], message: str, *, date: str | None = None) -> str:
    """The id of a new commit whose tree is `tree`, with `parents` in order, by plumbing: no index, work tree, HEAD or ref is touched (the
    object is only written). The author and committer are the factory's identity (`configure`'s, as every commit of the orchestrator),
    whatever the environment or the repository's config say, and the commit is not signed. `message` is cleaned (NUL bytes dropped,
    text that is not UTF-8 made safe), cut at MAX_COMMIT_MESSAGE bytes, never empty, and ends in one newline. `date` (git's raw form,
    `"<seconds> <+hhmm>"`) is the author and committer date: given, the same input is the same commit id, which a branch built again
    relies on; left out, it is the time now. ValueError for a tree or parent that is not a full sha1; a missing object is a NodeError."""
    for oid in (tree, *parents):
        if not isinstance(oid, str) or not _SHA1.fullmatch(oid):
            raise ValueError("a tree and its parents are named by full object ids")
    text = safefs.text(message).replace("\0", "")
    data = text.encode("utf-8")[:MAX_COMMIT_MESSAGE].decode("utf-8", "ignore").rstrip()
    body = (data or "(no message)") + "\n"
    name, email = _owner or _identity
    env = {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email}
    if date is not None:
        if not re.fullmatch(r"\d{1,12} [+-]\d{4}", date):
            raise ValueError("a date is `<seconds> <+hhmm>`")
        env.update({"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date})
    return git(ws, "commit-tree", "--no-gpg-sign", *(x for p in parents for x in ("-p", p)), "-F", "-", tree, stdin=body, env=env)


@orchestrated
def export_tree(ws: Path, tree: str, dest: Path) -> None:
    """Write the files of `tree` into the new directory `dest` (which must not exist), and make an empty `dest/.git`
    (the mount point for a read-only view of the workspace's own). A temporary index file next to `dest` is used: the
    workspace's index and files are never touched. Nothing is read from the workspace's working tree."""
    dest = Path(os.path.abspath(dest))
    dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    index = dest.parent / f".index-{dest.name}"
    index_lock = index.with_name(index.name + ".lock")
    safefs.remove_tree(index)
    safefs.remove_tree(index_lock)
    dest.mkdir()   # FileExistsError when it exists
    try:
        extra, root = {"GIT_INDEX_FILE": str(index)}, (dest.parent,)   # the only git calls that may write the export root
        git(ws, "read-tree", tree, env=extra, writable=root)
        git(ws, "checkout-index", "-a", f"--prefix={dest}/", env=extra, writable=root)
    finally:
        safefs.remove_tree(index)
        safefs.remove_tree(index_lock)
    (dest / ".git").mkdir()


@orchestrated
def unstage(ws: Path) -> None:
    git(ws, "reset", "-q", check=False)


@orchestrated
def reset_worktree(ws: Path, keep: tuple[str, ...] = ()) -> None:
    """Make the working tree exactly HEAD's: every top-level entry of the workspace except `.git` is removed, each by
    its own name through descriptors (so a tree past PATH_MAX, a mode-000 directory, a FIFO, a name that is not UTF-8,
    an ignored directory, a nested repository are all just entries), and then `git reset --hard` writes the tracked
    files back from HEAD. Ignored files do not survive. `keep`: relative paths that stay (the orchestrator's own files
    when its run directory is inside the workspace); a directory on the way to one is entered, anything else in it goes,
    and a link in its place is removed like any other entry."""
    kept = set(keep)
    ways = {"/".join(k.split("/")[:i]) for k in kept for i in range(1, len(k.split("/")))}

    def clean(rel: str) -> None:
        for name, mode in safefs.listdir(ws, rel):
            path = f"{rel}/{name}" if rel else name
            if path == ".git" or path in kept:
                continue
            if path in ways and stat.S_ISDIR(mode):
                clean(path)
            else:
                safefs.remove(ws, path)
    clean("")
    clear_index_lock(ws)
    git(ws, "reset", "-q", "--hard")


@orchestrated
def restore_path(ws: Path, rel: str) -> None:
    """Make the top-level entry `rel` of the working tree exactly HEAD's: what is there is removed as one entry, by its
    own name (a link, a deep tree, any file name), and git writes HEAD's subtree back when HEAD has one."""
    tree = git(ws, "rev-parse", "--verify", "HEAD^{tree}")   # checked: every caller runs after intake's commit
    has = git(ws, "ls-tree", tree, "--", rel).strip()   # first, and a failing git is an error, never "HEAD has none"
    safefs.remove(ws, rel)
    if has:
        git(ws, "checkout", "-q", "HEAD", "--", rel)


def head(ws: Path) -> str:
    return git(ws, "rev-parse", "HEAD")


TEST_PATH = re.compile(r"(^|/)tests?/|(^|/)test_[^/]*$|_test\.[a-z]+$|\.(test|spec)\.[a-z]+$")


def tag(ws: Path, base: str = "v0.1", suffix: str = "") -> str:
    """The next release tag. The number counts across both forms (`v0.1.3` and `v0.1.3-partial` use number 3)."""
    existing = set(git(ws, "tag", "--list", f"{base}.*").split())
    n = 0
    while f"{base}.{n}" in existing or f"{base}.{n}-partial" in existing:
        n += 1
    name = f"{base}.{n}{suffix}"
    git(ws, "tag", "-a", name, "-m", f"software-factory release {name}")
    return name
