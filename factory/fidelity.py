"""The brief-to-spec fidelity check: the idea text is split by the orchestrator into numbered units, a session says for each unit whether the PRD
still carries it at the strength the brief gave it, and what is `weakened`, `missing` or `contradicted` goes back to the PRD writer (`nodes.fidelity_pass`).

This module is the mechanical part: the splitter, the batches, the check of an answer, and the words of a problem. No session text is trusted: a verdict
that names a unit it was not given, a criterion the PRD does not have or a line it does not have is refused, and so is a unit left unanswered.
"""
from __future__ import annotations

import re

MAX_UNIT = 300          # characters of one unit: a longer sentence is cut (at `;`, then at a word) into units of its own
MAX_FENCED_UNIT = 1200  # characters of a unit that holds a code block (a request's wanted output): a sample or a log longer than this is cut and marked " (truncated)"
TRUNCATED = " (truncated)"
MIN_LETTERS = 3         # a piece with fewer letters and digits is no unit (a stray bullet, a rule line)
VERDICTS = ("carried", "weakened", "missing", "contradicted", "not_a_requirement")
OPEN = ("weakened", "missing", "contradicted")
MAX_CITES = 8

HEADING_RE = re.compile(r"^\s{0,3}#{1,6}(\s|$)")
RULE_RE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
BULLET_RE = re.compile(r"^\s*(?:[-*+]|\d{1,3}[.)])\s+(.*)$")
TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
ABBREV_RE = re.compile(r"\b(e\.g|i\.e|etc|vs|approx|incl|cf|resp|no)\.", re.I)
SENTENCE_END_RE = re.compile(r"(?<=[.!?])[\"')\]`*]*\s+(?=[A-Z0-9`\"'(\[*])")


def sentences(text: str) -> list[str]:
    """`text` cut after each full stop, question or exclamation mark that is followed by a space and a capital, digit or opening mark; the dots of `e.g.`,
    `i.e.`, `etc.` and numbers such as `1.5` (no space after them) do not end one."""
    protected = ABBREV_RE.sub(lambda m: m.group(0)[:-1] + "\x00", text)
    return [p.replace("\x00", ".").strip() for p in SENTENCE_END_RE.split(protected) if p.strip()]


def pieces(unit: str) -> list[str]:
    """`unit` as one or more units of at most MAX_UNIT characters: a long one is cut after `;` and then at a space."""
    if len(unit) <= MAX_UNIT:
        return [unit]
    out: list[str] = []
    for part in re.split(r"(?<=;)\s+", unit):
        while len(part) > MAX_UNIT:
            cut = part.rfind(" ", 0, MAX_UNIT)
            cut = cut if cut > MAX_UNIT // 2 else MAX_UNIT
            out.append(part[:cut].strip())
            part = part[cut:].strip()
        if part:
            out.append(part)
    return out


def table_row(line: str) -> str:
    return " | ".join(c.strip() for c in line.strip().strip("|").split("|") if c.strip())


