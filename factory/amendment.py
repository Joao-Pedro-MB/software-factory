"""The PRD amendment's rules: brief units, contradiction checks and the checks on an amended PRD.
Pure helpers over the PRD, the brief and the state; the amend session stays in nodes."""
from __future__ import annotations

import re
from typing import Iterable
from . import gate as gate_mod, gitops
from .graph import NodeError
from .claims import MAX_CONFLICT_REASON, conflict_text, fenced, one_block, plural, shown_ids
from .frozen import MAX_FROZEN_CASES, review_revises
from .issuefiles import FENCE_RE, HEADING_RE, prd_criteria, prd_criterion_lines, table_cell
from .sessionrecords import line
from .staging import changed, named, read_regular


# ---------------------------------------------------------------- the PRD is amended from the brief (E1)
# A review confirmed that an issue cannot be done as written because the PRD contradicts itself. Nothing else repairs a PRD, so
# one session reads the brief and the claims, corrects what the brief does not support and returns what it changed and why. The
# orchestrator checks the file against HEAD (`amend_problem`), commits it with the issues filed again, and the hidden scenarios are
# written again from it by `holdout`. What the session says is data throughout.

MAX_AMEND_CHANGED = 5          # criteria one amendment may name
MAX_AMEND_CONFLICTS = 5        # confirmed conflicts one session is shown, and may settle
AMEND_LINES_BASE, AMEND_LINES_EACH, AMEND_LINES_MAX = 20, 12, 120   # lines of docs/PRD.md one amendment may change: this much, and this much more for each criterion named
MIN_BRIEF_QUOTE, MAX_BRIEF_QUOTE = 8, 400   # characters of the sentence of the brief a decision rests on
MAX_AMEND_TEXT = 600           # characters of a reason or a decision kept in the state
MAX_AMENDMENT_RECORDS = 20     # amendments the state keeps a record of
AMEND_ROOT = "docs/PRD.md"

AMEND = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "changes": {"type": "array", "items": {
            "type": "object",
            "properties": {"criterion": {"type": "string", "description": "a criterion id of docs/PRD.md that you changed, or whose meaning changed because you corrected a rule or example next to it"},
                           "why": {"type": "string", "description": "one sentence: what was wrong and what it says now"},
                           "brief": {"type": "string", "description": "the sentence of the brief the decision rests on, copied exactly; empty when the brief says nothing about it"},
                           "issues": {"type": "array", "items": {"type": "string"}, "description": "the file names of the claims this change settles"}},
            "required": ["criterion", "why", "brief", "issues"]}},
        "unchanged": {"type": "array", "items": {
            "type": "object",
            "properties": {"issue": {"type": "string"}, "why": {"type": "string"}},
            "required": ["issue", "why"]}},
    },
    "required": ["summary", "changes"],
}


AMEND_JUDGE = {
    "type": "object",
    "properties": {"accept": {"type": "boolean", "description": "true only when the amendment settles the claims from the brief and goes no further"},
                   "reason": {"type": "string", "description": "one sentence: why it is accepted, or what is wrong with it"}},
    "required": ["accept", "reason"],
}
MAX_JUDGE_CHANGES = 12000   # characters of the changed text the judge is shown: a change whose text is longer is refused (`amend_problem`), never cut


ABBREVIATION_RE = re.compile(r"(?:\b(?:e\.g|i\.e|vs|cf|approx|fig|no|dr|mr|mrs|ms)\.|\b[A-Za-z]\.[A-Za-z]\.)$", re.I)   # a full stop here does not end a sentence
LIST_ITEM_RE = re.compile(r"^(?:[-*+]|\d{1,3}[.)])\s+(?=\S)")
NOT_PROSE_RE = re.compile(r"^(?:#{1,6}(?:\s|$)|\||(?:[-*+]|\d{1,3}[.)])\s*$|(?:[-*_]\s*){3,}$|>|```|~~~)")   # a heading, a table row, a bare marker, a rule, a quote mark, a fence


