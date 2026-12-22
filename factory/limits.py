"""A usage limit is waited out, not failed.

A session that ended in a usage limit (`llm.classify_fault`: "limit") is not the build's fault and not an ordinary outage: a retry in
half a minute meets the same limit. The result document of a run's sessions (`--output-format json`) carries no reset time; the
`rate_limit_event` of `stream-json` does. So the orchestrator asks with a probe of its own (`nodes.limit_probe`: the model whose session failed (the cheapest when it is not known), no
tools, a few cents, an empty directory) and plans the wait here:

- `rejected` with a reset time that is believable: wait until it plus a minute, then the node runs again;
- `allowed`: the limit is over or never was, so the failure is an ordinary outage, on its counter;
- nothing usable (no probe, a probe that failed or said nothing, a value that is not believable): a pause, a minute at the first limit
  failure and doubling at each further one up to half an hour, and then the node itself is the test: the probe is asked once per failure,
  never again after a pause, so a probe that says nothing cannot keep the run from trying.

Every number the probe returns is data: it is checked here, and a forged or odd one can cost waiting time only, and only within
`usage_limit_wait_s` (all the waits of a run together). The wait is wall-clock time, slept in pieces of at most a minute (a suspended
machine's monotonic clock stands still), and its deadline is kept in `state["limit_wait"]`, so that an interrupted run that is resumed waits
only for the rest. Nothing here quotes a session's text; the messages hold fixed words and numbers.
"""
from __future__ import annotations

import json
import math
import os
import time
from dataclasses import dataclass

from . import timings

DEFAULT_WAIT_S = 6 * 3600      # `usage_limit_wait_s` when the configuration has none
MAX_WAIT_S = 30 * 86400        # the most `usage_limit_wait_s` may be (checked at load)
RESET_MARGIN_S = 60            # waited for after the reset time, and the least a wait for one lasts
PIECE_S = 60                   # a wait is slept in pieces of at most this: the wall clock is looked at between them
FIRST_PAUSE_S, LAST_PAUSE_S = 60, 1800   # the doubling pauses when no reset time is known
MAX_PAUSES = 20                # the exponent is kept below this: a damaged state cannot overflow it
PAST_TOLERANCE_S = 300         # a reset time this far in the past is still a reset time (the other side's clock)
MAX_AHEAD_S = 8 * 86400        # a reset time further away than this is not believed (the longest window the plans have is a week)
PROBE_BUDGET_USD = 0.05        # "a few cents"
MAX_PROBES = 40                # per run: past it the pauses go on without a probe
MIN_SESSION_USD = 0.10         # `nodes._call` refuses to start a session below this much budget
PROBE_MODEL = "claude-haiku-5-5"
PROBE_TIMEOUT_S = 90
PROBE_PROMPT = "Reply with the single word: ok"
KINDS = ("reset", "pause")


@dataclass(frozen=True)
class Probe:
    status: str = "unknown"        # "allowed", "rejected" or "unknown"
    resets_at: object = None       # epoch seconds, as the probe says them: `sane_reset` decides whether they are believed
    cost_usd: float = 0.0


def _number(value: object) -> float | None:
    """A finite number (not a bool), or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        out = float(value)
    except OverflowError:
        return None
    return out if math.isfinite(out) else None


def sane_reset(value: object, now: float) -> float | None:
    """A reset time (epoch seconds) that can be believed: a finite number, not in the past beyond `PAST_TOLERANCE_S` and not more than
    `MAX_AHEAD_S` ahead. None otherwise (the caller then has nothing usable)."""
    t = _number(value)
    if t is None or t < now - PAST_TOLERANCE_S or t > now + MAX_AHEAD_S:
        return None
    return t


def read_stream(stdout: str) -> tuple[str, object]:
    """(status, resetsAt) of the last `rate_limit_event` of a `stream-json` output: the status is "allowed" ("allowed_warning" too),
    "rejected" or "unknown"; the reset time is a finite number or None. Lines that are not JSON, and events that are not of this shape, are
    skipped. What is returned is data a session's process could have written: the caller checks it (`sane_reset`)."""
    status, reset = "unknown", None
    for raw in (stdout or "").splitlines():
        try:
            doc = json.loads(raw)
        except ValueError:
            continue
        info = doc.get("rate_limit_info") if isinstance(doc, dict) and doc.get("type") == "rate_limit_event" else None
        if not isinstance(info, dict):
            continue
        seen = info.get("status")
        if seen in ("allowed", "allowed_warning"):
            status = "allowed"
        elif seen == "rejected":
            status = "rejected"
        else:
            continue
        reset = _number(info.get("resetsAt"))
    return status, reset


