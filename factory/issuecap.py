"""The issue cap: how a plan over the cap is described, kept and pruned.
Constants and helpers of the plan-one attempt and the over-cap judgement."""
from __future__ import annotations

import re
from . import safefs
from .claims import MAX_ISSUES_NAMED, plural
from .issuefiles import CRITERION_RE


STUB_WORDS = frozenset({"placeholder", "todo", "tbd", "n/a", "na", "none"})   # a body made of these alone plans nothing
STUB_MAX_CHARS = 20   # a body (front matter, headings and extra whitespace taken off) shorter than this plans nothing


def issue_body(text: str) -> str:
    """What an issue file says besides its frontmatter (the block between the first two `---` lines when the file opens with one), its
    headings (lines that start with `#`) and extra whitespace: one line of single spaces."""
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        end = next((i for i, ln in enumerate(lines[1:], 1) if ln.strip() == "---"), None)
        if end is not None:
            lines = lines[end + 1:]
    return " ".join(" ".join(ln.split()) for ln in lines if not ln.lstrip().startswith("#") and ln.strip()).strip()


def plans_nothing(text: str, required: list[str]) -> bool:
    """An issue file that is not an issue: it names no criterion id the PRD has (anywhere in its text, `covers` or not) AND its body
    (`issue_body`) is shorter than STUB_MAX_CHARS characters or made only of stub words (placeholder, todo, tbd, n/a, none). A file that
    names a criterion, or has a real body (a chore, a README task) with no criterion, is work and is never taken for a stub."""
    if any(m.group(0) in required for m in CRITERION_RE.finditer(text)):
        return False
    body = issue_body(text)
    if len(body) < STUB_MAX_CHARS:
        return True
    words = re.findall(r"[a-z0-9/]+", body.lower())
    return bool(words) and all(w in STUB_WORDS for w in words)


def over_cap_message(names: list[str], cap: int, total: int) -> str:
    shown = ", ".join(f"issues/{safefs.fsname(n)}" for n in names[:MAX_ISSUES_NAMED]) + (f" and {len(names) - MAX_ISSUES_NAMED} more" if len(names) > MAX_ISSUES_NAMED else "")
    return (f"You wrote {plural(total, 'issue file', 'issue files')}; the cap is {cap}: the files over it are {shown}. "
            f"Plan the same acceptance criteria in at most {plural(cap, 'issue', 'issues')}, and write no placeholder or empty file.")


class CountAttempt(Exception):
    """The plan has no fault but its count: its files as written (`raw`) and the message the second attempt is told."""
    def __init__(self, raw: dict[str, str], message: str):
        super().__init__(message)
        self.raw, self.message = raw, message


PLAN1_DIR = "logs/issues-plan1"   # under logs/: already ignored by git and kept by a discard


def kept_plan1(ctx, state: dict) -> dict[str, str] | None:
    row = state.get("issue_plan1")
    if not isinstance(row, dict) or not isinstance(row.get("names"), list) or not row["names"]:
        return None
    try:
        return {n: safefs.read(ctx.run_dir, f"{PLAN1_DIR}/{n}").decode("utf-8", errors="replace") for n in row["names"] if isinstance(n, str)}
    except (safefs.Unsafe, safefs.NotRegular, OSError):
        return None


def drop_plan1(ctx, state: dict) -> None:
    state.pop("issue_plan1", None)
    state["last_error"].pop("issues", None)
    try:
        safefs.remove(ctx.run_dir, PLAN1_DIR)
    except (safefs.Unsafe, safefs.NotRegular, OSError):
        pass


PRUNE = {
    "type": "object",
    "properties": {"files": {"type": "array", "items": {
        "type": "object",
        "properties": {"file": {"type": "string"}, "verdict": {"type": "string", "enum": ["needed", "not_needed"]},
                       "criterion": {"type": "string"}, "reason": {"type": "string"}},
        "required": ["file", "verdict"]}}},
    "required": ["files"],
}
MAX_PRUNED_FILES = 8        # files over the cap that one judging session is shown (the others are deferred as ever)
MAX_PRUNED_TEXT = 3000      # characters of one such file the session is shown
MAX_PRUNE_REASON = 200
MAX_KEPT_EXCERPT = 300      # characters of a kept issue's body the session is shown, so that a duplicate is judged on what the issue plans
MAX_KEPT_EXCERPTS = 3000    # and of all of them
