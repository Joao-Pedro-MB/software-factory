"""Which factory built a run: the commit of the checkout that is running, and the short list of commits a run's state keeps.

Standard library only and no import of another module of the factory, so the bench, the CLI and `factory stats` can all
use it without an import cycle."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMMIT = re.compile(r"[0-9a-f]{40}(\+dirty)?")
MAX_COMMITS = 8   # a state keeps this many, the latest: a run resumed more often than that has lost its earliest entries only
_COMMIT: list = []


def factory_commit() -> str | None:
    """The commit of the factory checkout that is running (`+dirty` after it when tracked files differ from it), None when it cannot be told.
    A plain `git` of this process, not `gitops` (whose module state is the build's git sandbox). Asked once per process."""
    if not _COMMIT:
        def git(*args: str) -> str | None:
            try:
                r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=20)
            except (OSError, subprocess.SubprocessError):
                return None
            return r.stdout.strip() if r.returncode == 0 else None
        head = git("rev-parse", "HEAD")
        dirty = git("status", "--porcelain", "--untracked-files=no")
        _COMMIT.append(None if not head or not re.fullmatch(r"[0-9a-f]{40}", head) else head + ("+dirty" if dirty else ""))
    return _COMMIT[0]


def commits_of(value: object) -> list[str]:
    """The commits a state holds, as read back: only well-formed entries, at most `MAX_COMMITS`, in order. The state is a file
    another process could have written, so a value of any other shape is an empty list."""
    if not isinstance(value, list):
        return []
    return [c for c in value if isinstance(c, str) and COMMIT.fullmatch(c)][-MAX_COMMITS:]


def note(state: dict) -> None:
    """Record the running factory's commit in `state["factory_commits"]` when it differs from the last one recorded (called
    when a run starts or resumes). A checkout whose commit cannot be told records nothing."""
    if (commit := factory_commit()) is None:
        return
    kept = commits_of(state.get("factory_commits"))
    if not kept or kept[-1] != commit:
        kept.append(commit)
    state["factory_commits"] = kept[-MAX_COMMITS:]
