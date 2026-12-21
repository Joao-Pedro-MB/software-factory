"""`factory stats`: one row per run on this machine and a totals row. Read only: it never writes to a run.

Everything read here was written by another process (a state file, an event log, a session log; with the sandbox off
they sit inside a workspace an agent can write to), so only the fields the table needs are taken, every number is
checked and every text is made a bounded line before it reaches the table or the CSV. A scenario's text is never read:
the holdout figure is a count taken from `state["holdout"]`."""
from __future__ import annotations

import csv
import io
import json
import math
import re
import stat
from pathlib import Path

from . import gates as gates_mod, llm as llm_mod, revision, safefs
from .nodes import line

MAX_STATE_BYTES = 16 * 1024 * 1024
MAX_EVENT_FILE_BYTES = 9 * 1024 * 1024   # the log's own cap (8 MiB) and a little over
MAX_LOG_BYTES = 8 * 1024 * 1024
MAX_RUNS = 5000
MAX_LOGS = 2000
DEFAULT_STATE_DIR = "~/.local/state/software-factory/sandbox"
LOG_NAME = re.compile(r"^(\d{1,6})-([A-Za-z_]{1,40})\.json$")

COLUMNS = ["slug", "outcome", "cost_usd", "wall_s", "issues_done", "issues_blocked", "cost_per_done_issue",
           "attempts_per_issue", "red_attempt_share", "review_issue_share", "review_rounds", "holdout_pass_rate",
           "denials_per_session", "interventions", "tokens_by_model", "validation_share",
           "factory_commit", "serious_by_round"]
MAX_ROUND, MAX_ROUNDS_SHOWN = 1000, 20   # a review round number above this is not believed; only this many rounds are shown
SHORT_COMMIT = 10
TOKEN_KEYS = ("tokens_in", "tokens_out", "cache_read", "cache_write")


def num(value: object, default: float = 0.0) -> float:
    """A finite, non-negative number below the count bound, or `default`."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    if isinstance(value, float) and not math.isfinite(value):
        return default
    return float(value) if 0 <= value <= llm_mod.MAX_COUNT else default


def ratio(top: float, bottom: float) -> float | None:
    return top / bottom if bottom > 0 else None


def _json(data: bytes) -> object:
    return json.loads(data.decode("utf-8", "replace"))


def read_state(root: Path, rel: str) -> dict:
    """The run state at `rel` below `root`; raises ValueError (with a reason) when it cannot be used."""
    try:
        data = _json(safefs.read(root, rel, MAX_STATE_BYTES))
    except safefs.Unsafe:
        raise ValueError("a link in the path") from None
    except safefs.NotRegular:
        raise ValueError("not a regular file, or too large") from None
    except FileNotFoundError:
        raise ValueError("no state file") from None
    except (OSError, ValueError, RecursionError):
        raise ValueError("unreadable or not JSON") from None
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    return data


def read_events(root: Path, rel: str) -> list[dict] | None:
    """The event log's lines that parse, as dicts; None when there is no log."""
    try:
        raw = safefs.read(root, rel, MAX_EVENT_FILE_BYTES, clip=True)
    except (OSError, ValueError):
        return None
    out = []
    for text in raw.decode("utf-8", "replace").splitlines():
        try:
            ev = json.loads(text)
        except (ValueError, RecursionError):
            continue
        if isinstance(ev, dict):
            out.append(ev)
    return out


def backfill_sessions(root: Path, rel_logs: str) -> list[dict]:
    """Session records derived from `<run>/logs/NNN-node.json`, for a run made before sessions were recorded. A log
    is the session's stdout (one JSON document, then perhaps `--- stderr`); an unparseable one is skipped. The model
    asked for is not in a log, and neither is the issue."""
    try:
        entries = safefs.listdir(root, rel_logs)
    except (OSError, ValueError):
        return []
    names = sorted(n for n, mode in entries if stat.S_ISREG(mode) and LOG_NAME.match(n))[:MAX_LOGS]
    out: list[dict] = []
    for name in names:
        try:
            text = safefs.read(root, f"{rel_logs}/{name}", MAX_LOG_BYTES, clip=True).decode("utf-8", "replace")
            doc, _ = json.JSONDecoder().raw_decode(text.lstrip())
        except (OSError, ValueError, RecursionError):
            continue
        if not isinstance(doc, dict):
            continue
        step, node = LOG_NAME.match(name).groups()
        models = [line(m) for m in llm_mod.used_models(doc)]
        denials = doc.get("permission_denials")
        ok = doc.get("subtype") == "success" and not doc.get("is_error") and doc.get("structured_output") is not None
        rec = {"step": int(step), "node": line(node), "issue": "", "model": "", "models": models,
               "ok": bool(ok), "ran": True, "transient": False,
               "cost_usd": round(num(doc.get("total_cost_usd")), 4),
               "seconds": round(num(doc.get("duration_ms")) / 1000, 1),
               "denials": len(denials) if isinstance(denials, list) else 0}
        rec.update(llm_mod.session_meta(doc))
        out.append(rec)
    return out


