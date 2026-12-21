"""Hidden scenarios that a review disputed, settled by an arbiter.

A hidden scenario that fails, and that the review disputes with evidence, used to stay disputed for ever: nobody could correct a scenario that
was wrong, and nothing sent the work back when the reviewer was. An arbiter (one private session on the scenario writer's side of the wall, which
never sees the build's code) now says for each such scenario whether the scenario is wrong (`scenario`, and it writes the corrected one) or the
code is (`code`: the dispute is overruled and the scenario is filed like one nobody disputed). This module holds what needs no session: the record
beside the store, the reading of the answer, the check of a corrected scenario, the records the state keeps and the report's lines. `nodes`
runs the session and the scenarios.

The wall: a scenario's text, the arbiter's reasons and the output of a run stay in the store's directory (`arbitrations.json`, `logs/`); the state,
the events and the report get ids, verdicts and counts only (`records`).
"""
from __future__ import annotations

import difflib
import hashlib
import json
import re
from collections.abc import Iterable
from pathlib import Path

from . import holdout as hs, safefs
from .issuefiles import CRITERION_RE

MAX_ARBITRATIONS = 5     # scenarios arbitrated in one run, whatever the rounds
MAX_RUN_TEXT = 3000      # characters of what a failing run printed, per scenario, shown to the arbiter
MAX_REASON = 600         # characters of a reason kept beside the store
MAX_STEP = 300           # characters of the step and of the words of the PRD named
LOG = "arbitrations.json"
SHARED = "shared.json"   # the shared-cause passes of the run: what each judged (ids, counts and the mechanical reasons of refusals)
MAX_SHARED_PASSES = 2    # shared-cause passes in a run, one a round at most
MAX_SHARED_ROWS = 100    # corrections of shared-cause passes kept in the record, besides the `2 * MAX_ARBITRATIONS` of single arbitrations
PROBES = "probes.json"   # what an arbiter's probes were and printed: beside the record, never in the state
MAX_PROBES = 3           # probes an arbiter may ask for in the first answer of an arbitration
VERDICTS = ("scenario", "code", "retire")
NONE = "none"            # an arbitration that gave no usable answer (the session failed, or its answer was not the schema)
MAX_LOG_BYTES = 1_000_000
MAX_TRIAGE_SESSIONS = 2  # triage sessions in a run: failing hidden checks judged before any fix issue is filed for them (`nodes.triage_failing`)
TRIAGE_DEFERRED = ("held until a fix has been tried: before any fix only a correction that renames fixtures and nothing else (the same contents under new "
                   "names, the command changed only by those names, the expectations and stdin as stored) is taken, and this one changes more")


def one_line(x: object, limit: int) -> str:
    """Text as one short printable line (white space collapsed)."""
    text = x if isinstance(x, str) else ""
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())[:limit]


def digest(scenario: dict) -> str:
    """What identifies a scenario's text: the hash of its canonical JSON."""
    return hashlib.sha256(json.dumps(scenario, sort_keys=True).encode("utf-8", "replace")).hexdigest()


# ---- the record beside the store: the owner's, and the truth the state is made from

def read_log(store: Path | None) -> list[dict]:
    """The arbitrations of this run as the store's record has them, oldest first, each id once, at most twice the cap. A missing or damaged file is nothing."""
    if store is None:
        return []
    try:
        path = Path(store) / LOG
        if not path.is_file() or path.stat().st_size > MAX_LOG_BYTES:
            return []
        raw = json.loads(path.read_text())
    except (OSError, ValueError, RecursionError):
        return []
    rows = raw.get("arbitrations") if isinstance(raw, dict) else None
    out: list[dict] = []
    for e in rows if isinstance(rows, list) else []:
        sid = e.get("id") if isinstance(e, dict) else None
        if (not isinstance(sid, str) or not hs.ID_RE.fullmatch(sid) or e.get("verdict") not in (*VERDICTS, NONE)
                or any(x["id"] == sid and x["shared"] == (e.get("shared") is True) and x["triage"] == (e.get("triage") is True) for x in out)):   # each id once in each lane: a pass may correct what a single arbitration answered `code`, and a check triaged before any fix may be arbitrated once after one
            continue
        settled = e.get("settled")
        out.append({"id": sid, "verdict": e["verdict"], "settled": settled if isinstance(settled, bool) else None,
                    "retire": e.get("retire") is True, "after_fix": e.get("after_fix") is True, "interrupted": e.get("interrupted") is True,
                    "old_digest": e["old_digest"] if isinstance(e.get("old_digest"), str) else "",
                    "new": e["new"] if isinstance(e.get("new"), dict) and settled is None else None, "round": e["round"] if isinstance(e.get("round"), int) and not isinstance(e.get("round"), bool) else 0,
                    "digest": e["digest"] if isinstance(e.get("digest"), str) else "", "unchecked": e.get("unchecked") is True,
                    "reason": one_line(e.get("reason"), MAX_REASON), "step": one_line(e.get("step"), MAX_STEP),
                    "prd_words": one_line(e.get("prd_words"), MAX_STEP), "refused": one_line(e.get("refused"), MAX_REASON),
                    "shared": e.get("shared") is True, "reasked": e.get("reasked") is True, "triage": e.get("triage") is True,
                    "deferred": e.get("deferred") is True})
        if (len([x for x in out if not x["shared"] and not x["triage"]]) >= 2 * MAX_ARBITRATIONS
                or len(out) >= 2 * MAX_ARBITRATIONS + MAX_SHARED_ROWS + MAX_TRIAGE_SESSIONS * MAX_ARBITRATIONS):
            break
    return out


