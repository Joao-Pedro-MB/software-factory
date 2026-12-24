"""The git side of the end of a change run: the clean branch built from the work branch, and its delivery into the owner's repository.

The work branch of a change run carries the factory's own files (`docs/PRD.md`, `issues/`, `.factory/`) beside the change. What the owner
gets is another branch, built mechanically and never by an agent: the target commit's tree, plus what the work branch changed after the
intake commit, minus every factory path. See docs/superpowers/plans/2026-12-17-change-runs.md, 2.1 and section 0.

Standard library only; git is run through `gitops`.
"""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import Callable

from . import gitops, safefs, treecheck

_SHA1 = re.compile(r"[0-9a-f]{40}")
_ZERO = "0" * 40
GITIGNORE = ".gitignore"
WIP = "wip:"


class _Commit:
    """What the clean branch reads of one commit of the work branch."""
    __slots__ = ("sha", "tree", "parents", "date", "message")

    def __init__(self, sha: str, raw: bytes):
        head, _, body = raw.partition(b"\n\n")
        self.sha, self.parents, self.date, self.tree = sha, [], None, ""
        for line in head.split(b"\n"):
            key, _, value = line.partition(b" ")
            if key == b"tree":
                self.tree = value.decode()
            elif key == b"parent":
                self.parents.append(value.decode())
            elif key == b"author":
                m = re.search(rb" (\d{1,12}) ([+-]\d{4})$", value)
                self.date = f"{m.group(1).decode()} {m.group(2).decode()}" if m else None
        self.message = body.decode("utf-8", "replace")

    @property
    def subject(self) -> str:
        return self.message.lstrip().split("\n", 1)[0]


def _commit(ws: Path, sha: str) -> _Commit:
    return _Commit(sha, gitops.git(ws, "cat-file", "commit", sha, raw=True, strip=False))


def _resolve(ws: Path, what: str, kind: str) -> str:
    out = gitops.git(ws, "rev-parse", "--verify", "-q", "--end-of-options", f"{what}^{{{kind}}}", check=False)
    if not _SHA1.fullmatch(out):
        raise ValueError(f"{what[:60]!r} is not a {kind} of the workspace")
    return out


def _strip_lines(blob: bytes, added: dict[bytes, int]) -> bytes:
    """`blob` without the lines in `added` ({line: how many}), taken from the end: what an intake appended is at the end."""
    lines = blob.split(b"\n")
    ends_open = lines[-1] == b""
    if ends_open:
        lines.pop()
    left = dict(added)
    kept: list[bytes] = []
    for line in reversed(lines):
        if left.get(line, 0) > 0:
            left[line] -= 1
        else:
            kept.append(line)
    kept.reverse()
    return b"\n".join(kept) + (b"\n" if kept and ends_open else b"")


class _Ignore:
    """The lines the intake commit added to `.gitignore` (anchored negations that keep the factory's own paths from being ignored): they
    belong to the work branch only, so they are taken out of any later `.gitignore` before it is applied to the owner's tree."""

    def __init__(self, ws: Path, target_tree: str, intake_tree: str):
        found = {t: gitops.tree_blob_ids(ws, t, [GITIGNORE]).get(GITIGNORE) for t in (target_tree, intake_tree)}
        self.base, self.intake = found[target_tree], found[intake_tree]
        self.active = self.base != self.intake
        self.added: dict[bytes, int] = {}
        if self.active:
            old = self._read(ws, self.base)
            new = self._read(ws, self.intake)
            counts: dict[bytes, int] = {}
            for line in old.split(b"\n"):
                counts[line] = counts.get(line, 0) + 1
            for line in new.split(b"\n"):
                if counts.get(line, 0) > 0:
                    counts[line] -= 1
                else:
                    self.added[line] = self.added.get(line, 0) + 1
            self.base_bytes = old

    @staticmethod
    def _read(ws: Path, entry: tuple[int, str] | None) -> bytes:
        if entry is None or entry[0] not in (treecheck.REG, treecheck.EXEC):
            return b""
        return gitops.git(ws, "cat-file", "blob", entry[1], raw=True, strip=False)

    def clean(self, ws: Path, change: gitops.TreeChange) -> gitops.TreeChange:
        """`change` (to `.gitignore`) with the intake's lines taken out of what it sets."""
        if not self.active or change.status == "D" or change.mode not in (treecheck.REG, treecheck.EXEC):
            return change
        mine = _strip_lines(self._read(ws, (change.mode, change.oid)), self.added)
        if mine == b"" and self.base is None:
            return gitops.TreeChange(change.path, "D", 0, _ZERO)   # the owner had none and nothing of the change's is left
        if self.base is not None and mine.rstrip(b"\n") == self.base_bytes.rstrip(b"\n"):
            return gitops.TreeChange(change.path, "M", self.base[0], self.base[1])   # only the intake's lines differed
        oid = gitops.git(ws, "hash-object", "-w", "--stdin", stdin=mine)
        return gitops.TreeChange(change.path, change.status, change.mode, oid)


