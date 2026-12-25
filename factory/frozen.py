"""Frozen-test and revise bookkeeping: cases, origins, baselines and the lines that report them.
Helpers over the frozen files and verdicts; running the frozen checks stays in nodes."""
from __future__ import annotations

import re
import shlex
from pathlib import Path
from typing import Iterable
from . import gate as gate_mod, gitops, safefs, sandbox as sandbox_mod, stacks
from .gate import GateResult
from .graph import NodeError
from .gatehelpers import quality_cfg
from .issuefiles import MAX_SHOWN_IDS, front_list, table_cell
from .sessionrecords import line


def frozen_at(ctx, ids: dict[str, dict], before: object, was: str, now: str) -> dict[str, dict]:
    """`ids` (the record a commit makes) with, for each, `at`: the commit that last changed the file that declares it. An id whose file the commit
    did not touch keeps the `at` it had; any other (a new test, a changed file, a moved test) gets this commit. It lets the review show one
    test's history (`git log -p <at>~1..HEAD -- <file>`): the reference of an attempt is the commit before it, so a weakening that the code
    still satisfied is only visible there."""
    try:
        touched = {c.path for c in gitops.changes_between(ctx.ws, was, now)}
    except sandbox_mod.EnvironmentFailed:
        raise
    except NodeError:   # the tree the record was made for is not in the repository any more: every id is this commit's
        touched = None
    here = gitops.head(ctx.ws)
    old = before if isinstance(before, dict) else {}
    out: dict[str, dict] = {}
    for i, entry in ids.items():
        kept = old.get(i, {}).get("at") if isinstance(old.get(i), dict) else None
        keep = touched is not None and isinstance(kept, str) and gate_mod.file_of(i) not in touched
        out[i] = {**entry, "at": kept if keep else here}
    return out


# ---- frozen tests: what an earlier issue committed and its tests proved does not quietly go away

FROZEN_STAGE = "frozen_tests"   # the `stage` of a gate result that the check of the frozen tests made red
MAX_REVISES = 10          # entries of one issue's `revises` that count; more is refused
MAX_FROZEN_HISTORY = 10   # outcomes of the check kept per issue (the last ones)
MAX_FROZEN_NOTES = 100    # lines the review is told about retirements and moves (the last ones)
MAX_FROZEN_CASES = 10     # unverified cases (and, separately, edited test files) one review round is shown
MAX_FROZEN_CHANGED = 50   # entries of `state["frozen_changed"]` kept (the last ones)
FROZEN_VERDICTS = ("sound", "weakened")   # what the review may say of an unverified case


def issue_revises(text: str, name: str = "", base: bool = False) -> tuple[str, ...]:
    """The issues the issue `text` (HEAD's copy of it: the implementer cannot change it) says it may revise, from the `revises:` line of its
    frontmatter: `scaffold`, or the number of an issue (`001`, from `001`, `1` or `001-slug.md`), at most MAX_REVISES. Only an earlier issue counts:
    with `name` (the issue's own file name) a number that is not lower than its own is dropped. What names nothing is dropped as well: a bad
    entry allows nothing. The planner writes this line; the implementer declares nothing."""
    own = gate_mod.issue_key(name) if name else ""
    found: list[str] = []
    for entry in (front_list(text, "revises") or [])[:MAX_REVISES]:
        key = gate_mod.issue_key(entry)
        if key == "scaffold":
            shown = "scaffold"
        elif key == gate_mod.BASE_ORIGIN and base:   # a change run whose PRD alters behaviour the project has (`change.base_grant`)
            shown = gate_mod.BASE_ORIGIN
        elif re.fullmatch(r"\d+", key) and re.fullmatch(r"\d{1,6}(?:-[^\s,]*)?(?:\.md)?", entry.strip()) and (not own.isdigit() or int(key) < int(own)):
            shown = f"{int(key):03d}"
        else:
            continue
        if shown not in found:
            found.append(shown)
    return tuple(found)


