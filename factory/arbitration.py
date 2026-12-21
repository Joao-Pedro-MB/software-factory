"""Hidden-check arbitration and triage helpers: failure groups, renames and the constants they use.
Pure helpers; the sessions that arbitrate and triage stay in nodes."""
from __future__ import annotations

import hashlib
import itertools
import json
import math
import re
import stat
from pathlib import Path
from typing import Iterable
from . import holdout as hs, safefs
from .claims import fenced, one_block, withdrawn_issues
from .frozen import CITE_RE
from .issuefiles import CRITERION_RE


# ---------------------------------------------------------------- a disputed hidden scenario is arbitrated
# A scenario that fails, and that the review disputes with evidence, is not filed as an issue, so nothing could ever correct a scenario that is wrong,
# and nothing sent the work back when the reviewer is. One private session on the scenario writer's side of the wall (the writer's tree with the PRD:
# never the build's code) now says for each such scenario whether the scenario or the code is wrong (`factory/disputes.py` has the rest of the design).
# What the orchestrator does with the answer is checked by it, not believed: a corrected scenario must be valid, keep its id, fail on the tree that lacks
# the behaviour and pass on HEAD. The answer is a model's judgement.

HOLDOUT_ARBITER = {
    "type": "object",
    "properties": {"probes": {"type": "array", "description": "optional, in the FIRST answer only, at most three: commands the orchestrator runs on the build for you and shows you what they printed, "
                                                           "before you give your verdicts (then `verdicts` may be empty)",
                              "items": {"type": "object", "properties": {
                                  "id": {"type": "string", "description": "the id of the scenario the probe is for"},
                                  "cmd": {"type": "string", "description": "POSIX sh command, run as a scenario's is"},
                                  "stdin": {"type": "string"}, "files": {"type": "object", "description": "fixture files, path to text"}},
                                  "required": ["cmd"]}},
                   "verdicts": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "id": {"type": "string", "description": "the id of the scenario"},
            "verdict": {"type": "string", "enum": ["scenario", "code", "retire"], "description": "`scenario`: the scenario is wrong; `code`: the scenario is right and the build is wrong; `retire` (only for a scenario of kept behaviour, in a change whose `Changes:` line is not none): the change alters the behaviour the scenario checks"},
            "changes_quote": {"type": "string", "description": "for `retire`: the entry of the PRD's `Changes:` line that alters the behaviour the scenario checks, copied exactly"},
            "reason": {"type": "string", "description": "one or two sentences"},
            "step": {"type": "string", "description": "for `scenario`: which step of the scenario goes beyond or against the PRD (cmd, stdin, files or which expect key)"},
            "prd_words": {"type": "string", "description": "for `scenario`: an exact quote of the PRD: the words it goes beyond or against as ONE unbroken run copied character for character from the PRD text, never a paraphrase (a correction whose `prd_words` are not found in docs/PRD.md is refused); the nearest words when the PRD is silent"},
            "scenario": {"type": "object", "description": "for `scenario`: the corrected scenario, the same keys and the same id as the stored one"}},
        "required": ["id", "verdict", "reason"]}}},
    "required": ["verdicts"],
}
HOLDOUT_SHARED = {
    "type": "object",
    "properties": {
        "probes": HOLDOUT_ARBITER["properties"]["probes"],
        "shared": {"type": "boolean", "description": "true: the failing checks (some of them) share one mistake that lies in the scenarios; false: the build is wrong for them"},
        "reason": {"type": "string", "description": "one or two sentences: the shared mistake, or why the build is wrong"},
        "corrections": {"type": "array", "description": "when `shared`: a corrected scenario for every scenario that has the shared mistake", "items": {
            "type": "object", "properties": {
                "id": {"type": "string"}, "step": {"type": "string", "description": "which step of the scenario is wrong (cmd, stdin, files or an expect key)"},
                "prd_words": {"type": "string", "description": "an exact quote of the PRD: the words it goes beyond or against as ONE unbroken run copied character for character from the PRD text, never a paraphrase (a correction whose `prd_words` are not found in docs/PRD.md is refused); the nearest words when the PRD is silent"},
                "scenario": {"type": "object", "description": "the corrected scenario: the same keys and the same id as the stored one"}},
            "required": ["id", "step", "prd_words", "scenario"]}}},
    "required": [],
}