def _ids(x: object, limit: int) -> list[str]:
    return [i for i in x if isinstance(i, str) and hs.ID_RE.fullmatch(i)][:limit] if isinstance(x, list) else []


def kept_passes(passes: list[dict]) -> list[dict]:
    """The passes in their order: at most `MAX_SHARED_PASSES` of the dispute road and one asked first (which has a count of its own)."""
    out, plain, first = [], 0, 0
    for p in passes:
        if p["first"]:
            first += 1
            if first > 1:
                continue
        else:
            plain += 1
            if plain > MAX_SHARED_PASSES:
                continue
        out.append(p)
    return out


def read_shared(store: Path | None) -> dict:
    """`{"passes": [...], "code": [ids]}` as the record of the shared-cause passes has them (`passes`: {round, verdict, shown, also, corrected, refused, probes};
    `code`: the ids a pass found right, which are not arbitrated singly). A missing or damaged file is nothing."""
    empty = {"passes": [], "code": [], "reasked": []}
    try:
        path = Path(store) / SHARED if store is not None else None
        raw = json.loads(path.read_text()) if path is not None and path.is_file() and path.stat().st_size <= MAX_LOG_BYTES else None
    except (OSError, ValueError, RecursionError):
        return empty
    if not isinstance(raw, dict):
        return empty
    passes = []
    for p in raw.get("passes") if isinstance(raw.get("passes"), list) else []:
        if not isinstance(p, dict) or p.get("verdict") not in ("shared", "code", "none", "pending") or type(p.get("round")) is not int:
            continue
        refused = p.get("refused") if isinstance(p.get("refused"), dict) else {}
        passes.append({"round": p["round"], "verdict": p["verdict"], "shown": p["shown"] if type(p.get("shown")) is int else 0,
                       "also": _ids(p.get("also"), 60), "corrected": _ids(p.get("corrected"), 100),
                       "refused": {i: one_line(w, MAX_REASON) for i, w in list(refused.items())[:100] if isinstance(i, str) and hs.ID_RE.fullmatch(i)},
                       "probes": p["probes"] if type(p.get("probes")) is int else 0,
                       "ids": _ids(p.get("ids"), 100), "first": p.get("first") is True})   # ids: for a pass asked first, the checks whose corrections it took (none in a record from before); first: asked before any fix issue
    return {"passes": kept_passes(passes), "code": _ids(raw.get("code"), 200),
            "reasked": _ids(raw.get("reasked"), 500)}


def write_shared(store: Path, record: dict) -> None:
    """The record of the shared-cause passes, replaced whole and atomically. The ids asked about once more (`reasked`: ids only) are never lost by a write
    that does not name them."""
    store = Path(store)
    store.mkdir(parents=True, exist_ok=True)
    record = {**record, "reasked": sorted({*_ids(record.get("reasked"), 500), *read_shared(store)["reasked"]})[:500]}
    safefs.atomic_write(store / SHARED, json.dumps(record, indent=2))


def add_reasked(store: Path, ids: Iterable[str]) -> None:
    """Note, before the session is asked, the ids of the corrections of a shared-cause pass that the arbiter is asked about once more (their entries are
    dropped from the record when they stay refused, so the record of the pass keeps that they were asked): ids only."""
    record = read_shared(store)
    write_shared(store, {**record, "reasked": [*record["reasked"], *ids]})


def write_log(store: Path, entries: list[dict]) -> None:
    """The record, replaced whole and atomically (a kill leaves the old file or the new one)."""
    store = Path(store)
    store.mkdir(parents=True, exist_ok=True)
    safefs.atomic_write(store / LOG, json.dumps({"arbitrations": entries}, indent=2))