def split_units(text: str, limit: int | None = None, attach_fences: bool = False) -> list[str]:
    """The units of a brief, in order (a unit's number is its position from 1: a pure function of the text, so a re-check numbers them as the first
    check did). Headings, rules, table separators and empty lines are skipped; a bullet, a numbered item and a table row is one unit each (its
    continuation lines joined to it); a paragraph of plain lines is joined and cut into sentences; a line inside a code fence is a unit of its own.
    A piece with fewer than MIN_LETTERS letters and digits is no unit. At most `limit` units are returned when it is given.
    With `attach_fences` (a change run's request: a traceback or a log is not a list of requirements) the lines of a code fence are not a unit each: the whole
    fence is joined to the line directly before it (no heading and no empty line between: `Expected:`, `Actual:`), or, when something stands between, is one unit
    of its own that starts with the text of the nearest heading before it. A unit that holds a fence is cut at MAX_FENCED_UNIT and ends with " (truncated)"."""
    units: list[str] = []
    para: list[str] = []
    bullet: list[str] = []
    in_fence = False
    fenced: list[str] = []
    adjacent = False      # the line just read is text that a fence right after it belongs to
    attach = False        # the fence being read is joined to the unit before it
    heading = ""          # the text of the nearest heading before the fence

    def close_fence() -> None:
        nonlocal fenced
        if fenced:
            body = " ".join(fenced)
            if attach and units:
                body = units.pop() + " " + body
            elif heading:
                body = heading + ": " + body
            units.append(body if len(body) <= MAX_FENCED_UNIT else body[:MAX_FENCED_UNIT - len(TRUNCATED)].rstrip() + TRUNCATED)
        fenced = []

    def flush() -> None:
        nonlocal para, bullet
        if bullet:
            units.extend(pieces(" ".join(bullet)))
            bullet = []
        if para:
            for s in sentences(" ".join(para)):
                units.extend(pieces(s))
            para = []

    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if FENCE_RE.match(raw):
            if in_fence and attach_fences:
                close_fence()
            elif not in_fence:
                attach = adjacent and bool(para or bullet or units)
            flush()
            if not in_fence and attach and not units:
                attach = False
            in_fence = not in_fence
            adjacent = False
            continue
        if in_fence:
            if raw.strip():
                if attach_fences:
                    fenced.append(raw.strip())
                else:
                    units.extend(pieces(raw.strip()))
            continue
        line = raw.rstrip()
        adjacent = bool(line.strip()) and not (HEADING_RE.match(line) or RULE_RE.match(line) or TABLE_SEP_RE.match(line))
        if not line.strip():
            flush()
        elif HEADING_RE.match(line) or RULE_RE.match(line) or TABLE_SEP_RE.match(line):
            flush()
            if HEADING_RE.match(line):
                heading = line.strip().lstrip("#").strip()
        elif line.lstrip().startswith("|"):
            flush()
            units.extend(pieces(table_row(line)))
        elif m := BULLET_RE.match(line):
            flush()
            bullet = [m.group(1).strip()]
        elif bullet and line.startswith((" ", "\t")):
            bullet.append(line.strip())
        else:
            if bullet:
                flush()
            para.append(line.strip())
    flush()
    if attach_fences:
        close_fence()   # a fence the text never closes
    units = [u for u in units if len(re.findall(r"[A-Za-z0-9]", u)) >= MIN_LETTERS]
    return units[:limit] if limit else units


def batches(numbers: list[int], size: int) -> list[list[int]]:
    """`numbers` in batches of at most `size` (at least 1): a short brief is one batch."""
    size = max(1, size)
    return [numbers[i:i + size] for i in range(0, len(numbers), size)]


LINE_CITE_RE = re.compile(r"(?:docs/PRD\.md:|PRD:|L|line\s*)?(\d{1,6})", re.I)


def cite_ok(cite: object, criteria: set[str], prd_lines: list[str]) -> bool:
    """Whether a citation exists: a criterion id of the PRD, or the number of a non-blank line of it (`12`, `L12`, `docs/PRD.md:12`)."""
    if not isinstance(cite, (str, int)) or isinstance(cite, bool):
        return False
    text = str(cite).strip()
    if text in criteria:
        return True
    m = LINE_CITE_RE.fullmatch(text)
    return bool(m) and 1 <= int(m.group(1)) <= len(prd_lines) and bool(prd_lines[int(m.group(1)) - 1].strip())


def accepted(answer: object, given: list[int], criteria: set[str], prd_lines: list[str]) -> dict[int, dict]:
    """The verdicts of `answer` (`{"verdicts": [{"unit", "verdict", "carried_by", "broken_by", "gap"}]}`) that can be believed, by unit: only for a unit that was given,
    each once (the first), with a verdict that is one of VERDICTS, a `carried` one only when it cites at least one criterion or line that exists
    (every citation must exist), and a `contradicted` one only when it has a `gap` and cites in `broken_by` at least one criterion or line that exists
    (every citation must exist). Anything else is not an answer for that unit."""
    out: dict[int, dict] = {}
    rows = answer.get("verdicts") if isinstance(answer, dict) else None
    for v in rows if isinstance(rows, list) else []:
        if not isinstance(v, dict) or isinstance(v.get("unit"), bool) or not isinstance(v.get("unit"), int):
            continue
        n, verdict = v["unit"], v.get("verdict")
        if n not in given or n in out or verdict not in VERDICTS:
            continue
        cites = v.get("carried_by")
        cites = [c for c in cites[:MAX_CITES]] if isinstance(cites, list) else []
        if verdict == "carried" and (not cites or not all(cite_ok(c, criteria, prd_lines) for c in cites)):
            continue
        broken = v.get("broken_by") if verdict == "contradicted" else None
        broken = [c for c in broken[:MAX_CITES]] if isinstance(broken, list) else []
        gap = " ".join(str(v.get("gap") or "").split())[:200]
        if verdict == "contradicted" and (not gap or not broken or not all(cite_ok(c, criteria, prd_lines) for c in broken)):
            continue
        out[n] = {"verdict": verdict, "carried_by": [str(c) for c in cites], "broken_by": [str(c) for c in broken], "gap": gap}
    return out


