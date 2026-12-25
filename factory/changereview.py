"""The write-up of a delivered change, for the person who has to decide whether to merge it (`.factory/CHANGE-REVIEW.md` of the run's workspace).

Written by the orchestrator at the end of a change run (`change.ship`), from what the run already knows: the state, the work branch's commits, the
review documents and git. No session writes it. It is a factory path (`.factory/**`): it is committed on the work branch beside the run's report, and
it is never part of the delivered branch, so the owner's repository gets nothing it did not ask for. `factory status` and the lines a change ends with
say where it is.

Nothing of the hidden store is in it: hidden checks are listed by id and title with pass or fail only (what `docs/FACTORY-REPORT.md` shows already),
never a command, a fixture or an expectation. Every text that a session wrote is cut to one bounded line.
"""
from __future__ import annotations

import re
import shlex
from pathlib import Path

from . import gitops, nodes
from .sessionrecords import assumed_note


def _change():
    """`factory.change`, imported when it is used: it imports this module for `WHERE` at its own import, so a top-level import here would be a cycle."""
    from . import change
    return change


def _revise():
    """`factory.revise`, imported when it is used, for the same reason."""
    from . import revise
    return revise


WHERE = ".factory/CHANGE-REVIEW.md"
MAX_FILES = 12        # files named in one line
MAX_ROWS = 60         # rows of a table
MAX_FINDINGS = 20     # findings listed for one review round
_NUMSTAT = re.compile(r"(\d+|-)\t(\d+|-)\t(.*)")


def _cell(value: object) -> str:
    """Text for one cell of a Markdown table: one line, with `|` and a backslash escaped and a control character a space; the words stay as they are."""
    text = "".join(" " if ord(c) < 32 or ord(c) == 127 else c for c in str(value))
    return " ".join(text.split()).replace("\\", "\\\\").replace("|", "\\|")[:160]


def _git(ws: Path, *args: str) -> str:
    try:
        return str(gitops.git(ws, *args, check=False, strip=False))
    except Exception:   # the write-up is for reading: a git that fails leaves a line unsaid, never a run failed
        return ""


def _numstat(text: str) -> list[tuple[int, int, str]]:
    """(added, deleted, path) of a `git diff --numstat -z --no-renames` or `git show --numstat -z` output; a binary file counts as 0 and 0."""
    out = []
    for rec in text.split("\0"):
        m = _NUMSTAT.fullmatch(rec.strip("\n"))
        if m:
            a, d, p = m.groups()
            out.append((int(a) if a.isdigit() else 0, int(d) if d.isdigit() else 0, p))
    return out