def probe_result(stdout: str, returncode: int, budget: float) -> Probe:
    """The probe session's answer from its stream and exit status. Charged as any session is: the document's `total_cost_usd` (clamped to the
    budget) when the process ended by itself with 0 or 1 and the final document has a usable one, the whole budget otherwise."""
    status, reset = read_stream(stdout)
    cost = budget
    if returncode in (0, 1):
        for raw in (stdout or "").splitlines():
            try:
                doc = json.loads(raw)
            except ValueError:
                continue
            if isinstance(doc, dict) and doc.get("type") == "result":
                c = _number(doc.get("total_cost_usd"))
                cost = budget if c is None or c < 0 else min(c, budget)
    return Probe(status, reset, cost)


# ---------------------------------------------------------------- the book kept in the state

def book(state: dict) -> dict:
    """`state["limit_wait"]`, made well formed: a state saved before this change has none, and a damaged one is read as far as it can be. Only
    numbers and known words are kept."""
    raw = state.get("limit_wait")
    raw = raw if isinstance(raw, dict) else {}
    out: dict = {}
    used = _number(raw.get("used_s"))
    out["used_s"] = used if used is not None and used >= 0 else 0.0
    k = raw.get("pause_k")
    out["pause_k"] = k if isinstance(k, int) and not isinstance(k, bool) and 0 <= k <= MAX_PAUSES else 0
    for key in ("steps", "probes"):
        n = raw.get(key)
        out[key] = n if isinstance(n, int) and not isinstance(n, bool) and 0 <= n <= 10 ** 6 else 0
    until, kind = _number(raw.get("until")), raw.get("kind")
    if until is not None and kind in KINDS:
        out["until"], out["kind"] = until, kind
    reset = _number(raw.get("reset"))
    if reset is not None:
        out["reset"] = reset
    model = raw.get("model")
    if isinstance(model, str) and 0 < len(model) <= 100 and model.isprintable():
        out["model"] = model   # the model whose session hit the limit: a limit can be that model's alone, so the probe asks with it
    state["limit_wait"] = out
    return out


def pending(state: dict) -> bool:
    """A wait is in progress (or was interrupted): the state holds its deadline."""
    raw = state.get("limit_wait")
    return isinstance(raw, dict) and _number(raw.get("until")) is not None and raw.get("kind") in KINDS


def steps_refunded(state: dict) -> int:
    """Steps the limit waits gave back: a failed session that was waited out is not a step."""
    raw = state.get("limit_wait")
    n = raw.get("steps") if isinstance(raw, dict) else 0
    return n if isinstance(n, int) and not isinstance(n, bool) and 0 <= n <= 10 ** 6 else 0


def refund_step(state: dict, by: int = 1) -> None:
    lw = book(state)
    lw["steps"] = max(lw["steps"] + by, 0)


def settled(state: dict) -> None:
    """A node went on: the doubling pauses begin again at a minute at the next limit. The time used stays used."""
    raw = state.get("limit_wait")
    if isinstance(raw, dict):
        raw["pause_k"] = 0
        for key in ("until", "kind", "reset"):
            raw.pop(key, None)


def forget(state: dict) -> None:
    """`factory resume --retry`: the operator asked again, so the bound starts anew."""
    raw = state.get("limit_wait")
    if isinstance(raw, dict):
        raw["used_s"] = 0.0
        raw["probes"] = 0
        settled(state)


def when(epoch: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(epoch))