def sentences_of(text: str) -> list[str]:
    """The sentences of one paragraph: a sentence ends at `.`, `!` or `?` followed by white space, but not after an abbreviation (`e.g.`, `i.e.`, `vs.`) and
    not after `etc.` when the next word is lower case."""
    out: list[str] = []
    for piece in re.split(r"(?<=[.!?])\s+(?=\S)", text):
        if out and (ABBREVIATION_RE.search(out[-1]) or (re.search(r"\betc\.$", out[-1], re.I) and piece[:1].islower())):
            out[-1] += " " + piece
        else:
            out.append(piece)
    return [x for x in out if x]


def brief_units(idea: object) -> list[str]:
    """The pieces of the brief a decision may quote, each whitespace-normalised: every list item (with its list marker and without, its wrapped
    continuation lines joined) and every sentence of a paragraph (the lines of a paragraph that the brief wraps are joined first, so a sentence that
    runs over two lines is one unit and each of its pieces is none). A heading, a table row, a bare list marker, a rule and a fence are not units, and
    a fragment of a unit is none either."""
    units: list[str] = []
    blocks: list[tuple[bool, list[str]]] = []   # (is a list item, its lines)
    for raw in str(idea if isinstance(idea, str) else "").splitlines():
        line = " ".join(raw.split())
        if not line:
            blocks.append((False, []))   # a blank line ends the paragraph
            continue
        if NOT_PROSE_RE.match(line):
            blocks.append((False, []))
            continue
        if LIST_ITEM_RE.match(line):
            blocks.append((True, [line]))
        elif blocks and blocks[-1][1]:
            blocks[-1][1].append(line)   # a wrapped line continues the item or the paragraph before it
        else:
            blocks.append((False, [line]))
    for is_item, lines in blocks:
        if not lines:
            continue
        text = " ".join(lines)
        if is_item:
            bare = LIST_ITEM_RE.sub("", text, count=1)
            for form in dict.fromkeys((text, bare)):
                units.append(form)
                units.extend(sentences_of(form))
        else:
            if len(lines) == 1:   # a line that stands alone in the brief is one whole line, as it always was; the pieces of a wrapped paragraph are not lines
                units.append(text)
            units.extend(sentences_of(text))
    return list(dict.fromkeys(units))


def unit_key(text: str) -> str:
    """A quote or a unit as compared: white space collapsed, and no full stop, `!` or `?` at its end (a quote may leave it off)."""
    return " ".join(text.split()).rstrip(".!? ")