def revises_problem(texts: dict[str, str], names: Iterable[str], base: bool = False) -> str:
    """The failure text for the issues among `names` whose `revises` line is not sound, "" when all are: each entry is `scaffold` or the number
    (or file name) of another issue of the set with a lower number than the issue's own, never the issue itself, and at most MAX_REVISES. An issue
    with no `revises` line is sound (the usual case). Pure: `texts` is {issue file name: text}."""
    names = sorted(names)
    numbers = {gate_mod.issue_key(n) for n in texts}
    bad: list[str] = []
    for name in names:
        entries = front_list(texts.get(name, ""), "revises")
        if entries is None:
            continue
        own = gate_mod.issue_key(name)
        why = [f"more than {MAX_REVISES} entries"] if len(entries) > MAX_REVISES else []
        for e in entries[:MAX_REVISES]:
            key = gate_mod.issue_key(e)
            if key == "scaffold" or (key == gate_mod.BASE_ORIGIN and base):
                continue
            ok_shape = re.fullmatch(r"\d{1,6}(?:-[^\s,]*)?(?:\.md)?", e.strip()) is not None
            if not ok_shape or key not in numbers:
                why.append(f"{table_cell(e)[:40]} is not an issue of this set")
            elif own.isdigit() and int(key) >= int(own):
                why.append(f"{table_cell(e)[:40]} is not an earlier issue" if key != own else f"{table_cell(e)[:40]} is the issue itself")
        if why:
            bad.append(f"issues/{table_cell(name)} has revises: {'; '.join(why[:3])}")
    if not bad:
        return ""
    return ("; ".join(bad[:MAX_SHOWN_IDS]) + ". `revises` in an issue's frontmatter lists, on one line, the earlier issues (by number or file name, "
            f"each with a lower number than this issue's, at most {MAX_REVISES}) and `scaffold` whose tests this issue may change: for example "
            "`revises: [001, scaffold]`. Leave the line out when the issue changes no earlier test.")


def named_origins(frozen: dict[str, dict], tests: object) -> set[str]:
    """The issues (`issue_key`) that froze the tests a finding names: `tests` lists test ids or the files that declare them; an entry that is neither
    names nothing. A file stands for every frozen test it declares."""
    if not isinstance(tests, list):
        return set()
    named = {t.strip() for t in tests[:MAX_REVISES * 10] if isinstance(t, str) and len(t) <= 300}
    return {gate_mod.issue_key(str(e.get("from"))) for i, e in frozen.items() if isinstance(e, dict) and (i in named or gate_mod.file_of(i) in named)}


class VerdictFinding(dict):
    """A finding the factory made from a verdict on an unverified case (`frozen_findings`). It is a type of its own, not a key, so that a review's
    result (a JSON object) cannot claim to be one."""


class NotClosed(dict):
    """The finding the orchestrator makes of a review's answer "not closed" for an earlier issue (`review_followups`). A type of its own, not a key, so that a
    review's result cannot claim to be one: it is what may carry the hidden checks of an issue that was made for them only (`hidden_ids`)."""


class RepeatedClaim(dict):
    """A serious finding that repeats a claim against the idea which was answered by leaving the PRD, and no issue was made for it (`take_idea_claims`): it is filed
    as any finding, and no round's scope holds it back (`hold_to_scope`): the code it is about need not have changed. `claims` are the records it repeats. A type of
    its own, so that a review's result cannot claim to be one."""
    claims: list[dict] = []


class ClaimCheck(dict):
    """The finding the orchestrator makes of a serious claim against the idea that no amendment will decide: the code is checked against the PRD as it stands.
    `claims` are the claims' records. A type of its own, so that a review's result cannot claim to be one."""
    claims: list[dict] = []


def hidden_ids(state: dict, name: str, also: dict | None = None) -> list[str]:
    """The hidden checks the issue `name` stands for when it is, or follows (`state["follows"]`, through any number of "not closed" findings), an issue
    the orchestrator made only for failing hidden checks (`state["hidden_only"]`; `also`: this round's, not in the state yet): their ids, else []."""
    only = {**(state.get("hidden_only") if isinstance(state.get("hidden_only"), dict) else {}), **(also or {})}
    follows = state.get("follows") if isinstance(state.get("follows"), dict) else {}
    seen: set[str] = set()
    cur = name
    while isinstance(cur, str) and cur not in seen and len(seen) < 50:
        if isinstance(only.get(cur), list) and only[cur]:
            return [i for i in only[cur] if isinstance(i, str)]
        seen.add(cur)
        cur = follows.get(cur)
    return []


def base_grant(state: dict) -> bool:
    """Whether `revises: [base]` means anything in this run: a change run whose PRD says it alters behaviour the project has (`change.base_grant`)."""
    if not state.get("change"):
        return False
    from . import change
    return change.base_grant(state)