def settle_pending(store: Path, entries: list[dict]) -> list[dict]:
    """The entries with no `pending` left: an entry that was written before its scenario went into the store (`settled` None) is settled when the
    store has that scenario now (its digest), and unsettled when it does not (the write never happened, or something replaced the scenario since)."""
    pending = [e for e in entries if e["settled"] is None]
    if not pending:
        return entries
    stored = (hs.load(store) or {}).get("scenarios") or []
    have = {sc.get("id"): digest(sc) for sc in stored if isinstance(sc, dict)}
    for e in pending:
        if e.get("retire"):   # a retirement is settled when the scenario is out of the store
            e["settled"] = e["id"] not in have
        elif bool(e["digest"]) and have.get(e["id"]) == e["digest"]:
            e["settled"] = True
        elif (isinstance(e.get("new"), dict) and digest(e["new"]) == e["digest"] and e.get("old_digest") and have.get(e["id"]) == e["old_digest"]
              and e["new"].get("id") == e["id"]):
            # the kill came between the record and the store write, the store still has the scenario as it was and the record has the corrected one whole
            # (it was accepted before the record was written): the write is finished
            data = hs.load(store) or {}
            data["scenarios"] = [e["new"] if isinstance(sc, dict) and sc.get("id") == e["id"] else sc for sc in data.get("scenarios", [])]
            hs.save(store, data)
            e["settled"] = True
        else:
            e["settled"], e["interrupted"] = False, True   # the scenario cannot be rebuilt from the record, or the store holds something else: the check stands as it was
        e.pop("new", None), e.pop("old_digest", None)
    write_log(store, entries)
    return entries


def records(entries: list[dict]) -> list[dict]:
    """What the state keeps of the arbitrations: id, verdict and whether the dispute is settled (and `unchecked` when the rewrite could not be shown to
    fail without the behaviour). Nothing else."""
    return [{"id": e["id"], "verdict": e["verdict"], "settled": e["settled"] is True, **({"unchecked": True} if e.get("unchecked") else {}),
             **({"interrupted": True} if e.get("interrupted") and e["settled"] is not True else {}),
             **({"after_fix": True} if e.get("after_fix") else {}), **({"shared": True} if e.get("shared") else {}),
             **({"triage": True} if e.get("triage") else {}), **({"deferred": True} if e.get("deferred") else {})} for e in entries]


def quoted(quote: object, header: str) -> bool:
    """Whether `quote` (at least 3 characters) is a real piece of the `Changes:` line `header`, white space aside: the entry the arbiter says alters the behaviour."""
    q, h = one_line(quote, MAX_STEP), one_line(header, 2000)
    return len(q) >= 3 and h.startswith("Changes:") and q in h[len("Changes:"):]


def ruled(entry: dict) -> bool:
    """Whether an entry of the record is the one ruling a check gets in a run. A single arbitration and a shared-cause pass are; a triage before any fix
    is (`triage`) only when it settled the check or answered `code`: no answer, a refused correction or one held until a fix was tried (`deferred`)
    leaves the check to the roads after a fix, once."""
    return not entry.get("triage") or entry["verdict"] == "code" or entry["settled"] is True


def overruled(entry: dict | None) -> bool:
    """Whether an earlier arbitration decided that the scenario's failure is the code's: the arbiter said `code`, or it rewrote the scenario and the
    rewritten one fails again (the build has moved since)."""
    return entry is not None and (entry["verdict"] == "code" or (entry["verdict"] == "scenario" and entry["settled"] is True))


# ---- the probes

def probe_scenarios(out: object) -> list[dict]:
    """The probes the first answer of an arbiter asks for, at most `MAX_PROBES`: `{n, for, scenario, problem}`. A probe is a scenario without `expect` (`cmd`,
    optional `stdin` and `files`, any other key is ignored), validated as a scenario is (with a placeholder expectation that is never checked) and held to
    POSIX `sh`; `scenario` is None and `problem` says why when it is not valid (the mechanical reason: it is shown to the arbiter in place of what it printed)."""
    rows = out.get("probes") if isinstance(out, dict) else None
    found = []
    for i, r in enumerate([x for x in rows if isinstance(x, dict)][:MAX_PROBES] if isinstance(rows, list) else [], 1):
        raw = {"id": f"probe-{i}", "title": "probe", "cmd": r.get("cmd"), "stdin": r.get("stdin", ""), "files": r.get("files", {}), "expect": {"exit_code": 0}}
        try:
            data = hs.validate({"scenarios": [raw]}, 1)
            problem = hs.shell_problems(data)
        except (ValueError, RecursionError) as e:
            data, problem = None, f"not valid: {e if isinstance(e, ValueError) else 'nested too deeply'}"
        found.append({"n": i, "for": one_line(r.get("id"), 60), "scenario": None if problem else {**data["scenarios"][0], "probe": True}, "problem": problem})
    return found


# ---- the answer

