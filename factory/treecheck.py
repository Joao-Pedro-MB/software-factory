"""A tree's listing, judged as data. Pure: no file system, no subprocess; `gitops.tree_entries` makes the listing.

A commit's tree is a finite, immutable list of (path, mode, size, link text). Every rule here is a question about that
list alone, so nothing a working directory can hold on top of it (ignored files, hidden rules, bytecode) matters.

In change mode the tree starts as an existing project's own, which the factory did not write and may not judge: `problems` then
takes the paths in which the tree differs from the project's base tree and applies the per-entry rules to those only.
"""
from __future__ import annotations

import os
import unicodedata
from collections import deque
from dataclasses import dataclass
from typing import Iterable

from . import safefs

MAX_FILE_BYTES = 100 * 1024 * 1024   # a regular file bigger than this: git would crawl over it
MAX_PATH_BYTES = 1024
MAX_DEPTH = 64
MAX_LINK_HOPS = 40       # links followed while resolving one link: the kernel's own limit; past it the link is not provably inside
MAX_LINK_TARGET = 4096   # the longest link text (Linux PATH_MAX)
MAX_REPORTED = 10
CLIP = 80

REG, EXEC, LINK, GITLINK, DIR = 0o100644, 0o100755, 0o120000, 0o160000, 0o040000
CONTRACT = b".factory/contract.json"
# The top-level paths the orchestrator writes into after an agent has run (`docs/review-N.md`, `docs/FACTORY-REPORT.md`,
# `issues/NNN-*.md` and the status line of an issue, `.factory/holdout`): each must be a directory of the tree. (`.gitignore`
# is also written, but only by `intake` before any agent has run.)
ORCHESTRATOR_DIRS = (b"docs", b"issues", b".factory")

# Agents may not leave instruction/settings sources a later session would load, at any depth. `AGENTS.md` is one:
# Claude Code (2.1.277 and later) reads it as the project's instructions when it finds no `CLAUDE.md`, and a build never
# has a `CLAUDE.md`.
PROTECTED_DIRS = {".claude"}
PROTECTED_FILES = {"CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", ".mcp.json"}


@dataclass(frozen=True)
class Entry:
    path: bytes
    mode: int               # the octal git mode as an int
    size: int | None        # bytes of a blob; None for a directory or a gitlink
    target: bytes | None    # the link text of a 0o120000 entry, else None
    oid: str | None = None  # the object id git gave the entry (a blob's content id: `export.verify_setup` compares it); None when unknown


def _fold(name: str) -> str:
    """A name as a case-insensitive, normalising file system would see it: NFKC, format/ignorable code points (category
    Cf: zero-width joiner, soft hyphen, ...) dropped, case-folded. Lone surrogates (a name that is not UTF-8) pass through."""
    s = unicodedata.normalize("NFKC", name)
    s = "".join(c for c in s if unicodedata.category(c) != "Cf")
    return unicodedata.normalize("NFKC", s.casefold())


_FOLDED_FILES = {_fold(n) for n in PROTECTED_FILES}
_FOLDED_DIRS = {_fold(n) for n in PROTECTED_DIRS}


def protected_name(name: str, is_dir: bool) -> bool:
    """The one definition of a protected name: a protected file name, or a protected directory name where the entry
    is (or stands for) a directory (a link counts: it would be followed). Names are compared as `_fold` makes them
    (`claude.md`, `CLAUDE.MD` and `.Claude/` would be live on a case-insensitive checkout)."""
    f = _fold(name)
    return f in _FOLDED_FILES or (is_dir and f in _FOLDED_DIRS)


def _clip(path: bytes) -> str:
    """A path for a message: printable, one line, at most CLIP characters."""
    s = "".join(c if c.isprintable() else f"\\x{ord(c):02x}" if ord(c) < 256 else f"\\u{ord(c):04x}"
                for c in safefs.text(os.fsdecode(path)))
    return s if len(s) <= CLIP else s[:CLIP] + "..."


def _leaves(link: Entry, by_path: dict[bytes, Entry]) -> bool:
    """True when the link's text, resolved component by component against the listing (other links met on the way
    are followed, at most MAX_LINK_HOPS), is absolute, too long, or leaves the root. A path that is not in the listing
    simply ends the walk: a link to something missing, inside, is fine."""
    t = link.target
    if t is None or t.startswith(b"/") or len(t) > MAX_LINK_TARGET:
        return True
    here = link.path.split(b"/")[:-1]
    pending = deque(t.split(b"/"))
    hops = 0
    while pending:
        c = pending.popleft()
        if c in (b"", b"."):
            continue
        if c == b"..":
            if not here:
                return True
            here.pop()
            continue
        here.append(c)
        e = by_path.get(b"/".join(here))
        if e is not None and e.mode == LINK:
            hops += 1
            nxt = e.target
            if hops > MAX_LINK_HOPS or nxt is None or nxt.startswith(b"/") or len(nxt) > MAX_LINK_TARGET:
                return True
            here.pop()   # the rest of the path is relative to the directory that holds this link
            pending.extendleft(reversed(nxt.split(b"/")))
    return False