def finding_revises(f: dict, done_names: Iterable[str], record: dict[str, dict] | None, base: bool = False) -> list[str]:
    """The `revises` of the issue made from finding `f`. A finding the factory made from a verdict on an unverified case (a `VerdictFinding`: it already
    names the issues that froze the tests that case could not re-run) keeps them; one the review wrote is tied to the tests it names (`review_revises`)."""
    if isinstance(f, VerdictFinding):
        return review_revises(f.get("revises"), done_names, base=base)
    return review_revises(f.get("revises"), done_names, f.get("tests"), record, base=base)


CITE_RE = re.compile(r"(?<![\w./-])((?:[\w.-]+/)*[\w.-]+\.\w{1,8}):[1-9]\d{0,5}\b")   # `path:line`


def evidence_revises(f: dict, done_names: Iterable[str], frozen: dict[str, dict] | None, *, base: bool = False) -> tuple[list[str], list[str]]:
    """The `revises` a finding's evidence earns by citing, as `path:line`, a file that declares frozen tests: (the done issues (or `scaffold`) that
    froze a test in a cited file, the cited files). The grant is per file (a line cannot be tied to one test), and goes through `review_revises`
    like any other: nobody but a done issue or the scaffold can be revised, and an unknown origin grants nothing."""
    if not frozen:
        return [], []
    text = " ".join(f[k] for k in ("evidence", "detail") if isinstance(f.get(k), str))
    files = [x for x in dict.fromkeys(m.group(1) for m in CITE_RE.finditer(text[:20000])) if any(gate_mod.file_of(i) == x for i in frozen)][:MAX_REVISES]
    revs = review_revises(sorted(named_origins(frozen, files)), done_names, base=base)
    return (revs, files) if revs else ([], [])


def review_revises(raw: object, done_names: Iterable[str], tests: object = None, frozen: dict[str, dict] | None = None, base: bool = False) -> list[str]:
    """The `revises` a review finding asked for, as the issue made from it will carry them: only entries that name an issue that is done (by
    number or file name) or `scaffold`, each once, as `001` or `scaffold`, at most MAX_REVISES. The finding is an independent judge's, and a
    done issue is the only thing there is to revise; whatever else it lists is dropped. With `frozen` (the record of a build whose earlier tests are
    frozen) the grant is tied to what the finding is about: it must name the tests or the files it means to change (`tests`), and only the issues that
    froze a test in one of them survive; a finding that names none grants nothing."""
    if not isinstance(raw, list):
        return []
    have = {gate_mod.issue_key(n) for n in done_names}
    allowed = None if frozen is None else named_origins(frozen, tests)
    out: list[str] = []
    for entry in raw[:MAX_REVISES]:
        if not isinstance(entry, str) or len(entry) > 80:
            continue
        key = gate_mod.issue_key(entry)
        if allowed is not None and key not in allowed:
            continue
        shown = ("scaffold" if key == "scaffold" else gate_mod.BASE_ORIGIN if key == gate_mod.BASE_ORIGIN and base
                 else f"{int(key):03d}" if key.isdigit() and key in have else None)
        if shown and shown not in out:
            out.append(shown)
    return out


def frozen_baseline(ctx, state: dict, stack: stacks.Stack) -> dict[str, dict] | None:
    """The frozen ids recorded in the state, {id: {"from", "cases"}}, or None when there is nothing to hold an attempt to: no record (a state from
    before, or a build that has just switched the check on), a record that is not what `commit_green` writes (the state is a file the operator may
    have edited), or tests that changed since the record was made by something other than the factory's own commits (an operator's edit of a
    test file: the record then no longer describes HEAD, and the next green commit makes a new one)."""
    kept = state.get("frozen_tests")
    if not isinstance(kept, dict) or not isinstance(kept.get("ids"), dict) or not isinstance(kept.get("tree"), str):
        return None
    ids = {}
    for i, entry in kept["ids"].items():
        if (not isinstance(i, str) or not isinstance(entry, dict) or not isinstance(entry.get("from"), str)
                or type(entry.get("cases")) is not int or entry["cases"] < 1):
            return None
        ids[i] = entry
    head = gitops.head_tree(ctx.ws)
    if kept["tree"] != head:
        is_test = re.compile(stack.test_paths) if stack.test_paths else gitops.TEST_PATH
        try:
            if any(is_test.search(c.path) for c in gitops.changes_between(ctx.ws, kept["tree"], head)):
                return None
        except sandbox_mod.EnvironmentFailed:
            raise
        except NodeError:   # the recorded tree is not in the repository any more
            return None
    return ids