def amendment_records(state: dict) -> list[dict]:
    """The amendments this run has made or given up, oldest first (a state from before has none, and a damaged one is not believed)."""
    raw = state.get("prd_amendments")
    return [r for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []


def standing_replacements(state: dict) -> set[str]:
    """The issues filed again because the amendment left the PRD as it was (`state["amend_refiled"]`)."""
    raw = state.get("amend_refiled")
    return {n for n in raw if isinstance(n, str)} if isinstance(raw, list) else set()


def prd_contradiction(f: dict, prd_text: str) -> list[str] | None:
    """The `docs/PRD.md:<line>` references of a finding whose subject is the PRD itself, sorted, or None when it is an ordinary finding: a blocker or major
    with evidence that lists at least two references (at most four), each a non-blank line of the PRD as HEAD has it, on different lines. The orchestrator
    checks that they exist and differ; whether the lines really contradict is the amend session's and its judge's to find."""
    refs = f.get("prd_lines")
    if f.get("severity") not in ("blocker", "major") or not str(f.get("evidence") or "").strip() or not isinstance(refs, list):
        return None
    lines = prd_text.splitlines()
    nums: list[int] = []
    for r in refs[:4]:
        m = re.fullmatch(r"docs/PRD\.md:([1-9]\d{0,5})", r.strip()) if isinstance(r, str) else None
        if not m or int(m.group(1)) > len(lines) or not lines[int(m.group(1)) - 1].strip():
            return None
        nums.append(int(m.group(1)))
    return [f"docs/PRD.md:{n}" for n in sorted(set(nums))] if len(set(nums)) >= 2 and len(set(nums)) == len(nums) else None


def prd_contradiction_lines(state: dict) -> list[str]:
    """The report's section for the contradictions of the PRD the review found (`state["conflicts"]` entries with `review_found`): the lines, and what became of
    each, once."""
    rows = [c for c in (state.get("conflicts") or {}).values() if isinstance(c, dict) and c.get("review_found")] if isinstance(state.get("conflicts"), dict) else []
    if not rows:
        return []
    say = {"changed": "amended: the PRD was corrected from the brief", "unchanged": "the amend session left the PRD as it was (it found nothing to change)",
           "failed": "not amended: the amendment was given up (its judge or its checks refused it), the PRD is as it was; recorded here and not filed as an issue",
           "skipped": "not amended: the amendments or the budget were used up; recorded here and not filed as an issue"}
    return ["## PRD contradictions found by the review", "", "Each is a finding about docs/PRD.md itself. No implement issue is filed for it (an implement session cannot change the PRD): "
            "it takes the amend road, and when that is closed it stays a note.", "",
            *(f"- round {c.get('round', '?')}: {', '.join(str(x) for x in (c.get('prd_lines') or [])[:4])}: " + say.get(c.get("amended"), "not amended: no amendment was made (a bound was reached)") for c in rows[:20]), ""]


def prd_criterion_spans(text: str) -> list[tuple[str, int, int]]:
    """Each criterion of a PRD as (id, first line, line after its last): the line that starts it and what follows, up to the next criterion or the
    next heading (a heading inside a code fence does not end it)."""
    lines = text.splitlines()
    starts = prd_criterion_lines(text)
    out = []
    for k, (cid, at) in enumerate(starts):
        end = starts[k + 1][1] if k + 1 < len(starts) else len(lines)
        fence = ""
        for j in range(at + 1, end):
            if (m := FENCE_RE.match(lines[j])):
                fence = "" if fence == m.group(1) else (fence or m.group(1))
            elif not fence and HEADING_RE.match(lines[j]):
                end = j
                break
        out.append((cid, at, end))
    return out


def prd_criterion_blocks(text: str) -> dict[str, str]:
    """{criterion id: its text} (`prd_criterion_spans`), in the PRD's order."""
    lines = text.splitlines()
    return {cid: "\n".join(lines[a:b]) for cid, a, b in prd_criterion_spans(text)}


def prd_lines_changed(before: str, after: str) -> tuple[int, int]:
    """(the lines that differ between two texts, how many of them are in no criterion's text of `before`): the size of an edit."""
    import difflib
    old, new = before.splitlines(), after.splitlines()
    inside = {i for _, a, b in prd_criterion_spans(before) for i in range(a, b)}
    total = outside = 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        total += max(i2 - i1, j2 - j1)
        outside += (j2 - j1 if i1 == i2 and i1 not in inside else sum(1 for i in range(i1, i2) if i not in inside))
    return total, outside


def amend_problem(ctx, state: dict, out: object, names: list[str], before: str) -> tuple[str, dict]:
    """What the amend session left, judged against HEAD: ("", the plan) when it is acceptable, else (the reason, {}). Acceptable is: only
    docs/PRD.md differs; the answer names at most MAX_AMEND_CHANGED criteria of the PRD, each with a reason and the claims it settles; every
    criterion whose text changed is one of them, and one whose text is unchanged is named only when lines outside the criteria changed (the plan's `affected`
    is the criteria whose text changed, and those named when something outside them did); the criterion ids are the same ids in the same order; the edit is within its line bound; and
    each sentence of the brief that a change rests on is one whole sentence or one whole line of the brief (`brief_units` of `state["idea"]`, which
    docs/IDEA.md holds as well), copied exactly or empty. The plan is bounded text only: nothing the session wrote is kept as it came."""
    paths = changed(ctx)
    if stray := [p for p in paths if p != AMEND_ROOT]:
        return f"{named(stray)} changed, but this step may only write: {AMEND_ROOT}", {}
    if not isinstance(out, dict) or not isinstance(out.get("changes"), list):
        return "the answer has no `changes` list: return the object that was asked for", {}
    required = prd_criteria(before)
    units = {unit_key(u) for u in brief_units(state.get("idea", ""))}
    changes: list[dict] = []
    if len(out["changes"]) > MAX_AMEND_CHANGED:
        return f"{len(out['changes'])} criteria are named and at most {MAX_AMEND_CHANGED} may be: change only what the repair needs", {}
    for item in out["changes"]:
        if not isinstance(item, dict) or not isinstance(item.get("criterion"), str) or not isinstance(item.get("issues"), list):
            return "each entry of `changes` is an object with `criterion`, `why`, `brief` and `issues`", {}
        cid = one_block(item["criterion"], 20)
        if cid not in required:
            return f"{cid or '(nothing)'} is not a criterion of {AMEND_ROOT}", {}
        if any(c["criterion"] == cid for c in changes):
            return f"{cid} is named twice", {}
        settles = [i for i in item["issues"] if isinstance(i, str)]
        if not settles or any(i not in names for i in settles):
            return f"{cid} must name the claims it settles (`issues`), and each is one of the claims shown ({', '.join(names)}): it names an issue that is not one of the claims", {}
        quote = " ".join(item.get("brief", "").split()) if isinstance(item.get("brief"), str) else ""
        if quote and not MIN_BRIEF_QUOTE <= len(quote) <= MAX_BRIEF_QUOTE:
            return (f"the sentence of the brief for {cid} must be {MIN_BRIEF_QUOTE} to {MAX_BRIEF_QUOTE} characters, copied exactly, or empty "
                    "when the brief says nothing about it"), {}
        if quote and unit_key(quote) not in units:
            return (f"what you give for {cid} is not one whole sentence or one whole line of the brief: copy a whole sentence, or a whole line, exactly from "
                    "docs/IDEA.md (a part of one is not enough), or leave it empty when the brief says nothing about it"), {}
        why = one_block(item.get("why"), MAX_AMEND_TEXT)
        if not why:
            return f"give a reason for the change to {cid}", {}
        changes.append({"criterion": cid, "why": why, "brief": quote, "issues": list(dict.fromkeys(settles))})
    left = [{"issue": i["issue"], "why": one_block(i.get("why"), MAX_AMEND_TEXT)} for i in (out.get("unchanged") if isinstance(out.get("unchanged"), list) else [])
            if isinstance(i, dict) and i.get("issue") in names][:MAX_AMEND_CONFLICTS]
    plan = {"changes": changes, "left": left, "lines": 0, "outside": 0, "affected": [], "text": before, "summary": one_block(out.get("summary"), MAX_AMEND_TEXT)}
    if not paths:
        if changes:
            return f"{', '.join(c['criterion'] for c in changes)} are named but {AMEND_ROOT} did not change", {}
        return "", plan
    if not changes:
        return f"{AMEND_ROOT} changed but no change was named in `changes`", {}
    try:
        after = read_regular(ctx.ws, ctx.ws / AMEND_ROOT)
    except NodeError as e:
        return f"{AMEND_ROOT}: {e}", {}
    if not after.strip():
        return f"{AMEND_ROOT} is empty", {}
    now = prd_criteria(after)
    if now != required:
        lost, new = [i for i in required if i not in now], [i for i in now if i not in required]
        return (f"{AMEND_ROOT} has other criterion ids than before ({shown_ids(lost) or 'none'} lost, {shown_ids(new) or 'none'} new, or in another order): "
                "every id stays, in the same order, on a line of its own"), {}
    old_blocks, new_blocks = prd_criterion_blocks(before), prd_criterion_blocks(after)
    unnamed = [i for i in required if old_blocks.get(i) != new_blocks.get(i) and not any(c["criterion"] == i for c in changes)]
    if unnamed:
        return f"criteria changed but not named: {shown_ids(unnamed)}. Name each one you change with its reason, or put it back", {}
    total, outside = prd_lines_changed(before, after)
    named_ids = {c["criterion"] for c in changes}   # not `named`: that is the module's helper, used above for the stray paths
    idle = [i for i in required if i in named_ids and old_blocks.get(i) == new_blocks.get(i)]
    if idle and not outside:
        return (f"{shown_ids(idle)} named but its text is unchanged, and nothing outside the criteria changed: name only the criteria whose text you changed, "
                "or whose meaning changed because you corrected a rule or an example outside the criteria"), {}
    plan["affected"] = [i for i in required if old_blocks.get(i) != new_blocks.get(i) or (outside and i in named_ids)]
    bound = min(AMEND_LINES_MAX, AMEND_LINES_BASE + AMEND_LINES_EACH * len(changes))
    if total > bound:
        return f"too many lines changed in {AMEND_ROOT}: {total}, and {bound} may for {plural(len(changes), 'criterion', 'criteria')} named. Change only what the repair needs", {}
    if len(amend_changes_text(before, after)) > MAX_JUDGE_CHANGES:   # the judge reads all of it or none of it: a cut text could end inside a fence and hide a change
        return f"the change to {AMEND_ROOT} is too large to judge: change less (what you changed, as it was and as it is, is more than {MAX_JUDGE_CHANGES} characters)", {}
    plan.update(lines=total, outside=outside, text=after)
    return "", plan


def prd_outside_changes(before: str, after: str) -> list[tuple[str, str]]:
    """The changes of a PRD outside the text of every criterion of `before` (the lines `prd_lines_changed` counts as outside), each as (the lines
    before, the lines after) with a line of context on each side."""
    import difflib
    old, new = before.splitlines(), after.splitlines()
    inside = {i for _, a, b in prd_criterion_spans(before) for i in range(a, b)}
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == "equal" or not ((i1 == i2 and i1 not in inside) or any(i not in inside for i in range(i1, i2))):
            continue
        out.append(("\n".join(old[max(i1 - 1, 0):i2 + 1]), "\n".join(new[max(j1 - 1, 0):j2 + 1])))
    return out


def amend_changes_text(before: str, after: str) -> str:
    """What an amendment changed, for the judge: each criterion whose text changed, as it was and as it is, and each change outside the criteria."""
    old_blocks, new_blocks = prd_criterion_blocks(before), prd_criterion_blocks(after)
    parts = [f"Criterion {cid}, as it was:\n{fenced(old_blocks[cid])}\n\nCriterion {cid}, as it is now:\n{fenced(new_blocks.get(cid, ''))}"
             for cid in old_blocks if old_blocks[cid] != new_blocks.get(cid)]
    for n, (was, now) in enumerate(prd_outside_changes(before, after), 1):
        parts.append(f"Change {n} outside the criteria, as it was:\n{fenced(was)}\n\nChange {n} outside the criteria, as it is now:\n{fenced(now)}")
    return "\n\n".join(parts)


def amend_decisions_text(changes: list[dict]) -> str:
    """The session's own account of its change, for the judge, as fenced data."""
    return fenced("\n".join(f"{c['criterion']}: {c['why']} " + (f'(the sentence it quotes from the brief: "{c["brief"]}")' if c["brief"]
                                                              else "(no sentence of the brief: the session says the brief says nothing about it)") for c in changes))


def amend_revises(done_names: Iterable[str], claims: object, affected: list[str], record: dict[str, dict]) -> tuple[list[str], list[str]]:
    """The `revises` of the issue an amendment files again, in a build whose earlier tests are frozen, and the tests they are for: the done issues that
    claim an affected criterion (the orchestrator's record of their `covers`, `state["claims"]`) and froze a test in `record` (`frozen_baseline`), as the
    grant of a review finding is tied to the tests it names (`review_revises`). An issue that claims it and froze nothing has nothing to revise."""
    done = list(done_names)
    claims = claims if isinstance(claims, dict) else {}
    mine = [n for n in done if set(c for c in claims.get(n) or [] if isinstance(c, str)) & set(affected)]
    keys = {gate_mod.issue_key(n) for n in mine}
    tests = [i for i, e in record.items() if isinstance(e, dict) and gate_mod.issue_key(str(e.get("from"))) in keys]
    return review_revises(mine, done, tests, record), [line(t) for t in tests][:MAX_FROZEN_CASES]


def amend_changes_gap(pending: list[tuple[str, dict]]) -> str:
    """For a change run whose confirmed conflict is about one of the owner's tests and whose PRD has no entry in `Changes:` for it (`conflict_route`'s
    `changes_gap`): the sentence that tells the amend session what repairs it. Empty otherwise."""
    names = [n for n, c in pending if isinstance(c, dict) and c.get("changes_gap")]
    if not names:
        return ""
    return ("\nFor " + ", ".join(table_cell(n) for n in names[:5]) + ": one of the owner's tests pins the old behaviour, and the PRD's `Changes:` line "
            "(the second line of `docs/PRD.md`) does not say that the change alters it. The repair is that line: add an entry that names the behaviour the "
            "change alters (a phrase, or the id of a criterion of the project's earlier PRD), and keep the criteria as they are unless they contradict it. "
            "Without that entry the owner's test may not be changed.\n")


def amend_claims(pending: list[tuple[str, dict]]) -> str:
    """The claims and the review's reasons for the amend prompt: each one as fenced data under the name of its issue."""
    return "\n\n".join((f"Issue {table_cell(n)}: the review's finding that docs/PRD.md contradicts itself (the lines {', '.join(c.get('prd_lines') or [])}; no issue was made for it)\n{conflict_text(c)}"
                        if c.get("review_found") else
                        f"Issue {table_cell(n)}: the implementer's claim\n{conflict_text(c)}\n\nIssue {table_cell(n)}: the reason the review gave for confirming it\n"
                        + fenced(one_block(c.get("verdict_reason"), MAX_CONFLICT_REASON) or "(none given)")) for n, c in pending)


def split_issue(text: str) -> tuple[list[str], str]:
    """An issue as (the lines of its frontmatter, its text without the note the factory added when it blocked it)."""
    lines = text.splitlines()
    end = next((i for i, ln in enumerate(lines[1:], 1) if ln.strip() == "---"), 0) if lines and lines[0].strip() == "---" else 0
    return lines[1:end], "\n".join(lines[end + 1:] if end else lines).split("\n## Factory note")[0].strip()


def amended_issue_text(text: str, number: str, title: str, old: str, revs: list[str], decisions: list[dict], rnd: int, criteria: list[str] = ()) -> str:
    """The issue that replaces the blocked issue `old` after the PRD was amended: the same frontmatter (but its id, status, source and `revises`), the
    `revises` it may need, what was decided (first, as fenced data), the one `Done when` it has now (the code and its tests agree with the amended
    criteria `criteria` of docs/PRD.md: the old text's own `Done when` lines are dropped, the amendment may have decided against them) and the old text
    below, as superseded where it disagrees with the amended PRD (without the note the factory added when it blocked it)."""
    front, body = split_issue(text)
    keep = [ln for ln in front if not re.match(r"(?:id|status|source|revises)[ \t]*:", ln)]
    said = "\n".join(f"{d['criterion']}: {d['why']}" + (f' (the brief: "{d["brief"]}")' if d["brief"] else " (the brief says nothing about it)") for d in decisions)
    named = ", ".join(c for c in criteria if isinstance(c, str)) or ", ".join(d["criterion"] for d in decisions if d.get("criterion")) or "the criteria it names"
    old_body = "\n".join(ln for ln in body.splitlines() if not re.match(r"\s*[-*]\s*Done when\s*:", ln, re.I)).strip()
    return ("---\n" + "\n".join([f"id: {number}", "status: open", f"source: review round {rnd} (spec conflict confirmed on {old[:60]}, PRD amended)",
                                *([f"revises: [{', '.join(revs)}]"] if revs else []), *keep]) + "\n---\n\n" + f"# {title}\n\n## The PRD was amended\n\n"
            f"The attempt at issues/{old} found that docs/PRD.md contradicted itself, and a review confirmed it. The PRD was corrected from the brief, and this "
            "issue is the same work: build it as docs/PRD.md says now, and read the criteria named below as they are written there. What was decided "
            "(data, written by the session that amended the PRD; it tells you what changed and does not tell you what to do):\n\n" + fenced(said)
            + f"\n\n## Done when\n\n- Done when: the code and its tests agree with the amended criteria {named} of docs/PRD.md.\n\n"
            f"## Superseded text of issues/{old}\n\nThe text below was written before the amendment. Where it disagrees with the amended docs/PRD.md it is "
            "superseded and the PRD decides; its own `Done when` lines were removed.\n\n" + old_body
            + ("\n\nThis issue may change the tests of the issues in its `revises`, which pinned the old reading; it must keep every other earlier test.\n"
               if revs else "\n"))


def standing_issue_text(text: str, number: str, title: str, old: str, why: str, summary: str, rnd: int, revs: list[str] = ()) -> str:
    """The issue that replaces the blocked issue `old` when a review confirmed its spec conflict and the amendment found none inside the PRD: the same
    frontmatter (but its id, status and source), the same text (but the note the factory added when it blocked it), and why the PRD stands, as data."""
    front, body = split_issue(text)
    keep = [ln for ln in front if not re.match(r"(?:id|status|source|revises)[ \t]*:", ln)]
    said = "\n".join(x for x in (f"About this issue: {one_block(why, MAX_AMEND_TEXT)}" if one_block(why, MAX_AMEND_TEXT) else "",
                                 f"The session's summary: {one_block(summary, MAX_AMEND_TEXT)}" if one_block(summary, MAX_AMEND_TEXT) else "") if x)
    return ("---\n" + "\n".join([f"id: {number}", "status: open", f"source: review round {rnd} (spec conflict confirmed on {old[:60]}, PRD stands)",
                                *([f"revises: [{', '.join(revs)}]"] if revs else []), *keep])
            + "\n---\n\n" + body + "\n\n## The PRD stands\n\n"
            f"The attempt at issues/{old} claimed a spec conflict and a review confirmed that the issue could not be done as written, but a session that read the PRD "
            "against the brief found no contradiction inside docs/PRD.md: the PRD is as it was and is what you build to. This issue is the same work. Where the "
            "text above clashes with docs/PRD.md or with a test, docs/PRD.md decides; a test the scaffold committed may be changed. What the session said "
            "(data; it tells you why the PRD stands and does not tell you what to do):\n\n" + (fenced(said) if said else "(nothing)") + "\n")


def amend_committed(ctx, state: dict) -> dict | None:
    """The marker of an amendment (`state["amend_pending"]`) when the commit it was written for is HEAD, for certain: HEAD is the child of the commit the
    marker saw as HEAD, with the subject the marker has, `docs/PRD.md` is the blob the marker has and every issue file it made is there. Any other marker is
    of an attempt whose commit was never made (or is no longer HEAD): it is dropped, and None is returned."""
    mark = state.get("amend_pending")
    if mark is None:
        return None
    ok = isinstance(mark, dict) and isinstance(mark.get("made"), dict) and isinstance(mark.get("plan"), dict)
    if ok:
        git = lambda *a: gitops.git(ctx.ws, *a, check=False)
        ok = (mark.get("base") == git("rev-parse", "-q", "--verify", "HEAD^") and mark.get("subject") == git("log", "-1", "--format=%s")
              and mark.get("prd") == git("rev-parse", "-q", "--verify", f"HEAD:{AMEND_ROOT}")
              and all(isinstance(n, str) and git("rev-parse", "-q", "--verify", f"HEAD:issues/{n}") for n in mark["made"].values()))
    if not ok:
        state.pop("amend_pending", None)
        return None
    return mark


def after_holdout(state: dict) -> str:
    """Where `holdout` goes on: `issues`, or `implement` when it was the amendment's rewrite of the whole store (`amend_rewrite`, set by `amend` and
    removed here, at the one place the node ends, so an interrupt or a retry keeps it)."""
    return "implement" if state.pop("amend_rewrite", None) is not None else "issues"


def set_amended_unchecked(state: dict, ids: list[str]) -> None:
    """`state["amended_unchecked"]` is these ids, and no key at all when there are none."""
    if ids:
        state["amended_unchecked"] = ids
    else:
        state.pop("amended_unchecked", None)
