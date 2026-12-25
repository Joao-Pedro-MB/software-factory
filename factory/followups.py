"""Review follow-ups and scope: finding lines, follow-up issues and the review's scope text.
Pure helpers over a review's findings and the issue files."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable
from . import evidence, gitops
from .claims import MAX_CONFLICT_EVIDENCE, MAX_REFILES, fenced, lineage_full, one_block
from .frozen import NotClosed, RepeatedClaim, hidden_ids
from .issuefiles import MAX_SHOWN_IDS


def finding_lines(f: dict, note: str = "") -> str:
    """The lines a review document adds below a finding of a build with a stack: its kind when it is a refactoring, and a note."""
    return ("\nKind: refactor\n" if f.get("kind") == "refactor" else "") + (f"\nNote: {note}\n" if note else "")


MAX_DONE_WHEN = 600          # characters of a finding's `done_when` that are kept
MAX_FOLLOWUP_TITLE = 120     # characters of an issue's title kept in the state for the next round
MAX_FOLLOWUPS_SHOWN = 20     # issues of earlier rounds the review is asked about at once (the latest ones)
MAX_ANSWERED = 200           # names of answered issues the state keeps
ISSUE_NAME_RE = re.compile(r"\d{3,6}-[a-z0-9-]{1,60}\.md")


def finding_criteria(refactor: bool, done_when: str) -> str:
    """The acceptance criteria of an issue made from a review finding: the finding's own `done_when` (one line, when it gave one),
    then the generic criteria, which stay."""
    own = f"- Done when: {done_when}\n" if done_when else ""
    if refactor:
        return own + ("- The problem described above is gone.\n- Behaviour is unchanged.\n"
                      "- The full gate is green with the existing tests, none removed or weakened.\n")
    return own + "- The problem above is fixed and covered by a test that would have caught it.\n"


def not_closed_title(title: str) -> str:
    """"Not closed: <title>", with one prefix at most: a title that has it already (an issue made from an answer) is not given another."""
    return "Not closed: " + re.sub(r"^(?:Not closed:\s*)+", "", " ".join(str(title).split()), flags=re.I)


def followups_text(shown: list[dict], statuses: dict[str, str]) -> str:
    """The `$followups` of the review prompt: one line per issue (file name, status, title, what it was to deliver), as fenced data."""
    if not shown:
        return "(none)"
    return fenced("\n".join(f"- {r['issue']} ({one_block(statuses.get(r['issue']), 12)}): {r['title']} | done when: {r['done_when'] or '(none given)'}"
                            + (f" | HIDDEN CHECK CORRECTED: {', '.join(one_block(c, 40) for c in r['corrected'][:MAX_SHOWN_IDS])} was found wrong by the arbiter, "
                               "rewritten, and passes now" if r.get("corrected") else "")
                            + (" | CLOSED ON A TEST ALONE: a test was added and no code changed; say whether the finding still stands" if r.get("kept") else "")
                            for r in shown))


def read_followups(out: dict, shown: set[str]) -> dict[str, tuple[bool | None, str]]:
    """{issue: (closed, evidence)} from the review's `followups`: only an entry that is an object naming an issue that was shown counts, and the
    first one for a name; `closed` is None unless it is a real boolean; the evidence is one bounded line."""
    got: dict[str, tuple[bool | None, str]] = {}
    raw = out.get("followups")
    for v in raw if isinstance(raw, list) else []:
        name = v.get("issue") if isinstance(v, dict) else None
        if isinstance(name, str) and name in shown and name not in got:
            got[name] = (v["closed"] if isinstance(v.get("closed"), bool) else None, one_block(v.get("evidence"), MAX_CONFLICT_EVIDENCE))
    return got


def review_followups(ctx, state: dict, out: dict, shown: list[dict], stuck: list[dict] | None = None,
                     fixed: list[str] | None = None) -> tuple[set[str], list[str], dict[str, dict]]:
    """What the review said about the issues it was shown (`shown`, `tracked_issues`): (the names that are answered, the lines for the review
    document, the judgements of the issues shown with `corrected`), and, in place, a `major` finding appended to `out["findings"]` for each one that is not
    closed, with evidence, unless a serious finding of the round names it in `reopens`. One without an answer, or not closed without evidence, is noted and
    nothing is made of it. An issue shown with `corrected` (a finding of a review whose hidden check the arbiter found wrong and rewrote) is judged by the
    answer: `closed` with evidence means it no longer stands (`{"result": "withdrawn", "evidence": ...}`: the caller takes it out of every count), `not closed`
    with evidence, or reported again by a finding of the round, means it stands (`{"result": "stands"}`: it keeps counting, and is not asked about again).
    `stuck` gets ({severity, title}) each "not closed" one that is filed no more (`lineage_full`), unless it stands for hidden checks: a finding left unfixed.
    `fixed` gets the title of each one answered closed with evidence."""
    names = {r["issue"] for r in shown}
    for f in out["findings"]:   # a name that was not shown is not an issue anybody can reopen
        if not isinstance(f.get("reopens"), str) or f["reopens"] not in names:
            f.pop("reopens", None)
    covered = {f["reopens"] for f in out["findings"] if f["severity"] in ("blocker", "major") and "reopens" in f}
    answers = read_followups(out, names)
    answered: set[str] = set()
    lines: list[str] = []
    judged: dict[str, dict] = {}
    claimed = {n for n, c in state.get("conflicts", {}).items() if isinstance(c, dict) and not c.get("refiled")} if isinstance(state.get("conflicts"), dict) else set()
    for r in shown:
        name = r["issue"]
        closed, proof = answers.get(name, (None, ""))
        if name in claimed and name not in covered:   # blocked with a claimed spec conflict: the conflict road decides what happens to it, not this one
            lines.append(f"- {name}: has a claimed spec conflict; the conflict decides, nothing was filed")
        elif name in covered:
            answered.add(name)
            lines.append(f"- {name}: not closed, reported again by a finding of this round")
            if r.get("corrected"):
                judged[name] = {"result": "stands"}
        elif r.get("corrected") and closed is True and proof:   # judged after its check was corrected: it no longer stands, with the review's evidence
            answered.add(name)
            judged[name] = {"result": "withdrawn", "evidence": proof}
            lines.append(f"- {name}: no longer stands, its hidden check having been corrected; taken back, it counts in no blocked issue")
        elif r.get("corrected") and closed is True:
            lines.append(f"- {name}: closed, but no evidence was given; it still counts, and is asked about again")
        elif r.get("kept") and closed is True and not proof:   # closed on a test alone, no code changed: the review's word counts only with evidence
            lines.append(f"- {name}: closed, but no evidence was given; it still counts, and is asked about again")
        elif closed is True:
            answered.add(name)
            lines.append(f"- {name}: closed")
            if fixed is not None and proof:
                fixed.extend((r["title"], not_closed_title(r["title"] or Path(name).stem)))   # a finding kept as "Not closed" goes with it
        elif closed is False and proof and lineage_full(state, name):
            lines.append(f"- {name}: not closed, but it was filed again {MAX_REFILES} times already; nothing was filed")
            if stuck is not None and not hidden_ids(state, name):
                stuck.append({"severity": r.get("severity", "major"), "title": not_closed_title(r["title"] or Path(name).stem)})
            if r.get("corrected"):
                judged[name] = {"result": "stands"}
        elif closed is False and proof:
            answered.add(name)
            if r.get("corrected"):
                judged[name] = {"result": "stands"}
            lines.append(f"- {name}: not closed, filed again")
            out["findings"].append(NotClosed({
                "severity": r.get("severity", "major"), "title": not_closed_title(r['title'] or Path(name).stem),
                "detail": f"issues/{name} was made from an earlier review finding and the review finds that it is not closed. "
                          f"It was to be done when: {r['done_when'] or '(no criterion was given)'}. Finish what it asked for.",
                "evidence": proof, "done_when": r["done_when"], "reopens": name}))
        else:
            why = "not closed, but no evidence was given" if closed is False else "no answer"
            lines.append(f"- {name}: {why}; nothing was filed, and it is asked about again")
            ctx.log(f"  review gave {why} for the earlier issue {name}")
    return answered, lines, judged


MAX_SCOPE_TITLE = 200       # characters of a title kept for the owner (the review document, the state, the report)
MAX_SCOPE_KEPT = 20         # findings of one round kept for the owner
SCOPE_NOTE = " (downgraded: outside this round's scope)"


def review_paper(path: str) -> bool:
    """A file the factory itself writes between rounds (the issues and the review documents): a change there is no change of the build."""
    return path.startswith("issues/") or re.fullmatch(r"docs/review-\d+\.md", path) is not None


def review_scope(ctx, state: dict, head: str) -> tuple[str, set[str]] | None:
    """What a later review round is held to: (the commit the last round that sent work back reviewed, the files changed since it, `head` being
    the commit this round reviews), or None when the round is a full one: it is the first, or the state has no usable record of that commit (a
    state from before, a damaged file, a commit that `head` does not have in its history, a build whose only round ended the review). Only a round
    that routes to `implement` records its commit: one that ends the review (at its cap, or with nothing serious) leaves the record as it was, so an
    operator's extra round after the cap reads what the cap round read, never an empty range. A round that failed before it counted records nothing,
    so its repeat reads the same range. Decided from git alone: nothing the session says changed counts. An empty set is a range with no change."""
    if state.get("review_rounds", 0) < 1 and not state.get("change"):   # a change run reviews the change, not the project, from its first round
        return None
    changed = gitops.paths_since(ctx.ws, state.get("review_commit"), head)
    return None if changed is None else (state["review_commit"], {p for p in changed if not review_paper(p)})


def scope_text(rnd: int, since: str, paths: set[str]) -> str:
    """The `$scope` of the review prompt in a later round: the range to read, what to answer, what a serious finding must be about. The three
    subagents search the whole build unless they are told otherwise, so the text says what range they get."""
    return (f"\n\n**This is round {rnd}, a later round.** Earlier rounds judged the whole build, and what they found was sent back to be fixed. "
            f"Read what changed since the last round reviewed it, not the range above: `git diff {since}..HEAD` and `git log --oneline {since}..HEAD` "
            "(leave out `issues/` and `docs/review-*.md`, which the orchestrator wrote)."
            + (" In the code, nothing changed since then; the earlier issues below are what is left to check." if not paths else "") + "\n\n"
            "1. For each earlier issue listed below, answer in `followups`: `closed`, and `evidence`.\n"
            "2. Review the changed code. Give each of the three subagents that range and tell it to look only at what the range touches: they search "
            "the whole build otherwise. The checks below apply to that range.\n\n"
            "A `blocker` or `major` finding must be about the changed code, or about an earlier issue (put its file name in `reopens`), or about a failing hidden check. "
            "Anything else you notice elsewhere in the build goes in as `minor`: it is kept for the owner and files no issue. "
            "A `blocker` anywhere in the build is reported with the `path:line` that shows it. "
            "The orchestrator checks this itself: unless a finding reopens an earlier issue or names a failing hidden check, its `evidence` must cite a `path:line` "
            "of a file changed in that range, also when the evidence is a command and its output.")


def hold_to_scope(ctx, tree: str, findings: list[dict], scope: tuple[str, set[str]] | None, shown: set[str], roots: Iterable[str], failing: set[str],
                  blockers_anywhere: bool = True) -> list[tuple[str, str]]:
    """In a later round (`scope`, `review_scope`), a finding the session wrote counts only when it reopens an earlier issue that was
    shown (`shown`), names a hidden check that fails now (`failing`: the ids of this round's run), or cites a `path:line` that exists in `tree` in a file changed since the last round (a `blocker` may cite any file of the tree, changed or not); any other is
    kept as `minor` with one fixed note, in place. Returns [(its severity, its title as one bounded line)] for the review document and the report. A finding
    that is `minor` already (no evidence, a refactoring that cites no place) is left alone: it has its note. `roots`: as for `file_refactors`. `blockers_anywhere` False (a change run: the review is of the change from round 1, and the owner's untouched code is beyond the request):
    a `blocker` is held like a `major`."""
    if scope is None:
        return []
    paths = scope[1]
    held = [f for f in findings if f["severity"] in ("blocker", "major") and not isinstance(f, RepeatedClaim)
            and not (isinstance(f.get("reopens"), str) and f["reopens"] in shown)
            and not (isinstance(f.get("holdout_ids"), list) and any(x in failing for x in f["holdout_ids"] if isinstance(x, str)))]
    seen = {id(f): evidence.relative(f["evidence"], roots) for f in held}
    wanted = evidence.paths_of(seen.values(), paths.__contains__)
    anywhere = evidence.paths_of(seen[id(f)] for f in held if f["severity"] == "blocker") if blockers_anywhere else []   # a blocker may cite any file of the tree, changed or not
    counts = gitops.line_counts(ctx.ws, tree, list(dict.fromkeys(wanted + anywhere))) if wanted or anywhere else {}
    out: list[tuple[str, str]] = []
    for f in held:
        if evidence.cites(seen[id(f)], counts.get if f["severity"] == "blocker" and blockers_anywhere else (lambda path: counts.get(path) if path in paths else None)):
            continue
        out.append((f["severity"], one_block(f["title"], MAX_SCOPE_TITLE)))
        f["severity"] = "minor"
        f["title"] += SCOPE_NOTE
    return out


def scope_section(held: list[tuple[str, str]], change: bool = False) -> str:
    """The review document's list of the findings a later round kept as minor for being outside its scope ("" when none)."""
    if not held:
        return ""
    if change:
        return ("\n## Noticed outside the change\n\nThis review is of the change, not of the owner's whole project. A blocker or major finding that is not about "
                "what changed, an earlier issue or a failing hidden check was kept as `minor` and files no issue; the owner should hear of it:\n\n"
                + "\n".join(f"- [{sev}] {title}" for sev, title in held[:MAX_SCOPE_KEPT])
                + (f"\n- ... and {len(held) - MAX_SCOPE_KEPT} more" if len(held) > MAX_SCOPE_KEPT else "") + "\n")
    return ("\n## Outside this round's scope\n\nA later round counts a blocker or major finding only when it is about what changed, an earlier issue or a "
            "failing hidden check. These were kept as `minor` (the `review` event counts them so) and file no issue:\n\n"
            + "\n".join(f"- [{sev}] {title}" for sev, title in held[:MAX_SCOPE_KEPT])
            + (f"\n- ... and {len(held) - MAX_SCOPE_KEPT} more" if len(held) > MAX_SCOPE_KEPT else "") + "\n")


def record_scope(state: dict, rnd: int, held: list[tuple[str, str]]) -> None:
    """What round `rnd` kept for the owner, in the state for the report (a repeated round replaces its own entry)."""
    kept = state.get("review_out_of_scope") if isinstance(state.get("review_out_of_scope"), dict) else {}
    kept.pop(str(rnd), None)
    if held:
        kept[str(rnd)] = [{"severity": sev, "title": title} for sev, title in held[:MAX_SCOPE_KEPT]]
    if kept:
        state["review_out_of_scope"] = kept
    else:
        state.pop("review_out_of_scope", None)


def out_of_scope_lines(state: dict) -> list[str]:
    """The factory report's section for what later rounds kept as minor (nothing when none): the state is read back from disk, so it is data."""
    raw = state.get("review_out_of_scope")
    lines: list[str] = []
    for rnd in sorted(raw, key=lambda k: int(k) if isinstance(k, str) and k.isdigit() else 0) if isinstance(raw, dict) else []:
        for e in raw[rnd][:MAX_SCOPE_KEPT] if isinstance(raw[rnd], list) else []:
            if isinstance(e, dict):
                lines.append(f"- round {one_block(rnd, 6)}, {one_block(e.get('severity'), 8)}: {one_block(e.get('title'), MAX_SCOPE_TITLE)}")
    if state.get("change"):
        return ["## Noticed outside the change", "",
                "A blocker or major finding that was not about what the change touched, an earlier issue or a failing hidden check, in the owner's own code: kept as minor, "
                "no issue was filed, and the owner should hear of it.", "", *lines, ""] if lines else []
    return ["## Findings outside a later round's scope", "",
            "A blocker or major finding of a later round that was not about what changed, an earlier issue or a failing hidden check: kept as minor, no issue was filed.", "",
            *lines, ""] if lines else []