def clean_branch(ws: Path, *, target_tree: str, intake_commit: str, head: str, branch: str,
                 is_factory_path: Callable[[str], bool], intake_gitignore: bool = False,
                 target_commit: str | None = None) -> str | None:
    """Build the clean branch `refs/heads/<branch>` in `ws` and return the id of its last commit; None, and no ref written, when nothing is
    left to deliver (the work branch's net change outside the factory paths is none).

    The clean tree after a commit `c` of the work branch is `target_tree` with the change from the intake commit's tree to `c`'s tree
    set over it, minus every path for which `is_factory_path(path)` is true: the identity "clean = target + the filtered diff
    `intake_commit..head`" holds after every commit, and a path the change touched and put back is the owner's original again. Files the
    intake took away or moved (`.factory/base/...`) are the owner's blobs and modes, untouched, because the diff starts after the intake.
    The commits of `intake_commit..head` are taken in first-parent order. One that changes nothing outside the factory paths is skipped; a
    subject that starts with `wip:` is folded into the next commit that is kept (its changes are in that commit's tree, and a `wip:` run
    at the very end is a commit of its own, so that nothing the work branch built is left out). Each commit keeps its subject and body
    (bounded), the factory's identity and its author date, so the same input is the same commits, and a run that is made again after a
    partial one (or a kill) gives the same ids and sets the same ref. The first parent of the first clean commit is `target_commit`
    (default: the first parent of `intake_commit`, whose tree must be `target_tree`); each next one has the previous.
    `intake_gitignore`: the intake commit changed `.gitignore` (it appends anchored negations so that the factory's paths are not
    ignored). Those lines never reach the owner: a later change of `.gitignore` arrives without them, and a `.gitignore` the work branch
    never touches stays the owner's. (The trees say whether the intake changed it; a True with equal files, or a False with different
    ones, changes nothing.)
    The index, the work tree, HEAD and every other ref of `ws` are untouched: plumbing only, through a temporary index inside `.git`.
    ValueError for an argument that is not what it must be (a sha that is not a commit, a branch that is not a name, the checked-out
    branch, an intake that is not on the first-parent line of `head`)."""
    if not isinstance(branch, str) or not branch or branch.startswith(("-", "/")) or "\0" in branch or "\n" in branch:
        raise ValueError("the branch is not a branch name")
    ref = f"refs/heads/{branch}"
    try:
        gitops.git(ws, "check-ref-format", ref)
    except RuntimeError:
        raise ValueError("the branch is not a branch name") from None
    if gitops.git(ws, "symbolic-ref", "-q", "HEAD", check=False) == ref:
        raise ValueError("the branch is the one that is checked out")
    intake_sha, head_sha = _resolve(ws, intake_commit, "commit"), _resolve(ws, head, "commit")
    if not isinstance(target_tree, str) or gitops.git(ws, "cat-file", "-t", target_tree, check=False) != "tree":
        raise ValueError("the target tree is not a tree of the workspace")
    target_tree = _resolve(ws, target_tree, "tree")
    intake = _commit(ws, intake_sha)
    parent = _resolve(ws, target_commit, "commit") if target_commit else (intake.parents[0] if intake.parents else "")
    if not parent or _commit(ws, parent).tree != target_tree:
        raise ValueError("the commit before the intake is not the target commit (its tree is not the target tree)")
    chain = gitops.git(ws, "rev-list", "--first-parent", "--reverse", f"{intake_sha}..{head_sha}").split()
    commits = [_commit(ws, sha) for sha in chain]
    before = intake_sha
    for c in commits:
        if not c.parents or c.parents[0] != before:
            raise ValueError("the intake commit is not on the first-parent line of the head")
        before = c.sha
    if not commits:
        return None
    ignore = _Ignore(ws, target_tree, intake.tree)
    scratch = ws / ".git" / "clean-branch-scratch"
    try:
        last, last_sha = target_tree, parent   # the tree and the id of the last clean commit
        tree, seen_tree = target_tree, intake.tree   # the clean tree after the commit being read, and the work tree it was made from
        for c in commits:
            if c.tree != seen_tree:
                entries = [ch for ch in gitops.changes_between(ws, intake.tree, c.tree) if not is_factory_path(ch.path)]
                entries = [ignore.clean(ws, ch) if ch.path == GITIGNORE else ch for ch in entries]
                tree = gitops.tree_taking(ws, target_tree, entries, scratch) if entries else target_tree
                seen_tree = c.tree
            if tree == last or c.subject.startswith(WIP):   # nothing new to deliver, or a `wip:` commit: its changes wait for the next kept one
                continue
            last_sha = gitops.commit_tree(ws, tree, [last_sha], c.message, date=c.date)
            last = tree
        if tree != last:   # a run of `wip:` commits with no kept commit after it: it is delivered, as a commit of its own
            last_sha = gitops.commit_tree(ws, tree, [last_sha], commits[-1].message, date=commits[-1].date)
        if tree == target_tree:   # nothing is left of the change once the factory's paths are out (or it put everything back): no branch
            return None
        gitops.git(ws, "update-ref", ref, last_sha)
        return last_sha
    finally:
        safefs.remove_tree(scratch)


