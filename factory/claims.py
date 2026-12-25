"""Conflicts, claims and lineages between issues and findings: parsing, routing and reports.
Pure rules over issue files and the state; judging a claim stays in nodes."""
from __future__ import annotations

import re
from typing import Callable, Iterable
from . import gate as gate_mod, safefs
from .frozen import CITE_RE, MAX_REVISES, named_origins, review_revises
from .issuefiles import FENCE_RE, MAX_COVERS, MAX_SHOWN_IDS, table_cell


def mentioned_criteria(entries: list[str], required: list[str]) -> list[str]:
    """The PRD criteria (and only those) that appear as an id in some entry, in the PRD's order. The entries are the
    holdout writer's own words: nothing of them is kept but which required ids they name."""
    text = "\n".join(entries)
    named = {m.group(0) for m in re.finditer(r"(?<![A-Za-z0-9])US-\d{1,3}\.\d{1,3}(?!\.?\d)", text)}
    return [c for c in required if c in named]


MAX_CONFLICT_EXPLANATION = 500   # characters of an implementer's conflict explanation that are kept
MAX_CONFLICT_EVIDENCE = 800
MAX_CONFLICT_REASON = 800        # the reviewer's reason for refuting one
MAX_CONFLICTS_SHOWN = 20         # claimed conflicts put in front of the reviewer at once


def one_block(value: object, limit: int) -> str:
    """Text a session wrote as a single bounded line: printable characters only, whitespace collapsed."""
    text = "".join(c if c.isprintable() else " " for c in safefs.text(value if isinstance(value, str) else ""))
    return " ".join(text.split())[:limit]


