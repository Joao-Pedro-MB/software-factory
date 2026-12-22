"""Exports: a tree written by git into a fresh directory outside the workspace, set up once, and viewed through
throwaway overlays. What is judged (tests, hidden scenarios, a review) runs on an export, never on the workspace.

With the sandbox on an export is cached by tree id and removed when another tree is exported; a directory without its
completion marker is a run killed halfway and is rebuilt. With it off nothing is cached: the caller `dispose`s what it
was given, and the export's `.git` is a link to the workspace's own (`dispose` removes the link, not what it names).
"""
from __future__ import annotations

import dataclasses
import hashlib
import os
import re
import stat
import subprocess
import time
from pathlib import Path
from typing import TYPE_CHECKING, Iterable, NamedTuple, Sequence

from . import gate, gitops, safefs, sandbox, treecheck
from .graph import NodeError

if TYPE_CHECKING:   # cli imports this module
    from .cli import Ctx

TAIL_CHARS = 3000
SETUP_TIMEOUT_S = 600   # `setup_timeout_s` in the config, when it is not set


class Setup(NamedTuple):
    ok: bool
    tail: str   # the end of the setup command's output when it failed; the problems `verify_setup` found when it did not
    checked: bool = False   # not ok because the export was not the tree after the setup (verification), not because the setup failed
    retried: bool = False   # the setup command failed once and was run again (`prepared_retrying`); what this holds is the second attempt's
    first_s: float = 0.0    # ... and the first attempt took this many seconds

    @property
    def timed_out(self) -> bool:
        """The setup command ran out of its time (`gate.run_cmd` ends such an output with `timed out after Ns`): not ok, not a verification's failure."""
        return not self.ok and not self.checked and re.search(r"\[factory\] [^\n]*timed out after \d+s\s*$", self.tail) is not None


def view(policy: sandbox.Policy | None, ws: Path) -> sandbox.Policy | None:
    """`policy` for running in an export: every write vanishes with the process, and `.git` is the workspace's own,
    read-only (git, setuptools-scm and the like work). The workspace itself is masked (`deny_read`, emitted after the
    `.git` bind): a judge must not read it by its absolute path where the home mount does not already hide it (a
    `builds_dir` outside `$HOME`). None stays None (sandbox off)."""
    if policy is None:
        return None
    return dataclasses.replace(policy, ephemeral=True, git_dir=ws / ".git", deny_read=(*policy.deny_read, ws))


def dispose(path: Path) -> None:
    """Delete an export (and its marker, if any) by its own name. The marker goes first: an export whose deletion
    fails halfway is then one nobody will reuse."""
    safefs.remove(path.parent, path.name + ".ok")
    safefs.remove_tree(path)


FORMAT = 3   # bump when what an export holds, or how it is built, changes: an export marked by an older format is rebuilt
             # (1 was the SHA-256 of `setup_cmd` alone; its setups ran in a home shared by every tree; 2 had no verification
             # after the setup, and a marker that is one word)
NOT_CHECKED = "-"   # what a marker says about the verification of an export that was not verified


def _digest(setup_cmd: str | None) -> str:
    return hashlib.sha256(f"{FORMAT}\0{setup_cmd or ''}".encode("utf-8", "surrogatepass")).hexdigest()


def _checked(outputs: Sequence[str] | None) -> str:
    """What a marker says about the verification: `NOT_CHECKED`, or the SHA-256 of the setup outputs the export was verified against."""
    if outputs is None:
        return NOT_CHECKED
    return hashlib.sha256("\0".join(outputs).encode("utf-8", "surrogatepass")).hexdigest()


def _marked(root: Path, name: str, want: str, checked: str = NOT_CHECKED) -> bool:
    """Whether the marker of the export `name` (a file beside it, outside what a setup can write) says it was built for `want`
    and, when `checked` is not NOT_CHECKED, verified against those setup outputs. An export that was verified serves a use that
    asks for no verification; one that was not does not serve a use that asks for it."""
    try:
        got = safefs.read(root, name + ".ok", 160).decode("ascii", "replace").split()
    except OSError:
        return False
    return len(got) == 2 and got[0] == want and (checked == NOT_CHECKED or got[1] == checked)


MAX_SETUP_PROBLEMS = 10   # paths a failed verification names; the rest are counted
HASH_CHUNK = 1024 * 1024