MAX_SHARED_TEXT = 90000        # characters of the cases of one pass
MAX_SHARED_SCENARIO = 3000     # characters of one scenario as stored, in a pass
MAX_SHARED_RUN = 1200          # characters of what one failing run printed, in a pass
MAX_ARBITER_PRD = 50000      # characters of the PRD the arbiter is shown
MAX_ARBITER_SCENARIO = 20000  # characters of one scenario as stored


def keep_private_logs(ctx, store: Path, node: str) -> None:
    """The logs of a session that was shown scenarios move into the store, as the writer's do: the workspace's run directory never holds one."""
    try:
        log_rel = safefs.rel(ctx._confine, ctx.log_dir)
        logs = [n for n, m in safefs.listdir(ctx._confine, log_rel) if n.endswith(f"-{node}.json") and stat.S_ISREG(m)]
    except OSError:
        logs = []
    if logs:
        (store / "logs").mkdir(parents=True, exist_ok=True)
    for lg in logs:
        try:
            (store / "logs" / safefs.fsname(lg)).write_bytes(safefs.read(ctx._confine, log_rel / lg, 64 * 1024 * 1024, clip=True))
        except OSError:
            pass
        try:
            safefs.remove(ctx._confine, log_rel / lg)
        except OSError:
            pass


MAX_RENAME_TRIES = 720   # pairings of fixtures with equal contents tried when a correction is read as a renaming (6! for six fixtures of one content)


def path_token(path: str) -> str:
    """The pattern of a fixture path as a whole token of a command: not part of a longer path or name, and either on its own or right after the fixture
    directory (`$HOLDOUT_TMP/`, `${HOLDOUT_TMP}/`)."""
    return r"(?:(?<=\$HOLDOUT_TMP/)|(?<=\$\{HOLDOUT_TMP\}/)|(?<![\w./-]))" + re.escape(path) + r"(?![\w./-])"


def renaming(old: dict, new: dict) -> bool:
    """Whether the corrected scenario `new` (as `hs.validate` keeps it) only renames the fixtures of the stored `old`: the same `expect` and `stdin`, a
    one-to-one pairing of the old fixture paths with the new ones in which each pair has the same contents and the same suffix, and a `cmd` that differs
    from the stored one exactly by putting each new path in place of its old one wherever the old one stands as a whole token. Nothing else may change: not
    a flag, not a pipe, not which file holds which content, not a file the command still reads under its old name."""
    same = lambda x, y: json.dumps(x, sort_keys=True) == json.dumps(y, sort_keys=True)   # noqa: E731
    if not same(new.get("expect"), old.get("expect")) or not same(new.get("stdin"), old.get("stdin")):
        return False
    was, now = old.get("files") or {}, new.get("files") or {}
    if not isinstance(was, dict) or not isinstance(now, dict) or len(was) != len(now) or not isinstance(old.get("cmd"), str):
        return False
    groups: dict[tuple, tuple[list[str], list[str]]] = {}
    for paths, side in ((was, 0), (now, 1)):
        for p, text in paths.items():
            groups.setdefault((text, Path(p).suffix), ([], []))[side].append(p)
    if any(len(a) != len(b) for a, b in groups.values()):
        return False
    tries = 1
    for a, _ in groups.values():
        tries *= math.factorial(len(a))
    if tries > MAX_RENAME_TRIES:
        return False
    ordered = sorted((p for a, _ in groups.values() for p in a), key=len, reverse=True)   # the longest first, so a path is never read as part of a longer one
    pattern = re.compile("|".join(f"(?P<p{i}>{path_token(p)})" for i, p in enumerate(ordered))) if ordered else None
    by_group = list(groups.values())
    for choice in itertools.product(*(itertools.permutations(b) for _, b in by_group)):
        to = {o: n for (a, _), perm in zip(by_group, choice, strict=True) for o, n in zip(a, perm, strict=True)}
        cmd = pattern.sub(lambda m, to=to: to[ordered[int(str(m.lastgroup)[1:])]], old["cmd"]) if pattern else old["cmd"]
        if cmd == new.get("cmd"):
            return True
    return False


