"""Orchestrator file-system operations on trees an agent can write (the build workspace, a private home).

One rule: below a trusted root, no path component is ever followed if it is a symlink. Every operation walks
the components with `O_NOFOLLOW | O_DIRECTORY` file descriptors, so an agent-made link, FIFO, directory or
mode-000 entry cannot redirect the orchestrator or make it hang. Names that come from directory listings may
carry bytes that are not UTF-8 (they decode to lone surrogates): `text` and `fsname` make them safe for any
UTF-8 sink, while the raw name is what is passed back to these functions.
"""
from __future__ import annotations

import errno
import os
import secrets
import stat
from pathlib import Path

MAX_READ = 2 * 1024 * 1024
_CHUNK = 1 << 20


class Unsafe(OSError):
    """A component below the root is a symlink or not a directory, or the path leaves the root."""


class NotRegular(OSError):
    """A path an agent controls is not a regular file (or is too large to be read as one)."""


def text(x: object) -> str:
    """Any value as a str that every UTF-8 sink (print, a pipe, a file, hashlib) accepts."""
    s = x if isinstance(x, str) else str(x)
    return s.encode("utf-8", "backslashreplace").decode("utf-8")


def fsname(n: str | bytes | os.PathLike) -> str:
    """A name from os.walk / os.listdir / os.scandir, safe to print or log. Not for addressing the file again."""
    return text(os.fsdecode(n))


def covers(parent: Path, child: Path) -> bool:
    return child == parent or parent in child.parents


def rel(root: Path, path: Path) -> Path:
    """`path` relative to `root` by name only (nothing is resolved); ValueError when it is not below it."""
    return Path(os.path.abspath(path)).relative_to(os.path.abspath(root))


def _parts(r: str | bytes | os.PathLike) -> list[bytes]:
    raw = os.fsencode(os.fspath(r))
    if raw.startswith(b"/"):
        raise Unsafe(errno.EPERM, "path is absolute")
    parts = [p for p in raw.split(b"/") if p not in (b"", b".")]
    if b".." in parts:
        raise Unsafe(errno.EPERM, "path leaves the root")
    return parts


_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def _chmod_dir(dirfd: int, name: bytes | str) -> None:
    """Give a directory entry (never a symlink) owner rwx without following anything: the entry is pinned with
    O_PATH and chmod'ed through /proc."""
    pin = os.open(name, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dirfd)
    try:
        os.chmod(f"/proc/self/fd/{pin}", 0o700)
    finally:
        os.close(pin)


def _open_dir(dirfd: int, name: bytes | str) -> int:
    try:
        try:
            return os.open(name, _DIR, dir_fd=dirfd)
        except PermissionError:   # a mode-000 directory an agent made: open it to its owner, once
            _chmod_dir(dirfd, name)
            return os.open(name, _DIR, dir_fd=dirfd)
    except OSError as e:
        if e.errno in (errno.ELOOP, errno.ENOTDIR):
            raise Unsafe(e.errno, "a path component is a symbolic link or not a directory") from None
        raise


def _walk_to(root: Path, parts: list[bytes], *, create: bool = False) -> int:
    """An open directory fd for `root/parts`, every component opened without following links. The root itself is
    trusted (it may be reached through links; with `create` it is made if missing). Raises FileNotFoundError, or
    Unsafe. The caller closes the fd."""
    if create:
        os.makedirs(root, exist_ok=True)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        for p in parts:
            try:
                nfd = _open_dir(fd, p)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(p, 0o777, dir_fd=fd)
                except FileExistsError:
                    pass
                nfd = _open_dir(fd, p)
            os.close(fd)
            fd = nfd
        return fd
    except BaseException:
        os.close(fd)
        raise


def _fchmod_owner(fd: int) -> None:
    os.fchmod(fd, stat.S_IMODE(os.fstat(fd).st_mode) | 0o700)


_WINDOW = 16   # directory fds `_rmtree_at` keeps open at once, however deep the tree is


def _ident(fd: int) -> tuple[int, int]:
    st = os.fstat(fd)
    return st.st_dev, st.st_ino


def _open_parent(fd: int) -> int:
    """An fd for the directory that contains the one `fd` is open on (`..` is never a link)."""
    return os.open("..", _DIR, dir_fd=fd)


