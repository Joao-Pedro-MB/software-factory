"""The run's report: the lines of the ship write-up and the outcome counts they read.
Functions that only turn `state` into lines of text; the outcome rules stay in nodes."""
from __future__ import annotations

import math
import re
from pathlib import Path
from . import egress as egress_mod, gate as gate_mod, inflight
from .claims import MAX_CONFLICT_EVIDENCE, MAX_CONFLICT_REASON, MAX_REFILES, awaiting_kept, awaiting_rejudgement, corrected_findings, lineage_full, lineage_of, one_block, withdrawn_issues
from .issuefiles import MAX_SHOWN_IDS, table_cell
from .retries import RED_UNAPPLIED
from .sessionrecords import line


def withdrawn_lines(state: dict) -> list[str]:
    """The report's section on the findings the review took back: every one, with its reason and the line of docs/PRD.md it cited, so the owner sees
    what no longer counts. The text is the review's: bounded to a line, in a list."""
    raw = state.get("withdrawn")
    if not isinstance(raw, dict) or not raw:
        return []
    out = ["## Findings withdrawn", "",
           "A review confirmed that each of these issues, made from a finding of an earlier round, asked for something docs/PRD.md does not say (the review's "
           "judgement, with a line of the PRD cited), or, for an issue whose hidden check was corrected, that it no longer stands (see the section on corrected hidden "
           "checks), or the arbiter found the hidden check an orchestrator's own issue was made for wrong and rewrote it. The issue files stay as they are; they count in no blocked issue. The hidden checks, the later "
           "review rounds and the ship gate are untouched, and a defect that is real still fails them.", ""]
    for name, w in list(raw.items())[:MAX_SHOWN_IDS]:
        if isinstance(name, str) and isinstance(w, dict):
            out.append(f"- issues/{table_cell(name)} (round {table_cell(w.get('round', '?'))}): {one_block(w.get('reason'), MAX_CONFLICT_REASON) or '(no reason given)'}; "
                       f"cited: {one_block(w.get('evidence'), MAX_CONFLICT_EVIDENCE) or '(none)'}")
    return out + [""]


def lineage_lines(state: dict, statuses: list[tuple[str, str]]) -> list[str]:
    """The report's section on the issues that were filed again as often as they may be (`MAX_REFILES`) and are not done: the lineage, oldest first."""
    stuck = [(n, lineage_of(state, n)) for n, st in statuses if st != "done" and n not in withdrawn_issues(state) and lineage_full(state, n)]
    if not stuck:
        return []
    out = ["## Issues filed again too often", "",
           f"An issue and its replacements are filed again at most {MAX_REFILES} times in all, by any road. These are the last of their lineage; they stay as they are."
           , ""]
    for n, chain in stuck[:MAX_SHOWN_IDS]:
        out.append(f"- issues/{table_cell(n)}: " + " -> ".join(f"issues/{table_cell(x)}" for x in [*reversed(chain), n]))
    return out + [""]


def issue_number(name: str) -> int:
    """The number an issue file name starts with (`003-x.md` is 3); an issue is a successor of another when its number is higher."""
    m = re.match(r"\d+", name)
    return int(m.group()) if m else -1


