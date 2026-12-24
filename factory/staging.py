"""Staging and checking files in the build workspace: path bounds, regular-file reads, change lists.
Helpers that refuse what a session may not write or touch; commits stay in nodes."""
from __future__ import annotations

import re
import stat
from pathlib import Path
from . import gitops, safefs, sandbox as sandbox_mod
from .graph import NodeError


def _rel(ws: Path, path: Path) -> Path:
    try:
        return safefs.rel(ws, Path(path))
    except ValueError:
        raise NodeError(f"{Path(path).name} is outside the workspace") from None


def inside(ws: Path, path: Path) -> Path:
    """`path` itself, once it is known to be a plain file (or nothing yet) below the workspace with no link on the
    way: agents control these paths, and a link, FIFO or directory would make the orchestrator read or write
    elsewhere, or hang."""
    rel = _rel(ws, path)
    try:
        st = safefs.lstat(ws, rel)
    except safefs.Unsafe:
        raise NodeError(f"{safefs.fsname(rel)} is reached through a symbolic link; the orchestrator does not follow it") from None
    except OSError as e:
        raise NodeError(f"{safefs.fsname(rel)} cannot be examined: {e.strerror}") from None
    if st is not None and stat.S_ISLNK(st.st_mode):
        raise NodeError(f"{safefs.fsname(rel)} is a symbolic link; the orchestrator does not follow it")
    if st is not None and not stat.S_ISREG(st.st_mode):
        raise NodeError(f"{safefs.fsname(rel)} is not a regular file")
    return Path(path)


def read_regular(ws: Path, path: Path) -> str:
    """Text of a regular file below the workspace, opened without following links and without blocking, and
    refused when it is larger than the read cap (decided from fstat, before reading)."""
    rel = _rel(ws, path)
    name = safefs.fsname(Path(path).name)
    try:
        return safefs.read(ws, rel).decode("utf-8", errors="replace")
    except safefs.NotRegular as e:
        raise NodeError(f"{name} is too large to read" if "large" in str(e) else f"{name} is not a regular file") from None
    except safefs.Unsafe:
        raise NodeError(f"{name} is reached through a symbolic link; the orchestrator does not follow it") from None
    except OSError as e:
        raise NodeError(f"{name} cannot be read: {e.strerror}") from None


def require_in(root: Path, *paths: str) -> None:
    missing = []
    for p in paths:
        inside(root, root / p)
        if safefs.lstat(root, p) is None or not read_regular(root, root / p).strip():
            missing.append(p)
    if missing:
        raise NodeError(f"expected output file(s) missing or empty: {', '.join(missing)}")


def require(ctx, *paths: str) -> None:
    require_in(ctx.ws, *paths)


def matches(name: str, pattern: str) -> bool:
    """Shell-style match where `*` and `?` stay inside one path segment (`issues/*.md` is not `issues/x/CLAUDE.md`)."""
    return re.fullmatch("".join("[^/]*" if c == "*" else "[^/]" if c == "?" else re.escape(c) for c in pattern), name) is not None


class StagingFailed(NodeError):
    """`gitops.stage_all` failed for any reason (a name git refuses, a timeout, a full disk): there is no tree to judge."""


def stage(ctx) -> str:
    """`gitops.stage_all` of the workspace, with a failure of any kind turned into `StagingFailed` whose message is
    git's own, trimmed. What the workspace holds is not looked at to decide: the failure itself is what is reacted to."""
    try:
        return gitops.stage_all(ctx.ws)
    except sandbox_mod.EnvironmentFailed:   # the sandbox wrapper could not start git: the machine's, not a tree that cannot be staged (the work stays where it is, nothing is charged)
        raise
    except Exception as e:
        if gitops.disk_full(e):
            raise
        why = str(e) if isinstance(e, NodeError) else f"{type(e).__name__}: {e}"
        raise StagingFailed(" ".join(safefs.text(why.removeprefix("stage_all failed: ")).split())[:300]) from None