def status_line(state: dict, now: float) -> str:
    """What `factory status` says about a wait that is still ahead, "" when there is none."""
    raw = state.get("limit_wait")
    until = _number(raw.get("until")) if isinstance(raw, dict) else None
    if until is None or until <= now or until > now + MAX_AHEAD_S + MAX_WAIT_S or raw.get("kind") not in KINDS:
        return ""
    return (f"waiting for the usage limit until {when(until)} ("
            + ("the reset time the API reported plus a minute" if raw["kind"] == "reset" else "no reset time is known: the pauses double and the limit is asked again after each")
            + "); `factory resume` goes on from here")


# ---------------------------------------------------------------- planning and waiting

def _emit(ctx, kind: str, **fields: object) -> None:
    if (hook := getattr(ctx, "event", None)) is not None:
        hook(kind, **fields)


def sleep_until(ctx, deadline: float, clock, stop=None) -> None:
    """Sleep until the wall clock reads `deadline`, with `ctx.sleep` in pieces of at most `PIECE_S`: a machine that was suspended finds
    the deadline passed when it wakes. The sum of the pieces is also bounded by what was asked, so a clock that does not move cannot hold
    the run. `stop`: a function looked at before each piece; when it says True the wait ends there."""
    sleep = getattr(ctx, "sleep", None) or time.sleep
    rest = deadline - clock()
    slept = 0.0
    while rest - slept > 0 and clock() < deadline and not (stop is not None and stop()):
        piece = min(PIECE_S, rest - slept)
        sleep(piece)
        slept += piece


def _charge(state: dict, cost: float) -> None:
    state["cost_usd"] = state.get("cost_usd", 0.0) + cost
    by_node = state.setdefault("cost_by_node", {})
    by_node["limit_probe"] = round(by_node.get("limit_probe", 0.0) + cost, 4)


def _ask(ctx, state: dict, lw: dict) -> tuple[Probe, bool]:
    """(the probe's answer as data, whether it answered). Never raises (an Exception is nothing usable), never asks without a budget
    for it and a session after it, and charges what it cost."""
    probe = getattr(ctx, "probe_limit", None)
    if probe is None or lw["probes"] >= MAX_PROBES:
        return Probe(), False
    total = ctx.cfg.get("total_budget_usd")
    if isinstance(total, (int, float)) and not isinstance(total, bool) and total - state.get("cost_usd", 0.0) < MIN_SESSION_USD + PROBE_BUDGET_USD:
        return Probe(), False   # a probe and then a session do not fit: the pauses go on without it
    lw["probes"] += 1
    try:
        got = probe(PROBE_BUDGET_USD, lw.get("model", ""))
    except KeyboardInterrupt:   # killed while it worked: it may have spent all of its budget, as for any session that is killed
        _charge(state, PROBE_BUDGET_USD)
        raise
    except Exception:
        return Probe(), False   # a probe that cannot answer is no test of the limit: after the pause the session is
    if not isinstance(got, Probe):
        return Probe(), False
    cost = _number(got.cost_usd)
    cost = PROBE_BUDGET_USD if cost is None else min(max(cost, 0.0), PROBE_BUDGET_USD)
    _charge(state, cost)
    status = got.status if got.status in ("allowed", "rejected") else "unknown"
    return Probe(status, got.resets_at, cost), True


def _warn_login(ctx, wait_s: float) -> None:
    """A session started after the wait needs the stored login to be good then: say so now when it will not be. The check before the next
    session decides; this is a line in the log."""
    if getattr(ctx, "session_sandbox", None) is None:
        return
    from . import sandbox   # sandbox imports graph, which imports this module
    if not any(k in os.environ for k in sandbox.SESSION_ENV_KEEP) and (problem := sandbox.login_problem(within=wait_s)):
        ctx.log(f"  warning: {problem} (the wait is {round(wait_s / 60)} minutes)")