def delivered_issues(state: dict, statuses: list[tuple[Path, str]]) -> dict[str, list[str]]:
    """The blocked issues whose work the issues after them delivered, each with the issues that delivered it: {blocked issue: [issue, ...]}.
    These are not counted as blocked (nor as blocked by a conflict or by a dependency): the successors are what stand for them.

    The rule, exactly:
    - the issue is `blocked` in `statuses` (HEAD's statuses) and has a claim: `state["claims"][issue]`, the criteria the orchestrator recorded
      from its `covers` (only ids the PRD has, at most MAX_COVERS). What a session says of its own work is never read. An issue with no
      claim, or an empty one, is not delivered by anything: it is counted as it always was;
    - every criterion of that claim is claimed (`state["claims"]`) by a successor, an issue with a higher number than its own that was filed
      after the block, not planned beside it (`state["planned_issues"]`: the files the `issues` session wrote, recorded by the orchestrator when
      the node committed them; the only issues after that are the orchestrator's own, made from a review finding, filed again, or by an
      amendment, and sessions cannot add an issue file: `restore_issues` puts `issues/` back as HEAD has it after every session. What a planned
      sibling's `covers` says is a plan, not a delivery, and its frontmatter is never read for this), whose status is `done`. A state that
      does not have the record (a run from before it, or a damaged one) delivers nothing, so such a run counts as it always did. No other status counts (a blocked, open or deferred successor has delivered nothing). One successor that claims only
      some of the criteria does not make it so: the criteria must all be covered, by one done successor or by several together;
    - the issues named are, for each criterion in the claim's order, the lowest-numbered done successor that claims it, each once, in order.
      An issue filed again (`state["refiled"]`) is delivered by its replacement as by any other done successor: it carries the old claim.

    Only issue counts change. A hidden check that fails, a criterion no issue claimed, and the review's round cap are other reasons and are not
    read here, so a delivered issue never hides a failing check. A state or a claim that is damaged gives no delivery."""
    claims = state.get("claims")
    if not isinstance(claims, dict):
        return {}
    ids = lambda name: [c for c in claims.get(name) or [] if isinstance(c, str)] if isinstance(claims.get(name), list) else []
    planned = state.get("planned_issues")
    if not isinstance(planned, list):
        return {}
    planned = {x for x in planned if isinstance(x, str)}
    done = sorted((p.name for p, st in statuses if st == "done" and p.name not in planned), key=lambda n: (issue_number(n), n))
    out: dict[str, list[str]] = {}
    waiting = awaiting_rejudgement(state)   # a finding whose check was corrected counts until a review judges it: no later issue takes it out of the count
    for p, st in statuses:
        wanted = ids(p.name) if st == "blocked" and p.name not in waiting else []
        if not wanted:
            continue
        by: list[str] = []
        for crit in wanted:
            first = next((n for n in done if issue_number(n) > issue_number(p.name) and crit in ids(n)), None)
            if first is None:
                break
            if first not in by:
                by.append(first)
        else:
            out[p.name] = sorted(by, key=lambda n: (issue_number(n), n))
    return out


def live_refiled(state: dict, present: set[str] | None) -> dict[str, str]:
    """`state["refiled"]` as far as it can be trusted: the entries whose replacement is an issue file at HEAD (`present`, the names of the issue files
    there; None when the caller does not know, and then every entry). An entry whose replacement is not there takes no issue out of any count."""
    raw = state.get("refiled")
    if not isinstance(raw, dict):
        return {}
    return {o: n for o, n in raw.items() if present is None or n in present}


def closed_by_checks(state: dict, ho: dict, results: list | None) -> set[str]:
    """The fix issues the orchestrator made only for failing hidden checks (`state["hidden_only"]`: single or grouped, never a finding a session wrote)
    whose every check passes on the tree that ships (`results` is the run of the store: none, none shown to pass; `ho["failing"]` is what failed in it).
    They are no work left, as a withdrawn issue is: the check is what the issue was for."""
    only = state.get("hidden_only")
    if results is None or not isinstance(only, dict):
        return set()
    failing = {x.get("id") for x in ho.get("failing") or [] if isinstance(x, dict)}
    return {n for n, ids in only.items() if isinstance(n, str) and isinstance(ids, list) and ids and all(isinstance(i, str) and i not in failing for i in ids)}


def void_lines(state: dict) -> list[str]:
    """The report's list of "not closed" findings that were not filed because the check they rested on was corrected the same round."""
    rows = [x for x in state.get("void_followups") or [] if isinstance(x, dict)] if isinstance(state.get("void_followups"), list) else []
    if not rows:
        return []
    return ["## Findings void because their hidden check was corrected", "",
            "Each was a review's \"not closed\" for an issue made only for hidden checks; in the same round the arbiter found the check wrong and rewrote it, "
            "and it passes. No issue was filed and no session was spent on it.", "",
            *(f"- round {x.get('round')}: issues/{table_cell(str(x.get('issue')))}: {', '.join(table_cell(str(i)) for i in (x.get('checks') or [])[:10])}" for x in rows[:20]), ""]


