"""A tree's listing, judged as data. Pure: no file system, no subprocess; `gitops.tree_entries` makes the listing.

A commit's tree is a finite, immutable list of (path, mode, size, link text). Every rule here is a question about that
list alone, so nothing a working directory can hold on top of it (ignored files, hidden rules, bytecode) matters.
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
# has a `CLAUDE.md`. The names of the other coding-agent CLIs the factory runs sessions on (OpenCode, Pi, Hermes) or may
# meet (Aider's `CONVENTIONS.md`, Gemini's `GEMINI.md`, Cursor's `.cursorrules`) are here too, so that an untrusted build
# cannot plant the configuration of a harness a later session runs on. Read from the installed CLIs: Pi and Hermes load
# `AGENTS.override.md` before `AGENTS.md` and skills from `.agents/skills`, Hermes loads `.hermes.md`, `HERMES.md` and `.cursor/rules`. `sandbox.INSTRUCTION_NAMES` and `INSTRUCTION_DIRS`
# are these same tuples: one definition.
# Of them, `OWN_FILE_NAMES` are loaded by none of the CLIs the factory runs: one the project already has is just a file of the project (`kept_files`).
PROTECTED_DIR_NAMES = (".claude", ".opencode", ".pi", ".hermes", ".agents", ".cursor")
PROTECTED_FILE_NAMES = ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", ".mcp.json", "opencode.json", "opencode.jsonc",
                        "CONVENTIONS.md", "GEMINI.md", ".cursorrules", "AGENTS.override.md", ".hermes.md", "HERMES.md")
PROTECTED_DIRS = set(PROTECTED_DIR_NAMES)
PROTECTED_FILES = set(PROTECTED_FILE_NAMES)
OWN_FILE_NAMES = ("CONVENTIONS.md",)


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
_FOLDED_OWN = {_fold(n) for n in OWN_FILE_NAMES}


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


def _bytecode(name: str) -> bool:
    f = _fold(name)
    return f == "__pycache__" or f.endswith((".pyc", ".pyo"))


def kept_files(entries: Iterable[Entry]) -> dict[bytes, tuple[int, str | None]]:
    """`path -> (mode, object id)` of the files and links of a change run's base listing that the run may hold although their name is protected
    (`OWN_FILE_NAMES`): what `offending` takes as `kept`. Not one below a protected or bytecode name (it goes with that directory), at `issues/` or
    `.factory/` (the factory's paths) or a link that leaves the tree: intake removes those, as it always has."""
    es = list(entries)
    by_path = {e.path: e for e in es}
    out: dict[bytes, tuple[int, str | None]] = {}
    for e in es:
        parts = e.path.split(b"/")
        if (e.mode in (REG, EXEC, LINK) and _fold(os.fsdecode(parts[-1])) in _FOLDED_OWN and parts[0] not in (b"issues", b".factory")
                and not any(protected_name(n, True) or _bytecode(n) for n in map(os.fsdecode, parts[:-1]))
                and not (e.mode == LINK and _leaves(e, by_path))):
            out[e.path] = (e.mode, e.oid)
    return out


# The reasons `offending` gives, one text each: `problems` prints them as they are, and `change.set_aside_plan` sorts the offenders by them.
R_PROTECTED = "protected path (instruction and settings files and directories of coding agents, such as .claude/, CLAUDE.md and AGENTS.md, are off limits)"
R_KEPT = "protected path (a file of the project that must stay exactly as it was: put it back, do not change, move or delete it)"
R_BYTECODE = "bytecode (__pycache__, .pyc, .pyo)"
R_ORCHESTRATOR_DIR = "a path the orchestrator writes into must be a directory (not a file, link or submodule)"
R_GITLINK = "a submodule or nested repository (gitlink)"
R_BIG = f"file over {MAX_FILE_BYTES // (1024 * 1024)} MiB"
R_LONG = f"path longer than {MAX_PATH_BYTES} bytes"
R_DEEP = f"path deeper than {MAX_DEPTH} levels"
R_CONTRACT = "the contract must be a regular, non-executable file"
R_LEAVES = "link that is absolute, too long or leaves the tree"


def offending(entries: Iterable[Entry], kept: dict[bytes, tuple[int, str | None]] | None = None) -> list[tuple[bytes, str]]:
    """Every path of the listing that breaks a rule, with the reason, in listing order and each pair once, with no cap. A protected name or
    bytecode is reported at the first component that is one (`.claude` for `.claude/settings.json`, and again at each deeper component that is
    one); every other rule at the entry itself. `kept` (`kept_files` of the base): a path in it is not reported for its name, and is reported when
    the listing lacks it or has it otherwise. `problems` is this list as lines; `change.set_aside_plan` is the other reader. Pure."""
    kept = kept or {}
    es = list(entries)
    by_path = {e.path: e for e in es}
    out: list[tuple[bytes, str]] = []
    seen: set[tuple[bytes, str]] = set()

    def add(reason: str, path: bytes) -> None:
        if (path, reason) not in seen:
            seen.add((path, reason))
            out.append((path, reason))

    for e in es:
        parts = e.path.split(b"/")
        for i, comp in enumerate(parts):
            prefix = b"/".join(parts[:i + 1])
            last = i == len(parts) - 1
            is_dir = not last or e.mode in (DIR, LINK, GITLINK)
            name = os.fsdecode(comp)
            if protected_name(name, is_dir) and not (last and prefix in kept):
                add(R_PROTECTED, prefix)
            if _bytecode(name):
                add(R_BYTECODE, prefix)
        if len(parts) == 1 and e.path in ORCHESTRATOR_DIRS and e.mode != DIR:
            add(R_ORCHESTRATOR_DIR, e.path)
        if e.mode == GITLINK:
            add(R_GITLINK, e.path)
        if e.size is not None and e.mode != LINK and e.size > MAX_FILE_BYTES:
            add(R_BIG, e.path)
        if len(e.path) > MAX_PATH_BYTES:
            add(R_LONG, e.path)
        if len(parts) > MAX_DEPTH:
            add(R_DEEP, e.path)
        if e.path == CONTRACT and e.mode != REG:
            add(R_CONTRACT, e.path)
        if e.mode == LINK and _leaves(e, by_path):
            add(R_LEAVES, e.path)
    for path, was in kept.items():
        e = by_path.get(path)
        if e is None or (e.mode, e.oid) != was:
            add(R_KEPT, path)
    return out


def problems(entries: Iterable[Entry], kept: dict[bytes, tuple[int, str | None]] | None = None) -> list[str]:
    """Why this tree must not be committed: one line per reason, at most MAX_REPORTED, in listing order. Empty when
    it may be."""
    out: list[str] = []
    seen: set[str] = set()
    for path, reason in offending(entries, kept):
        line = f"{reason}: {_clip(path)}"
        if line not in seen:
            seen.add(line)
            out.append(line)
            if len(out) >= MAX_REPORTED:
                break
    return out
