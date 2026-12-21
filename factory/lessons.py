"""`factory lessons signals`: what recurs across runs, found without a model, so a lesson starts from evidence.

Read only. It finds runs the way `factory stats` does and reads their `state.json` and `events.jsonl` with the same
defensive readers. All of it was written by another process and much of it by an agent (a failure reason, a denied
command, a finding title), so every text is made a bounded line, then normalised into a cluster key; a key is never
used to run, route or write anything. The command prints; it changes no run.

How text becomes a cluster key (`normalise`): one printable line, lower case, then a path (anything with a `/` or a file
extension we know), a hex hash (7 or more hex digits with a digit among them), a criterion id (`US-2.3`) and every run of
digits are each replaced by `<path>`, `<hash>`, `<id>` and `<n>`, spaces are collapsed and the key is cut to MAX_TEXT
characters. Two failures that differ only in a temp path, a line number or a commit id therefore share a key.

A cluster is reported when it was seen in at least `min_runs` runs. A bench trial is an ordinary run, but the trials of
one idea under one variant are one idea built many times, so they count together as one run toward the threshold.

A hidden scenario is never read beyond the ids of the checks that failed: the criteria cluster is made from those ids
and nothing else (no title, no command, no PRD text)."""
from __future__ import annotations

import re

from . import safefs, stats
from .nodes import MAX_RECORD_TEXT, line

MAX_TEXT = MAX_RECORD_TEXT      # a key or an example
MAX_EXAMPLES = 3                # distinct raw examples kept per cluster
MAX_CLUSTERS = 30               # clusters printed
MAX_KEYS = 5000                 # distinct keys held while reading: later ones are dropped, never the run
MAX_ITEMS = 200                 # entries read from one list in a state
DEFAULT_MIN_RUNS = 5
KINDS = ("failure", "denial", "blocked", "criteria", "finding")
TITLES = {"failure": "failure signatures by node", "denial": "denied calls", "blocked": "blocked reasons",
          "criteria": "criteria that fail hidden checks", "finding": "recurring review findings"}

BENCH_SLUG = re.compile(r"bench\.s\d{8}T\d{6}-[0-9a-f]{4}\.(?P<idea>.+)\.(?P<variant>[^.]+)\.t\d+")
EXTENSIONS = "py|js|jsx|ts|tsx|json|md|toml|txt|sh|rb|go|rs|java|c|h|cpp|html|css|yml|yaml|lock|cfg|ini|log"
PATH = re.compile(rf"[\w.~@+\-]*(?:/[\w.~@+\-]+)+/?|[\w\-]+\.(?:{EXTENSIONS})\b")
HASH = re.compile(r"\b(?=[0-9a-f]*\d)[0-9a-f]{7,64}\b")
CRITERIA_IDS = re.compile(r"us-\d+\.\d+[\w-]*(?:,\s*us-\d+\.\d+[\w-]*)*(?:,\s*\.\.\.)?")
CRITERION = re.compile(r"US-(\d{1,3})\.\d{1,3}(?:[-_][A-Za-z0-9_-]{1,30})?")
COMMAND_WORD = re.compile(r"[A-Za-z][\w.+-]{0,29}")


def normalise(text: object) -> str:
    """A cluster key from agent text (see the module notes)."""
    t = line(text).lower()
    t = PATH.sub("<path>", t)
    t = CRITERIA_IDS.sub("<ids>", t)
    t = HASH.sub("<hash>", t)
    t = re.sub(r"\d+(?:\.\d+)?", "<n>", t)
    return re.sub(r"\s+", " ", t).strip()[:MAX_TEXT]


def denial_shape(denied: object) -> str:
    """What a denied call tried, without its arguments. The state keeps `str(tool_input)[:300]`: a shell call is its
    command (`command npm install`), anything else the name of its first input (`file_path`)."""
    text = line(denied).strip()
    if m := re.match(r"\{\s*['\"]command['\"]\s*:\s*['\"](.*)", text):
        words = [w for w in m.group(1).split() if not re.match(r"[A-Za-z_]\w*=", w)]   # NAME=value prefixes are not the command
        first = words[0].rsplit("/", 1)[-1] if words else ""
        shape = [first] if COMMAND_WORD.fullmatch(first) else ["<command>"]
        if len(words) > 1 and COMMAND_WORD.fullmatch(words[1]) and shape[0] != "<command>":
            shape.append(words[1])
        return "command " + " ".join(shape)
    if m := re.match(r"\{\s*['\"]([A-Za-z_]{1,30})['\"]", text):
        return m.group(1)
    return normalise(text)[:40] or "(unknown)"


BENCH_GROUP = re.compile(r"bench-change:[A-Za-z0-9._-]{1,40}:[A-Za-z0-9_-]{1,30}")   # what a ticket case's runs carry in `bench_group` (`benchchange.run_trial`)


def group_of(name: str, state: dict | None = None) -> str:
    """What counts as one run: a bench trial is its idea and variant (the trials share one), a run of a bench ticket case is its case and variant (its slug is a
    queue's, which says nothing of the sweep), anything else is itself."""
    if state is not None and isinstance(g := state.get("bench_group"), str) and BENCH_GROUP.fullmatch(g):
        return g
    m = BENCH_SLUG.fullmatch(name)
    return f"bench:{m.group('idea')}:{m.group('variant')}" if m else name