def _same_blob(path: bytes, entry: treecheck.Entry) -> bool:
    """Whether the regular file `path` has the content git's object `entry.oid` has (the blob id is hashed in the object
    format the id's length says: 40 hex digits SHA-1, 64 SHA-256). An entry with no id cannot be compared, and a file that cannot be
    compared is a change (fail closed): `gitops.tree_entries` always gives one."""
    if entry.oid is None:
        return False
    algorithm = {40: "sha1", 64: "sha256"}.get(len(entry.oid))
    if algorithm is None:
        return False
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return False
    with os.fdopen(fd, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        h = hashlib.new(algorithm, b"blob %d\0" % size)
        while chunk := f.read(HASH_CHUNK):
            h.update(chunk)
    return h.hexdigest() == entry.oid


def _shown(path: bytes) -> str:
    return safefs.text(path.decode("utf-8", "backslashreplace"))


def verify_setup(dest: Path, entries: Iterable[treecheck.Entry], outputs: Sequence[str]) -> list[str]:
    """What a setup command did to the export `dest` of the tree whose listing is `entries` (`gitops.tree_entries`), as
    problem lines; empty when it did nothing it may not. Every entry of the tree is in the export as the same kind of thing: a
    regular file has the blob id git gave it, its size and its executable bit; a link has the same text; a directory is a
    directory and not a link. Every other path lies under one of the setup `outputs` (directory prefixes such as `.venv/`, which
    are not looked into at all, nor are tree paths under them). Nothing is followed: a link is read as a link, so a directory
    replaced by a link to a copy of its own bytes is a change, and what a link points to is never opened. The root's `.git` is
    the orchestrator's (an empty mount point, or a link to the workspace's own) and is not looked at. At most
    MAX_SETUP_PROBLEMS paths are named; the rest are counted (`... and N more`)."""
    listing = {e.path: e for e in entries}
    children: dict[bytes, set[bytes]] = {}   # a directory of the tree: the names the tree has directly in it
    for path in listing:
        parts = path.split(b"/")
        for i in range(len(parts)):
            children.setdefault(b"/".join(parts[:i]), set()).add(parts[i])
    outs = [o.rstrip("/").encode() for o in outputs]
    problems: list[str] = []
    base = os.fsencode(dest)

    def output(path: bytes) -> bool:
        return any(path == o or path.startswith(o + b"/") for o in outs)

    def same(path: bytes, entry: treecheck.Entry, st: os.stat_result) -> bool:
        full = os.path.join(base, path)
        if entry.mode == treecheck.LINK:
            return stat.S_ISLNK(st.st_mode) and os.readlink(full) == entry.target
        return (stat.S_ISREG(st.st_mode) and bool(st.st_mode & 0o111) == (entry.mode == treecheck.EXEC)
                and (entry.size is None or st.st_size == entry.size) and _same_blob(full, entry))

    def walk(rel: bytes) -> None:
        try:
            with os.scandir(os.path.join(base, rel) if rel else base) as it:
                found = sorted(e.name for e in it)
        except OSError:   # a setup that made a directory of the tree unreadable changed it: say so, do not raise
            problems.append(f"setup changed {_shown(rel) if rel else 'the export root'}")
            return
        if not rel:
            found = [n for n in found if n != b".git"]
        for name in found:
            path = rel + b"/" + name if rel else name
            if output(path):
                continue
            try:
                inspect(path)
            except OSError:   # gone or unreadable by the time it is looked at
                problems.append(f"setup changed {_shown(path)}")
        for name in sorted(children.get(rel, ()) - set(found)):
            path = rel + b"/" + name if rel else name
            if not output(path):
                problems.append(f"setup changed {_shown(path)}")   # the tree has it and the export does not

    def inspect(path: bytes) -> None:
        st = os.lstat(os.path.join(base, path))
        entry = listing.get(path)
        if entry is None and path not in children:
            if stat.S_ISDIR(st.st_mode) and any(o.startswith(path + b"/") for o in outs):
                walk(path)
            else:
                problems.append(f"setup created {_shown(path)} outside the stack's setup outputs")   # a new directory is named once
        elif path in children:   # a directory of the tree
            if stat.S_ISDIR(st.st_mode):
                walk(path)
            else:
                problems.append(f"setup changed {_shown(path)}")
        elif entry is not None and entry.mode != treecheck.GITLINK and not same(path, entry, st):
            problems.append(f"setup changed {_shown(path)}")

    walk(b"")
    if len(problems) > MAX_SETUP_PROBLEMS:
        problems[MAX_SETUP_PROBLEMS:] = [f"... and {len(problems) - MAX_SETUP_PROBLEMS} more"]
    return problems


class Built(NamedTuple):
    path: Path          # the directory the scenarios run in
    problem: str = ""   # why the preparation did not work (the scenarios then run in the set-up export as it is); "" when it did
    copied: bool = False   # `path` is a copy that the caller deletes (`dispose`)


def built(ctx: "Ctx", exp: Path, prepare: str, before=None) -> Built:
    """The directory the hidden scenarios of a stack's build run in, after the stack's `[run] prepare` ran once in it (offline, with the
    stack's `env`): a build that every scenario would otherwise do again (`go build`, Gradle's `installDist`) is done once, and the scenarios,
    each in a throwaway overlay of this directory, find its product. With the sandbox on the set-up export is cached and used by other
    judges, so the preparation runs in a copy of it (`<export>-r`, `cp -a`: links stay links) that the caller deletes; with the sandbox
    off the export is this use's own and is prepared as it is. A preparation that fails or times out leaves the set-up export as it was
    (the scenarios then run unprepared, and the program's own commands say what is wrong): the result carries the tail of its output.
    `before` is called once before the preparation starts (a service's reset: `cli.Ctx.before`)."""
    sandbox_on = ctx.command_sandbox is not None
    dest = exp.parent / (exp.name + "-r") if sandbox_on else exp
    policy = ctx.command_sandbox
    try:
        if policy is not None:   # not `view`: what the preparation writes has to stay in the copy
            policy = dataclasses.replace(policy, git_dir=ctx.ws / ".git", deny_read=(*policy.deny_read, ctx.ws))
            dispose(dest)
            copy = subprocess.run(["cp", "-a", "--reflink=auto", "--", str(exp), str(dest)], capture_output=True, text=True, timeout=600)
            if copy.returncode != 0:
                dispose(dest)
                return Built(exp, f"the set-up export could not be copied: {copy.stderr.strip()[-300:]}")
        code, out = gate.run_cmd(prepare, dest, ctx.cfg["test_timeout_s"], policy, label="run preparation", path_first=ctx.host_path_first,
                                 env=ctx.host_env, **({} if before is None else {"before": before}))
    except BaseException:
        if sandbox_on:
            dispose(dest)
        raise
    if code != 0:
        if sandbox_on:
            dispose(dest)
        return Built(exp, out[-TAIL_CHARS:])
    return Built(dest, "", sandbox_on)


def _ours(root: Path) -> None:
    """The export root must be a real directory of ours that nobody else can enter: it can be a predictable name in a
    shared temporary directory, where another user (or a link) could be waiting."""
    st = os.lstat(root)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise NodeError("the export root exists but is not a private directory of this user (not a plain directory, "
                        "owned by someone else, or open to others); remove it")


def _run_setup(ctx: "Ctx", setup_cmd: str, dest: Path) -> tuple[int, str]:
    """Run `setup_cmd` in the export `dest`. With the sandbox on it gets a home of its own: made empty just before the
    run and deleted right after it (whatever the outcome), so what an earlier tree's setup left in `~` (a `.npmrc`, a
    cache) is never there for this one, and nothing is shared between setups but what the tree itself holds."""
    policy, home = ctx.setup_sandbox, None
    if policy is not None:
        home = ctx.setup_home
        safefs.remove_tree(home)   # whatever is there is not ours: a killed run, or the persistent home of an older version
        home.mkdir(parents=True, mode=0o700)
        policy = dataclasses.replace(policy, home=home, git_dir=ctx.ws / ".git", deny_read=(*policy.deny_read, ctx.ws))
    try:
        return gate.run_cmd(setup_cmd, dest, ctx.cfg.get("setup_timeout_s", SETUP_TIMEOUT_S), policy, label="setup command",
                            path_first=ctx.host_path_first)   # no sandbox: the toolbox's `bin` is put first on PATH, as for a stage
    finally:
        if home is not None:
            try:
                safefs.remove_tree(home)
            except OSError:
                pass   # the next setup, or the next intake, wipes it first


def prepared_retrying(ctx: "Ctx", tree: str, *, setup_cmd: str | None, verify: Sequence[str] | None = None) -> tuple[Path, Setup]:
    """`prepared`, and once more when the setup command fails. The setup is the one step of a gate that has the network, and a dropped
    connection there would charge an attempt to a session that did nothing wrong; a failure that repeats is the build's (a module that does
    not exist fails twice), so nothing guesses at the text of an error. Not retried: a setup that ran and left an export that is not the tree
    (`checked`: that is the command's doing, every time), and a tree with no setup command (nothing ran). A failed setup leaves no directory and no
    marker, so the second run is a whole one. `Setup.retried` and `Setup.first_s` say that it happened and what the first attempt took; the
    returned `tail` is the second attempt's. A setup that ran out of its time is not run again either: it would take the whole limit twice, and a
    command that is too slow once is too slow (a dropped connection fails fast); it is a red with `timed out after N s` in what it printed."""
    started = time.monotonic()
    exp, setup = prepared(ctx, tree, setup_cmd=setup_cmd, verify=verify)
    if setup.ok or setup.checked or not setup_cmd or setup.timed_out:
        return exp, setup
    first = time.monotonic() - started
    exp, again = prepared(ctx, tree, setup_cmd=setup_cmd, verify=verify)
    return exp, again._replace(retried=True, first_s=round(first, 1))


def prepared(ctx: "Ctx", tree: str, *, setup_cmd: str | None, verify: Sequence[str] | None = None) -> tuple[Path, Setup]:
    """The export directory of `tree`: `<tree>-s` when `setup_cmd` is given (it has been run in the export itself, with
    network and a home of its own that is deleted afterwards), `<tree>-p` otherwise. With the sandbox on it is reused when its
    marker (the SHA-256 of the export format and `setup_cmd`, and what was verified) is there; anything else under the export root
    that is not of this tree is deleted first. A setup that fails or times out leaves no directory and no marker:
    `Setup(False, <last 3000 characters of its output>)`.
    `verify`: the setup outputs of a stack (a list of directory prefixes, possibly empty), which asks for the export to be
    verified after the setup (`verify_setup`: it holds the tree and nothing but what is under those outputs). A setup that
    changed or added anything else leaves no directory and no marker either: `Setup(False, <the problems>, checked=True)`.
    Nothing ran when there is no `setup_cmd`, so nothing is verified. The outcome is recorded in the marker, which lives beside
    the export and not in it, so that a reused export is not walked again and a setup cannot write it. With the sandbox off the
    export is built afresh each time, so it is verified each time."""
    root, cached = ctx.export_root, ctx.command_sandbox is not None
    name = f"{tree}-{'s' if setup_cmd else 'p'}"
    dest, want = root / name, _digest(setup_cmd)
    checking = verify if setup_cmd else None
    checked = _checked(checking)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    _ours(root)
    for entry, _ in safefs.listdir(root):
        if not str(entry).startswith(tree + "-"):
            safefs.remove(root, entry)   # an export of another tree, or the leftover of a killed run
    if cached and dest.is_dir() and _marked(root, name, want, checked):
        return dest, Setup(True, "")
    dispose(dest)   # no marker, another setup command, another verification, or not cached at all: built afresh
    try:
        gitops.export_tree(ctx.ws, tree, dest)
        if not cached:   # no sandbox, so nothing contains anyone anyway: `git log`, setuptools-scm and `git diff <baseline>` work
            (dest / ".git").rmdir()
            os.symlink(ctx.ws / ".git", dest / ".git")
        if setup_cmd:
            code, out = _run_setup(ctx, setup_cmd, dest)
            if code != 0:
                dispose(dest)
                return dest, Setup(False, out[-TAIL_CHARS:])
            if checking is not None and (problems := verify_setup(dest, gitops.tree_entries(ctx.ws, tree), checking)):
                dispose(dest)
                return dest, Setup(False, "\n".join(problems), True)
        if cached:
            # whole or not at all: a marker cut short is read as no marker (`_marked`), which only costs a rebuild, and a rename leaves no such file
            safefs.write(root, name + ".ok.tmp", f"{want} {checked}", sync=True)
            safefs.replace(root, name + ".ok.tmp", name + ".ok")
    except BaseException:
        dispose(dest)
        raise
    return dest, Setup(True, "")