def fixtures_only(old: dict, new: dict) -> bool:
    """Whether the corrected scenario `new` may be judged without a conclusive failure on a product build's scaffold: it only renames the fixtures of `old`
    (`renaming`), so it gives the program what the stored check gave it, under other names, and expects what it expected. A changed fixture content,
    `stdin` or `cmd` needs a conclusive failure there, as any other correction does."""
    return renaming(old, new)


MAX_HELD_ANSWER = 200_000   # characters of a review answer kept while the session is asked for a better one
MAX_FILED_FAILURES = 5   # hidden checks failing in one round that are filed one by one; more are grouped (`group_failures`)
FAIL_TOGETHER = ("These hidden checks fail together, so look for one cause they share before treating them one by one. Start from the PRD's own examples for "
                 "this story: run them against the program and see where they go wrong. Done when those hidden checks pass.")
MAX_AFTER_FIX = 12   # rounds of failing ids kept


def failing_together(failing: Iterable[str], run: int, gate_green: bool) -> bool:
    """Whether the hidden checks that would be filed as fix issues fail together on a build whose own gate is green: more than `MAX_FILED_FAILURES` of them (the
    threshold of the shared-cause pass) AND most of the checks the round ran (`2 * failing > run`, so a build that is simply unfinished, where only some fail, is
    not taken for it). The one rule that asks the shared-cause pass BEFORE any fix issue is filed, when the review disputed nothing."""
    n = len(set(failing))
    return bool(gate_green) and n > MAX_FILED_FAILURES and 2 * n > run


def checks_only_finding(f: dict, failing: Iterable[str], settled: Iterable[str]) -> bool:
    """Whether the finding `f`, which a review session wrote, has no ground but hidden checks that the arbiter corrected in this very round: it names failing
    checks (`holdout_ids`), every one of them is settled (corrected, failing on the tree that lacks the behaviour, passing on HEAD), and it carries nothing that
    would be a ground of its own: no place of the build (`path:line`) in its detail or evidence, no reopened issue, no tests, no `revises`, no PRD lines, not a
    refactoring. The orchestrator's own structural test, never a reading of what the finding says. A finding that fails any of it is filed as ever."""
    ids = [x for x in f.get("holdout_ids") or [] if isinstance(x, str)] if isinstance(f.get("holdout_ids"), list) else []
    failing, settled = set(failing), set(settled)
    if not ids or not all(x in failing and x in settled for x in ids):
        return False
    if any(f.get(k) for k in ("reopens", "tests", "revises", "prd_lines")) or f.get("kind") == "refactor":
        return False
    return not CITE_RE.search(f"{f.get('detail') or ''}\n{f.get('evidence') or ''}"[:20000])
TRIAGE_REASON = ("No one disputed this scenario and no fix has been tried for it yet: it failed in this round's run, and the orchestrator asks before it files "
                 "an issue for it. Judge it as any other case. Before a fix has been tried, a correction is taken only when it renames fixtures and nothing "
                 "else: the same contents under new names, its `cmd` changed only by putting the new names in place of the old ones, its `expect` and `stdin` "
                 "as stored; any other correction is held until a fix has been tried. `code` means an issue is filed for the build and the scenario is not "
                 "arbitrated again.")
AFTER_FIX_REASON = ("No one disputed this scenario. A fix was attempted for it (an issue was filed for this failing check, and it was committed as done or given up "
                    "with no code change) and the scenario still fails.")