class Seen:
    """Clusters while reading: kind and key -> the runs (as groups) that showed it, how often, and a few examples."""

    def __init__(self) -> None:
        self.found: dict[tuple[str, str], dict] = {}

    def add(self, kind: str, key: str, example: str, group: str) -> None:
        key = key[:MAX_TEXT]
        slot = self.found.get((kind, key))
        if slot is None:
            if len(self.found) >= MAX_KEYS:
                return
            slot = self.found[(kind, key)] = {"kind": kind, "key": key, "groups": set(), "count": 0, "examples": []}
        slot["count"] += 1
        slot["groups"].add(group)
        example = line(example)[:MAX_TEXT]
        if example and example not in slot["examples"] and len(slot["examples"]) < MAX_EXAMPLES:
            slot["examples"].append(example)


def node_of(value: object) -> str:
    return line(value)[:40] or "(unknown)"


def read_run(seen: Seen, state: dict, events: list[dict], group: str) -> None:
    """Add what one run shows. A cluster counts a run once however often it repeats in it."""
    for ev in events:
        kind = ev.get("kind")
        if kind == "gate" and ev.get("ok") is False:
            reason = line(ev.get("reason") or "")
            seen.add("failure", f"{node_of(ev.get('node'))}: {normalise(reason) or '(no reason)'}",
                     f"{node_of(ev.get('node'))}: {reason}", group)
        elif kind == "issue_status" and ev.get("status") == "blocked":
            reason = line(ev.get("reason") or "")
            seen.add("blocked", f"issue blocked: {normalise(reason)[:40] or '(no reason)'}", reason, group)
        elif kind == "issue_status" and ev.get("status") == "open" and ev.get("source") == "review" \
                and isinstance(ev.get("title"), str) and ev["title"].strip():
            seen.add("finding", normalise(ev["title"]), ev["title"], group)
        elif kind == "verdict" and isinstance(ev.get("reasons"), list):
            for reason in ev["reasons"][:MAX_ITEMS]:
                if isinstance(reason, str) and reason.strip():
                    seen.add("blocked", f"partial: {normalise(reason)}", reason, group)
    denials = state.get("denials")
    for entry in denials[:MAX_ITEMS] if isinstance(denials, list) else ():
        if isinstance(entry, dict) and isinstance(entry.get("denied"), list):
            for denied in entry["denied"][:MAX_ITEMS]:
                seen.add("denial", f"{node_of(entry.get('node'))}: {denial_shape(denied)}", str(denied), group)
    holdout = state.get("holdout")
    failing = holdout.get("failing") if isinstance(holdout, dict) else None
    for item in failing[:MAX_ITEMS] if isinstance(failing, list) else ():
        # The id of a failed check is all that is read of it: the title next to it in the state is never touched.
        sid = item.get("id") if isinstance(item, dict) else None
        if isinstance(sid, str) and (m := CRITERION.fullmatch(sid)):
            seen.add("criteria", f"story US-{int(m.group(1))}", sid, group)


def signals(cfg: dict, slugs: tuple[str, ...] | list[str] = (), min_runs: int = DEFAULT_MIN_RUNS,
            max_clusters: int = MAX_CLUSTERS) -> tuple[list[dict], list[str]]:
    """The clusters seen in at least `min_runs` runs, most widespread first, and one warning line per run skipped
    (a state that cannot be read, or a run with no event log)."""
    seen = Seen()
    warnings: list[str] = []
    for base, name, tail in stats.run_places(cfg, slugs):
        rel = f"{name}/{tail}"
        try:
            if not safefs.lstat(base, f"{rel}/state.json"):
                continue   # a directory that is not a run
        except (OSError, ValueError):
            continue
        try:
            state = stats.read_state(base, f"{rel}/state.json")
        except ValueError as e:
            warnings.append(f"warning: skipped {line(name)}: {e}")
            continue
        events = stats.read_events(base, f"{rel}/events.jsonl")
        if events is None:
            warnings.append(f"warning: skipped {line(name)}: no event log")
            continue
        read_run(seen, state, events, group_of(name, state))
    found = [c for c in seen.found.values() if len(c["groups"]) >= min_runs]
    found.sort(key=lambda c: (-len(c["groups"]), -c["count"], KINDS.index(c["kind"]), c["key"]))
    return [{"kind": c["kind"], "key": c["key"], "runs": len(c["groups"]), "count": c["count"], "examples": c["examples"]}
            for c in found[:max(0, max_clusters)]], warnings


def signals_text(clusters: list[dict], min_runs: int = DEFAULT_MIN_RUNS) -> str:
    """The clusters as text, grouped by kind."""
    if not clusters:
        return f"no clusters seen in at least {min_runs} runs"
    out: list[str] = []
    for kind in KINDS:
        mine = [c for c in clusters if c["kind"] == kind]
        if not mine:
            continue
        out.append(f"{TITLES[kind]}:")
        for c in mine:
            out.append(f"  {c['runs']} runs, {c['count']} times: {c['key']}")
            out += [f"      e.g. {e}" for e in c["examples"]]
    return "\n".join(out)