def _files(rows: list[tuple[int, int, str]]) -> str:
    names = [f"`{nodes.one_line(p, 100)}`" for _, _, p in rows[:MAX_FILES]]
    return ", ".join(names) + (f" and {len(rows) - MAX_FILES} more" if len(rows) > MAX_FILES else "")


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def what_changed(state: dict, ws: Path) -> list[str]:
    """The files of the delivered tree against the project as it was, with insertions and deletions, then the same by issue (the work branch's commits
    since the intake, without the factory's own files)."""
    ch = state["change"]
    out = ["## What changed", ""]
    result = ch.get("result_commit")
    if isinstance(result, str) and isinstance(ch.get("target_tree"), str):
        rows = _numstat(_git(ws, "diff", "--numstat", "-z", "--no-renames", ch["target_tree"], result))
        out += [f"The change against the project as it was (`{str(ch['target_rev'])[:12]}`): {_plural(len(rows), 'file')}, "
                f"{sum(r[0] for r in rows)} insertions(+), {sum(r[1] for r in rows)} deletions(-).", ""]
        out += [f"- `{nodes.one_line(p, 100)}`: +{a} -{d}" for a, d, p in rows[:MAX_ROWS]]
        if len(rows) > MAX_ROWS:
            out.append(f"- and {len(rows) - MAX_ROWS} more files")
        if not rows:
            out.append("- the clean branch is the project as it was")
    else:
        out.append("There is no clean branch: the change makes no difference outside the factory's own files, or what it made did not pass (see below).")
    out.append("")
    log = _git(ws, "log", "--reverse", "--no-merges", "--format=%H%x1f%s%x1f%b%x1e", f"{ch['intake_commit']}..HEAD") if ch.get("intake_commit") else ""
    rows = []
    for rec in log.split("\x1e"):
        parts = rec.strip("\n").split("\x1f")
        if len(parts) < 2 or "(factory)" in parts[1].split(":")[0]:
            continue
        sha, subject, body = parts[0].strip(), parts[1], (parts[2] if len(parts) > 2 else "")
        mine = [r for r in _numstat(_git(ws, "show", "--no-renames", "--numstat", "-z", "--format=", sha)) if not _change().is_factory_path(r[2])]
        rows.append((subject, nodes.one_line(body, 300), mine))
    if rows:
        out += ["By issue (a work-branch commit each, in the order they were made):", ""]
        for subject, summary, mine in rows[:MAX_ROWS]:
            out.append(f"- {nodes.one_line(subject, 120)}" + (f": {summary}" if summary else "")
                       + f" (+{sum(r[0] for r in mine)} -{sum(r[1] for r in mine)}" + (f" in {_files(mine)}" if mine else "") + ")")
        out.append("")
    return out


def hidden_checks(state: dict, results: list[dict] | None) -> list[str]:
    """Each hidden check by id and title with what it said on the project as it was and on the change; never what it runs."""
    ch, ho = state["change"], state.get("holdout") or {}
    if results is None:
        return ["- Hidden checks: none ran" + ("" if ch.get("holdouts") else " (this run has none)")]
    green, unknown = set(ch.get("green_at_base") or []), set(ch.get("unknown_at_base") or [])
    regression, judged = set(ch.get("regression_ids") or []), bool(ch.get("holdouts"))

    def base(sid: str) -> str:
        if sid in regression or (judged and nodes.scenario_kind(state, sid) == "kept" and sid not in unknown):   # a `KEEP-` check was run on the project as it was, and kept only if it passed there
            return "passes (behaviour the project had)"
        if sid in regression:
            return "passes (behaviour the project had)"
        if sid in green:
            return "passes (shows nothing of the change)"
        if sid in unknown:
            return "not judged"
        return "fails (as it should)" if judged else "not run"
    out = [f"- Hidden checks: {ho.get('passed', sum(bool(r['ok']) for r in results))}/{len(results)} pass on the change", "",
           "| Check | Title | On the project as it was | On the change |", "|---|---|---|---|"]
    for r in results[:MAX_ROWS]:
        out.append(f"| {_cell(r['id'])} | {_cell(nodes.one_line(r['title'], 120))} | {base(str(r['id']))} | {'PASS' if r['ok'] else 'FAIL'} |")
    if len(results) > MAX_ROWS:
        out.append(f"| ... | {len(results) - MAX_ROWS} more | | |")
    return out


def verified(ctx, state: dict, g, results: list[dict] | None, test_cmd: str) -> list[str]:
    ch = state["change"]
    out = ["## How it was verified", "",
           f"- The project's own tests: {ch.get('base_tests', 'n/a')} at the base, {g.count} on the work branch's last commit"
           + (" (the base was red)" if ch.get("base_red") else ""),
           f"- Test command: `{nodes.one_line(test_cmd, 300)}`"]
    if g.stages:
        out.append("- Gates that ran on the final tree: " + ", ".join(f"{nodes.one_line(s.name, 40)} {'ok' if s.ok else 'RED'}" for s in g.stages[:12]))
    else:
        out.append("- Gate on the final tree: the project's test command" + (" (green)" if g.ok else " (RED)"))
    if g.mutation is not None and g.mutation.score is not None:
        out.append(f"- Mutation check: {g.mutation.score:.0f}% of {g.mutation.counted} changes noticed by a test")
    out.append("- " + nodes.fidelity_oneline(ctx, state))
    out += hidden_checks(state, results)
    red = nodes.red_check_lines(state)
    if red:
        out += red
    return [*out, ""]