def answers(out: object, wanted: list[str]) -> dict[str, dict]:
    """The usable answers of the arbiter, by scenario id, for the ids asked about, the first for each. An answer is usable when it says `scenario` or `code`
    with a reason and, for `scenario`, the step of the scenario that is wrong, the words of the PRD it goes beyond or against and a scenario (an object)."""
    rows = out.get("verdicts") if isinstance(out, dict) else None
    found: dict[str, dict] = {}
    for r in rows[:4 * MAX_ARBITRATIONS] if isinstance(rows, list) else []:
        sid = r.get("id") if isinstance(r, dict) else None
        if sid not in wanted or sid in found or r.get("verdict") not in VERDICTS:
            continue
        reason = one_line(r.get("reason"), MAX_REASON)
        if not reason:
            continue
        got = {"verdict": r["verdict"], "reason": reason}
        if r["verdict"] == "retire":
            got["changes_quote"] = one_line(r.get("changes_quote"), MAX_STEP)
            if not got["changes_quote"]:
                continue
        if r["verdict"] == "scenario":
            step, words = one_line(r.get("step"), MAX_STEP), one_line(r.get("prd_words"), MAX_STEP)
            if not step or not words or not isinstance(r.get("scenario"), dict):
                continue
            got.update(step=step, prd_words=words, scenario=r["scenario"])
        found[sid] = got
    return found


# ---- the floor of a correction: what can be told without judging the PRD
# Each `expect` key looks at one thing the program does, more or less exactly: its exit status, what it prints (out or err), the files it leaves. A
# correction may change the expectations its `step` names and add any. Beyond that it may not assert less in a way that can be told mechanically: an
# expectation its `step` does not name stays, with every string of its list and every path of its map (`files`, `files_absent`, the `*_contains` lists),
# unless an exact `stdout` takes its place and still holds it (`implied`: each string it had to contain is in that output, each it had to lack is not); and no thing the stored scenario asserted on is asserted on less exactly than
# before (`EXACTNESS`), or not at all, whatever the `step` names. Left to the arbiter (the runs on the tree that lacks the behaviour and on HEAD are the
# only other checks): whether a changed `cmd`, `stdin` or fixture still checks the criterion, and any changed value that is not a string or path taken out.
EXACTNESS = {"exit_code": ("the exit status", 1),
             "stdout": ("what it prints", 3), "stdout_json": ("what it prints", 3), "stdout_contains": ("what it prints", 2),
             "stderr_contains": ("what it prints", 2), "stdout_not_contains": ("what it prints", 1), "stderr_not_contains": ("what it prints", 1),
             "files": ("the files it leaves", 2), "files_absent": ("the files it leaves", 1)}
_KEY_WORDS = {"exit_code": (("exit", "code"), ("exit", "status")), "stdout": (("stdout",),), "stdout_json": (("stdout", "json"),),
              "stdout_contains": (("stdout", "contains"),), "stdout_not_contains": (("stdout", "not", "contains"),),
              "stderr_contains": (("stderr", "contains"),), "stderr_not_contains": (("stderr", "not", "contains"),),
              "files": (("expect", "files"),), "files_absent": (("files", "absent"),)}
_LONGER = {"stdout": {"contains", "json", "not"}, "files": {"absent"}}   # `stdout` or `files` followed by one of these is another key
MIN_PRD_WORDS = 8        # characters of the words of the PRD a correction names, at least (as a quote of the brief in the amend step)
CITATION_REFUSAL = (f"`prd_words` is not in docs/PRD.md: the WHOLE of `prd_words` must be one unbroken run copied character for character from docs/PRD.md "
                    f"(white space, backticks and asterisks aside), at least {MIN_PRD_WORDS} characters (a paraphrase or a summary is refused)")
MAX_PRD_LINE = 300       # characters of a line of the PRD shown to the arbiter to copy from
MAX_NEAREST = 3          # lines of the PRD nearest to the words a citation refusal names, shown once for each distinct citation
MAX_CRITERION_LINES = 2  # lines of the PRD that carry the id of a refused scenario, shown under that id
MAX_CITATION_HELP = 4000 # characters added to the re-ask for all its citation refusals
CUT = "[…]"              # where a long line of the PRD is cut when it is shown


def named_keys(step: object) -> set[str]:
    """The `expect` keys the `step` of a correction names (`expect.stdout_contains`, `exit code`, ...), read from its words in order. `files` alone is the
    fixtures (a key of the scenario); the expectation is `expect.files`. `expect` with no key named is all of them (the floor on exactness still holds)."""
    words = re.findall(r"[a-z]+", step.lower()) if isinstance(step, str) else []
    out: set[str] = set()
    for key, forms in _KEY_WORDS.items():
        for form in forms:
            for i in range(len(words) - len(form) + 1):
                end = i + len(form)
                if tuple(words[i:end]) == form and not (key in _LONGER and end < len(words) and words[end] in _LONGER[key]):
                    out.add(key)
    return out or (set(EXACTNESS) if "expect" in words else out)