def issue_figures(events: list[dict] | None) -> dict:
    """What the event log says about issues and attempts; every value None when there is no log."""
    if events is None:
        return {"done": None, "blocked": None, "issues": None, "from_review": None, "attempts": None, "red": None}
    last: dict[str, str] = {}
    review: set[str] = set()
    attempts = red = 0
    for ev in events:
        kind = ev.get("kind")
        if kind == "issue_status" and isinstance(ev.get("issue"), str) and isinstance(ev.get("status"), str):
            last[line(ev["issue"])] = line(ev["status"])
            if ev.get("source") == "review":
                review.add(line(ev["issue"]))
        elif kind == "gate" and ev.get("node") == "implement" and isinstance(ev.get("ok"), bool):
            attempts += 1
            red += not ev["ok"]
    return {"done": sum(s == "done" for s in last.values()), "blocked": sum(s == "blocked" for s in last.values()),
            "issues": len(last), "from_review": len(review), "attempts": attempts, "red": red}


def serious_by_round(events: list[dict] | None) -> list[int] | None:
    """Blockers plus majors per review round, in round order, from the `review` events: a round that appears again counts once, with
    its last event (a failed attempt is repeated as the same round). An event without a whole round number or whole counts is
    ignored. None when there is no log or no usable review event: that is not a run with no serious finding."""
    last: dict[int, int] = {}
    for ev in events or ():
        if ev.get("kind") != "review":
            continue
        rnd, blocker, major = ev.get("round"), ev.get("blocker"), ev.get("major")
        if not all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= llm_mod.MAX_COUNT for v in (blocker, major)):
            continue
        if isinstance(rnd, int) and not isinstance(rnd, bool) and 1 <= rnd <= MAX_ROUND:
            last[rnd] = blocker + major
    return [last[r] for r in sorted(last)][:MAX_ROUNDS_SHOWN] or None


def outcome_of(state: dict) -> str:
    node = state.get("node")
    if node == "FAILED":
        return "failed"
    if node == "STOPPED":   # the operator ended it at a gate: neither shipped nor failed
        return "stopped"
    if node == "END":
        out = state.get("outcome")
        return line(out) if isinstance(out, str) and out else "shipped"
    return f"running ({line(node)})" if isinstance(node, str) and node else "unknown"


def shadow_figures(events: list[dict] | None) -> dict[str, list[int]]:
    """Shadow firings per gate from the event log: `{gate: [would have paused, would not]}`. Only gates this factory knows
    and a real boolean count; everything else in an event is ignored."""
    out: dict[str, list[int]] = {}
    for ev in events or ():
        if ev.get("kind") == "gate_shadow" and ev.get("gate") in gates_mod.GATES and isinstance(ev.get("would_pause"), bool):
            out.setdefault(ev["gate"], [0, 0])[0 if ev["would_pause"] else 1] += 1
    return out


