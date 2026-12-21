"""Where a build's wall time went: measurement and report only, nothing here routes, budgets or stops.

`state["timings"]` is one bounded record, checkpointed with the rest of the state: totals and counts per key, never one entry per run.

    wall_s      seconds the factory process ran for, over every segment of the run (a resume adds one: time while no process ran is not counted);
                `segments` counts them, `seg_base` / `seg_t0` are the open segment's (the wall time at its start, the clock then)
    session     {node: {n, s}}                 every session, by node (a failed one too)
    gate        {"all": {n, s}}                every gate of the stack's gate()'s wrapper, whole: stages, setup, export, service start and what else
    stage       {stage: {n, s, fail, re, re_s, cached}}   the stack's stages as the gate ran them (the mutation check is the stage "mutation");
                `re` / `re_s`: runs on a tree the same stage already ran on, `cached`: a verdict that was kept and not run again (no run, no time)
    check       {red_check | frozen_check | kept_tests: {n, s}}
    scenario    {label: {n, s}}                runs of the hidden scenarios by label (review-N, ship, base, hint, other): set-up, service and scenarios
    service     {start | reset: {n, s}}        start-up waits (inside a gate's or a scenario run's time) and resets (inside the stages' times)
    wait        {usage_limit | outage | login: {n, s}} time slept waiting out a limit, an outage or the lapse of the stored login: never counted as work
    seen        the last trees and stages that ran ("tree:stage"), what the re-run flag is judged by

The clock is `ctx.mono()` (`cli.Ctx.mono`, which a test replaces), `time.monotonic` for a context without one. The categories are disjoint by
construction: a session's time is the call's, the gate's is the wrapper's (its stages and service start-up are parts of it), a scenario run's is the
call's, a check's is its own; the rest of the wall time is "orchestrator and unaccounted" (git, staging, prompts, the probes of a limit wait)."""
from __future__ import annotations

import contextlib
import functools
import math
import time

MAX_KEYS = 32          # keys of one group; one more is added to OTHER
MAX_KEY_CHARS = 40
MAX_SEEN = 64
OTHER = "(other)"
GATE_REST = "setup, export, service start and other"