def _rmtree_at(pfd: int, name: bytes | str) -> None:
    """Remove the directory `name` below `pfd` and everything in it: no recursion and a bounded number of open fds
    whatever the depth, in time linear in the number of directories. Each directory is opened up to its owner (mode 000
    or read-only ones included) as it is reached; links, FIFOs and files are unlinked as themselves, never followed.
    Descending keeps the deepest `_WINDOW` directories open and notes each one's device and inode; when the way back
    up has used them all, `..` is opened from the shallowest one still held, `_WINDOW` levels at a time, and every
    directory so reached must be the one recorded on the way down (otherwise the tree was changed under us and
    nothing more is touched)."""
    path: list[bytes | str] = [name]    # path[i]: the name of the directory at depth i
    fds = [_open_dir(pfd, name)]        # fds[j] is open on the directory at depth lo + j
    ids = [_ident(fds[0])]              # ids[i]: depth i's (device, inode) when it was opened
    lo = 0
    try:
        while path:
            fd = fds[-1]
            _fchmod_owner(fd)
            sub = None
            for e in list(os.scandir(fd)):
                if e.is_dir(follow_symlinks=False):
                    sub = sub if sub is not None else e.name
                else:
                    os.unlink(e.name, dir_fd=fd)
            if sub is not None:
                try:
                    nfd = _open_dir(fd, sub)
                except FileNotFoundError:
                    continue
                path.append(sub)
                ids.append(_ident(nfd))
                fds.append(nfd)
                if len(fds) > _WINDOW:
                    os.close(fds.pop(0))
                    lo += 1
                continue
            if len(fds) == 1 and lo > 0:   # only the leaf is held: climb up to `_WINDOW` levels from it, checking each
                up: list[int] = []
                try:
                    cur = fds[0]
                    for depth in range(lo - 1, max(lo - _WINDOW, 0) - 1, -1):
                        cur = _open_parent(cur)
                        up.insert(0, cur)
                        if _ident(cur) != ids[depth]:
                            raise Unsafe(errno.EPERM, "a directory changed while it was being removed")
                except BaseException:
                    for x in up:
                        os.close(x)
                    raise
                fds[:0] = up
                lo -= len(up)
            leaf = path.pop()
            ids.pop()
            os.close(fds.pop())
            os.rmdir(leaf, dir_fd=fds[-1] if fds else pfd)
    finally:
        for fd in fds:
            os.close(fd)


def _remove_at(pfd: int, name: bytes) -> bool:
    try:
        st = os.stat(name, dir_fd=pfd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    for attempt in (0, 1):
        try:
            if stat.S_ISDIR(st.st_mode):
                _rmtree_at(pfd, name)
            else:
                os.unlink(name, dir_fd=pfd)
            return True
        except FileNotFoundError:
            return True
        except PermissionError:
            if attempt:
                raise
            _fchmod_owner(pfd)   # the directory holding it was read-only: open it up and retry
    return True


def remove(root: Path, r: str | bytes | os.PathLike) -> bool:
    """Delete what is at `root/r` and nothing else: a symlink is unlinked itself, a tree is removed with fd-based
    rmtree (read-only directories are opened up and retried), a missing path is fine, and a path that passes
    through a symlink (or a non-directory) is not there as far as this is concerned. True if something was removed."""
    parts = _parts(r)
    if not parts:
        raise Unsafe(errno.EPERM, "cannot remove the root")
    try:
        pfd = _walk_to(root, parts[:-1])
    except (FileNotFoundError, Unsafe):
        return False
    try:
        return _remove_at(pfd, parts[-1])
    finally:
        os.close(pfd)


def remove_tree(path: Path) -> bool:
    """Remove the directory or file at `path` itself, by its own name (never through a link in its parents'
    final component). For paths the orchestrator owns, e.g. a per-session scratch directory."""
    path = Path(os.path.abspath(path))
    return remove(path.parent, path.name)


def _read_fd(fd: int, n: int) -> bytes:
    return os.read(fd, n)


def read(root: Path, r: str | bytes | os.PathLike, cap: int = MAX_READ, *, clip: bool = False) -> bytes:
    """Bytes of a regular file below `root`. Refused (NotRegular) when it is a link, FIFO, device or directory, or
    when `fstat` says it is larger than `cap`, before a byte is read; a file that lies about its size is
    refused as soon as more than `cap` bytes arrive (never more than cap+1 are read). With `clip`, an oversized
    file is cut at `cap` bytes instead. FileNotFoundError when it is missing; Unsafe through a link."""
    parts = _parts(r)
    if not parts:
        raise NotRegular("not a regular file")
    pfd = _walk_to(root, parts[:-1])
    try:
        try:
            fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=pfd)
        except OSError as e:
            if e.errno == errno.ELOOP:
                raise NotRegular("not a regular file") from None
            raise
    finally:
        os.close(pfd)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise NotRegular("not a regular file")
        if st.st_size > cap and not clip:
            raise NotRegular("file too large")
        out, left = [], cap + 1
        while left > 0:
            chunk = _read_fd(fd, min(_CHUNK, left))
            if not chunk:
                break
            out.append(chunk)
            left -= len(chunk)
        data = b"".join(out)
        if len(data) > cap:
            if not clip:
                raise NotRegular("file too large")
            data = data[:cap]
        return data
    finally:
        os.close(fd)