def row_of(state: dict, name: str, events: list[dict] | None, sessions: list[dict] | None) -> dict:
    """One run's figures, as raw numerators and denominators (so totals are sums, not averages of ratios)."""
    sessions = [s for s in (sessions or []) if isinstance(s, dict)]
    fig = issue_figures(events)
    tokens: dict[str, dict[str, int]] = {}
    for s in sessions:
        models = [line(m) for m in (s.get("models") or []) if isinstance(m, str)] or [line(s.get("model") or "") or "unknown"]
        key = "+".join(m.replace(";", ",") for m in models[:4])
        per = tokens.setdefault(key, dict.fromkeys(TOKEN_KEYS, 0))
        for k in TOKEN_KEYS:
            per[k] += int(num(s.get(k)))
    seconds = state.get("node_seconds")
    split = dict.fromkeys(("session", "gate", "holdout"), 0.0)
    if isinstance(seconds, dict):
        for per in seconds.values():
            if isinstance(per, dict):
                for k in split:
                    split[k] += num(per.get(k))
    history = state.get("history")
    wall = sum(num(h.get("secs")) for h in history if isinstance(h, dict)) if isinstance(history, list) else 0.0
    holdout = state.get("holdout") if isinstance(state.get("holdout"), dict) else {}
    ho_total, ho_passed = num(holdout.get("total")), num(holdout.get("passed"), -1)
    done_attempts = state.get("issue_attempts")
    interventions = state.get("interventions")
    return {
        "slug": line(state.get("slug") or name) or line(name), "outcome": outcome_of(state),
        "cost_usd": num(state.get("cost_usd")), "wall_s": wall,
        "issues_done": fig["done"], "issues_blocked": fig["blocked"], "issues": fig["issues"],
        "from_review": fig["from_review"], "attempts": fig["attempts"], "red": fig["red"],
        "attempt_total": sum(num(v) for v in done_attempts.values()) if isinstance(done_attempts, dict) else None,
        "attempted": len(done_attempts) if isinstance(done_attempts, dict) else None,
        "review_rounds": int(num(state.get("review_rounds"))),
        "ho_passed": ho_passed if ho_total > 0 and ho_passed >= 0 else None,
        "ho_total": ho_total if ho_total > 0 and ho_passed >= 0 else None,
        "denials": sum(int(num(s.get("denials"))) for s in sessions), "sessions": len(sessions),
        "interventions": (len(interventions) if isinstance(interventions, list) else 0)
                         + int(num(state.get("interventions_dropped"))),
        "shadow": shadow_figures(events),
        "factory_commits": revision.commits_of(state.get("factory_commits")) or None,
        "serious": serious_by_round(events),
        "tokens": tokens, "val_s": split["gate"] + split["holdout"], "all_s": sum(split.values()),
    }


def run_places(cfg: dict, slugs: tuple[str, ...] | list[str] = ()) -> list[tuple[Path, str, str]]:
    """Where every run lives, as `(base, name, tail)` (the run is `<base>/<name>/<tail>`): under the state directory
    (`<state_dir>/<slug>/run`) and under every build made with the sandbox off (`<builds_dir>/<slug>/.factory`)."""
    places: list[tuple[Path, str, str]] = []
    sb = cfg.get("sandbox") if isinstance(cfg.get("sandbox"), dict) else {}
    for base, tail in ((Path(sb.get("state_dir") or DEFAULT_STATE_DIR).expanduser(), "run"),
                       (Path(cfg.get("builds_dir", "runs")).expanduser(), ".factory")):
        try:
            names = sorted(n for n, mode in safefs.listdir(base) if stat.S_ISDIR(mode))
        except (OSError, ValueError):
            continue
        places += [(base, n, tail) for n in names if not slugs or n in slugs]
    return places[:MAX_RUNS]


def collect(cfg: dict, slugs: tuple[str, ...] | list[str] = (), backfill: bool = False) -> tuple[list[dict], list[str]]:
    """Rows for every run `run_places` finds, and one warning line per run that was skipped."""
    rows: list[dict] = []
    warnings: list[str] = []
    for base, name, tail in run_places(cfg, slugs):
        rel = f"{name}/{tail}"
        try:
            if not safefs.lstat(base, f"{rel}/state.json"):
                continue   # a directory that is not a run
        except (OSError, ValueError):
            continue
        shown = line(name)
        try:
            state = read_state(base, f"{rel}/state.json")
        except ValueError as e:
            warnings.append(f"warning: skipped {shown}: {e}")
            continue
        sessions = state.get("sessions")
        if not isinstance(sessions, list):
            sessions = None
        spent = num(state.get("cost_usd")) > 0
        if sessions is None and spent:
            if backfill:
                sessions = backfill_sessions(base, f"{rel}/logs")
            else:
                warnings.append(f"warning: skipped {shown}: made before sessions were recorded (see --backfill)")
                continue
        events = read_events(base, f"{rel}/events.jsonl")
        rows.append(row_of(state, name, events, sessions))
    return rows, warnings


def total_of(rows: list[dict]) -> dict:
    """The totals row: sums of the numerators and denominators, tokens merged."""
    out: dict = {"slug": "TOTAL", "outcome": f"{len(rows)} runs", "tokens": {}}
    for key in ("cost_usd", "wall_s", "denials", "sessions", "interventions", "review_rounds", "val_s", "all_s"):
        out[key] = sum(r[key] for r in rows)
    for key in ("issues_done", "issues_blocked", "issues", "from_review", "attempts", "red", "attempt_total", "attempted",
                "ho_passed", "ho_total"):
        known = [r[key] for r in rows if r[key] is not None]
        out[key] = sum(known) if known else None
    out["shadow"] = {}
    for r in rows:
        for gate, (would, would_not) in r.get("shadow", {}).items():
            into = out["shadow"].setdefault(gate, [0, 0])
            into[0] += would
            into[1] += would_not
        for model, per in r["tokens"].items():
            into = out["tokens"].setdefault(model, dict.fromkeys(TOKEN_KEYS, 0))
            for k in TOKEN_KEYS:
                into[k] += per[k]
    return out