def fit(label: str, unit: str, what: str, gap: str, tail: str, cap: int) -> str:
    """`<label>: "<unit>": <what> (<gap>)<tail>` within `cap` characters with the tail whole: the unit is shortened first (to 60 characters at least), then the gap."""
    unit, gap = unit[:MAX_UNIT], gap[:200]
    room = cap - len(label) - len(what) - len(tail) - 9 - (3 if gap else 0)
    if len(unit) + len(gap) > room and len(unit) > 63:
        unit = unit[:max(60, room - len(gap) - 3)].rstrip() + "..."
    if len(unit) + len(gap) > room and len(gap) > 23:
        gap = gap[:max(20, room - len(unit) - 3)].rstrip() + "..."
    return f"{label}: \"{unit}\": {what}" + (f" ({gap})" if gap else "") + tail


def problem_text(n: int, unit: str, verdict: str, gap: str, change: bool = False, instruction: bool = True, broken_by: object = None, limit: int | None = None) -> str:
    """One problem for the PRD writer: the unit's number and words, what is wrong, and what to do (bounded: the writer's channel holds lines). In a change run
    (`change`) the instruction is narrower: only the criterion of this statement is added or strengthened, and nothing else of the PRD is touched. Without
    `instruction` (the report of a change run) the text says what is wrong and nothing more. A `contradicted` unit names where (`broken_by`); its text is fitted to
    `limit` (1000) by shortening the quoted unit and the gap, never the instruction."""
    cites = ", ".join(str(c) for c in broken_by[:MAX_CITES]) if isinstance(broken_by, list) else ""
    what = {"weakened": "the PRD says less than the brief, or says it only for one command, path or example where the brief says it generally",
            "missing": "the PRD does not carry it",
            "contradicted": "the PRD says something the brief rules out: it refuses, accepts, prints, orders or counts otherwise than the brief fixes"
                            + (f", in {cites}" if cites else "")}.get(verdict, verdict)
    if change:
        what = what.replace("the brief", "the request")
        if verdict == "contradicted":
            tail = (". The request wins: change only the criteria and lines cited above so that they agree with the request. Do not touch the `Changes:` header, the other criteria "
                    "or the scope of the change, and do not go past the most criteria a change may have: if it would, leave the statement as it is.") if instruction else "."
            if limit and limit < 700:   # a short row (the plan problems, the report): the gap and the citations matter more than the instruction
                tail = ". The request wins: change only the criteria and lines cited." if instruction else "."
            return fit("Request statement " + str(n), unit, what, gap, tail, limit or 1000)
        tail = (". Add or strengthen only the criterion for this statement. Do not touch the `Changes:` header, the other criteria or the scope of the change, "
                "and do not go past the most criteria a change may have: if it would, leave the statement as it is.") if instruction else "."
        return (f"Request statement {n}: \"{unit[:MAX_UNIT]}\": {what}" + (f" ({gap})" if gap else "") + tail)[:700]
    if verdict == "contradicted":
        tail = (". The brief wins: take the addition out of the PRD or bring it in line with the brief, everywhere it appears (criteria, invariants, contracts, decisions); "
                "design the product so that the brief's rule holds, not the other way round.")
        if limit and limit < 700:
            tail = ". The brief wins: take the addition out of the PRD." if instruction else "."
        return fit("Brief unit " + str(n), unit, what, gap, tail, limit or 1000)
    return (f"Brief unit {n}: \"{unit[:MAX_UNIT]}\": {what}" + (f" ({gap})" if gap else "")
            + ". State it in the PRD with the strength the brief gave it: wherever it applies, in a criterion and in the description of the output or behaviour it concerns.")[:700]