def group_failures(findings: list[dict], failing: dict, rnd: int, by_story: bool) -> list[dict]:
    """The findings the orchestrator made of failing hidden checks, grouped: one for each PRD story (`US-<n>`; the other ids together) or one for all.
    Each lists its checks (ids and titles, as one finding for one check does), carries every id in `holdout_ids`, and opens with `FAIL_TOGETHER`."""
    buckets: dict[str, list[str]] = {}
    for f in findings:
        for sid in f.get("holdout_ids") or []:
            m = re.match(r"US-(\d+)\.", sid)
            buckets.setdefault(f"story US-{m.group(1)}" if by_story and m else "other checks" if by_story else "all stories", []).append(sid)
    out = []
    for key, ids in buckets.items():
        lines = "\n".join(f"- {sid}: {one_block(failing[sid]['title'], 120)}" for sid in ids if sid in failing)
        out.append({"severity": "major", "title": f"Hidden checks fail together: {key} ({len(ids)} checks)",
                    "detail": f"{FAIL_TOGETHER}\n\nThe failing hidden checks:\n{lines}",
                    "evidence": f"orchestrator holdout run, round {rnd}", "holdout_ids": ids})
    return out


def after_fix_cases(state: dict, rnd: int, failing: Iterable[str], statuses: dict[str, str]) -> list[dict]:
    """The scenarios that failed in the previous round's run as well and whose fix was tried since (an issue that names the scenario, `state["hidden_fix"]`,
    is `done` or `blocked`), as the cases `arbitrate_disputes` takes: `{id, reason, evidence, after_fix: True, summary}`. `summary` is the implement session's
    own last words about it, bounded: untrusted. Nothing for the first round."""
    before = (state.get("holdout_failed") or {}).get(str(rnd - 1)) if isinstance(state.get("holdout_failed"), dict) else None
    fixes = state.get("hidden_fix") if isinstance(state.get("hidden_fix"), dict) else {}
    summaries = state.get("fix_summary") if isinstance(state.get("fix_summary"), dict) else {}
    out = []
    for sid in sorted(failing):
        names = [n for n in fixes.get(sid, []) if isinstance(n, str) and statuses.get(n) in ("done", "blocked") and n not in withdrawn_issues(state)]
        if isinstance(before, list) and sid in before and names:
            said = next((summaries[n] for n in reversed(names) if summaries.get(n)), "")
            out.append({"id": sid, "reason": AFTER_FIX_REASON, "evidence": "", "after_fix": True, "summary": said})
    return out


def id_order(sid: str) -> list:
    """Ids in the order a person reads them (`US-1.2` before `US-1.10`)."""
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", sid)]


REASKED = ("## Your corrected scenarios were refused\n\nThe orchestrator refused the corrected scenario you gave for each case below, for the reason "
           "shown, before running it. Answer again for these scenarios only, once: either a complete corrected answer (verdict `scenario`, with `reason`, "
           "`step`, `prd_words` and the whole corrected `scenario`) that meets the rule the reason names, or verdict `code`, which withdraws the correction "
           "and leaves the scenario as it is stored. This answer is checked as the first was, and a second refusal is final. No probes are run.\n\n")


REASKED_RUN = ("## Your corrected scenarios were run and refused\n\nThe orchestrator ran the corrected scenario you gave for each case below and refused it, "
               "for the reason shown (the correction is shown as you gave it). Answer again for these scenarios only, once: either a complete corrected answer "
               "(verdict `scenario`, with `reason`, `step`, `prd_words` and the whole corrected `scenario`) that meets what the reason names, or verdict `code`, "
               "which withdraws the correction and leaves the scenario as it is stored. Do not soften a scenario to make it pass. This answer is checked as the "
               "first was (the same rules, then the run on the tree that lacks the behaviour and on HEAD), and a second refusal is final. No probes are run.\n\n")
