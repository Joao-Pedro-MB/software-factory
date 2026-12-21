"""An implement attempt that was in flight when the process died is not the build's attempt.

`implement` counts an attempt (`state["issue_attempts"]`, `state["implement_runs"]`) before its session starts. A process that is killed from outside (no handler
runs) while the session is in flight leaves those counters on disk if any checkpoint was made after they were raised, and the resumed run would then charge the
issue for an attempt that never ended. So the counters travel with a marker, `state["attempt_inflight"]`, set in the same step, checkpointed before the session
starts and cleared (`clear`) when the session's result is in: a marker found at the start of `implement` means the attempt never finished, and `hand_back`
gives its counters back. Hand-backs are counted per issue and capped (`MAX_HANDBACKS`), so a session that itself takes the machine down each time cannot be
retried for free for ever; past the cap the attempt stays charged. A state with no marker (a run begun before this existed) is resumed as it always was."""
from __future__ import annotations

from typing import Callable

MAX_HANDBACKS = 2   # per issue
MAX_ISSUES = 200    # issues whose hand-backs are recorded


def mark(ctx, state: dict, issue: str) -> None:
    """Record that the attempt at `issue` is in flight and write the state: the marker and the counters are on disk together before the session starts."""
    state["attempt_inflight"] = {"issue": issue, "run": state.get("implement_runs", 0)}
    if (save := getattr(ctx, "checkpoint", None)) is not None:
        save(state)


def clear(state: dict) -> None:
    """The attempt's session has ended (whatever it ended in): it is no longer in flight."""
    state.pop("attempt_inflight", None)


def hand_back(ctx, state: dict, uncharge: Callable[[dict, str], None]) -> str:
    """At the start of `implement`: if the marker says an attempt never finished, give its run and attempt back (`uncharge(state, issue)`), within the cap,
    and record it (an event, a line in the log and in the report). Returns the issue handed back, "" when there is no marker or the cap is reached."""
    marker = state.pop("attempt_inflight", None)
    issue = marker.get("issue") if isinstance(marker, dict) else None
    if not isinstance(issue, str) or not issue:
        return ""
    given = state.setdefault("attempt_handbacks", {})
    n = given.get(issue, 0) if isinstance(given.get(issue), int) else 0
    event = getattr(ctx, "event", None)
    if n >= MAX_HANDBACKS or (issue not in given and len(given) >= MAX_ISSUES):
        if event is not None:
            event("attempt_kept", issue=issue, handed_back=n)
        ctx.log(f"  issue {issue}: an attempt cut off from outside is charged: it was already handed back {n} times")
        return ""
    uncharge(state, issue)
    given[issue] = n + 1
    if event is not None:
        event("attempt_handed_back", issue=issue, handed_back=n + 1)
    ctx.log(f"  issue {issue}: the last attempt was cut off from outside before it ended (hand-back {n + 1}/{MAX_HANDBACKS}): it is not counted")
    return issue


def report_lines(state: dict) -> list[str]:
    """The report's line about attempts handed back (none: nothing)."""
    given = state.get("attempt_handbacks")
    rows = [(i, n) for i, n in given.items() if isinstance(i, str) and isinstance(n, int) and n > 0] if isinstance(given, dict) else []
    if not rows:
        return []
    shown = "; ".join(f"{' '.join(i.split())[:80]} ({n})" for i, n in rows[:20])
    return ["", f"Attempts handed back: {sum(n for _, n in rows)} on {len(rows)} issue{'s' if len(rows) != 1 else ''}, each in flight when the process was killed from outside "
                f"and not counted against the issue (at most {MAX_HANDBACKS} per issue): {shown}"]