_ESCAPE_RE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?|\x1b\[[0-?]*[ -/]*[@-~]|\x1b[@-_]?")   # a whole terminal sequence, not its first character only
# What would act where a reason is shown (Markdown, HTML, a forge, a chat). Each replacement stays inert wherever the line is cut afterwards, which a pair of
# backticks would not.
_INERT = ((re.compile("`"), "'"), (re.compile(r"\["), "("), (re.compile(r"\]"), ")"), (re.compile(r"<(?=[A-Za-z!/?])"), "< "), (re.compile(r"&(?=#?\w+;)"), "& "),
          (re.compile(r"@(?=\S)"), "@ "), (re.compile(r"#(?=\d)"), " no. "), (re.compile(r"(?i)\bGH-(?=\d)"), "GH "), (re.compile("://"), ": //"),
          (re.compile(r"(?i)www\."), "www ."))


def plain_text(value: object, limit: int) -> str:
    """`one_block` with the terminal sequences taken out whole."""
    return one_block(_ESCAPE_RE.sub(" ", value) if isinstance(value, str) else "", limit)


def idea_claims_on(state: dict) -> bool:
    """Whether a review may claim that the PRD disagrees with the idea, and what is left unsettled of it makes the run partial (`idea_quote`, the amendment, the
    issue filed after it, the partial reasons and the prompts' words). New builds only: a change run is as it was. The one place that switches it."""
    return not state.get("change")


def title_line(value: object, limit: int = 120) -> str:
    """A session's title as it may stand in a partial reason: one printable line that opens no heading, link, image, tag, mention or closing reference."""
    text = plain_text(value, 4 * limit)
    for rx, new in _INERT:
        text = rx.sub(new, text)
    return " ".join(text.split())[:limit].rstrip()


def fenced(text: str) -> str:
    """Text as a code fence that its own backticks cannot close."""
    fence = "`" * max(3, max((len(m) for m in re.findall(r"`+", text)), default=0) + 1)
    return f"{fence}\n{text}\n{fence}"


def conflict_text(c: dict) -> str:
    """One claimed conflict as fenced data: for the issue's factory note, the review prompt and the report."""
    return fenced(f"criterion: {c.get('criterion') or '(none of the PRD criteria)'}\n"
                  f"explanation: {c.get('explanation', '')}\nevidence: {c.get('evidence', '')}")


MAX_STAGE_FAILURE = 1500   # characters of a gate failure kept with a claim, from its end (the part that names the rule)


GATE_WINS = ("Where a line of an issue's Interfaces section or a signature of the PRD's technical design cannot hold under a gate stage's rule (a type its layer may not import, "
             "a name the linter refuses), the stage's rule stands: the stage commands and their configuration are the factory's and cannot be changed, and the nearest form the "
             "rule allows is the right one. That is not a spec conflict and not a reason to report the issue as not done. Do the issue in that form, and say in your report which "
             "line you deviated from and why: the issue is done when its acceptance criteria hold and the gates are green.")


def gate_claim_feedback(stage: str, claim: dict) -> str:
    """The failure text of an attempt that ended in a claim about a gate stage's rule and no PRD criterion: not a spec conflict, so the issue is not blocked
    and its work is not discarded; the next attempt is told which side wins."""
    return (f"Your last attempt reported a spec conflict, but it names no acceptance criterion and what it is about is the gate's `{stage}` stage, not the PRD. "
            f"{GATE_WINS}\n\nWhat you reported:\n{conflict_text(claim)}")


def refuted_stage_detail(old: str, reason: str, stage: str) -> str:
    """The text of the issue that files a refuted claim again, when the claim was about a gate stage: the rule stands, the code must satisfy it."""
    return (f"The implementer gave up on issues/{old} claiming a spec conflict, but what it names is the gate's `{stage}` stage, not the PRD; the review refutes it: "
            f"{reason or '(no reason given)'} The `{stage}` stage's rule stands and the code must satisfy it: the stage commands and their configuration are the factory's "
            f"and cannot be changed, a comment cannot waive a rule, and this is not a spec conflict, so do not report it as one. Work from the stage's own failure "
            f"under Evidence: change the code until the `{stage}` stage passes, then do what issues/{old} asks for, except where one of its lines (an Interfaces signature, "
            f"say) cannot hold under the `{stage}` stage's rule: that line is not asked for as written, the nearest form the rule allows is right, and your report says which "
            f"line you deviated from and why. The issue's work was discarded and is still to do.")


MAX_REFILES = 2   # times an issue and its replacements are filed again in all, by any road
FINDING_SOURCE_RE = re.compile(r"^source[ \t]*:[ \t]*review round \d+ \((?:blocker|major|minor)\)[ \t]*$", re.M)   # the line of an issue made from a finding
PRD_CITE_RE = re.compile(r"(?<![\w./-])docs/PRD\.md:([1-9]\d{0,5})\b")
CAUSES = ("prd", "issue", "test")


def lineage_of(state: dict, name: str) -> list[str]:
    """The issues `name` was filed again from, nearest first: through `state["refiled"]` (old -> its replacement: a refuted conflict, a conflict about
    tests, the issue's cause, an amendment, an amendment that left the PRD as it was) and `state["follows"]` (an issue made from a `Not closed` answer ->
    the issue it follows). Read from the state, so every entry is checked and a cycle ends it."""
    parents: dict[str, str] = {}
    refiled = state.get("refiled")
    for old, new in refiled.items() if isinstance(refiled, dict) else []:
        if isinstance(old, str) and isinstance(new, str):
            parents.setdefault(new, old)
    follows = state.get("follows")
    for new, old in follows.items() if isinstance(follows, dict) else []:
        if isinstance(old, str) and isinstance(new, str):
            parents.setdefault(new, old)
    out: list[str] = []
    cur = name
    while cur in parents and parents[cur] not in out and parents[cur] != name and len(out) < 50:
        cur = parents[cur]
        out.append(cur)
    return out


def lineage_full(state: dict, name: str) -> bool:
    """Whether the issue is the last one of its lineage: it and its predecessors were filed again `MAX_REFILES` times already."""
    return len(lineage_of(state, name)) >= MAX_REFILES


def lineage_root(state: dict, name: str) -> str:
    chain = lineage_of(state, name)
    return chain[-1] if chain else name


def withdrawn_issues(state: dict) -> set[str]:
    """The issues whose finding the review took back (`state["withdrawn"]`): in no count of blocked issues, not asked about, not filed again."""
    raw = state.get("withdrawn")
    return {n for n in raw if isinstance(n, str)} if isinstance(raw, dict) else set()


def corrected_findings(state: dict) -> dict[str, dict]:
    """The issues a review wrote (a finding that named a failing hidden check and described a defect of its own) whose hidden check the arbiter then found wrong and
    rewrote (`state["check_corrected"]`): {issue: {round, checks, judged?}}. Not withdrawn with the check, as an issue only the orchestrator made for it is: it counts
    until a review round judges that it no longer stands (`judged`: {round, result: "withdrawn" | "stands"}). The state is read back from disk, so it is data."""
    raw = state.get("check_corrected")
    out: dict[str, dict] = {}
    for n, e in (raw.items() if isinstance(raw, dict) else []):
        if isinstance(n, str) and isinstance(e, dict):
            out[n] = {"round": e.get("round") if isinstance(e.get("round"), int) else 0,
                      "checks": [c for c in e.get("checks") or [] if isinstance(c, str)][:MAX_SHOWN_IDS * 5] if isinstance(e.get("checks"), list) else [],
                      **({"judged": e["judged"]} if isinstance(e.get("judged"), dict) else {}), **({"dropped": True} if e.get("dropped") is True else {}),
                      **({"held_round": e["held_round"]} if isinstance(e.get("held_round"), int) else {}), **({"held": True} if e.get("held") is True else {})}
    return out


def awaiting_rejudgement(state: dict) -> dict[str, list[str]]:
    """{issue: its corrected checks} for the issues of `corrected_findings` that no review round has judged yet and that are not withdrawn or filed again: they count,
    and the next review round is asked about them."""
    gone = withdrawn_issues(state) | ({x for x in state["refiled"] if isinstance(x, str)} if isinstance(state.get("refiled"), dict) else set())
    return {n: e["checks"] for n, e in corrected_findings(state).items() if "judged" not in e and n not in gone}


def awaiting_kept(state: dict) -> list[str]:
    """The issues closed on a kept test alone (`state["kept_closed"]`) that no review round has answered yet and that are not withdrawn or filed again: they count (a
    finding nobody judged does not disappear), and the next review round is asked about them, once more when the first answer is none (`state["kept_held"]`)."""
    raw = state.get("kept_closed")
    answered = {x for x in state.get("review_answered") or [] if isinstance(x, str)} if isinstance(state.get("review_answered"), list) else set()
    gone = withdrawn_issues(state) | ({x for x in state["refiled"] if isinstance(x, str)} if isinstance(state.get("refiled"), dict) else set())
    return [n for n in dict.fromkeys(raw) if isinstance(n, str) and n not in answered and n not in gone] if isinstance(raw, list) else []


def cited_frozen_files(text: str, frozen: dict[str, dict] | None) -> list[str]:
    """The files cited in `text` as `path:line` that declare a frozen test."""
    if not isinstance(frozen, dict) or not isinstance(text, str):
        return []
    return [x for x in dict.fromkeys(m.group(1) for m in CITE_RE.finditer(text[:20000])) if any(gate_mod.file_of(i) == x for i in frozen)][:MAX_REVISES]


MIN_WITHDRAWAL_WORDS = 4   # consecutive words of the cited line that the reason must repeat (the whole line when it has fewer)


def prd_line_quoted(prd_text: object, number: int, said: str) -> bool:
    """Whether line `number` (from 1) of the PRD is a line of a criterion or a rule (not blank, not a heading, not a fence or a line inside one, not a rule of
    a table or a thematic break) and `said` repeats words of it: at least MIN_WITHDRAWAL_WORDS consecutive words, or all of them when the line has fewer. A
    line that exists says nothing about the finding unless the reviewer shows which of its words the finding contradicts."""
    if not isinstance(prd_text, str) or not isinstance(number, int) or number < 1:
        return False
    fence = ""
    lines = prd_text.splitlines()
    if number > len(lines):
        return False
    for at, raw in enumerate(lines[:number]):
        if m := FENCE_RE.match(raw):
            fence = "" if fence == m.group(1) else (fence or m.group(1))
            if at == number - 1:
                return False
    line = lines[number - 1]
    if fence or not line.strip() or line.lstrip().startswith("#") or not re.search(r"[A-Za-z0-9]", line):
        return False

    def words(t: str) -> list[str]:
        return [w for w in (x.strip(".,;:!?()[]`*_\"'|").lower() for x in t.split()) if w]
    have, mine = words(line), words(said)
    need = min(MIN_WITHDRAWAL_WORDS, len(have))
    if need < 2:
        return False
    runs = {tuple(have[i:i + need]) for i in range(len(have) - need + 1)}
    return any(tuple(mine[i:i + need]) in runs for i in range(len(mine) - need + 1))


def conflict_route(v: dict, claim: dict, *, root_text: str, prd_text: str, record: dict | None, done_names: Iterable[str],
                   owner: Callable[[str], bool] | None = None, base: bool = False) -> dict:
    """What the review's word on a confirmed claim adds to the conflict's record, and so where the conflict goes. Pure; the caller has checked that the
    verdict confirms. Always `verdict: confirmed` and the reason; then, only when the cause holds up:
    - `cause: test` and `origins` (the done issues, or `scaffold`, that froze the tests of the cited file): the issue is filed again with `revises` for them.
      The citation is `path:line` of a file that declares frozen tests, in the verdict's `test`, then in its evidence; and with no cause given, or
      none valid, one that the claim or the verdict cites is the same (an implementer or a reviewer that names the earlier test has named the cause);
    - a change run with no stack (`record` None, `owner` says which paths are the owner's test files): the cited test is one of the owner's, and with the
      grant of the PRD's `Changes:` (`base`) the issue is filed again with `revises: [base]` (`origins: [base]`); without it the PRD must gain the behaviour
      first: the conflict is the amend road's (`cause: prd`, `changes_gap`), and the amend session is told so;
    - `cause: issue`: the issue is filed again with the PRD deciding; when the root of the issue's lineage was made from a finding and the verdict's
      evidence cites a line of docs/PRD.md that is inside a criterion or a rule (not a heading, a blank line or a fence) and the reason or the evidence
      repeats words of that line (`prd_line_quoted`), `withdrawn: true`: the finding is taken back instead;
    - `cause: prd`: the conflict as it always was (`amend`).
    Anything else is the confirmed conflict as it always was."""
    reason = one_block(v.get("reason"), MAX_CONFLICT_REASON)
    proof = one_block(v.get("evidence"), MAX_CONFLICT_EVIDENCE)
    out: dict = {"verdict": "confirmed", "verdict_reason": reason}
    cause = v.get("cause") if v.get("cause") in CAUSES else ""
    claim = claim if isinstance(claim, dict) else {}
    if cause in ("", "test"):
        cites = " ".join([one_block(v.get("test"), 300), proof, reason] + ([one_block(claim.get("explanation"), MAX_CONFLICT_REASON), one_block(claim.get("evidence"), MAX_CONFLICT_EVIDENCE)] if not cause else []))
        if record is None and owner is not None:   # a change run with no stack: the earlier tests are the owner's files
            mine = [m.group(1) for m in CITE_RE.finditer(cites[:20000]) if owner(m.group(1))]
            if mine:
                return {**out, "cause": "test", "origins": [gate_mod.BASE_ORIGIN]} if base else {**out, "cause": "prd", "changes_gap": True}
        files = cited_frozen_files(cites, record)
        origins = review_revises(sorted(named_origins(record, files)), done_names) if files else []
        if origins:
            return {**out, "cause": "test", "origins": origins}
        if cause == "test":
            return out
    if cause == "issue":
        if FINDING_SOURCE_RE.search(str(root_text or "").split("\n---", 1)[0]):
            cited = [int(m.group(1)) for m in PRD_CITE_RE.finditer(proof)]
            if any(prd_line_quoted(prd_text, n, f"{reason} {proof}") for n in cited):
                return {**out, "cause": "issue", "withdrawn": True, "verdict_evidence": proof}
            return out
        return {**out, "cause": "issue"}
    if cause == "prd":
        return {**out, "cause": "prd"}
    return out


def pending_conflicts(state: dict) -> list[tuple[str, dict]]:
    """The claims no reviewer has judged yet that one review round deals with: the first MAX_CONFLICTS_SHOWN by issue
    name. Both what the reviewer is shown and whose verdicts are accepted come from here, so they are the same set."""
    return sorted(((n, c) for n, c in state.get("conflicts", {}).items() if not c.get("verdict")),
                  key=lambda x: x[0])[:MAX_CONFLICTS_SHOWN]


def conflict_report(state: dict) -> str:
    """The claims no reviewer has judged yet, labelled as what they are, for the review prompt."""
    pending = pending_conflicts(state)
    if not pending:
        return "(none)"
    return "\n\n".join(f"Issue {table_cell(n)}:\n{conflict_text(c)}" for n, c in pending)


PLAIN_ENTRY_RE = re.compile(r"[A-Za-z0-9._-]{1,24}")   # an entry of `covers` that a message may quote


def shown_ids(ids: list[str]) -> str:
    return ", ".join(ids[:MAX_SHOWN_IDS]) + (f" and {len(ids) - MAX_SHOWN_IDS} more" if len(ids) > MAX_SHOWN_IDS else "")


def plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


MAX_ISSUES_NAMED = 6   # issue files a failure message names one by one; the rest are counted


def covers_sentences(unknown_in: dict[str, list[str]], named_in: dict[str, list[str]], over: dict[str, int]) -> list[str]:
    """What is wrong with the `covers` of the issues, one plain sentence per problem and per issue: the file (`issues/<name>`), what is wrong with
    it and what to write instead. At most MAX_ISSUES_NAMED files are named for each kind of problem and the others are counted."""
    out: list[str] = []

    def add(kind: dict, say) -> None:
        for name in sorted(kind)[:MAX_ISSUES_NAMED]:
            out.append(say(f"issues/{name}", kind[name]))
        if len(kind) > MAX_ISSUES_NAMED:
            out.append(f"{len(kind) - MAX_ISSUES_NAMED} more issue(s) have the same problem.")
    add(over, lambda f, n: f"{f} lists {n} entries in `covers`, and an issue may list at most {MAX_COVERS}: "
                           f"list only the criteria this issue delivers and move the others to an issue of their own.")
    add(unknown_in, lambda f, ids: f"{f} lists {plural(len(ids), 'id', 'ids')} in `covers` that docs/PRD.md does not have ({shown_ids(ids)}): "
                                   f"write only criterion ids that are in docs/PRD.md.")
    add(named_in, lambda f, es: f"{f} has {plural(len(es), 'entry', 'entries')} in `covers` that {'is' if len(es) == 1 else 'are'} not "
                                f"{'a criterion id' if len(es) == 1 else 'criterion ids'} ({shown_ids(es)}): write each as `US-<story>.<n>`, for example `US-1.2`.")
    return out