# ---------------------------------------------------------------------------------------------------------------- delivery

_DEST = re.compile(r"refs/(?:heads/factory|factory)/[A-Za-z0-9._][A-Za-z0-9._/-]*")
_SRC = re.compile(r"refs/[A-Za-z0-9._][A-Za-z0-9._/-]*")
# What the owner's own config could otherwise make `git fetch` do. Given on the command line they beat the repository's config (and
# reach the processes the fetch starts); `host_git` has already dropped the global and system config, every GIT_* variable, and
# every protocol but `file`. `core.hooksPath` and `core.fsmonitor` are pinned by `gitops._argv`.
FETCH_OVERRIDES = (
    "gc.auto=0", "gc.autoDetach=false", "maintenance.auto=false", "fetch.writeCommitGraph=false", "fetch.prune=false", "fetch.pruneTags=false",
    "fetch.recurseSubmodules=false", "fetch.showForcedUpdates=true", "fetch.parallel=1", "core.alternateRefsCommand=true", "core.sshCommand=false", "core.gitProxy=false",
    "core.askPass=false", "credential.helper=", "protocol.file.allow=always", "core.commitGraph=false", "core.multiPackIndex=false",
    "core.logAllRefUpdates=true",
)
# `--no-write-fetch-head`: no FETCH_HEAD. The rest: no tags, no pruning, no submodule work, no `gc`/maintenance after, no commit graph.
# `--show-forced-updates` is not for display: with `--no-show-forced-updates` (or `fetch.showForcedUpdates=false`) git skips the
# fast-forward check altogether and a rewritten branch is accepted without a `+`.
FETCH_FLAGS = ("--quiet", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules", "--no-prune", "--no-prune-tags", "--no-auto-gc",
               "--no-auto-maintenance", "--no-write-commit-graph", "--show-forced-updates", "--refmap=")


def _line(text: str, limit: int = 240) -> str:
    return " ".join(safefs.text(text).split())[:limit]


def _worktree_branches(owner: Path) -> list[str]:
    """The branches (full names) that are checked out in the owner's work tree and in every linked worktree of it."""
    rc, out, _ = gitops.host_git(owner, "worktree", "list", "--porcelain", "-z")
    return [rec[7:] for rec in out.decode("utf-8", "replace").replace("\n", "\0").split("\0") if rec.startswith("branch ")] if rc == 0 else []