REFUSED_ON_BASE = "the corrected scenario passes on the tree that lacks the behaviour: it would check nothing"
REFUSED_ON_HEAD = "the corrected scenario fails on HEAD"
BASE_ASK = ("The corrected scenario passes on the scaffold of the build, whose program may print nothing and exit 0 whatever its arguments, so it would check "
            "nothing. Answer with your correction plus a positive control, and nothing else changed: keep `files`, `stdin` and every expectation of your "
            "correction exactly as they are; the new `cmd` must be your `cmd` unchanged, then ` && `, then ONE control command whose output the PRD fixes. "
            "When the stored scenario asserts on what the program prints to stdout, send the control's output to stderr (`>&2`) or to a file under "
            "`$HOLDOUT_TMP` and assert it with an ADDED expectation (`stderr_contains`, `files`); otherwise `stdout_contains` may be added. Any other change is "
            "refused and the refusal is final. Or answer `code`, which withdraws the correction.")
HEAD_ASK = ("The corrected scenario fails on HEAD (the build). What it printed and returned there:\n{shown}\nAnswer with a corrected scenario again, or with "
            "`code` and the words of the PRD the build breaks (`prd_words`). Do not soften a scenario to make it pass: an expectation the PRD fixes stays.")


def triage_takes(old: dict, raw: object) -> bool:
    """Whether a triage before any fix may take the corrected scenario `raw` of the stored `old`: it only renames its fixtures (`renaming`: the same
    contents under new names, the command changed by those names alone, the same `expect` and `stdin`). Any other change (a flag, a pipe, a fixture's
    content, which file holds what) waits until a fix has been tried. A `raw` that is no valid scenario is not judged here: `dp.corrected` refuses it with
    its reason."""
    if not isinstance(raw, dict):
        return True
    try:
        new = hs.validate({"scenarios": [{**raw, "title": old.get("title", "")}], "uncovered": []}, 1)["scenarios"][0]
    except (ValueError, RecursionError, KeyError, TypeError):
        return True
    return renaming(old, new)


# ---------------------------------------------------------------- an independent reading of the PRD for a correction of what a check expects
# The mechanical rules a correction passes (a real quote of the PRD, the floor, fails without the behaviour, passes on HEAD) do not ask whether the quoted
# words SUPPORT the new expectation, and "passes on HEAD" is met by a correction that mirrors the build. So a correction that changes what is expected
# (anything `triage_takes` would not take) is stored only when a SEPARATE session, shown the PRD and the two candidates and nothing of the build or of the
# arbiter's reasons, chooses the new expectation. The session has no tools and runs on the cheapest model (`nodes.support_judged`).

HOLDOUT_SUPPORT = {
    "type": "object",
    "properties": {"verdicts": {"type": "array", "items": {
        "type": "object",
        "properties": {"id": {"type": "string", "description": "the criterion id of the case"},
                       "pick": {"type": "string", "enum": ["A", "B", "neither", "unclear"],
                                "description": "A or B: the candidate the PRD requires; `neither`: the PRD requires something else or contradicts both; `unclear`: the PRD does not decide between them"},
                       "reason": {"type": "string", "description": "one short line quoting the PRD words relied on"}},
        "required": ["id", "pick"]}}},
    "required": ["verdicts"],
}
MAX_SUPPORT_BATCH = 12         # corrections one support session judges; the others of the same answer are refused unjudged
MAX_SUPPORT_PRD = 60000        # characters of the PRD the support session is shown
MAX_SUPPORT_LINE = 2000        # characters of one PRD line kept when the PRD is cut
MAX_SUPPORT_CANDIDATE = 12000  # characters of one candidate shown; a candidate over it is not asked about
MAX_SUPPORT_FILE = 2000        # characters of one fixture file a candidate shows
MAX_SUPPORT_FILES = 8000       # characters of all the fixture files of one candidate
MAX_SUPPORT_RECORDS = 20       # support sessions kept in the state
SUPPORT_REFUSED = "an independent reading of the PRD did not choose the corrected expectation"
SUPPORT_UNAVAILABLE = ("the independent reading of the PRD that a correction of what is expected needs could not be had (no session could be paid for or it gave no usable answer), "
                       "so the correction was not taken")
