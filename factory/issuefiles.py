"""Reading issue files and the PRD's criteria: front matter, kinds, blockers and criterion ids.
Pure parsing of text the sessions wrote; it is data, so every read is bounded."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable
from . import gitops, safefs, stacks
from .gatehelpers import quality_cfg
from .sessionrecords import line


# ---- issues: issues/NNN-slug.md with a `status:` line in YAML frontmatter

STATUS_RE = re.compile(r"^status:\s*(\w+)\s*$", re.MULTILINE)


def restore_issues(ctx) -> tuple[str, ...]:
    """Make the workspace's `issues/` exactly HEAD's (issue files are the orchestrator's: only it changes a status, and
    a session neither adds nor removes one). Nothing in it is judged or listed: whatever is there is removed as one
    entry and git writes HEAD's subtree back. Returns the path, for `commit`'s `own` (which covers what is under it)."""
    gitops.restore_path(ctx.ws, "issues")
    return ("issues",)


def next_issue_number(ws: Path) -> int:
    try:
        names = [n for n, _ in safefs.listdir(ws, "issues") if n.endswith(".md")]
    except safefs.Unsafe:
        names = []
    nums = [int(m.group(1)) for n in names if (m := re.match(r"(\d+)", n))]
    return max(nums, default=0) + 1


def slugify(text: str, n: int = 40) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:n].strip("-") or "item"


# Acceptance-criterion ids. The PRD and the issue files are written by sessions, so both are data: an id is a PRD
# criterion only if it has this shape and starts a criterion line outside "Out of scope" and code fences; an issue's
# claim is kept only if it has the same shape and names a criterion the PRD has. Everything else is counted, never kept.
CRITERION_RE = re.compile(r"US-\d{1,3}\.\d{1,3}")
MAX_CRITERIA = 200   # criteria read from one PRD; further ones are not required
MAX_COVERS = 20      # entries read from one issue's `covers`
MAX_SHOWN_IDS = 20   # ids a failure message or a report line lists
CRITERION_LINE_RE = re.compile(
    r"^[ \t]*(?:\|[ \t]*)?(?:(?:[-*+]|\d{1,3}[.)])[ \t]+)?(?:\[[ xX]\][ \t]*)?(?:\*\*|__|`)?"
    r"(US-\d{1,3}\.\d{1,3})(?!\.?\d)(?:\*\*|__|`)?(?=[\s:.)|\-\u2013\u2014]|$)")
HEADING_RE = re.compile(r"^[ ]{0,3}(#{1,6})[ \t]+(.*?)[ \t#]*$")
FENCE_RE = re.compile(r"^[ ]{0,3}(```|~~~)")
OUT_OF_SCOPE_RE = re.compile(r"^(?:[-*+]|\d{1,3}[.)])?\s*(?:\*\*|__)?\s*(?:out[ -]of[ -]scope|not in scope|non-goals?)\b[^\n]{0,40}$", re.IGNORECASE)


def prd_criterion_lines(text: str) -> list[tuple[str, int]]:
    """The criteria of a PRD as (id, index of the line that starts it), in order, each id once, at most MAX_CRITERIA. An id counts only
    when it starts a line (after a list marker, checkbox, table bar or bold) so one quoted in a sentence is not required; lines under an
    "Out of scope" (or "Non-goals") heading, or a bold line of that name, up to the next heading of the same or a higher
    level, and lines in code fences are skipped."""
    found: list[tuple[str, int]] = []
    fence = ""
    skip_level = 0   # the level of the heading that opened a skipped section; 7 for a bold line, which any heading ends
    for at, raw in enumerate(text.splitlines()):
        if (m := FENCE_RE.match(raw)):
            fence = "" if fence == m.group(1) else (fence or m.group(1))
            continue
        if fence:
            continue
        if (h := HEADING_RE.match(raw)):
            level = len(h.group(1))
            if skip_level and level <= min(skip_level, 6):
                skip_level = 0
            if not skip_level and OUT_OF_SCOPE_RE.match(h.group(2).strip()):
                skip_level = level
            continue
        if OUT_OF_SCOPE_RE.match(raw.strip()):
            skip_level = 7
            continue
        if skip_level:
            continue
        if (m := CRITERION_LINE_RE.match(raw)) and all(m.group(1) != i for i, _ in found):
            found.append((m.group(1), at))
            if len(found) >= MAX_CRITERIA:
                break
    return found


def prd_criteria(text: str) -> list[str]:
    """The criterion ids of a PRD, in order, each once, at most MAX_CRITERIA (`prd_criterion_lines` says what counts)."""
    return [i for i, _ in prd_criterion_lines(text)]


def front_list(text: str, key: str) -> list[str] | None:
    """The entries of `key: [a, b]` in the frontmatter of an issue (only the block between the first two `---` lines,
    which must open the file; at most 60 lines are read). None when there is no such key. At most MAX_COVERS + 1 entries,
    each cut at MAX_RECORD_TEXT characters: a caller sees that the list was too long, and keeps no unbounded text."""
    lines = text.splitlines()[:60]
    if not lines or lines[0].strip() != "---":
        return None
    for ln in lines[1:]:
        if ln.strip() == "---":
            return None
        m = re.match(rf"{re.escape(key)}:[ \t]*(.*)$", ln)
        if m:
            body = m.group(1).strip().removeprefix("[").removesuffix("]")
            parts = [x.strip().strip("'\"").strip() for x in body[:2000].split(",")]
            return [line(x) for x in parts if x][:MAX_COVERS + 1]
    return None


def front_value(text: str, key: str) -> str | None:
    """The value of the line `key: value` in the frontmatter of an issue (read as `front_list` reads it: only the block between
    the first two `---` lines, which must open the file, at most 60 lines; the first such line counts), with one pair of
    quotes taken off and cut at MAX_RECORD_TEXT characters. None when there is no such key."""
    lines = text.splitlines()[:60]
    if not lines or lines[0].strip() != "---":
        return None
    for ln in lines[1:]:
        if ln.strip() == "---":
            return None
        m = re.match(rf"{re.escape(key)}:[ \t]*(.*)$", ln)
        if m:
            value = m.group(1).strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                value = value[1:-1].strip()
            return line(value)
    return None


def filed_by_review(text: str) -> bool:
    """Whether the review filed the issue `text` from a finding or a conflict: its `source` in the frontmatter (the block the factory wrote) starts with the word
    `review` (`source: review round 2 (major)`). Not a line of the body, and not another key whose value says it (a title that quotes `source: review`)."""
    return bool(re.match(r"review\b", front_value(text, "source") or ""))


def issue_kind(text: str) -> str:
    """The `kind` of the issue `text` (read from HEAD's copy of it: the implementer cannot change it): one of
    `stacks.ISSUE_KINDS`, `feature` when the issue has no `kind` line or its value is not one of them (the strictest reading)."""
    value = front_value(text, "kind")
    return value if value in stacks.ISSUE_KINDS else "feature"


def kind_problem(texts: dict[str, str], names: Iterable[str], covers_checked: bool = False) -> str:
    """The failure text for the issues among `names` whose `kind` is not one of `stacks.ISSUE_KINDS`, "" when all are sound
    (an issue with no `kind` line is a `feature`). With `covers_checked` (the red check is on) an issue that lists `covers:`
    (it claims acceptance criteria, so it changes behavior) may not be one of the kinds the red check exempts: otherwise the
    session that writes the issues could exempt behavior from the check."""
    kinds = [(n, front_value(texts.get(n, ""), "kind")) for n in sorted(names)]
    bad = [(n, v) for n, v in kinds if v is not None and v not in stacks.ISSUE_KINDS]
    exempting = [(n, v) for n, v in kinds if covers_checked and v in stacks.KIND_EXEMPT and front_list(texts.get(n, ""), "covers")]
    parts = []
    if bad:
        parts.append("; ".join(f"issues/{table_cell(n)} has kind: {table_cell(v) or '(nothing)'}" for n, v in bad[:MAX_SHOWN_IDS])
                     + f". `kind` in an issue's frontmatter is one of: {', '.join(stacks.ISSUE_KINDS)} (one line, for example "
                     "`kind: feature`). Leave the line out for a feature.")
    if exempting:
        parts.append("; ".join(f"issues/{table_cell(n)} has kind: {v} and lists `covers:`" for n, v in exempting[:MAX_SHOWN_IDS])
                     + ". An issue that delivers acceptance criteria changes behavior: it is a `feature` or a `fix` (leave the "
                     "`kind` line out for a feature), so that its tests are checked to fail first.")
    return " ".join(parts)


def red_check_on(ctx, state: dict) -> bool:
    """Whether this run's attempts are checked to be test-first: it has a stack, or is a change run (which has the project's own test command
    and test paths from the survey), and `[quality] red_check` is on (the default). A change run is checked only when its planner was told about issue
    kinds (`state["change"]["red_told"]`, set when the issues were planned): a run planned before the check existed has issues with no kind, which would all read as features."""
    if quality_cfg(ctx).get("red_check", True) is False:
        return False
    if state.get("stack"):
        return True
    ch = state.get("change")
    return isinstance(ch, dict) and bool(ch.get("red_told"))


def finding_kinds_on(ctx, state: dict) -> bool:
    """Whether a review finding keeps its `kind` (and the issue made from it says it): in a build with a stack, and in a change run whose red check is on."""
    return bool(state.get("stack")) or (bool(state.get("change")) and red_check_on(ctx, state))


MAX_BLOCKERS = 10   # entries of one issue's `blocked_by` that count; more is refused


def resolve_blockers(text: str, names: set[str]) -> tuple[list[str], list[str]]:
    """The issues that the issue `text` says block it, as (file names, entries that are not). An entry is data written by
    a session: it is accepted only when it names exactly one existing issue file (`001-slug.md`, `001-slug` or the number
    `001`/`1`), whatever else it says. At most MAX_BLOCKERS entries count; the rest, and every entry that names nothing
    or two files, come back as `bad`, each cut to one short, safe cell."""
    entries = front_list(text, "blocked_by") or []
    found: list[str] = []
    bad = [f"more than {MAX_BLOCKERS} entries"] if len(entries) > MAX_BLOCKERS else []
    for e in entries[:MAX_BLOCKERS]:
        if e in names:
            hit = [e]
        elif e + ".md" in names:
            hit = [e + ".md"]
        elif re.fullmatch(r"\d{1,4}", e):
            hit = [n for n in names if (m := re.match(r"(\d+)-", n)) and int(m.group(1)) == int(e)]
        else:
            hit = []
        if len(hit) == 1:
            if hit[0] not in found:
                found.append(hit[0])
        else:
            bad.append(table_cell(e)[:40])
    return found, bad


def blocker_graph(texts: dict[str, str], effective: dict[str, str], absent: set[str] | None = None) -> tuple[dict[str, list[str]], str, list[str]]:
    """(the blockers that count for each issue, the failure text for the rest, the entries set aside as short cells).
    The `blocked_by` lines of the issues are sound when every entry names another existing issue file, at most MAX_BLOCKERS of
    them, and no chain comes back to its start. A deferred issue is not checked (it is never attempted); an edge to one is
    allowed (its dependents are blocked, not attempted). An entry that is not sound is *absent* from the first item: a name
    that resolves to no issue, one past the tenth, a self-reference, and the one edge that closes a cycle (the other edges of
    the cycle stay, so its issues run in the order that remains). The scheduler uses the first item, so the run never waits on
    something that cannot happen; the second is what a retry's prompt carries; the third is what is recorded."""
    names = set(effective)
    problems: list[str] = []
    ignored: list[str] = []
    usable: dict[str, list[str]] = {}
    walk: dict[str, list[str]] = {}
    for name in sorted(n for n, st in effective.items() if st != "deferred"):
        found, bad = resolve_blockers(texts.get(name, ""), names | (absent or set()))
        found = [b for b in found if b not in (absent or set())]   # an issue file the orchestrator removed (a stub): the entry is absent, not a bad one
        if bad:
            problems.append(f"issues/{name} lists blockers that are not issue files or are too many: {', '.join(bad[:5])}")
            ignored += [f"{table_cell(name)}: {b}" for b in bad[:MAX_SHOWN_IDS]]
        if name in found:
            problems.append(f"issues/{name} lists itself as its own blocker")
            ignored.append(f"{table_cell(name)}: itself")
        usable[name] = [b for b in found if b != name]
        walk[name] = [b for b in usable[name] if effective.get(b) != "deferred"]
    state: dict[str, int] = {}   # 1 on the path being walked, 2 finished
    for start in walk:
        stack = [(start, iter(walk[start]))]
        state[start] = 1
        while stack:
            node, it = stack[-1]
            nxt = next(it, None)
            if nxt is None:
                state[node] = 2
                stack.pop()
            elif state.get(nxt) == 1:
                ring = [n for n, _ in stack]
                ring = ring[ring.index(nxt):]
                problems.append("these issues block each other in a cycle: " + " -> ".join(table_cell(n) for n in ring + [nxt]))
                ignored.append(f"{table_cell(node)}: cycle edge to {table_cell(nxt)}")
                usable[node] = [b for b in usable[node] if b != nxt]
            elif nxt not in state:
                state[nxt] = 1
                stack.append((nxt, iter(walk.get(nxt, []))))
    text = ""
    if problems:
        text = ("; ".join(problems[:MAX_SHOWN_IDS]) + ". An issue declares what blocks it in its frontmatter as "
                f"`blocked_by: [001, 002]` (one line; the numbers or file names of other issues, at most {MAX_BLOCKERS}); "
                "an issue never blocks itself and the blockers never form a cycle.")
    return usable, text, ignored[:MAX_SHOWN_IDS]


def check_blockers(texts: dict[str, str], effective: dict[str, str]) -> str:
    """The failure text for the `blocked_by` lines of the issues just written, "" when they are sound (see `blocker_graph`)."""
    return blocker_graph(texts, effective)[1]


MAX_CELL = 60    # characters of one table cell in the report's matrix
MAX_ROW_ISSUES = 5   # issues named in one row of the matrix


def table_cell(value: object) -> str:
    """Text for one cell of a Markdown table: only letters, digits and `. _ - +`, anything else becomes `?`, bounded."""
    return re.sub(r"[^A-Za-z0-9._+-]", "?", str(value))[:MAX_CELL]