def lstat(root: Path, r: str | bytes | os.PathLike) -> os.stat_result | None:
    """lstat of `root/r` with no link followed anywhere; None when missing. Unsafe through a link."""
    parts = _parts(r)
    if not parts:
        return os.lstat(root)
    try:
        pfd = _walk_to(root, parts[:-1])
    except FileNotFoundError:
        return None
    try:
        return os.stat(parts[-1], dir_fd=pfd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    finally:
        os.close(pfd)


def listdir(root: Path, r: str | bytes | os.PathLike = "") -> list[tuple[str, int]]:
    """(name, lstat mode) for each entry of the directory `root/r`; [] when it is missing. Names are raw (may carry
    surrogates; use `fsname` for output). Unsafe when the directory is reached through a link."""
    try:
        fd = _walk_to(root, _parts(r))
    except FileNotFoundError:
        return []
    try:
        out = []
        for e in os.scandir(fd):
            try:
                out.append((e.name, e.stat(follow_symlinks=False).st_mode))
            except OSError:
                pass
        return sorted(out)
    finally:
        os.close(fd)


MAX_REL_BYTES = 1024   # an entry whose path below the walked root is longer than this is over the structural limit ...
MAX_DEPTH = 64         # ... and so is one nested deeper than this (both are far below PATH_MAX, see `walk`)


class Entry:
    """One directory entry as `walk` lists it: the raw `name` (bytes) and answers taken from the entry itself,
    never by following it (`is_dir` is False for a link to a directory)."""
    __slots__ = ("name", "_e")

    def __init__(self, name: bytes, e: os.DirEntry):
        self.name, self._e = name, e

    def is_dir(self) -> bool:
        return self._e.is_dir(follow_symlinks=False)

    def is_symlink(self) -> bool:
        return self._e.is_symlink()

    def is_file(self) -> bool:
        return self._e.is_file(follow_symlinks=False)

    def lstat(self) -> os.stat_result:
        return self._e.stat(follow_symlinks=False)


class Dir:
    """A directory `walk` is at: `rel` its path below the root (bytes, empty for the root), `depth`, `fd` (an open
    descriptor, valid until the walk moves on: use it as `dir_fd`), `entries` (sorted by name), `descend` (the
    names of the subdirectories the walk will enter next: the caller may remove names from it) and `over` (the
    relative paths of entries that break the structural limit; they are listed in `entries` but never entered)."""
    __slots__ = ("rel", "depth", "fd", "entries", "descend", "over")

    def __init__(self, rel: bytes, depth: int, fd: int):
        self.rel, self.depth, self.fd = rel, depth, fd
        self.entries: list[Entry] = []
        self.descend: list[bytes] = []
        self.over: list[bytes] = []

    def path(self, name: bytes) -> bytes:
        return self.rel + b"/" + name if self.rel else name


def _open_root(root: Path) -> int:
    try:
        return os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except PermissionError:   # the trusted root itself was made unreadable
        os.chmod(root, stat.S_IMODE(os.stat(root).st_mode) | 0o700)
        return os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)