def changed(ctx) -> list[str]:
    """The paths in which the workspace differs from HEAD (untracked ones included, ignored ones not): the workspace is
    staged as `stage_all` does (files too big for git to hash in reasonable time and trees past the structural limit
    go first), the staged tree is compared with HEAD's, and the index is emptied again. When it cannot be staged the
    uncommitted state is discarded (`discard` finds nothing through git, so a name git refuses cannot keep it) and
    the node fails, to be retried from HEAD."""
    try:
        tree = stage(ctx)
    except StagingFailed as e:
        discard(ctx)
        raise StagingFailed(f"staging the workspace failed ({e}); the working tree was reset to HEAD") from None
    try:
        names = gitops.changed_between(ctx.ws, gitops.head_tree(ctx.ws), tree)
    finally:
        gitops.unstage(ctx.ws)
    return [n.decode("utf-8", "backslashreplace") for n in names]


def run_dir_keep(ctx) -> tuple[str, ...]:
    """The orchestrator's own files that live inside the workspace (the sandbox is off: its run directory is
    `.factory/`), which a discard must not take."""
    try:
        rel = safefs.rel(ctx.ws, ctx.run_dir).as_posix()
    except ValueError:
        return ()
    if rel in ("", "."):
        return ()
    return tuple(f"{rel}/{n}" for n in ("lock", "state.json", "state.tmp", "errors.log", "events.jsonl", "logs"))


def discard(ctx) -> None:
    """Throw away uncommitted work: the workspace becomes exactly HEAD (`gitops.reset_worktree`), except for the
    orchestrator's own run files when they live in the workspace."""
    gitops.reset_worktree(ctx.ws, keep=run_dir_keep(ctx))


class GateRefused(Exception):
    """The operator's decision at a gate cannot be carried out; the message says why. Nothing was changed."""


OPERATOR_PRD = "docs/PRD.md"
MAX_NAMED_PATHS = 5   # paths a refusal names; the rest are counted


def workspace_changes(ctx) -> list[str]:
    """The paths in which the workspace differs from HEAD (untracked and ignored ones included, the orchestrator's own run
    files not), by git's own account; nothing is staged, discarded or removed."""
    own = run_dir_keep(ctx)
    found = []
    for p in gitops.status_paths(ctx.ws):
        bare = p.rstrip("/")
        if not any(bare == k or bare.startswith(k + "/") for k in own):
            found.append(p)
    return sorted(found)


def named(paths: list[str]) -> str:
    shown = ", ".join(safefs.fsname(p) for p in paths[:MAX_NAMED_PATHS])
    return shown + (f" and {len(paths) - MAX_NAMED_PATHS} more" if len(paths) > MAX_NAMED_PATHS else "")


def require_unchanged(ctx, why: str) -> None:
    """Refuse (GateRefused) when the workspace is not exactly HEAD's."""
    if paths := workspace_changes(ctx):
        raise GateRefused(f"the workspace differs from the last commit in: {named(paths)}; {why}")


def require_only(ctx, *patterns: str) -> None:
    """A planning step may only write its own artifact; anything else is discarded and retried."""
    shown = changed(ctx)
    stray = [f for f in shown if not any(matches(f, p) for p in patterns)]
    if stray:
        discard(ctx)
        raise NodeError(f"{safefs.text(', '.join(stray))} changed, but this step may only write: {', '.join(patterns)}")


def require_only_docs_restored(ctx, own: str) -> list[str]:
    """`require_only(ctx, own)` for a step that writes one document under `docs/`, with one difference: when the file it may write changed and the ONLY other
    changes are to other files under `docs/` (edited, created or deleted), those files are put back as HEAD has them (`gitops.restore_path`: removed by their
    own name, never followed, and written from HEAD when it has them) and the paths are returned (sorted, as git names them). A change anywhere else, or
    `own` not among the changes, is `require_only`'s refusal as it was (the workspace is discarded and the step fails)."""
    shown = changed(ctx)
    stray = [f for f in shown if f != own]
    if (own in shown and stray and all(f.startswith("docs/") and ".." not in f.split("/") and "\x00" not in f and not f.endswith("/") for f in stray)):
        for f in stray:
            gitops.restore_path(ctx.ws, f)
        if sorted(changed(ctx)) == [own]:
            return sorted(stray)
    require_only(ctx, own)
    return []
