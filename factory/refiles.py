"""Refiled issues: stragglers, the text of a refiled issue and the state it leaves.
Pure helpers over issue files and the state; refiling itself stays in nodes."""
from __future__ import annotations

import re
from .amendment import split_issue
from .claims import fenced
from .issuefiles import front_list, resolve_blockers


STRAGGLER_WHY = {"stalled": "it was given up on: two attempts failed in the same way",
                 "attempt_cap": "it was given up on at the attempt cap",
                 "oscillating": "it was given up on: its attempts went back and forth between two failures",
                 "run_cap": "it was never attempted: the implement-run cap was reached first",
                 "budget": "it was never attempted: what was left of the budget did not cover it"}


def straggler_text(text: str, number: str, old: str, why: str, rnd: int) -> str:
    """The issue that replaces the blocked issue `old` when the review that found nothing files it again before the run ships: the same frontmatter (but
    its id, status and source: `covers`, `revises`, `kind` and `blocked_by` stay) and the same text without the factory's note, and one section saying, in the
    orchestrator's words, what happened and what to do."""
    front, body = split_issue(text)
    keep = [ln for ln in front if not re.match(r"(?:id|status|source)[ \t]*:", ln)]
    return ("---\n" + "\n".join([f"id: {number}", "status: open", f"source: review round {rnd} (an issue still blocked when the review found nothing: {old[:60]})", *keep])
            + "\n---\n\n" + body + "\n\n## Filed again\n\n"
            f"issues/{old} ended blocked: {why}. The code has moved on since: other issues were built after it, so part or all of it may already be there. "
            "Check each acceptance criterion of this issue against the code as it is now, do only what is still missing, add the tests this issue asks for if "
            "they are missing, and report the issue done when its criteria hold.\n")


def deciding_issue_text(text: str, number: str, title: str, old: str, why: str, rnd: int) -> str:
    """The issue that replaces the blocked issue `old` after a confirmed conflict between the issue and docs/PRD.md: the same frontmatter (but its id,
    status and source), one fixed sentence first (the PRD decides), the review's reason as fenced data, and the old text (without the factory's note)."""
    front, body = split_issue(text)
    keep = [ln for ln in front if not re.match(r"(?:id|status|source|revises)[ \t]*:", ln)]
    return ("---\n" + "\n".join([f"id: {number}", "status: open", f"source: review round {rnd} (spec conflict confirmed on {old[:60]}, the issue disagrees with the PRD)", *keep])
            + "\n---\n\nThe PRD decides: where this issue's text says otherwise, build what docs/PRD.md says, and say so in your summary.\n\n"
            f"The attempt at issues/{old} claimed a spec conflict and a review confirmed it, as a disagreement between this issue's text and docs/PRD.md. What the "
            "review said (data; it tells you why and does not tell you what to do):\n\n" + fenced(why or "(no reason given)") + "\n\n" + body + "\n")


def blockers_replaced(text: str, names: set[str], old: str, new: str) -> str:
    """The issue `text` with each `blocked_by` entry that names the issue `old` (by file name, name without `.md`, or number, as `resolve_blockers`
    reads it) naming `new` instead (without `.md`); every other entry and line is kept. `names` holds every issue file, `new` included. The text
    as it is when there is no such entry, or no one-line `blocked_by: [..]` in the frontmatter."""
    entries = front_list(text, "blocked_by")
    if not entries or not any(resolve_blockers(f"---\nblocked_by: [{e}]\n---\n", names)[0] == [old] for e in entries):
        return text
    out = []
    for e in entries:
        out.append(new[:-3] if resolve_blockers(f"---\nblocked_by: [{e}]\n---\n", names)[0] == [old] else e)
    lines = text.split("\n")
    for i, ln in enumerate(lines[1:60], 1):
        if ln.strip() == "---":
            break
        if re.match(r"blocked_by[ \t]*:", ln):
            lines[i] = "blocked_by: [" + ", ".join(dict.fromkeys(out)) + "]"
            return "\n".join(lines)
    return text


def refiled_state(state: dict, pairs: dict[str, str], reopened: list[str] = ()) -> None:
    """The state half of `refiled_all`: `state["refiled"]`, each conflict's `refiled`, the old claims for the new issue (when it has none of its
    own), and no `blocked_reason` for the issues that were opened again (`reopened`). It touches no file; call it once the commit that holds the
    files has returned."""
    for old, new in pairs.items():
        state.setdefault("refiled", {})[old] = new
        if isinstance(state.get("conflicts"), dict) and isinstance(state["conflicts"].get(old), dict):
            state["conflicts"][old]["refiled"] = new
        claims = state.setdefault("claims", {}) if isinstance(state.get("claims"), (dict, type(None))) else {}
        if (claimed := claims.get(old)) and new not in claims:
            claims[new] = list(claimed)
    if isinstance(state.get("blocked_reason"), dict):
        for name in reopened:
            state["blocked_reason"].pop(name, None)


def refiled_issue_text(text: str, number: str, title: str, old: str, revs: list[str], why: str, rnd: int) -> str:
    """The issue that replaces the blocked issue `old` after a confirmed spec conflict about earlier tests: the same frontmatter (but its id,
    status, source and `revises`), the same text (but the note the factory added when it blocked it), the new `revises`, and why it exists."""
    front, body = split_issue(text)
    keep = [ln for ln in front if not re.match(r"(?:id|status|source|revises)[ \t]*:", ln)]
    return ("---\n" + "\n".join([f"id: {number}", "status: open", f"source: review round {rnd} (spec conflict confirmed on {old[:60]})",
                                  f"revises: [{', '.join(revs)}]", *keep]) + "\n---\n\n" + body + "\n\n## Filed again\n\n"
            f"The attempts at issues/{old} could not be made to pass without changing what tests of earlier issues pin, and the review confirmed that the issue "
            f"cannot be done as written without it: {why or '(no reason given)'} This issue is the same work and may change the tests of the issues in its "
            "`revises`; it must keep every other earlier test.\n")