def frozen_origins(frozen: dict[str, dict], ids: Iterable[str]) -> tuple[str, ...]:
    """The issues that froze `ids` (the `from` of each in the record), each once, at most MAX_REVISES: whose tests a conflict about this refusal is about."""
    return tuple(dict.fromkeys(str(frozen[i]["from"]) for i in ids if i in frozen))[:MAX_REVISES]


def frozen_edited(ctx, stack: stacks.Stack, g: GateResult, frozen: dict[str, dict], issue: str, revises: Iterable[str]) -> tuple[str, ...]:
    """The test files the attempt modified that declare a frozen test the issue may not revise: the old tests still pass on the new code, but the
    file is not what the last commit had, and a weakening that today's code still satisfies is visible only in the text of the change (docs/stacks.md,
    "Frozen tests": the reference of the next attempt is this one). Listed for the review; nothing is decided from it."""
    is_test = re.compile(stack.test_paths) if stack.test_paths else gitops.TEST_PATH
    allowed = gate_mod.revisable(frozen, issue, revises)
    held = {gate_mod.file_of(i) for i in frozen if i not in allowed}
    return tuple(sorted(c.path for c in gitops.changes_between(ctx.ws, gitops.head_tree(ctx.ws), g.tree)
                        if c.status == "M" and c.path in held and is_test.search(c.path)))


def failure_tail(out: str, stack: stacks.Stack) -> str:
    """The end of what the runner printed (the id line left out): what a red backward run shows, bounded as a gate's `output_tail` is."""
    text = gate_mod.strip_ids(out, stack.ids) if stack.ids is not None else out
    return safefs.text(text[-gate_mod.MAX_BACKWARD_TAIL:])


def frozen_bound(ctx) -> int:
    """`[quality] frozen_unverified`: how many attempts a build may commit whose earlier tests could not all be run again."""
    value = quality_cfg(ctx).get("frozen_unverified", stacks.DEFAULT_FROZEN_UNVERIFIED)
    return value if type(value) is int and value >= 0 else stacks.DEFAULT_FROZEN_UNVERIFIED


def frozen_cases(state: dict) -> dict[str, dict]:
    """The unverified cases the state keeps, {issue file name: case}: committed attempts whose earlier tests could not all be run again (`support`,
    `inconclusive`), each with the files, up to ten ids, the two commits to compare and, once the review has judged it, `verdict`. The state is a
    file the operator may have edited: an entry that is not a case is not one."""
    kept = state.get("frozen_unverified")
    if not isinstance(kept, dict):
        return {}
    return {n: c for n, c in kept.items() if isinstance(n, str) and isinstance(c, dict) and isinstance(c.get("before"), str)
            and isinstance(c.get("after"), str) and isinstance(c.get("files"), list)}


def unverified_refusal(ctx, state: dict, issue_name: str, check: gate_mod.FrozenCheck) -> str:
    """Why an attempt whose outcome is unverified may not be committed, "" when it may: the build has already committed as many as
    `[quality] frozen_unverified` allows (0 refuses every one) or this issue already has one committed (one issue, at most one). The reason names
    the files and the ids and says what settles it."""
    bound = frozen_bound(ctx)
    kept = frozen_cases(state)
    others = sorted(n for n in kept if n != issue_name)
    if issue_name in kept:
        why = "this issue already has an attempt committed whose earlier tests could not all be run again (one issue, at most one)"
    elif len(others) >= bound:
        why = (f"this build accepts at most {bound} such attempt(s) (`[quality] frozen_unverified`) and has committed {len(others)}"
               + (f": {', '.join(Path(n).stem for n in others[:MAX_SHOWN_IDS])}" if others else ""))
    else:
        return ""
    ids = ", ".join(gate_mod._plain(i) for i in check.unverified) + (f" and {check.unverified_count - len(check.unverified)} more" if check.unverified_count > len(check.unverified) else "")
    files = ", ".join(check.files) + (" ..." if len(check.files) >= gate_mod.MAX_UNVERIFIED_FILES else "")
    return (f"the tests of earlier issues could not all be run again on this attempt's code ({check.outcome}: "
            f"{check.note or 'they pass only with the support files of this attempt, and not with the ones the last commit had'}), and {why}.\n"
            f"  tests not settled ({check.unverified_count}): {ids}\n"
            f"  test-side files this attempt changed: {files}\n"
            "What settles it: keep the earlier tests and their support code (fakes, fixtures, helpers, contract packages, data) exactly as they are and add\n"
            "new ones beside them, so that the earlier tests run on your code as they were committed. If this issue itself requires the change, report a spec\n"
            "conflict (the `conflict` field): the review judges it and, when it confirms it, files the issue again with `revises` for the issues that froze them.")