def cells(r: dict) -> dict[str, str]:
    """A row as the text of each column; an unknown figure is empty."""
    def f(value, fmt="{:.2f}"):
        return "" if value is None else fmt.format(value)
    issues_done = r["issues_done"]
    return {
        "slug": r["slug"], "outcome": r["outcome"], "cost_usd": f"{r['cost_usd']:.2f}", "wall_s": f"{r['wall_s']:.0f}",
        "issues_done": f(issues_done, "{:.0f}"), "issues_blocked": f(r["issues_blocked"], "{:.0f}"),
        "cost_per_done_issue": f(ratio(r["cost_usd"], issues_done or 0)),
        "attempts_per_issue": f(ratio(r["attempt_total"], r["attempted"] or 0) if r["attempt_total"] is not None else None),
        "red_attempt_share": f(ratio(r["red"], r["attempts"] or 0) if r["red"] is not None else None, "{:.0%}"),
        "review_issue_share": f(ratio(r["from_review"], r["issues"] or 0) if r["from_review"] is not None else None, "{:.0%}"),
        "review_rounds": f"{r['review_rounds']:.0f}",
        "holdout_pass_rate": f(ratio(r["ho_passed"], r["ho_total"] or 0) if r["ho_total"] else None, "{:.0%}"),
        "denials_per_session": f(ratio(r["denials"], r["sessions"])),
        "interventions": f"{r['interventions']:.0f}",
        "tokens_by_model": "; ".join(f"{m} {p['tokens_in']}/{p['tokens_out']}/{p['cache_read']}/{p['cache_write']}"
                                     for m, p in sorted(r["tokens"].items())),
        "validation_share": f(ratio(r["val_s"], r["all_s"]), "{:.0%}"),
        "factory_commit": short_commit(r.get("factory_commits")),
        "serious_by_round": ",".join(map(str, r.get("serious") or ())),
    }


def short_commit(commits: list[str] | None) -> str:
    """The latest factory commit of a run, short (`+dirty` kept), with the number of different ones in brackets when there was
    more than one; empty when the run recorded none."""
    if not commits:
        return ""
    last = commits[-1]
    return last[:SHORT_COMMIT] + ("+dirty" if last.endswith("+dirty") else "") + (f" ({len(commits)})" if len(commits) > 1 else "")


def safe_cell(text: str) -> str:
    """One line a spreadsheet will not take for a formula: a cell that starts with a formula character is quoted."""
    text = line(text) if text else ""
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def csv_text(rows: list[dict]) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(COLUMNS)
    for r in [*rows, total_of(rows)] if rows else []:
        c = cells(r)
        w.writerow([";".join(r.get("factory_commits") or ()) if k == "factory_commit" and r.get("factory_commits")   # whole, not cut to a line:
                    else safe_cell(c[k]) for k in COLUMNS])                                                      # `revision.commits_of` checked each one
    return out.getvalue()


HEADERS = {"slug": "run", "outcome": "outcome", "cost_usd": "cost $", "wall_s": "wall s", "issues_done": "done",
           "issues_blocked": "blocked", "cost_per_done_issue": "$/done", "attempts_per_issue": "att/issue",
           "red_attempt_share": "red", "review_issue_share": "from review", "review_rounds": "rounds",
           "holdout_pass_rate": "holdout", "denials_per_session": "denied/sess", "interventions": "interv",
           "tokens_by_model": "tokens in/out/cacheR/cacheW by model", "validation_share": "validating",
           "factory_commit": "factory", "serious_by_round": "serious/round"}


def shadow_text(total: dict) -> str:
    """A line per gate that ran in shadow, below the table; nothing when none did."""
    return "".join(f"\nshadow gate {gate}: {would} would have paused, {would_not} would not"
                   for gate, (would, would_not) in sorted(total.get("shadow", {}).items()))


def table_text(rows: list[dict]) -> str:
    if not rows:
        return "no runs found"
    body = [{k: safe_cell(v) for k, v in cells(r).items()} for r in [*rows, total_of(rows)]]
    widths = {k: max(len(HEADERS[k]), *(len(b[k]) for b in body)) for k in COLUMNS}
    fmt = lambda row: "  ".join(row[k].ljust(widths[k]) for k in COLUMNS).rstrip()
    return "\n".join([fmt(HEADERS), fmt({k: "-" * widths[k] for k in COLUMNS}), *map(fmt, body[:-1]),
                      fmt({k: "-" * widths[k] for k in COLUMNS}), fmt(body[-1])]) + shadow_text(total_of(rows))
