"""The evidence of a review finding, read as text. Pure: no file system, no subprocess; `gitops.line_counts` says what a tree has.

A design finding that asks for a refactoring has nothing to run: its evidence is a place in the code. The orchestrator makes
sure there is such a place before it turns a `major` or `blocker` finding of that kind into an issue: the evidence must name at
least one `path:line` whose path is a regular source file of the reviewed tree (not Markdown, not a manifest the stack calls
neutral, not under `.factory/`) and whose line is one of that file's lines. A reviewer that cites no place that exists has not
shown the problem, whatever the finding says, and the finding is reported as `minor`. A session sees the path of the export it
works in, so that prefix is taken off the text first (`relative`). This does not decide whether the quoted code is there or whether the consequence follows: it decides that the claim
points at the code at all.
"""
from __future__ import annotations

import re
from typing import Callable, Iterable

MAX_TEXT = 20_000        # characters of one finding's evidence that are read
MAX_CANDIDATES = 50      # distinct `path:line` pairs looked at in one finding
MAX_LINE = 10_000_000    # a line number past this is not one (and cannot be a count of the lines of a file the factory reads)

# A repository-relative path (names of plain characters joined by `/`), `:`, and a line number that no digit follows. What comes
# before the path may not be part of a longer path (`/abs/x.py:3` is absolute, `a/../x.py:3` climbs: neither names a file of the tree).
# No repetition sits inside another and a name cannot start where the one before it ends, so the cost is linear in the text: a
# leading `./` is a name here and `candidates` drops it.
PATH_LINE = re.compile(r"(?<![\w./@+~-])([\w@+.-]+(?:/[\w@+.-]+)*):(\d+)(?!\d)")


def candidates(text: str) -> list[tuple[str, int]]:
    """The distinct `(path, line)` pairs `text` names, in order of appearance: a repository-relative path (a leading `./` is
    dropped; an absolute path, one with a `..` component and a `.` or `..` alone are not paths), a colon and a line number of
    1 or more. At most `MAX_CANDIDATES`, from the first `MAX_TEXT` characters."""
    found: list[tuple[str, int]] = []
    for m in PATH_LINE.finditer(text[:MAX_TEXT]):
        path = m.group(1)
        while path.startswith("./"):
            path = path[2:]
        parts = path.split("/")
        line = int(m.group(2)) if len(m.group(2)) <= 8 else 0
        if not path or {"", ".", ".."} & set(parts) or not 1 <= line <= MAX_LINE or (path, line) in found:
            continue
        found.append((path, line))
        if len(found) >= MAX_CANDIDATES:
            break
    return found


def relative(text: str, roots: Iterable[str]) -> str:
    """`text` with each root (the directory a session worked in, as it saw it) taken off the paths that start with it: `/tmp/x/app/a.py:3`
    is `app/a.py:3`. Only a whole path that starts with the root: not `/elsewhere/tmp/x/...`, not `/tmp/xy/...`, not the root alone."""
    for root in roots:
        root = root.rstrip("/")
        if root:
            text = re.sub(r"(?<![\w./@+~-])" + re.escape(root) + "/", "", text)
    return text


def is_source(path: str, neutral: re.Pattern | None) -> bool:
    """Whether `path` can be a place a refactoring is asked for: not Markdown, not a manifest or lock file (`neutral`: the stack's
    `neutral_paths`), not under `.factory/`. What such a file holds is the build's paperwork, not its code."""
    return not (path.lower().endswith(".md") or path.startswith(".factory/") or (neutral is not None and neutral.search(path)))


def paths_of(texts: Iterable[str], keep: Callable[[str], bool] | None = None) -> list[str]:
    """The distinct paths that the `candidates` of every text name (those `keep` accepts): what to look up in the tree, once."""
    return list(dict.fromkeys(path for text in texts for path, _ in candidates(text) if keep is None or keep(path)))


def cites(text: str, line_count: Callable[[str], int | None]) -> bool:
    """Whether `text` names at least one `path:line` that exists. `line_count(path)` is the number of lines of the regular file
    `path` of the reviewed tree, None when the tree has no such regular file (or it cannot be read)."""
    for path, line in candidates(text):
        count = line_count(path)
        if count is not None and line <= count:
            return True
    return False