def review_rounds(state: dict, ws: Path, statuses: list[tuple[Path, str]]) -> list[str]:
    """What each review round found (from its document on the work branch) and what became of the issues made from the findings."""
    ended = {p.name: st for p, st in statuses}
    out = ["## What the review found", ""]
    rounds = int(state.get("review_rounds") or 0)
    if not rounds:
        return out + ["No review round ran.", ""]
    made = state.get("review_issues") if isinstance(state.get("review_issues"), dict) else {}
    withdrawn = state.get("withdrawn") if isinstance(state.get("withdrawn"), dict) else {}
    for n in range(1, min(rounds, 12) + 1):
        doc = _git(ws, "show", f"HEAD:docs/review-{n}.md")
        verdict = re.match(r"# Review round \d+: (\w+)", doc)
        found = re.findall(r"^## \[(blocker|major|minor)\] (.*)$", doc, re.M)
        out.append(f"- Round {n}: {verdict.group(1) if verdict else 'n/a'}, {_plural(len(found), 'finding')}")
        out += [f"  - [{sev}] {nodes.title_line(title, 140)}" for sev, title in found[:MAX_FINDINGS]]
        entries = made.get(str(n)) if isinstance(made.get(str(n)), list) else []
        for e in entries[:MAX_FINDINGS]:
            name = e.get("issue") if isinstance(e, dict) else None
            if isinstance(name, str) and nodes.ISSUE_NAME_RE.fullmatch(name):
                gone = withdrawn.get(name)
                end = "withdrawn by the review" if gone else ended.get(name, "no longer in the backlog")
                out.append(f"  - filed as issues/{name} ({nodes.title_line(e.get('title'), 100)}): {end}")
    out.append("")
    return out


def not_verified(state: dict, statuses: list[tuple[Path, str]], reasons: list[str]) -> list[str]:
    """What the run did not show, or left: the partial reasons, the criteria with no check, the problems the plan review left open, withdrawn findings."""
    ch, ho = state["change"], state.get("holdout") or {}
    out = ["## What is not verified, or was left", ""]
    rows: list[str] = [f"- {nodes.one_line(r, 300)}" for r in reasons]
    if ho.get("unaccounted"):
        rows.append(f"- No hidden check and not listed as uncheckable: {', '.join(nodes.one_line(i, 40) for i in ho['unaccounted'][:nodes.MAX_SHOWN_IDS])}"
                    + (" ..." if len(ho["unaccounted"]) > nodes.MAX_SHOWN_IDS else ""))
    if ho.get("uncheckable"):
        rows.append(f"- Listed as not checkable by a command: {', '.join(nodes.one_line(i, 40) for i in ho['uncheckable'][:nodes.MAX_SHOWN_IDS])}")
    if ch.get("already_true"):
        rows.append(f"- Already true before the change: {', '.join(nodes.one_line(i, 40) for i in ch['already_true'][:nodes.MAX_SHOWN_IDS])}")
    if ch.get("confirmed"):
        rows.append(f"- Shown by the review's confirmation, no hidden check: {', '.join(nodes.one_line(i, 40) for i in ch['confirmed'][:nodes.MAX_SHOWN_IDS])}")
    if ch.get("base_tests_edited"):
        rows.append(f"- Tests of the project that existed at the base were edited: {_plural(len(ch['base_tests_edited']), 'file')}; read them before you merge")
    if state.get("withdrawn"):
        rows.append(f"- Findings the review took back: {', '.join(sorted(nodes.one_line(n, 60) for n in state['withdrawn'])[:nodes.MAX_SHOWN_IDS])}")
    open_plan = nodes.open_problem_lines(state, statuses)
    out += rows or ["- Nothing is recorded as left open: no reason makes the outcome partial and no criterion is listed without a check."]
    if open_plan:
        out += ["", *open_plan]
    return [*out, ""]