def corrected_lines(state: dict) -> list[str]:
    """The report's list of the issues of the review's own findings whose hidden check the arbiter corrected (`corrected_findings`): what a later review round
    said of each, or that none judged it (it counts)."""
    rows = corrected_findings(state)
    if not rows:
        return []
    out = ["## Findings whose hidden check was corrected", "",
           "Each of these issues was made from a finding the review wrote, which named a failing hidden check and described a defect of its own. The arbiter found "
           "the check wrong and rewrote it, which does not by itself take the finding back: it counts as a blocked issue until a later review round judges that it "
           "no longer stands.", ""]
    for n, e in list(rows.items())[:MAX_SHOWN_IDS]:
        checks = ", ".join(table_cell(c) for c in e["checks"][:10]) or "(unrecorded)"
        j = e.get("judged") if isinstance(e.get("judged"), dict) else None
        said = ("a review judged it no longer stands, and it is taken back (see the findings withdrawn)" if j and j.get("result") == "withdrawn" else
                "a review judged that it still stands: it counts" if j else
                ("a round was held to judge it and the review gave no answer: it counts" if e.get("held_round") else
                 "the finding was never re-judged after its check was corrected: it counts"))
        out.append(f"- issues/{table_cell(n)}: {checks} corrected in round {table_cell(e['round'])}; {said} (round {table_cell(j.get('round', '?'))})" if j
                   else f"- issues/{table_cell(n)}: {checks} corrected in round {table_cell(e['round'])}; {said}"
                   + ("; its \"not closed\" answer of that round was given before the correction and was not filed" if e.get("dropped") else ""))
    return out + [""]


def kept_lines(state: dict) -> list[str]:
    """The report's list of the issues closed on a kept test alone that no review round answered (`awaiting_kept`): they count."""
    names = awaiting_kept(state)
    if not names:
        return []
    return ["## Closed on a test alone, never judged", "",
            "Each of these issues was made from a review's finding that only asked for a test; an attempt added it, it passes, and the issue was closed on it with no change of "
            "code. The review was asked whether the finding still stands and gave no answer with evidence: it counts.", "",
            *(f"- issues/{table_cell(n)}" for n in names[:MAX_SHOWN_IDS]), ""]


def closed_lines(state: dict, ho: dict, results: list | None, statuses) -> list[str]:
    """The report's list of blocked fix issues that are not counted because their hidden checks pass (`closed_by_checks`)."""
    closed = closed_by_checks(state, ho, results)
    names = [p.name for p, st in statuses if st == "blocked" and p.name in closed]
    if not names:
        return []
    return ["## Issues closed by its hidden check passing", "",
            "Each of these fix issues was filed only for failing hidden checks and gave up, and every one of those checks passes on the tree that ships: "
            "it counts as no blocked issue. A check that fails still gives its own reason.", "",
            *(f"- issues/{table_cell(n)}: {', '.join(table_cell(i) for i in state['hidden_only'][n][:10])}" for n in names[:MAX_SHOWN_IDS]), ""]


def taken_out_of_the_count(state: dict, ho: dict, results: list | None) -> set[str]:
    """The blocked issues that are no work left, whatever else is said of them: a finding the review took back (`withdrawn_issues`) and a fix issue whose hidden
    checks all pass on the run of the store `results` is of (`closed_by_checks`). One definition for the outcome (`partial_reasons`) and for the issues a
    review that finds nothing files again (`blocked_stragglers`), so that the two cannot count differently."""
    return withdrawn_issues(state) | closed_by_checks(state, ho, results)


def unfinished_issues(statuses) -> list[list[str]]:
    return [[p.name for p, st in statuses if st == kind] for kind in ("blocked", "open", "deferred")]


def mutation_lines(state: dict) -> list[str]:
    """What the mutation check found in the code that was shipped: how many of the counted changes were noticed and, for a green verdict, the
    changes no test noticed. The state's values are data from a file: anything else is ignored."""
    last = state.get("mutation_last")
    if not isinstance(last, dict):
        return []
    nums = [last.get(k) for k in ("counted", "noticed", "invalid")]
    if not all(isinstance(n, int) and not isinstance(n, bool) for n in nums):
        return []
    counted, noticed, invalid = nums
    out = [f"- Mutation check: {noticed} of {counted} changes noticed" + (f", {invalid} dropped (did not compile)" if invalid else "")
           + (f", of {last['sites']} places in the pure layers" if isinstance(last.get("sites"), int) and not isinstance(last.get("sites"), bool) else "")
           + (f"; judged on {counted} of {last['cap']} that may be counted, the time budget ended the drawing" if last.get("budget_hit") is True and isinstance(last.get("cap"), int) else "")
           + ("; nothing was counted, the check judged nothing" if counted == 0 else "")]
    survivors = last.get("survivors") if isinstance(last.get("survivors"), list) else []
    out += [f"  - survived: {line(s)}" for s in survivors[:gate_mod.MAX_SURVIVORS_SHOWN] if isinstance(s, str)]
    if len(survivors) > gate_mod.MAX_SURVIVORS_SHOWN:
        out.append(f"  - ... and {len(survivors) - gate_mod.MAX_SURVIVORS_SHOWN} more")
    return out