def frozen_recorded(state: dict, issue_name: str, check: gate_mod.FrozenCheck, before: str, after: str) -> None:
    """Keep what the review is shown of a committed attempt (`frozen_cases`): an unverified one becomes a case (its issue's earlier case, if
    any, is replaced), and a file of another issue's tests that the attempt modified is listed (the last MAX_FROZEN_CHANGED)."""
    if check.is_unverified:
        state.setdefault("frozen_unverified", {})[issue_name] = {
            "issue": issue_name, "outcome": check.outcome, "files": list(check.files), "ids": list(check.unverified), "count": check.unverified_count,
            "origins": list(check.origins), "note": line(check.note)[:300], "before": before, "after": after}
    if check.edited:
        changed = state.setdefault("frozen_changed", [])
        changed.append({"issue": issue_name, "files": list(check.edited), "before": before, "after": after})
        del changed[:-MAX_FROZEN_CHANGED]


def pending_frozen_cases(state: dict) -> list[tuple[str, dict]]:
    """The cases the review has not judged yet that one round deals with: the first MAX_FROZEN_CASES by issue name. What it is shown and whose
    verdicts are accepted come from here, so they are the same set."""
    return sorted(((n, c) for n, c in frozen_cases(state).items() if not c.get("verdict")), key=lambda x: x[0])[:MAX_FROZEN_CASES]


def diff_command(before: str, after: str, files: Iterable[str]) -> str:
    """The command that shows one attempt's change to `files`: a `git diff` the review's command list accepts."""
    return f"git diff {shlex.quote(before)} {shlex.quote(after)} -- " + " ".join(shlex.quote(f) for f in files)


def frozen_cases_text(state: dict) -> str:
    """The section of the review brief for the earlier tests that could not be run again, and for the files of other issues' tests that an
    attempt modified: per case the issue, what could not be re-run and why, the files, and the command that shows the change. "(none)" when
    there is nothing. The strings come from the state, a file: each is one bounded printable line."""
    cases = pending_frozen_cases(state)
    changed = [c for c in state.get("frozen_changed", []) if isinstance(c, dict) and isinstance(c.get("files"), list)
               and isinstance(c.get("before"), str) and isinstance(c.get("after"), str)] if isinstance(state.get("frozen_changed"), list) else []
    if not cases and not changed:
        return "(none)"
    out: list[str] = []
    if cases:
        out.append("Attempts whose earlier tests could NOT all be run again on their code. Each needs a verdict in `frozen_verdicts`:")
        for name, c in cases:
            files = [line(f) for f in c["files"] if isinstance(f, str)][:gate_mod.MAX_UNVERIFIED_FILES]
            ids = [line(i) for i in c.get("ids", []) if isinstance(i, str)][:gate_mod.MAX_UNVERIFIED_IDS]
            why = ("the old tests pass only with the attempt's own support files" if c.get("outcome") == "support"
                   else "some old tests did not run at all against the new code")
            out += [f"- issue {line(name)} ({line(c.get('outcome'))}): {why}. {line(c.get('note', ''))}".rstrip(),
                    f"  test-side files it changed: {', '.join(files)}",
                    f"  {c.get('count', len(ids))} earlier test(s) not settled, for example: {', '.join(ids)}",
                    f"  show the change: `{diff_command(c['before'], c['after'], files)}`"]
    if changed:
        out += ["", "Test files of earlier issues that an attempt modified (their tests still pass on today's code; no verdict is needed, but read the change for a"
                    " weakened assertion: the next attempt is held to the new text, not to the old):"]
        for c in changed[-MAX_FROZEN_CASES:]:
            files = [line(f) for f in c["files"] if isinstance(f, str)]
            out.append(f"- issue {line(c.get('issue'))}: {', '.join(files)}; show it: `{diff_command(c['before'], c['after'], files)}`")
    return "\n".join(out)


def frozen_noted(state: dict, issue_name: str, check: gate_mod.FrozenCheck) -> None:
    """Keep, for the review and the report, what a committed attempt retired or moved and a backward run that could not say (the last
    MAX_FROZEN_NOTES lines, each `<issue number>: <what>`)."""
    notes = state.setdefault("frozen_notes", [])
    number = gate_mod.issue_key(issue_name)
    number = f"{int(number):03d}" if number.isdigit() else number
    notes.extend(f"{number}: {line(text)}"[:300] for text in check.lines())
    del notes[:-MAX_FROZEN_NOTES]