SUPPORT_UNREADABLE = ("the two expectations could not be shown to an independent reading of the PRD so that they can be told apart (a candidate too long, or equal as shown), "
                      "so the correction was not taken")
SUPPORT_CAPPED = f"more corrections of what is expected than one independent reading judges ({MAX_SUPPORT_BATCH}); this one was not judged and was not taken"


def support_candidate(sc: dict, keys: set[str]) -> dict:
    """One candidate as the reader is shown it: the whole check as the scenario `sc` has it (`cmd`, `expect`, and `stdin` and `files` when either candidate has
    them, so both show the same keys), with every fixture file's NAME and CONTENT (a file cut at `MAX_SUPPORT_FILE` characters, and the files of one candidate at
    `MAX_SUPPORT_FILES` in all, say so in the text: a cut is marked)."""
    out: dict = {"cmd": sc.get("cmd") or "", "expect": sc.get("expect") or {}}
    if "stdin" in keys:
        out["stdin"] = sc.get("stdin") or ""
    if "files" in keys:
        files, room = {}, MAX_SUPPORT_FILES
        for name in sorted(sc.get("files") or {}):
            text = str((sc.get("files") or {})[name])
            shown = text[:max(0, min(MAX_SUPPORT_FILE, room))]
            room -= len(shown)
            files[name] = shown + (f"[... {len(text) - len(shown)} more character(s) not shown]" if len(shown) < len(text) else "")
        out["files"] = files
    return out


def support_parts(old: dict, new: dict) -> tuple[dict, dict]:
    """(the candidate of `old`, the candidate of `new`): the whole check each way, with the same keys."""
    keys = {k for sc in (old, new) for k in ("stdin", "files") if sc.get(k)}
    return support_candidate(old, keys), support_candidate(new, keys)


def support_new_is_a(sid: str, old_text: str, new_text: str) -> bool:
    """Whether the new expectation is shown as candidate `A`: the parity of the set bits of a stable hash of the id and the two canonical texts, so the order says nothing."""
    return int.from_bytes(hashlib.sha256(f"{sid}\n{old_text}\n{new_text}".encode("utf-8", "replace")).digest(), "big").bit_count() & 1 == 1


def support_case(sid: str, old: dict, new: dict) -> tuple[str | None, str]:
    """(the case as the support session is shown it, the label `A` or `B` of the NEW expectation); (None, "") when the two cannot be shown so that they can be told
    apart (a candidate over `MAX_SUPPORT_CANDIDATE` characters, or the two equal as shown): such a correction is not asked about. Neither candidate is called old or new."""
    mine, theirs = support_parts(old, new)
    dump = lambda x: json.dumps(x, indent=2, sort_keys=True, ensure_ascii=False)   # noqa: E731
    one, two = dump(mine), dump(theirs)
    if len(one) > MAX_SUPPORT_CANDIDATE or len(two) > MAX_SUPPORT_CANDIDATE or one == two:
        return None, ""
    new_a = support_new_is_a(sid, one, two)
    first, second = (two, one) if new_a else (one, two)
    text = (f"### {sid}\n\nAcceptance check of this criterion: {one_block(old.get('title'), 200)}\n\nCandidate A:\n{fenced(first)}\n\nCandidate B:\n{fenced(second)}")
    return text, "A" if new_a else "B"


SUPPORT_BUDGET_USD = 0.5   # what one reading of the PRD may cost when the configuration says nothing
SUPPORT_TIMEOUT_S = 300
SUPPORT_EFFORT = "low"