def _safe(default=None):
    """A public function that cannot raise into the run: a failure of the measurement (a state edited by hand, a clock that fails) is swallowed
    and counted in `timings["errors"]` (the report says "N measurements failed")."""
    def wrap(fn):
        @functools.wraps(fn)
        def inner(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except Exception:
                try:
                    state = next((a for a in args if isinstance(a, dict)), None)
                    if state is not None:
                        t = state.get("timings")
                        if not isinstance(t, dict):
                            t = state["timings"] = {}
                        t["errors"] = t["errors"] + 1 if isinstance(t.get("errors"), int) and not isinstance(t.get("errors"), bool) else 1
                except Exception:
                    pass
                return default
        return inner
    return wrap


def now(ctx) -> float:
    """The clock of `ctx` (a fake one in a test), else the monotonic clock."""
    try:
        hook = getattr(ctx, "mono", None)
        return float(hook()) if callable(hook) else time.monotonic()
    except Exception:
        return time.monotonic()


def _num(value: object) -> float:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0 else 0.0


def _record(state: dict) -> dict | None:
    """`state["timings"]`, made a dict when it is something else (a state edited by hand: what it held is not measurement)."""
    if not isinstance(state, dict):
        return None
    if not isinstance(state.get("timings"), dict):
        state["timings"] = {}
    return state["timings"]


def _sub(t: dict, group: str, kind: type):
    if not isinstance(t.get(group), kind):
        t[group] = kind()
    return t[group]


@_safe()
def add(state: dict, group: str, key: object, secs: object, n: int = 1, **counts: float) -> None:
    """One run of `key` in `group` that took `secs`: `n` runs (0 for what was not run), and each of `counts` added to its own counter."""
    t = _record(state)
    if t is None:
        return
    g = _sub(t, group, dict)
    name = str(key)[:MAX_KEY_CHARS]
    if name not in g and len(g) >= MAX_KEYS:
        name = OTHER
    if not isinstance(g.get(name), dict):
        g[name] = {"n": 0, "s": 0.0}
    rec = g[name]
    rec["n"] = int(_num(rec.get("n"))) + n
    rec["s"] = round(_num(rec.get("s")) + _num(secs), 3)
    for k, v in counts.items():
        rec[k] = round(_num(rec.get(k)) + _num(v), 3) if k.endswith("_s") else rec.get(k, 0) + v


@_safe()
def begin(ctx, state: dict) -> None:
    """A process takes the run up (`Graph.run`): a new segment, which starts from the wall time the earlier ones added up to."""
    if getattr(ctx, "timing_open", False) is True and isinstance(state.get("timings"), dict) and "seg_t0" in state["timings"]:
        return   # this process already opened its segment (a wait for the login before the first node): one process, one segment
    fresh = "timings" not in state
    t = _record(state)
    if t is None:
        return
    if fresh and state.get("steps"):
        t["partial"] = True   # the run began before this was kept: what follows counts what happened since
    t["segments"] = int(_num(t.get("segments"))) + 1
    t["seg_base"] = round(_num(t.get("wall_s")), 3)
    t["seg_t0"] = now(ctx)
    t["wall_s"] = t["seg_base"]
    try:
        ctx.timing_open = True   # this process measures the segment: a checkpoint made before it (an approve, a deliver) adds no dead time
    except AttributeError:
        pass


@_safe()
def tick(ctx, state: dict) -> None:
    """The wall time as of now (called where the state is checkpointed): a process that dies loses only what happened since. Only a process
    that opened its own segment (`begin`) ticks: `seg_t0` in a state is an earlier process's clock."""
    t = state.get("timings") if isinstance(state, dict) else None
    if isinstance(t, dict) and "seg_t0" in t and getattr(ctx, "timing_open", False) is True:
        t["wall_s"] = round(_num(t.get("seg_base")) + max(now(ctx) - _num(t.get("seg_t0")), 0.0), 3)


@contextlib.contextmanager
def waiting(ctx, state: dict, kind: str):
    """The time slept in the block is a wait of `kind` ("usage_limit", "outage", "login"), however it ends."""
    started = now(ctx)
    try:
        yield
    finally:
        add(state, "wait", kind, now(ctx) - started)


@_safe()
def gate_done(state: dict, wall: float, g) -> None:
    """A gate that took `wall` seconds, and gave `g` (None: it raised)."""
    add(state, "gate", "all", wall)
    t = _record(state)
    seen = _sub(t, "seen", list) if t is not None else []
    tree = getattr(g, "tree", "") if g is not None else ""
    for run in getattr(g, "stages", ()) or ():
        if getattr(run, "cached", False):
            add(state, "stage", run.name, 0, n=0, cached=1)
            continue
        mark = f"{str(tree)[:16]}:{run.name}" if tree else ""
        again = bool(mark) and mark in seen
        if mark and not again:
            seen.append(mark)
            del seen[:-MAX_SEEN]
        add(state, "stage", run.name, run.seconds, fail=0 if run.ok else 1, **({"re": 1, "re_s": run.seconds} if again else {}))


@_safe()
def served_done(state: dict, served) -> None:
    """What the service `served` (a `services.Running`, or None for a run without one) took: its start-up, and its resets."""
    if served is not None:
        add(state, "service", "start", getattr(served, "ready_s", 0) + getattr(served, "init_s", 0))
        add(state, "service", "reset", getattr(served, "reset_seconds", 0), n=getattr(served, "resets", 0))


def _group(t: dict, name: str) -> dict[str, dict]:
    g = t.get(name)
    return {str(k): v for k, v in g.items() if isinstance(v, dict)} if isinstance(g, dict) else {}


def _spent(rec: dict) -> tuple[int, float]:
    n = rec.get("n")
    return (n if isinstance(n, int) and not isinstance(n, bool) and n > 0 else 0), _num(rec.get("s"))


def _clock(secs: float) -> str:
    s = int(round(secs))
    return f"{s // 3600} h {s % 3600 // 60:02d} min" if s >= 3600 else f"{s // 60} min {s % 60:02d} s" if s >= 60 else f"{s} s"


def _cell(text: object) -> str:
    return "".join(c if c.isprintable() and c != "|" else " " for c in str(text))[:MAX_KEY_CHARS + 20]


@_safe([])
def report_lines(state: dict) -> list[str]:
    """The report's "Where the time went" section; nothing for a state that kept no timings (a run from before they were)."""
    t = state.get("timings") if isinstance(state, dict) else None
    if not isinstance(t, dict) or not isinstance(t.get("wall_s"), (int, float)) or isinstance(t.get("wall_s"), bool):
        return []
    wall = _num(t["wall_s"])
    waits = {k: _spent(v) for k, v in _group(t, "wait").items()}
    work = wall - sum(s for _, s in waits.values())
    rows: list[tuple[str, str, int, float, str]] = []   # (category, item, runs, seconds, note)
    for node, rec in _group(t, "session").items():
        n, s = _spent(rec)
        rows.append(("session", node, n, s, ""))
    stage_total = 0.0
    for name, rec in _group(t, "stage").items():
        n, s = _spent(rec)
        stage_total += s
        notes = [f"{int(_num(rec.get('re')))} re-run on the same tree ({_num(rec.get('re_s')):.1f} s)"] if _num(rec.get("re")) else []
        notes += [f"{int(_num(rec.get('fail')))} red"] if _num(rec.get("fail")) else []
        notes += [f"{int(_num(rec.get('cached')))} verdict kept, not run"] if _num(rec.get("cached")) else []
        if n or s:
            rows.append(("gate stage", name, n, s, ", ".join(notes)))
    for rec in _group(t, "gate").values():
        n, s = _spent(rec)
        if s - stage_total > 0.05:
            rows.append(("gate", GATE_REST, n, s - stage_total, ""))
    for label, rec in _group(t, "scenario").items():
        n, s = _spent(rec)
        rows.append(("hidden scenarios", label, n, s, ""))
    for name, rec in _group(t, "check").items():
        n, s = _spent(rec)
        rows.append(("other checks", name.replace("_", " "), n, s, ""))
    rows = [r for r in rows if r[2] or r[3]]
    rows.sort(key=lambda r: -r[3])
    accounted = sum(r[3] for r in rows)
    share = lambda s: f"{100 * s / work:.1f}%" if work > 0 else ""
    out = ["## Where the time went", "",
           f"Wall time of the run: {wall:.1f} s ({_clock(wall)}) over {int(_num(t.get('segments'))) or 1} process segment"
           f"{'s' if _num(t.get('segments')) > 1 else ''}; time while no process ran is not counted."
           + (" The run began before timings were kept: only what happened since is counted." if t.get("partial") else ""),
           "Waits (a usage limit, an API outage or the lapse of the stored login waited out, not work): "
           + ("; ".join(f"{k.replace('_', ' ')} {s:.1f} s ({n} waits)" for k, (n, s) in waits.items()) if waits else "none") + ".",
           f"Work time (wall time less the waits): {work:.1f} s ({_clock(max(work, 0))}).",
           *([f"{int(t['errors'])} measurements failed and are not in the table."] if isinstance(t.get("errors"), int) and not isinstance(t.get("errors"), bool) and t["errors"] > 0 else []), "",
           "| category | item | runs | total s | mean s | share of work time |", "|---|---|---|---|---|---|"]
    for cat, item, n, s, note in rows:
        out.append(f"| {cat} | {_cell(item)}{f' ({note})' if note else ''} | {n} | {s:.1f} | {s / n:.1f} | {share(s)} |" if n
                   else f"| {cat} | {_cell(item)} | {n} | {s:.1f} | | {share(s)} |")
    out += [f"| orchestrator and unaccounted | git, staging, prompts, probes | | {work - accounted:.1f} | | {share(work - accounted)} |",
            f"| total work time | | | {work:.1f} | | {share(work)} |", ""]
    if rows:
        cat, item, n, s, _ = rows[0]
        out += [f"The largest single item is {cat} {_cell(item)}: {s:.1f} s, {share(s)} of the work time.", ""]
    service = {k: _spent(v) for k, v in _group(t, "service").items()}
    if any(s for _, s in service.values()):
        out += ["Inside the rows above: " + "; ".join(
            f"service {k} {s:.1f} s ({n}x" + (", in the stage times" if k == "reset" else ", in the gate's and the scenario runs' times") + ")"
            for k, (n, s) in service.items() if s) + ".", ""]
    return out