def frozen_note_lines(state: dict) -> list[str]:
    """The lines `$test_edits` of the review prompt gains: `- 003: retired tests/test_x.py::test_y (from 001; revises: 001)`. Data from a file:
    anything that is not a string is ignored."""
    notes = state.get("frozen_notes")
    return [f"- {line(n)}" for n in notes if isinstance(n, str)] if isinstance(notes, list) else []


def frozen_lines(state: dict) -> list[str]:
    """The report's block on the frozen tests: how many tests are frozen, how the attempts were judged, and the retirements, moves and
    inconclusive backward runs there were. Nothing for a build that recorded no ids. The state's values are data from a file."""
    kept = state.get("frozen_tests")
    ids = kept.get("ids") if isinstance(kept, dict) else None
    if not isinstance(ids, dict) or not ids:
        return []
    checks = state.get("frozen_checks") if isinstance(state.get("frozen_checks"), dict) else {}
    seen = [o for outcomes in checks.values() if isinstance(outcomes, list) for o in outcomes if isinstance(o, str)]
    rebuilt = state.get("frozen_rebuilt")
    out = ["", f"Frozen tests: {len(ids)} test ids from earlier issues are held to stay and pass"
           + (": " + ", ".join(f"{o} {seen.count(o)}" for o in ("ok", "first", "red", "support", "inconclusive") if seen.count(o)) if seen else ""), ""]
    if type(rebuilt) is int and rebuilt > 0:
        out += [f"The record was made again from HEAD {rebuilt} time(s) (there was none that described it): those tests have no issue that may change them."]
    out += frozen_note_lines(state)[:MAX_SHOWN_IDS]
    cases = sorted(frozen_cases(state).items())
    if cases:
        out += ["", "Attempts whose earlier tests could not all be run again (committed; each shown to the review, which had to judge it):"]
        out += [f"- {line(n)}: {line(c.get('outcome'))}, {c.get('count', '?')} test(s) not settled, files {', '.join(line(f) for f in c['files'][:5])}"
                f"; verdict: {line(c['verdict']) + ' (' + line(c.get('verdict_reason', ''))[:200] + ')' if c.get('verdict') else 'none yet'}" for n, c in cases[:MAX_SHOWN_IDS]]
    changed = state.get("frozen_changed")
    if isinstance(changed, list) and changed:
        out += ["", "Test files of earlier issues that an attempt modified (shown to the review):"]
        out += [f"- {line(c.get('issue'))}: {', '.join(line(f) for f in c['files'][:5])}" for c in changed[-MAX_SHOWN_IDS:]
                if isinstance(c, dict) and isinstance(c.get("files"), list)]
    return out


def frozen_findings(state: dict, verdicts: dict[str, tuple[str, str]], unjudged: list[str]) -> list[dict]:
    """The findings the verdicts on unverified cases make: `weakened` is a blocker whose issue may revise the issues that froze the tests (so the fix
    can put the expectation back), and a case the review gave no verdict for is a major one."""
    out: list[dict] = []
    cases = frozen_cases(state)
    for name, (verdict, reason) in sorted(verdicts.items()):
        if verdict != "weakened":
            continue
        c = cases[name]
        origins = [o for o in c.get("origins", []) if isinstance(o, str)][:MAX_REVISES]
        out.append(VerdictFinding({"severity": "blocker", "title": f"Earlier tests weakened by {Path(name).stem}",
                    "detail": f"The attempt at issues/{name} changed test files of earlier issues, and the review judges that they no longer pin what the earlier "
                              f"issues' criteria say: {reason} Put the expectation back: restore the earlier tests and their support code as the commit before "
                              f"that attempt had them ({diff_command(c['before'], c['after'], [f for f in c['files'] if isinstance(f, str)])}) and make the code "
                              "satisfy them.",
                    "evidence": reason, "revises": origins}))
    for name in unjudged:
        out.append({"severity": "major", "title": f"No verdict on the earlier tests of {Path(name).stem}",
                    "detail": f"The attempt at issues/{name} changed test files so that the tests of earlier issues could not all be run again on its code, and "
                              "the review gave no verdict on it. Put the earlier tests and their support code back as the commit before that attempt had them "
                              "and add what the issue needs beside them, so that the old tests run on the current code.",
                    "evidence": "the review was asked for a verdict on this case and gave none"})
    return out