def how_to(state: dict, ws: Path, ref: str) -> list[str]:
    """The exact git commands, for a local branch: look at it, merge it, throw it away. Nothing is pushed by the factory."""
    ch = state["change"]
    target, rev = shlex.quote(str(ch["target"])), str(ch["target_rev"])[:12]
    out = ["## Inspect, merge or discard", ""]
    d, refused = ch.get("delivered"), ch.get("delivery_refused")
    if isinstance(d, dict):
        short = d["ref"][len("refs/heads/"):]
        out += [f"The change is the local branch `{short}` in {target}; nothing was pushed, and your checkout is untouched.", "",
                "```", f"git -C {target} log --oneline {rev}..{short}", f"git -C {target} diff --stat {rev}...{short}", f"git -C {target} diff {rev}...{short}",
                "", "# merge it (from the branch you want it on)", f"git -C {target} merge {short}",
                "", "# or throw it away", f"git -C {target} branch -D {short}", "```"]
    elif isinstance(refused, dict):
        out += [f"The delivery was refused: {nodes.one_line(refused.get('reason'), 300)}. The branch is `{clean_name(state)}` of the run's workspace.", "",
                "```", str(refused.get("command") or ""), "```"]
    else:
        out += [f"Nothing was delivered: {nodes.one_line(ch.get('not_delivered') or 'no reason is recorded', 300)}"]
        if ch.get("clean_ok") and ch.get("not_delivered") == "--no-deliver":
            out += ["", "```", f"factory deliver {state['slug']}", "```"]
    out += ["", f"The run's own record (work branch, issues, review documents, report) is in {shlex.quote(str(ws))}; "
            "the report is `docs/FACTORY-REPORT.md` there."]
    return out


def clean_name(state: dict) -> str:
    return f"change/{state['slug']}"


def build(ctx, state: dict, *, g, results: list[dict] | None, statuses: list[tuple[Path, str]], reasons: list[str], ref: str, test_cmd: str) -> str:
    """The whole write-up. Called after the delivery has been tried, so that it says what happened to the branch."""
    ws, ch = ctx.ws, state["change"]
    partial = state.get("outcome") == "partial"
    head = [f"# Change review: {state['slug']}", ""]
    if partial:
        head += ["> **PARTIAL.** This change is not complete. Read what is not verified before you merge anything.", ""]
        head += [f"> - {nodes.one_line(r, 300)}" for r in reasons[:12]] + [""]
        found, total = nodes.unfixed_at_ship(state, results, statuses)
        if found:   # the reason is cut at 300 characters: each is listed here
            head += ["> Serious findings left unfixed:", ">", *[f"> {line}" for line in nodes.unfixed_lines(found, total)], ""]
    d = ch.get("delivered")
    head += [f"**Outcome:** {state.get('outcome')}", "",
             f"**Request:** {nodes.one_line(state.get('idea'), 600)}", "",
             *[f"- This change is {t}" for t in _change().changes_lines(state)],
             f"- Project: {nodes.one_line(str(ch['target']), 300)} at {str(ch['target_rev'])[:12]}",
             *_revise().review_lines(state),
             "- Branch: " + (f"`{d['ref'][len('refs/heads/'):]}` (delivered, local)" if isinstance(d, dict) else
                              f"`{ref[len('refs/heads/'):]}` (NOT delivered)"),
             f"- Cost: ${state.get('cost_usd', 0.0):.2f}{assumed_note(state)}", ""]
    return "\n".join([*head, *what_changed(state, ws), *verified(ctx, state, g, results, test_cmd), *review_rounds(state, ws, statuses),
                      *not_verified(state, statuses, reasons), *how_to(state, ws, ref)]) + "\n"