def problems(entries: Iterable[Entry], changed: Iterable[bytes] | None = None, base: Iterable[Entry] | None = None) -> list[str]:
    """Why this tree must not be committed: one line per reason, at most MAX_REPORTED, in listing order. Empty when
    it may be.
    `changed` (change mode: the paths in which the tree differs from the project's base tree, deletions included): an entry is judged
    by the per-entry rules (protected name, bytecode, gitlink, size, path length, depth, link that leaves the tree) only when its own
    path is in `changed`, because what the run did not touch is the project's business. The whole listing still resolves links. Two
    rules hold whatever `changed` says, as they are about the factory's own paths: `ORCHESTRATOR_DIRS` and the contract. A changed
    path that the listing no longer has (the run deleted it) is a problem when a component of it has a protected name: a run may
    neither add, change nor delete an instruction file a later session would load; these are reported after the listing's own
    problems. None: every entry is judged, as before.
    A link is judged on its own path only by what it points at, and what it points at is what the run may have changed: replacing the
    directory `a/q` by a link makes the untouched link `a/L -> q/../..` leave the tree. So with `changed` the link rule runs on every
    link of the listing, changed or not, except the project's own: an unchanged link that is a link in `base` (the base tree's listing)
    and leaves the tree resolved against `base` already did before the run. A caller that gives `changed` should give `base` too; without
    it unchanged links are not judged (the project's escaping links cannot be told from the run's)."""
    es = list(entries)
    by_path = {e.path: e for e in es}
    changed = None if changed is None else frozenset(changed)
    base_by_path = None if base is None else {e.path: e for e in base}
    out: list[str] = []
    seen: set[str] = set()

    def add(reason: str, path: bytes) -> None:
        line = f"{reason}: {_clip(path)}"
        if line not in seen:
            seen.add(line)
            out.append(line)

    protected = "protected path (.claude/, CLAUDE.md, CLAUDE.local.md, AGENTS.md and .mcp.json are off limits)"
    for e in es:
        parts = e.path.split(b"/")
        if changed is None or e.path in changed:
            for i, comp in enumerate(parts):
                prefix = b"/".join(parts[:i + 1])
                last = i == len(parts) - 1
                is_dir = not last or e.mode in (DIR, LINK, GITLINK)
                name = os.fsdecode(comp)
                if protected_name(name, is_dir):
                    add(protected, prefix)
                f = _fold(name)
                if f == "__pycache__" or f.endswith((".pyc", ".pyo")):
                    add("bytecode (__pycache__, .pyc, .pyo)", prefix)
        if len(parts) == 1 and e.path in ORCHESTRATOR_DIRS and e.mode != DIR:
            add("a path the orchestrator writes into must be a directory (not a file, link or submodule)", e.path)
        if changed is None or e.path in changed:
            if e.mode == GITLINK:
                add("a submodule or nested repository (gitlink)", e.path)
            if e.size is not None and e.mode != LINK and e.size > MAX_FILE_BYTES:
                add(f"file over {MAX_FILE_BYTES // (1024 * 1024)} MiB", e.path)
            if len(e.path) > MAX_PATH_BYTES:
                add(f"path longer than {MAX_PATH_BYTES} bytes", e.path)
            if len(parts) > MAX_DEPTH:
                add(f"path deeper than {MAX_DEPTH} levels", e.path)
        if e.path == CONTRACT and e.mode != REG:
            add("the contract must be a regular, non-executable file", e.path)
        if e.mode == LINK and (changed is None or e.path in changed or base_by_path is not None) and _leaves(e, by_path):
            was = base_by_path.get(e.path) if base_by_path is not None and changed is not None and e.path not in changed else None
            if was is None or was.mode != LINK or not _leaves(was, base_by_path):   # not the project's own escaping link
                add("link that is absolute, too long or leaves the tree", e.path)
        if len(out) >= MAX_REPORTED:
            break
    if changed is not None:
        for path in sorted(p for p in changed if p not in by_path):
            if len(out) >= MAX_REPORTED:
                break
            parts = path.split(b"/")
            for i, comp in enumerate(parts):
                if protected_name(os.fsdecode(comp), True):   # the last component may have been a directory (or a link to one) too
                    add(protected, b"/".join(parts[:i + 1]))
    return out[:MAX_REPORTED]