def deliver(owner: Path, ws: Path, *, src_ref: str, dest_ref: str, expect: str | None) -> tuple[bool, str]:
    """Fetch the commit `src_ref` names in the workspace `ws` into the owner's repository as the ref `dest_ref`; (True, the commit id) when the
    owner's `dest_ref` is that commit, (False, a one-line reason) when it was refused or failed. Never raises for a refusal or a git failure.
    This is the one write a change run makes in the owner's repository: `git fetch --no-write-fetch-head ... <ws> <src_ref>:<dest_ref>`,
    no `+` (the old tip must be an ancestor of the new), run by `gitops.host_git` (see there) with `FETCH_OVERRIDES` and `FETCH_FLAGS`:
    no hook, no program named by the owner's config (`core.fsmonitor`, `core.sshCommand`, `core.alternateRefsCommand`, `credential.helper`,
    `gc.auto`, `maintenance.auto`, `uploadpack.*`, a `url.*.insteadOf` onto another transport, `includeIf`), no FETCH_HEAD, no prune, no tag.
    The owner's work tree, index, HEAD and every other ref are not touched: the fetch writes objects and the one ref.
    Refused: `dest_ref` not under `refs/heads/factory/` or `refs/factory/` (or not a ref name git accepts, or carrying a refspec's
    syntax); `src_ref` not a commit of `ws`; `owner` not the top level of a repository (a work tree's, or a bare one); `dest_ref` checked out in
    the owner's work tree or any linked worktree; `dest_ref` exists and is neither the commit being delivered (then it is simply ok:
    delivering again) nor `expect` (the commit delivered before: pass None for a first delivery); the delivery would not be a fast-forward
    of `expect`."""
    try:
        return _deliver(Path(os.path.abspath(owner)), Path(os.path.abspath(ws)), src_ref, dest_ref, expect)
    except (RuntimeError, OSError) as e:
        return False, _line(f"the delivery failed: {e}")


def _deliver(owner: Path, ws: Path, src_ref: str, dest_ref: str, expect: str | None) -> tuple[bool, str]:
    if not isinstance(dest_ref, str) or not _DEST.fullmatch(dest_ref) or ".." in dest_ref or "//" in dest_ref or dest_ref.endswith(("/", ".lock", ".")):
        return False, "the delivery goes only to a ref under refs/heads/factory/ or refs/factory/"
    if not isinstance(src_ref, str) or not _SRC.fullmatch(src_ref) or ".." in src_ref or src_ref.endswith(("/", ".lock")):
        return False, "the commit to deliver is named by a full ref of the workspace"
    if expect is not None and not (isinstance(expect, str) and _SHA1.fullmatch(expect)):
        return False, "the commit delivered before must be a full commit id"
    if not owner.is_dir() or not ws.is_dir():
        return False, "the owner's repository or the workspace is not a directory"
    for name in (dest_ref, src_ref):
        if gitops.host_git(ws, "check-ref-format", name)[0] != 0:
            return False, "not a ref name git accepts"
    rc, out, _ = gitops.host_git(ws, "rev-parse", "--verify", "-q", "--end-of-options", f"{src_ref}^{{commit}}")
    new = out.decode().strip()
    if rc != 0 or not _SHA1.fullmatch(new):
        return False, "the workspace has no commit under that ref"
    bare = gitops.host_git(owner, "rev-parse", "--is-bare-repository")
    if bare[0] != 0:
        return False, "the owner's path is not a git repository"
    if bare[1].strip() == b"true":
        gitdir = gitops.host_git(owner, "rev-parse", "--absolute-git-dir")
        top_ok = gitdir[0] == 0 and os.path.realpath(os.fsdecode(gitdir[1].strip())) == os.path.realpath(owner)
    else:
        top = gitops.host_git(owner, "rev-parse", "--show-toplevel")
        top_ok = top[0] == 0 and os.path.realpath(os.fsdecode(top[1].strip())) == os.path.realpath(owner)
    if not top_ok:
        return False, "the owner's path is not the top level of a repository"
    if gitops.host_git(owner, "rev-parse", "--show-object-format")[1].strip() != b"sha1":
        return False, "the owner's repository does not use sha1 object names"
    rc, out, _ = gitops.host_git(owner, "rev-parse", "--verify", "-q", "--end-of-options", dest_ref)
    current = out.decode().strip() if rc == 0 else None
    if current is not None:
        if current == new:
            return True, new
        if expect is None or current != expect:
            return False, f"{dest_ref} exists and is not the commit delivered before (it is {current[:12]})"
    if dest_ref in _worktree_branches(owner):
        return False, f"{dest_ref} is checked out in a work tree of the owner's repository"
    # The workspace is named by a link of a random name in a directory made for this call, as a file:// address: no rule of the owner's can
    # name that address (an `insteadOf` that equals it would win a tie against the pin below), and the pin is the longest match for any
    # rule that is a prefix of it.
    holder = Path(tempfile.mkdtemp(prefix="sf-deliver-"))
    try:
        link = holder / "ws"
        os.symlink(ws, link)
        url = link.as_uri()
        overrides = (*FETCH_OVERRIDES, f"url.{url}.insteadOf={url}")
        rc, _, err = gitops.host_git(owner, "fetch", *FETCH_FLAGS, "--", url, f"{src_ref}:{dest_ref}", overrides=overrides)
    finally:
        safefs.remove_tree(holder)
    if rc != 0:
        if "non-fast-forward" in err or "rejected" in err:
            return False, f"{dest_ref} has moved on: the delivery would not be a fast-forward of it"
        if "checked out" in err or "refusing to fetch into" in err:
            return False, f"{dest_ref} is checked out in a work tree of the owner's repository"
        return False, _line(f"git fetch failed: {err}")
    rc, out, _ = gitops.host_git(owner, "rev-parse", "--verify", "-q", "--end-of-options", dest_ref)
    got = out.decode().strip()
    if rc != 0 or got != new:   # the fetch came from somewhere else than asked: put the ref back as it was
        if rc == 0:
            gitops.host_git(owner, "update-ref", *(("-d", dest_ref, got) if current is None else (dest_ref, current, got)))
        return False, f"{dest_ref} was not the delivered commit after the fetch, and was put back"
    return True, new