def support_settings(cfg: dict) -> dict:
    """What the session of the reading of the PRD (`holdout_support`) runs with: the configuration's own value for the node, else the default for a
    configuration that lacks it (the cheapest model: the one that prunes issues, else the one that ships, else the default; a small budget, a short timeout, low
    effort). A pure read: `load_config` writes these defaults into the configuration, and a configuration built without it is read through here. When the configuration
    names a model of another provider than Claude, the default is not that one (which may be a Claude model the operator never chose): it is the cheapest configured model that the rule of
    `judge_separation` allows against `implement` (`escalation.support_default`), when there is one."""
    from . import escalation   # escalation imports this module
    models = cfg.get("models") or {}
    default = escalation.support_default(cfg) if "holdout_support" not in models else None
    return {"model": models.get("holdout_support", default or models.get("issue_prune") or models.get("ship") or models.get("default", "")),
            "budget": (cfg.get("node_budget_usd") or {}).get("holdout_support", SUPPORT_BUDGET_USD),
            "timeout": (cfg.get("timeouts_s") or {}).get("holdout_support", SUPPORT_TIMEOUT_S),
            "effort": (cfg.get("effort") or {}).get("holdout_support", SUPPORT_EFFORT)}


def fill_support(cfg: dict) -> None:
    """Write `support_settings` into the tables of a configuration that lacks the node's keys (once, when the configuration is loaded)."""
    got = support_settings(cfg)
    cfg.setdefault("models", {}).setdefault("holdout_support", got["model"])
    cfg.setdefault("node_budget_usd", {}).setdefault("holdout_support", got["budget"])
    cfg.setdefault("timeouts_s", {}).setdefault("holdout_support", got["timeout"])
    cfg.setdefault("effort", {}).setdefault("holdout_support", got["effort"])


def support_prd(prd: str, ids: Iterable[str], limit: int = MAX_SUPPORT_PRD) -> str:
    """The PRD for the support session: the whole text when it fits `limit`; else the lines that carry one of the ids in full (each bounded), then the
    lines from the start while there is room, in their order, with a line saying how many lines were left out."""
    if len(prd) <= limit:
        return prd
    lines = prd.splitlines()
    # a scenario id is its criterion's id with a suffix (`US-1.2-empty` checks `US-1.2`), and a criterion id is matched whole, as the disputes do:
    # `US-1.1` is not found in a line that has only `US-1.10`
    needles = {m.group(0) if (m := CRITERION_RE.match(i)) else i for i in ids if i}
    found = [re.compile(r"(?<![A-Za-z0-9])" + re.escape(n) + r"(?!\d|\.\d)") for n in sorted(needles)]
    keep: set[int] = set()
    used = 0
    for at, text in enumerate(lines):
        if any(f.search(text) for f in found):
            used += min(len(text), MAX_SUPPORT_LINE) + 1
            keep.add(at)
    for at, text in enumerate(lines):
        if at not in keep and used + min(len(text), MAX_SUPPORT_LINE) + 1 <= limit - 200:
            used += min(len(text), MAX_SUPPORT_LINE) + 1
            keep.add(at)
    out: list[str] = []
    gap = 0
    for at, text in enumerate(lines):
        if at in keep:
            if gap:
                out.append(f"[... {gap} line(s) of the PRD left out here ...]")
                gap = 0
            out.append(text[:MAX_SUPPORT_LINE])
        else:
            gap += 1
    if gap:
        out.append(f"[... {gap} line(s) of the PRD left out here ...]")
    return "\n".join(out)[:limit]


def support_picks(out: object, ids: Iterable[str]) -> dict[str, str]:
    """{id: `A`, `B`, `neither` or `unclear`} for the ids of `ids` the answer `out` gave a usable pick for. An id answered twice with different picks is `unclear`;
    anything else (a missing id, another id, a pick that is none of the four) gives nothing, and code treats that as not chosen."""
    rows = out.get("verdicts") if isinstance(out, dict) else None
    wanted, got = set(ids), {}
    for row in rows if isinstance(rows, list) else []:
        sid = row.get("id") if isinstance(row, dict) else None
        pick = row.get("pick") if isinstance(row, dict) else None
        if not isinstance(sid, str) or sid not in wanted or pick not in ("A", "B", "neither", "unclear"):
            continue
        got[sid] = "unclear" if sid in got and got[sid] != pick else pick
    return got