def _list(fd: int, rel: bytes, depth: int, max_depth: int, max_bytes: int) -> Dir:
    """Open the directory up to its owner (a mode-000 one cannot be listed) and read it."""
    if os.fstat(fd).st_mode & 0o700 != 0o700:
        _fchmod_owner(fd)
    d = Dir(rel, depth, fd)
    with os.scandir(fd) as it:
        found = sorted((os.fsencode(e.name), e) for e in it)
    for name, e in found:
        d.entries.append(Entry(name, e))
        path = d.path(name)
        if len(path) > max_bytes or depth + 1 > max_depth:
            d.over.append(path)
        elif e.is_dir(follow_symlinks=False):
            d.descend.append(name)
    return d


def walk(root: Path, *, max_depth: int = MAX_DEPTH, max_bytes: int = MAX_REL_BYTES):
    """Every directory below `root` (the root included), top-down, as `Dir` objects. The one way the orchestrator
    walks a tree an agent can write. Every directory is reached from its parent's descriptor (`openat` with
    `O_NOFOLLOW`), so no absolute path is ever built: a tree whose absolute path is longer than PATH_MAX is
    walked like any other, a link is listed but never entered, and at most `max_depth + 2` descriptors are open.
    An entry deeper than `max_depth` levels or whose relative path is longer than `max_bytes` bytes is not entered;
    it is reported in `Dir.over` (the structural limit: the caller removes it: `gitops.remove_overlimit`).
    Nothing is skipped silently: any error (a directory that cannot be opened even after being opened up to its
    owner, ELOOP, ENAMETOOLONG, ...) is raised as the OSError it is. An entry that vanished meanwhile is ignored.
    Names are bytes; `os.fsdecode` gives the str that `remove`, `lstat` and the like take back."""
    stack: list[tuple[Dir, object]] = []
    fd = _open_root(root)
    try:
        stack.append((_list(fd, b"", 0, max_depth, max_bytes), None))
    except BaseException:
        os.close(fd)
        raise
    try:
        while stack:
            d, it = stack[-1]
            if it is None:
                yield d
                it = iter(list(d.descend))
                stack[-1] = (d, it)
            name = next(it, None)
            if name is None:
                stack.pop()
                os.close(d.fd)
                continue
            try:
                nfd = _open_dir(d.fd, name)
            except FileNotFoundError:
                continue
            try:
                child = _list(nfd, d.path(name), d.depth + 1, max_depth, max_bytes)
            except BaseException:
                os.close(nfd)
                raise
            stack.append((child, None))
    finally:
        for d, _ in stack:
            os.close(d.fd)


def remove_at(pfd: int, name: bytes | str) -> bool:
    """`remove` for the entry `name` of the open directory `pfd`."""
    return _remove_at(pfd, os.fsencode(name))


def ensure_dir(root: Path, r: str | bytes | os.PathLike) -> None:
    """mkdir -p below `root` without following any link; Unsafe when a component is a link or a file."""
    os.close(_walk_to(root, _parts(r), create=True))


def _sync_dir(fd: int) -> None:
    """fsync a directory descriptor so a rename in it survives a power loss. Best effort: a filesystem that cannot
    fsync a directory (EINVAL, ENOTSUP, EBADF ...) must not fail the run."""
    try:
        os.fsync(fd)
    except OSError:
        pass


