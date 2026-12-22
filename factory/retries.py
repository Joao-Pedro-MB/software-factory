"""What an implement retry is told, the attempt report and the leftover-session helpers.
Pure text and bookkeeping over the failure of the last attempt."""
from __future__ import annotations

import re
from . import gitops, leftovers, safefs, stacks
from .graph import NodeError


RETRY_NOTE_RED = ("This is a retry: an earlier attempt at this issue failed the orchestrator's test run shown "
                  "below, and its uncommitted work is still in the workspace. Before changing any code, load the "
                  "skill `factory:diagnose` and follow it.")
RETRY_NOTE_RED_CHECK = ("This is a retry: the tests are green, but an earlier attempt at this issue failed the orchestrator's "
                        "test-first check shown below, and its uncommitted work is still in the workspace. The check runs only "
                        "your new or changed tests against the previous commit's code and wants them to fail there: make each "
                        "new test fail for the right reason without the code, then make it pass. If an earlier issue already built the behaviour "
                        "the tests check, take your code change out and keep the tests: an attempt that changes tests only is accepted.")
RETRY_NOTE_FROZEN = ("This is a retry: the tests are green, but an earlier attempt at this issue failed the orchestrator's frozen-tests check "
                     "shown below, and its uncommitted work is still in the workspace. Tests that earlier issues committed must still "
                     "run and pass under their names, with at least as many cases. Put back what the check names (`git show HEAD:<file>` "
                     "shows the committed file), make the code pass it, and add your new tests beside it.")
RETRY_NOTE_NOT_DONE = ("This is a retry: an earlier attempt left the tests green but reported the issue not done; "
                       "its reason is shown below. Nothing is failing: finish what is missing, test-first.")
RETRY_NOTE_HIDDEN = ("This is a retry: the tests are green, but hidden acceptance checks for criteria this issue claims "
                     "are failing. Only the ids of the failing checks are shown below, each marked FAIL; you are not told "
                     "what they check or how they fail. Re-read the PRD's text for those criteria and make sure this issue "
                     "delivers them fully, test-first. This is the only retry the hidden checks give.")
RETRY_NOTE_LEFTOVERS = ("This is an extra session, not a retry: your earlier work at this issue is green and committed, but the orchestrator found files it added that nothing "
                        "refers to, shown below. Nothing else is failing and nothing else is wanted: remove them or refer to them, then say the issue is done.")
NOT_DONE_PREFIX = "Tests are green but"   # common to the old ("... you reported") and the current stored text
REPORT_CAP = 1200


def retry_note(state: dict, name: str) -> str:
    """The retry paragraph for issue `name`, from what the last recorded failure was. A state written before the kind
    was recorded has none: it is read from the stored text."""
    failure = state.get("gate_failure", {}).get(name)
    if failure is None:
        return ""
    kind = state.get("gate_failure_kind", {}).get(name) or ("not_done" if failure.startswith(NOT_DONE_PREFIX) else "red")
    if kind == "hidden_check":
        return RETRY_NOTE_HIDDEN
    if kind == "not_done":
        return RETRY_NOTE_NOT_DONE
    if kind == "leftovers":
        return RETRY_NOTE_LEFTOVERS
    note = RETRY_NOTE_RED_CHECK if kind == "red_check" else RETRY_NOTE_FROZEN if kind == "frozen" else RETRY_NOTE_RED
    report = state.get("attempt_report", {}).get(name)
    if not report:
        return note
    fence = "`" * max(3, max((len(m) for m in re.findall(r"`+", report)), default=0) + 1)
    return note + f"\nThe session that made that attempt reported:\n\n{fence}\n{report}\n{fence}\n"


MAX_FIX_SUMMARIES = 60   # issues whose last implement summary is kept (for the arbiter of a scenario that kept failing after a fix)
MAX_FIX_SUMMARY = 600    # characters of one


def record_attempt_report(state: dict, name: str, red: bool, out: dict) -> None:
    """Keep the hand-off of a red session that gave up, for the next attempt only; otherwise drop any older one. The last summary of the session is also kept
    (bounded, untrusted text) in `state["fix_summary"]`, which `attempt_summary` reads."""
    kept = state.setdefault("fix_summary", {})
    kept[name] = safefs.text(str(out.get("summary", "")))[:MAX_FIX_SUMMARY]
    while len(kept) > MAX_FIX_SUMMARIES:
        kept.pop(next(iter(kept)))
    if red and out.get("done") is False:
        text = safefs.text(out.get("summary", ""))
        report = text[:REPORT_CAP] + ("\n(truncated)" if len(text) > REPORT_CAP else "")
        state.setdefault("attempt_report", {})[name] = report
    else:
        state.get("attempt_report", {}).pop(name, None)


def clear_failure(state: dict, name: str) -> None:
    for key in ("gate_failure", "gate_failure_kind", "attempt_report"):
        state.get(key, {}).pop(name, None)


MAX_HINT_IDS = 20   # ids of failing hidden checks told to one attempt


RED_UNAPPLIED = "did not apply: this change run was planned before the check was told to its planner, so its issues have no kind"
MAX_RED_HISTORY = 10   # outcomes of the red check kept per issue (the last ones)


def leftover_files(ctx, state: dict, issue_text: str, tree: str, stack: "stacks.Stack | None") -> list[str]:
    """The files the attempt that `tree` is the judged tree of adds to HEAD that nothing refers to (`leftovers.find`); [] when the check is off or fails
    (it is a courtesy: no failure of it costs an attempt)."""
    if not ctx.cfg.get("leftover_check", True):
        return []
    try:
        return leftovers.find(ctx.ws, gitops.head_tree(ctx.ws), tree, issue_text, stack.test_paths if stack and stack.test_paths else None,
                              stack.neutral_paths if stack and stack.neutral_paths else None,
                              known=[p for v in (state.get("leftovers") or {}).values() if isinstance(v, list) for p in v if isinstance(p, str)],
                              root_source=bool(stack and stack.mutation))   # a stack with a mutation check says where its source lives, and the root is none of it
    except (RuntimeError, OSError, re.error, NodeError) as e:
        from .sandbox import EnvironmentFailed
        if isinstance(e, EnvironmentFailed):
            raise
        return []


def leftover_session_fits(ctx, state: dict, others: int) -> bool:
    """Whether the extra session that is told about leftovers can be afforded as `hint_failing`'s extra attempt is: a run left for it and for each of the `others`
    issues still open, and budget left for it and for them at twice the average cost of an implement session so far. Not then: the files are listed, nothing is asked."""
    runs = state.get("implement_runs", 0)
    session = float(state.get("cost_by_node", {}).get("implement", 0) or 0) / max(runs, 1)
    need = max((2 * (others + 1) + 4) * session, (2 if others == 0 else 3) * 0.10)
    return runs + 1 + others <= ctx.cfg["max_implement_runs"] and ctx.cfg["total_budget_usd"] - state.get("cost_usd", 0.0) >= need   # and four sessions of what follows (review, ship)


def leftover_list(ctx, state: dict) -> list[str]:
    """The files implement attempts added and committed that nothing refers to, as HEAD has them now."""
    rows = state.get("leftovers")
    if not ctx.cfg.get("leftover_check", True) or not isinstance(rows, dict):
        return []
    try:
        return leftovers.still(ctx.ws, gitops.head(ctx.ws), [p for v in rows.values() if isinstance(v, list) for p in v if isinstance(p, str)])
    except (RuntimeError, OSError, NodeError) as e:
        from .sandbox import EnvironmentFailed
        if isinstance(e, EnvironmentFailed):
            raise
        return []