def wait_out(ctx, state: dict, node: str, *, fresh: bool, model: str = "", retry_after_s: float | None = None) -> tuple[str, str]:
    """Plan and sit out the wait for a usage limit. `fresh`: a session just ended in the limit; not fresh: the run was resumed with a wait
    in the state. `retry_after_s`: an explicit Retry-After / reset delay reported by a non-Claude provider (429 header or error payload).
    Returns (what to do, message): "retry", "outage", "stop", or "budget"."""
    clock = getattr(ctx, "clock", None) or time.time
    bound = ctx.cfg.get("usage_limit_wait_s", DEFAULT_WAIT_S)
    bound = bound if isinstance(bound, (int, float)) and not isinstance(bound, bool) and 0 <= bound <= MAX_WAIT_S else DEFAULT_WAIT_S
    lw = book(state)
    if fresh and isinstance(model, str) and 0 < len(model) <= 100 and model.isprintable():
        lw["model"] = model   # kept in the state: a resumed wait asks about the same model
    total = ctx.cfg.get("total_budget_usd")
    if isinstance(total, (int, float)) and not isinstance(total, bool) and total - state.get("cost_usd", 0.0) < MIN_SESSION_USD:
        lw.pop("until", None)
        lw.pop("kind", None)
        return "budget", f"${state.get('cost_usd', 0.0):.2f} spent of ${total:.2f}: no session can start after a wait"
    if not fresh:   # resumed with a wait in the state: its rest (never more than the bound now allows), then the node is the test
        until, kind = lw.pop("until", None), lw.pop("kind", None)
        lw.pop("reset", None)
        now = clock()
        if until is not None and bound > 0 and until - now <= MAX_AHEAD_S + RESET_MARGIN_S:
            until = min(until, now + bound)   # a state edited, or a bound lowered since: no longer than the bound itself
            lw["until"], lw["kind"] = until, kind
            with timings.waiting(ctx, state, "usage_limit"):
                sleep_until(ctx, until, clock)
            lw.pop("until", None)
            lw.pop("kind", None)
        return "retry", ""
    if bound <= 0:
        return "stop", "the API reports a usage limit, and usage_limit_wait_s is 0 (it is not waited out)"
    now = clock()
    ra = _number(retry_after_s)
    if ra is not None and 0 < ra <= MAX_AHEAD_S:
        answer = Probe("rejected", now + ra, 0.0)
    else:
        # one probe per failure; after a pause the node itself is the test (a probe that says nothing must not keep the run from trying)
        answer, _ = _ask(ctx, state, lw)
        if answer.status == "allowed":
            return "outage", ""
        now = clock()
    reset = sane_reset(answer.resets_at, now) if answer.status == "rejected" else None
    if reset is not None:
        wait, kind = max(reset + RESET_MARGIN_S - now, RESET_MARGIN_S), "reset"
    else:
        wait, kind = min(LAST_PAUSE_S, FIRST_PAUSE_S * 2 ** lw["pause_k"]), "pause"
    if lw["used_s"] + wait > bound:
        if reset is not None:
            return "stop", (f"the API reports a usage limit that resets at {when(reset)}, which is more than is left of usage_limit_wait_s "
                            f"({max(bound - lw['used_s'], 0):.0f} s of {bound:g} s)")
        return "stop", (f"the API reports a usage limit and nothing says when it lifts; the pauses, and the sessions tried after them, used up "
                        f"usage_limit_wait_s ({bound:g} s)")
    if kind == "pause":
        lw["pause_k"] = min(lw["pause_k"] + 1, MAX_PAUSES)
    lw["used_s"] += wait
    lw["until"], lw["kind"] = now + wait, kind
    if reset is not None:
        lw["reset"] = reset
    else:
        lw.pop("reset", None)
    ctx.log(f"  usage limit: waiting {wait:.0f}s until {when(now + wait)} "
            + ("(the reset time the API reported, plus a minute)" if kind == "reset" else "(no reset time is known; the pauses double)")
            + f" — {lw['used_s']:.0f}s of {bound:g}s used")
    _warn_login(ctx, wait)
    _emit(ctx, "limit_wait", node=node, wait_kind=kind, wait_s=round(wait), until=round(now + wait), used_s=round(lw["used_s"]),
          bound_s=round(bound), probed=answer.status != "unknown")
    ctx.checkpoint(state)   # before the pause: an interrupt (or a crash) keeps the deadline
    with timings.waiting(ctx, state, "usage_limit"):
        sleep_until(ctx, lw["until"], clock)
    lw.pop("until", None)
    lw.pop("kind", None)
    return "retry", ""