def _bare(text: str) -> str:
    return " ".join(text.replace("`", " ").replace("*", " ").split())


def prd_quoted(words: object, prd: object) -> bool:
    """Whether `words` were copied from the PRD `prd`: white space (and markdown's backticks and asterisks) aside, at least `MIN_PRD_WORDS` characters."""
    if not isinstance(words, str) or not isinstance(prd, str):
        return False
    q = _bare(words)
    return len(q) >= MIN_PRD_WORDS and q in _bare(prd)


def _line_text(text: str, at: int = 0, size: int = 0) -> str:
    """A line of the PRD as the arbiter is shown it: white space collapsed, and one longer than `MAX_PRD_LINE` cut to a window that holds its characters
    `at`..`at + size` (what was matched; the start of the line with none), with `CUT` standing apart where it was cut, so that what is shown between the
    marks is still a run of the PRD."""
    text = " ".join(text.split())
    if len(text) <= MAX_PRD_LINE:
        return text
    start = max(0, min(at - max(0, MAX_PRD_LINE - size) // 2, len(text) - MAX_PRD_LINE))
    return (f"{CUT} " if start else "") + text[start:start + MAX_PRD_LINE] + (f" {CUT}" if start + MAX_PRD_LINE < len(text) else "")


def criterion_lines(sid: str, prd: str, limit: int = MAX_CRITERION_LINES) -> list[tuple[int, str]]:
    """The lines (number, text) of the PRD that carry the criterion id of the scenario `sid` (`US-1.2`, `US-1.2a` and `US-1.2-x` all mean `US-1.2`) as a
    whole id: `US-1.1` is not found in a line that has only `US-1.10`. A long line is shown from the id on."""
    m = CRITERION_RE.match(sid)
    if not m:
        return []
    found = re.compile(r"(?<![A-Za-z0-9])" + re.escape(m.group(0)) + r"(?!\d|\.\d)")
    out = []
    for n, raw in enumerate(prd.splitlines(), 1):
        line = " ".join(raw.split())
        if hit := found.search(line):
            out.append((n, _line_text(line, hit.start() if hit.start() > 40 else 0, MAX_PRD_LINE)))   # the id near the start: from the start
    return out[:limit]


def nearest_lines(words: str, prd: str, skip: Iterable[int] = (), limit: int = MAX_NEAREST) -> list[tuple[int, str]]:
    """The lines (number, text) of the PRD nearest to `words`, mechanically: the longest run of characters the line shares with the words (after `_bare`), ties
    by the words they share, then by position. Lines that share a run shorter than `MIN_PRD_WORDS` (no quote of them could be taken) are not near. The text is the line as the check reads it
    (`_bare`: no backticks or asterisks), and of a long line the part around the shared run, so what is shown can be copied."""
    quote, skipped = _bare(words).lower()[:MAX_STEP], set(skip)
    cited = set(quote.split())
    scored = []
    for n, raw in enumerate(prd.splitlines(), 1):
        bare = _bare(raw)
        line = bare.lower()
        if n in skipped or not line:
            continue
        hit = difflib.SequenceMatcher(None, quote, line, autojunk=False).find_longest_match(0, len(quote), 0, len(line))
        if hit.size >= MIN_PRD_WORDS:
            at = hit.b if len(line) == len(bare) else 0   # lowering changed no length: the place in `line` is the place in `bare`
            scored.append((-hit.size, -len(cited & set(line.split())), n, _line_text(bare, at, hit.size)))
    return [(n, t) for _, _, n, t in sorted(scored)[:limit]]


def citation_help(cited: dict[str, str], prd: str) -> str:
    """What the arbiter is shown beside the refusal `CITATION_REFUSAL` of the ids in `cited` ({id: the words it cited as `prd_words`}) to copy a quote from:
    for each distinct citation (the ids that share it are named together), the words cited, quoted, as not in docs/PRD.md as one unbroken quote; then, once
    for the citation, the nearest lines (`nearest_lines`); then for each id the lines of the PRD that carry its criterion (a line shown already, as a
    near one or for another id, is named by its number only); and at the end what to do with them. The text is bounded by `MAX_CITATION_HELP`: a line that does not fit is left out, the ones after it that
    fit are not, and the text says that lines were left out. Only ids, the arbiter's own words and lines of the PRD: no value of a hidden check. "" when
    none is cited."""
    groups: dict[str, list[str]] = {}
    for sid, words in cited.items():
        if quote := _bare(str(words)):
            groups.setdefault(quote, []).append(sid)
    closing = ("Copy the quote from the PRD text (the lines shown or any other), do not retype it from memory. "
               f"`{CUT}` marks where a long line is cut here: it is not part of the PRD.")
    left_out = "Some lines did not fit here and are left out: read docs/PRD.md."
    out: list[str] = []
    room, dropped = MAX_CITATION_HELP - len(closing) - len(left_out) - 2, False
    for quote, ids in groups.items():
        ids.sort(key=_id_key)
        head = f"Your `prd_words` for {', '.join(ids)} are not in docs/PRD.md as one unbroken quote: \"{one_line(quote, MAX_STEP)}\""
        carried = {sid: criterion_lines(sid, prd) for sid in ids}
        near = nearest_lines(quote, prd)
        lines, seen = [], {n for n, _ in near}   # a criterion's line that is also near is shown there, around the words it shares
        if near:
            lines += ["Nearest lines of the PRD to your words:", *[f"  docs/PRD.md:{n}: {t}" for n, t in near]]
        for sid in ids:
            for n, t in carried[sid]:
                lines.append(f"  {sid} is carried by docs/PRD.md:{n}" + ("" if n in seen else f": {t}"))
                seen.add(n)
        for line in [head, *lines]:
            if len(line) + 1 > room:
                dropped = True
                if line is head:   # its lines would stand under another citation's heading
                    break
                continue
            out.append(line)
            room -= len(line) + 1
    if not out:
        return left_out + "\n" + closing if dropped else ""
    return "\n".join([*out, *([left_out] if dropped else []), closing]) + "\n"


def _id_key(sid: str) -> list:
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", sid)]


def _parts(value: object) -> list[str]:
    """The strings of a list expectation, or the paths and contents of a `files` map, each as one item a correction may not take out."""
    if isinstance(value, dict):
        return [json.dumps([k, v]) for k, v in value.items()]
    return [json.dumps(x) for x in value] if isinstance(value, list) else []


def implied(key: str, value: object, now: dict) -> bool:
    """Whether the exact `stdout` of the corrected expectations `now` still holds the stored `key` (`stdout_contains`, `stdout_not_contains`) with `value`."""
    out = now.get("stdout")
    if not isinstance(out, str) or not isinstance(value, list) or key not in ("stdout_contains", "stdout_not_contains"):
        return False
    return all(isinstance(x, str) and ((x in out) == (key == "stdout_contains")) for x in value)


def floor_problem(old: dict, new: dict, step: object) -> str:
    """Why the corrected scenario `new` asserts less than the stored `old` in a way that can be told without judging the PRD, or "". The reason names keys
    and the things they look at, never a value of the scenario."""
    was, now = old.get("expect") or {}, new.get("expect") or {}
    named = named_keys(step)
    rank = lambda e, thing: max((r for k, (t, r) in EXACTNESS.items() if t == thing and k in e), default=0)   # noqa: E731
    for key in sorted(was):
        if key in named or implied(key, was[key], now):
            continue
        if key not in now:
            return (f"the corrected scenario drops `expect.{key}`, which its `step` does not name: a correction changes the expectations its `step` names "
                    "(each by its key, as `expect.stdout_contains`) and keeps the others")
        if [x for x in _parts(was[key]) if x not in _parts(now[key])]:
            return (f"the corrected scenario takes something out of `expect.{key}`, which its `step` does not name: a correction changes the expectations "
                    "its `step` names (each by its key, as `expect.stdout_contains`) and keeps the others")
    for thing in dict.fromkeys(t for t, _ in EXACTNESS.values()):
        if rank(now, thing) < rank(was, thing):
            keys = lambda e, thing=thing: ", ".join(f"`{k}`" for k in sorted(e) if EXACTNESS.get(k, ("", 0))[0] == thing) or "nothing"   # noqa: E731
            return (f"the corrected scenario asserts less exactly on {thing} than the stored one ({keys(was)} became {keys(now)}): an exact expectation "
                    "may not become a looser one (`stdout` to `stdout_contains`, an `exit_code` dropped), whatever the `step`")
    return ""


def control_problem(first: object, raw: object, title: object) -> str:
    """Why the second answer `raw`, given after the correction `first` passed on the tree that lacks the behaviour, is not `first` plus a positive control, or
    "". Mechanically: the same `files` and `stdin`; a `cmd` that is the first one unchanged (right-stripped), then ` && `, then the control command; no
    expectation of `first` dropped, shrunk or made less exact (`floor_problem` with an empty step) and at least one expectation or entry added. An answer
    that is no valid scenario is not judged here (`corrected` refuses it with its reason). The reason names keys and rules, never a value."""
    try:
        one, two = (hs.validate({"scenarios": [{**x, "title": title}], "uncovered": []}, 1)["scenarios"][0] for x in (first, raw))
    except (ValueError, RecursionError, KeyError, TypeError, AttributeError):
        return ""
    if one.get("files") != two.get("files") or one.get("stdin") != two.get("stdin"):
        return "the second answer changes `files` or `stdin`: they must stay as in the first correction, which only gains a control"
    head = str(one["cmd"]).rstrip() + " && "
    if not str(two["cmd"]).startswith(head) or not str(two["cmd"])[len(head):].strip():
        return ("the `cmd` of the second answer is not the `cmd` of the first correction unchanged, then ` && `, then one control command: the original "
                "commands must run first and their exit status decide")
    if why := floor_problem(one, two, ""):
        return f"the second answer is not the first correction plus a control: {why}"
    was, now = one.get("expect") or {}, two.get("expect") or {}
    if not any(k not in was or [x for x in _parts(now[k]) if x not in _parts(was[k])] for k in now):
        return "the second answer adds no expectation to the first correction: a control is asserted by an added expectation"
    return ""


def corrected(old: dict, raw: object, step: object = None, prd_words: object = None, prd: object = None) -> tuple[dict | None, str]:
    """(the corrected scenario as the store keeps it, "") or (None, why it is refused). It must be a scenario that `hs.validate` accepts (so with at least
    one assertion) and whose commands are POSIX sh, with the id of the old one (so the criterion it checks) and its stored title (the reviewer is shown
    titles, and they are not the arbiter's to change), and it must differ from the old one. With the PRD `prd` (`nodes.rewritten` gives HEAD's, for the
    single arbitration and the shared-cause pass alike), the words of it the correction names (`prd_words`) must be copied from it (`prd_quoted`), and
    the correction must not assert less than the old one where that can be told mechanically (`floor_problem`)."""
    if not isinstance(raw, dict):
        return None, "the answer holds no scenario"
    if raw.get("id") != old["id"]:
        return None, "the corrected scenario has another id"
    try:
        data = hs.validate({"scenarios": [{**raw, "title": old["title"]}], "uncovered": []}, 1)
    except (ValueError, RecursionError) as e:
        return None, f"the corrected scenario is not valid: {e if isinstance(e, ValueError) else 'nested too deeply'}"
    if why := hs.shell_problems(data):
        return None, why
    new = data["scenarios"][0]
    if digest(new) == digest(old):
        return None, "the corrected scenario is the old one"
    if prd is not None:
        if not prd_quoted(prd_words, prd):
            return None, CITATION_REFUSAL
        if why := floor_problem(old, new, step):
            return None, why
    return new, ""


# ---- the report

def triage_line(sid: str, e: dict) -> str:
    """The report's line for a check triaged before any fix issue was filed for it."""
    if e.get("verdict") == "scenario" and e.get("settled") is True:
        return (f"- {sid}: settled before any fix was tried: the arbiter found the check wrong on its face, and the correction only renamed its fixtures (the "
                "same contents under new names, its command changed only by those names, what it expects and its stdin as stored); it failed on the tree "
                "lacking the behaviour and passes now, and no fix issue was filed")
    if e.get("verdict") == "code":
        return f"- {sid}: judged before any fix was tried; the arbiter found the code wrong, so a fix issue was filed and the check is not arbitrated again"
    if e.get("deferred"):
        return (f"- {sid}: judged before any fix was tried; the arbiter's correction changed more than the names of its fixtures, which is not taken "
                "before a fix has been tried: a fix issue was filed, and the check may be arbitrated once more after it")
    if e.get("verdict") == "scenario":
        return (f"- {sid}: judged before any fix was tried; the arbiter found the check wrong but the corrected one was refused: a fix issue was filed, "
                "and the check may be arbitrated once more after it")
    return f"- {sid}: judged before any fix was tried; the arbiter gave no usable answer: a fix issue was filed"


def triage_lines(state: dict) -> list[str]:
    """The lines of the report's section "Hidden checks judged before any fix was tried": one per check a triage judged."""
    ho = state.get("holdout") if isinstance(state.get("holdout"), dict) else {}
    rows = ho.get("arbitrated") if isinstance(ho.get("arbitrated"), list) else []
    return [triage_line(e["id"][:60], e) for e in rows if isinstance(e, dict) and e.get("triage") and isinstance(e.get("id"), str)]


def report_lines(state: dict) -> list[str]:
    """The lines of the report's section "Hidden checks settled after a dispute": one per arbitrated scenario, ids and what became of it."""
    ho = state.get("holdout") if isinstance(state.get("holdout"), dict) else {}
    rows = ho.get("arbitrated") if isinstance(ho.get("arbitrated"), list) else []
    out = []
    by_pass = {e["id"] for e in rows if isinstance(e, dict) and e.get("shared") and e.get("verdict") == "scenario" and e.get("settled") is True}
    for e in rows:
        if not isinstance(e, dict) or not isinstance(e.get("id"), str):
            continue
        sid = e["id"][:60]
        if e.get("triage"):   # their own section (`triage_lines`)
            continue
        if e.get("interrupted") and e.get("settled") is not True:
            out.append(f"- {sid}: interrupted, the check stands as it was (the run stopped between the arbiter's answer and the store, and the corrected scenario could not be rebuilt)")
        elif e.get("verdict") == "scenario" and e.get("settled") is True and e.get("after_fix"):
            out.append(f"- {sid}: rewritten after it kept failing following a fix (no reviewer disputed it) and now passing; the check was changed after the build was written"
                       + (" (it could not be shown to fail without the behaviour: there was no earlier tree to run it on)" if e.get("unchecked") else ""))
        elif e.get("verdict") == "code" and e.get("after_fix"):
            out.append(f"- {sid}: overruled after it kept failing following a fix (no reviewer disputed it); the arbiter found the code wrong, so the check is filed like one nobody disputed")
        elif e.get("verdict") == "code" and not e.get("shared") and e["id"] in by_pass:
            out.append(f"- {sid}: answered `code` when it was judged alone; the shared-cause pass then corrected it (see below)")
        elif e.get("verdict") == "scenario" and e.get("settled") is True and e.get("shared"):
            out.append(f"- {sid}: rewritten by the shared-cause pass and now passing; the check was changed after the build was written"
                       + (" (it could not be shown to fail without the behaviour: there was no earlier tree to run it on)" if e.get("unchecked") else ""))
        elif e.get("verdict") == "scenario" and e.get("settled") is True:
            out.append(f"- {sid}: rewritten after the dispute and now passing; the check was changed after the build was written"
                       + (" (it could not be shown to fail without the behaviour: there was no earlier tree to run it on)" if e.get("unchecked") else ""))
        elif e.get("verdict") == "retire" and e.get("settled") is True:
            out.append(f"- {sid}: retired; the PRD's `Changes:` line alters the behaviour it checked, so it is no longer run (it was a check of kept behaviour)")
        elif e.get("verdict") == "retire":
            out.append(f"- {sid}: kept; the arbiter asked to retire it but the quote of `Changes:` was not accepted")
        elif e.get("verdict") == "code":
            out.append(f"- {sid}: overruled; the arbiter found the code wrong, so the check is filed like one nobody disputed")
        elif e.get("verdict") == "scenario":
            out.append(f"- {sid}: left as it was; the arbiter found the check wrong but the corrected one was refused (it did not fail without the behaviour, "
                       "or it did not pass now, or it was not a valid scenario, or an independent reading of the PRD did not choose it)")
        else:
            out.append(f"- {sid}: left as it was; the arbiter gave no usable answer")
    for p in ho.get("shared_passes") if isinstance(ho.get("shared_passes"), list) else []:
        if not isinstance(p, dict):
            continue
        head = f"- shared-cause pass (round {p.get('round')}): {p.get('shown')} failing check(s) shown to one arbiter" + (
            f", {len(p['also'])} more named as also failing" if p.get("also") else "")
        ids = lambda xs: ", ".join(str(i)[:60] for i in xs[:30]) + (", ..." if len(xs) > 30 else "")   # noqa: E731
        if p.get("verdict") == "code":
            out.append(f"{head}; the arbiter found no mistake shared by the checks (the build is wrong for them): nothing was changed and the checks are filed as they would be")
        elif p.get("verdict") == "shared":
            out.append(f"{head}; the arbiter found one mistake shared by the checks. Corrected: {ids(p.get('corrected') or []) or 'none'}."
                       + (" Refused (the check stands as it was): " + "; ".join(f"{str(i)[:60]}: {w}" for i, w in list((p.get("refused") or {}).items())[:30]) + "." if p.get("refused") else ""))
        else:
            out.append(f"{head}; the arbiter gave no usable answer: nothing was changed")
    totals = ho.get("support_totals") if isinstance(ho.get("support_totals"), dict) else None
    if totals:
        taken, refused = (totals[k] if isinstance(totals.get(k), int) and not isinstance(totals.get(k), bool) else 0 for k in ("taken", "refused"))
        out.append(f"- {taken + refused} correction(s) of what a check expects (a rename of fixtures included) were read against the PRD by an independent reader, who is told nothing of what the program does: "
                   f"{taken} confirmed (the reader chose the corrected expectation), {refused} refused (the check stands as it was)")
    if isinstance(ho.get("probes_run"), int) and ho["probes_run"] > 0:
        out.append(f"- {ho['probes_run']} probe(s) run on the build for the arbiter (their commands and what they printed stay with the record beside the store)")
    capped = ho.get("arbiter_capped")
    if isinstance(capped, list) and capped:
        shown = ", ".join(str(i)[:60] for i in capped[:20] if isinstance(i, str)) + (", ..." if len(capped) > 20 else "")
        out.append(f"- not arbitrated because the cap of {MAX_ARBITRATIONS} arbitrations a run was used: {shown}")
    return out