def red_check_lines(state: dict) -> list[str]:
    """The "Test-first checks" block of the report: how many attempts got each outcome of the red check (one line per outcome
    that happened, in the order of `gate_mod.RED_OUTCOMES`) and the issues that ever failed it (`not_red` or `no_tests`, with
    how many times). Nothing when no attempt was checked. The state's values are data from a file: anything else is ignored."""
    checks = state.get("red_checks") if isinstance(state.get("red_checks"), dict) else {}
    seen = {n: [o for o in outcomes if o in gate_mod.RED_OUTCOMES] for n, outcomes in checks.items() if isinstance(outcomes, list)}
    if isinstance(state.get("change"), dict) and state["change"].get("red_unapplied") is True and not any(seen.values()):
        return ["", f"Test-first checks: {RED_UNAPPLIED}."]
    if not any(seen.values()):
        return []
    out = ["", "Test-first checks (each green attempt's new tests must fail without its code):", ""]
    for outcome in gate_mod.RED_OUTCOMES:
        if n := sum(o.count(outcome) for o in seen.values()):
            out.append(f"- {outcome}: {n}")
    skipped = state.get("red_skipped") if isinstance(state.get("red_skipped"), dict) else {}
    out += [f"  - skipped because {line(why)}: {n}" for why, n in list(skipped.items())[:MAX_SHOWN_IDS] if isinstance(why, str) and isinstance(n, int)]
    failed = [(table_cell(n), [(o, os_.count(o)) for o in gate_mod.RED_FAILS if o in os_]) for n, os_ in seen.items()
              if any(o in gate_mod.RED_FAILS for o in os_)]
    if failed:
        out += ["", "Issues whose attempt failed the check:", ""]
        out += [f"- {n}: " + ", ".join(f"{o} {c}" for o, c in counts) for n, counts in failed[:MAX_SHOWN_IDS]]
    return out