# ---------------------------------------------------------------------------------------------------------------- the check

def verify_clean(ws: Path, clean_sha: str, *, target_tree: str, is_factory_path: Callable[[str], bool],
                 target_commit: str) -> tuple[str, list[str]]:
    """What the clean branch ending at `clean_sha` must be, read from git's objects: (the id of its tree, the problems; empty when it is
    sound). Checked: every commit from `target_commit` (whose tree must be `target_tree`) to `clean_sha` is a single-parent link of one line
    that starts at the target commit; no commit's tree differs from `target_tree` at a factory
    path (so nothing of the factory is in any clean commit, and what the owner had there is exactly as it was); and the final tree has no
    problem for `treecheck.problems` that `target_tree` does not already have (a protected name, a link out of the tree, bytecode,
    a gitlink, a huge file the change adds; what the owner's own tree holds, restored by construction, is not the change's).
    The gate's test command is not run here and `nodes.gate` is not the way to run it: that gate refuses a tree with the owner's own
    `CLAUDE.md`, `.claude/` or bytecode (`not committable`), which the clean tree has by design. The caller exports the tree
    (`export.prepared_retrying(ctx, tree, setup_cmd=...)`: no tree check there) and runs the test command in the export."""
    clean_sha = _resolve(ws, clean_sha, "commit")
    problems: list[str] = []
    target_commit = _resolve(ws, target_commit, "commit")
    if _commit(ws, target_commit).tree != target_tree:
        return "", ["the target commit's tree is not the target tree"]
    rows = [line.split() for line in gitops.git(ws, "rev-list", "--reverse", "--parents", f"{target_commit}..{clean_sha}").splitlines()]
    if not rows:
        return _commit(ws, clean_sha).tree, ["the clean branch holds no commit of the change"]
    for i, row in enumerate(rows):
        if len(row) != 2:
            problems.append(f"{row[0][:12]} is not a single-parent commit of one line")
        elif i > 0 and row[1] != rows[i - 1][0]:
            problems.append(f"{row[0][:12]} does not follow the commit before it")
    if len(rows[0]) == 2 and rows[0][1] != target_commit:
        problems.append("the first commit does not start at the target commit")
    for row in rows:
        c = _commit(ws, row[0])
        for ch in gitops.changes_between(ws, target_tree, c.tree):
            if is_factory_path(ch.path) and len(problems) < treecheck.MAX_REPORTED:
                problems.append(f"{row[0][:12]} differs from the owner's tree at a factory path: {safefs.text(ch.path)[:120]}")
    final = _commit(ws, rows[-1][0]).tree
    base = gitops.tree_entries(ws, target_tree)
    kept = treecheck.kept_files(base)
    own = set(treecheck.problems(base, kept))
    problems += [f"the clean tree: {p}" for p in treecheck.problems(gitops.tree_entries(ws, final), kept) if p not in own]
    return final, problems[:treecheck.MAX_REPORTED]