def write(root: Path, r: str | bytes | os.PathLike, data: str | bytes, *, append: bool = False, sync: bool = False) -> None:
    """Write a regular file below `root`. Missing parents are created; a parent that is a symlink or a file is
    Unsafe and nothing happens. An existing entry that is not a regular file (link, FIFO, directory) is removed,
    not followed or opened. The file is opened without following links and without blocking. With `sync` the data
    is flushed and fsync'ed before the file is closed (for a temporary file that is about to be `replace`d, so a
    power loss cannot leave the renamed file empty)."""
    parts = _parts(r)
    if not parts:
        raise NotRegular("not a regular file")
    raw = data if isinstance(data, bytes) else text(data).encode("utf-8")
    pfd = _walk_to(root, parts[:-1], create=True)
    try:
        name = parts[-1]
        try:
            st = os.stat(name, dir_fd=pfd, follow_symlinks=False)
        except FileNotFoundError:
            st = None
        if st is not None and not stat.S_ISREG(st.st_mode):
            _remove_at(pfd, name)
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
                     | (os.O_APPEND if append else 0), 0o644, dir_fd=pfd)
    finally:
        os.close(pfd)
    with os.fdopen(fd, "wb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise NotRegular("not a regular file")
        if not append:
            f.truncate(0)
        f.write(raw)
        if sync:
            f.flush()
            os.fsync(f.fileno())


def open_regular(root: Path, r: str | bytes | os.PathLike) -> int:
    """An open read-write descriptor on the regular file `root/r`, made if missing, for whoever keeps the descriptor
    for a while (a `flock`). Like `write`, no component is followed (the last one is opened with `O_NOFOLLOW`,
    the parents with `_walk_to`), an existing entry that is not a regular file is removed first, and a descriptor
    that is not on a regular file is closed and refused. The file is not truncated. The caller closes the fd."""
    parts = _parts(r)
    if not parts:
        raise NotRegular("not a regular file")
    pfd = _walk_to(root, parts[:-1], create=True)
    try:
        name = parts[-1]
        try:
            st = os.stat(name, dir_fd=pfd, follow_symlinks=False)
        except FileNotFoundError:
            st = None
        if st is not None and not stat.S_ISREG(st.st_mode):
            _remove_at(pfd, name)
        fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o644, dir_fd=pfd)
    except OSError as e:
        if e.errno == errno.ELOOP:
            raise NotRegular("not a regular file") from None
        raise
    finally:
        os.close(pfd)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise NotRegular("not a regular file")
    return fd


def names_fd(root: Path, r: str | bytes | os.PathLike, fd: int) -> bool:
    """Whether `root/r` (no link followed) is, right now, the very file `fd` is open on (same device and inode)."""
    try:
        st = lstat(root, r)
    except (Unsafe, OSError):
        return False
    me = os.fstat(fd)
    return st is not None and (st.st_dev, st.st_ino) == (me.st_dev, me.st_ino)


def write_quiet(root: Path, path: Path, data: str, *, append: bool = False) -> None:
    """`write` for logs and checkpoints: a path that cannot be written safely is skipped, never fatal."""
    try:
        write(root, rel(root, path), data, append=append)
    except (Unsafe, NotRegular, ValueError):
        pass


def replace(root: Path, src: str | bytes | os.PathLike, dst: str | bytes | os.PathLike) -> None:
    """Atomically rename `root/src` over `root/dst`, both in the same directory, no link followed in the directory
    path, then fsync the directory (best effort) so the rename itself survives a power loss. Unsafe when the
    directory is reached through a link."""
    sp, dp = _parts(src), _parts(dst)
    if not sp or not dp or sp[:-1] != dp[:-1]:
        raise Unsafe(errno.EPERM, "both paths must be in one directory")
    pfd = _walk_to(root, sp[:-1])
    try:
        os.rename(sp[-1], dp[-1], src_dir_fd=pfd, dst_dir_fd=pfd)
        _sync_dir(pfd)
    finally:
        os.close(pfd)


def atomic_write(path: Path, data: str | bytes) -> None:
    """Replace the file `path` (a store or state file the orchestrator owns, not one an agent can write) whole and
    atomically: the data goes to a temporary file of its own beside it (`.<name>.<pid>.<random>.tmp`, created new and not
    through a link), is flushed and fsync'ed, and is renamed over `path`; the directory is then fsync'ed (best effort). A kill, a
    crash or a power loss leaves the old file or the new one, never a truncated or empty one. If anything fails the temporary
    file is removed and the old file stays. The mode of an existing file is kept; a new file gets the usual 0o666 minus the
    umask. Writers of the same file, in this process or others, never share a temporary: each publishes the whole of its own
    data and the last rename wins (there is no merging: a writer that must not lose the other's change takes a lock first). A
    temporary that a killed process left is never read as the file, and no later write touches it."""
    path = Path(path)
    raw = data if isinstance(data, bytes) else text(data).encode("utf-8")
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp")
    try:
        mode = stat.S_IMODE(os.stat(path).st_mode)
    except OSError:
        mode = None
    made = False
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o666)
        made = True
        with os.fdopen(fd, "wb") as f:
            if mode is not None:
                os.fchmod(f.fileno(), mode)
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        if made:   # (a name that was taken is not ours to remove)
            try:
                os.unlink(tmp)
            except OSError:
                pass
        raise
    try:
        dfd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError:
        return
    try:
        _sync_dir(dfd)
    finally:
        os.close(dfd)