def escalation_lines(state: dict) -> list[str]:
    """The report's escalation lines: when `[escalation]` ran attempts on another model, how many attempts and on which issues (and which attempt on which
    model); and when it was held back for an issue whose only ground is hidden checks the arbiter judged wrong, how many attempts and on which issues."""
    def rows_of(key: str) -> list[tuple[str, list]]:
        seen = state.get(key)
        rows = [(line(i), sorted((a, line(m)) for a, m in v.items() if isinstance(a, str) and isinstance(m, str)))
                for i, v in seen.items() if isinstance(i, str) and isinstance(v, dict)] if isinstance(seen, dict) else []
        return [(i, v) for i, v in rows if v]
    out: list[str] = []
    rows = rows_of("escalated_attempts")
    if rows:
        n = sum(len(v) for _, v in rows)
        shown = "; ".join(f"{i} (" + ", ".join(f"attempt {a} on {m}" for a, m in v) + ")" for i, v in rows[:MAX_SHOWN_IDS])
        out += ["", f"Escalated attempts: {n} on {len(rows)} issue{'s' if len(rows) != 1 else ''}: {shown}" + (f"; {len(rows) - MAX_SHOWN_IDS} more issues" if len(rows) > MAX_SHOWN_IDS else "")]
    held = rows_of("escalation_held")
    if held:
        n = sum(len(v) for _, v in held)
        shown = "; ".join(f"{i} (attempt " + ", ".join(a for a, _ in v) + ")" for i, v in held[:MAX_SHOWN_IDS])
        out += ["", f"Escalation held back: {n} attempt{'s' if n != 1 else ''} on {len(held)} issue{'s' if len(held) != 1 else ''} whose only ground is a hidden check the arbiter judged wrong, kept on the model of the first attempt: {shown}"
                + (f"; {len(held) - MAX_SHOWN_IDS} more issues" if len(held) > MAX_SHOWN_IDS else "")]
    if budget_held := rows_of("escalation_held_budget"):
        n = sum(len(v) for _, v in budget_held)
        shown = "; ".join(f"{i} (attempt " + ", ".join(a for a, _ in v) + ")" for i, v in budget_held[:MAX_SHOWN_IDS])
        out += ["", f"Escalation held back for the budget: {n} attempt{'s' if n != 1 else ''} on {len(budget_held)} issue{'s' if len(budget_held) != 1 else ''} the budget left could not "
                f"pay on the next model, run on the model of the first attempt: {shown}" + (f"; {len(budget_held) - MAX_SHOWN_IDS} more issues" if len(budget_held) > MAX_SHOWN_IDS else "")]
    asks = [r for r in (state.get("escalated_reasks") if isinstance(state.get("escalated_reasks"), list) else []) if isinstance(r, dict)]
    if asks:
        n = sum(r["count"] for r in asks if isinstance(r.get("count"), int) and not isinstance(r.get("count"), bool))
        shown = "; ".join(f"{', '.join(line(i) for i in (r.get('ids') if isinstance(r.get('ids'), list) else []) if isinstance(i, str)) or 'no ids'} (on {line(r.get('model'))}, asked after a refusal "
                          f"{'before a run' if r.get('kind') == 'refused' else 'after a run'})" for r in asks[:MAX_SHOWN_IDS])
        out += ["", f"Escalated arbiter second asks: {len(asks)} ask{'s' if len(asks) != 1 else ''} about {n} refused correction{'s' if n != 1 else ''}, run on the next model up: {shown}"
                + (f"; {len(asks) - MAX_SHOWN_IDS} more asks" if len(asks) > MAX_SHOWN_IDS else "")]
    return out


def run_metrics_lines(state: dict) -> list[str]:
    """The report's Run metrics section from the session records and the time split; nothing when there are none
    (a state from before they were kept). Names and numbers come from the state, bounded where they were recorded."""
    raw_sessions = state.get("sessions")
    sessions = [r for r in (raw_sessions if isinstance(raw_sessions, list) else []) if isinstance(r, dict)]
    if not sessions:
        return []

    def num(rec: dict, key: str) -> float:
        v = rec.get(key)
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else 0
    out = ["## Run metrics", "",
           f"Sessions: {len(sessions)} · {sum(not r.get('ok') for r in sessions)} failed · "
           f"{sum(bool(r.get('transient')) for r in sessions)} transient · "
           f"{sum(int(num(r, 'denials')) for r in sessions)} denied calls"
           + (f" · {state['sessions_dropped']} more not recorded" if state.get("sessions_dropped") else ""), ""]
    by_node: dict[str, list[dict]] = {}
    for r in sessions:
        by_node.setdefault(line(r.get("node", "")), []).append(r)
    for n, recs in by_node.items():
        tokens = {k: int(sum(num(r, k) for r in recs)) for k in ("tokens_in", "tokens_out", "cache_read", "cache_write")}
        out.append(f"- {n}: {len(recs)} sessions · ${sum(num(r, 'cost_usd') for r in recs):.2f} · "
                   f"{int(sum(num(r, 'turns') for r in recs))} turns · {sum(num(r, 'seconds') for r in recs):.0f}s · "
                   f"tokens in {tokens['tokens_in']}, out {tokens['tokens_out']}, "
                   f"cache read {tokens['cache_read']}, cache write {tokens['cache_write']}")
    models = sorted({line(m) for r in sessions for m in (r.get("models") if isinstance(r.get("models"), list) else []) if isinstance(m, str)})
    if models:
        out += ["", f"Models used: {', '.join(models)}"]
    out += escalation_lines(state) + egress_mod.report_lines(state)
    out += inflight.report_lines(state)
    split = state.get("node_seconds")
    if isinstance(split, dict) and split:
        out += ["", "Seconds by node (sessions / gates / holdout runs):"]
        for n, per in split.items():
            if isinstance(per, dict):
                out.append(f"- {line(n)}: " + " / ".join(f"{num(per, k):.0f}" for k in ("session", "gate", "holdout")))
    return out + [""]
