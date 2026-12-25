"""Gates: places where a run may stop for the operator.

A gate is a named edge of the graph (a node and the node it routes to) with a mode. `auto` lets the run through; `pause`
stops it; `shadow` lets it through and records what `pause` would have done; `before_ship` also has `pause_if_partial`, which stops it only when the build would be partial. The mode comes
from `[gates]` in `config.toml` or, for one run, from `factory new --pause-after`, which is kept in the run state. Both are
the operator's: nothing a session writes (a file in the workspace, text in a result, an issue or the PRD) is ever read to
decide whether a gate pauses or whether a pause is over.

A pause is one record, `state["paused"]`, in the run state (outside every sandbox when the sandbox is on). The graph
runner enters it (`enter`, once, after the node has routed and before the next one starts) and the operator's command
leaves it (`leave`, under the run lock). A state without the key is a state that is not paused, so a state from
before gates resumes as it always did.

A gate set to `shadow` never pauses: `shadow` says what it would have done, and the graph runner records that as a
`gate_shadow` event, so the operator can see how often a gate would fire before switching it on.

Whether a gate would pause, and why, is a separate step from pausing: `evaluate` reads the configuration and the state
and changes nothing (it writes no event and no state), so a caller that only wants to know can run it alone.
"""
from __future__ import annotations

import os
import re
import signal
import subprocess
import time

# gate name -> the edge it sits on (a node and the node it routes to), the name `--pause-after` uses (None: configuration
# only), the modes it accepts, what the operator can choose there, what to read
GATES = {
    "after_plan_review": {"edge": ("plan_review", "scaffold"), "flag": "plan_review",
                          "modes": ("auto", "pause", "pause_if_changes", "shadow"), "choices": ("approve", "reject"),
                          "waiting": "the plan passed plan review and waits for you",
                          "reject_to": "prd",
                          "read": ("docs/PRD.md", "docs/decisions.md", "docs/research.md")},
    "before_ship": {"edge": ("review", "ship"), "flag": None,
                    "modes": ("auto", "pause", "pause_if_partial", "shadow"), "choices": ("approve", "another_round", "stop"),
                    "waiting": "the review is over and the build is about to ship",
                    "read": ("docs/review-{rounds}.md", "issues/")},
}
FLAGS = {g["flag"]: name for name, g in GATES.items() if g["flag"]}   # `--pause-after plan_review` -> `after_plan_review`
EXIT_PAUSED = 3
EXIT_STOPPED = 4   # the operator stopped the run at a gate: nothing shipped, and nothing failed
MAX_REASONS = 20
NOTIFY_EVENTS = ("paused", "shipped", "partial", "failed")   # the whole vocabulary of FACTORY_EVENT; a stopped run is the operator's own act and does not notify
NOTIFY_SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
NOTIFY_TIMEOUT_S = 10   # the command is cut off after this long (a module constant so a test need not wait)
MAX_NOTIFY_ARGS = 32
MAX_NOTIFY_ARG = 1000


def check_config(table: object) -> str | None:
    """A problem with a `[gates]` table, or None."""
    if not isinstance(table, dict):
        return "[gates] must be a table"
    for name, mode in table.items():
        if name == "notify_cmd":
            if problem := check_notify(mode):
                return problem
            continue
        if name == "notify_webhook":
            from . import webhook
            if problem := webhook.validate_url(mode):
                return f"[gates] notify_webhook: {problem}"
            continue
        if name not in GATES:
            return f"[gates] {str(name)[:40]!r}: not a gate (have: {', '.join(GATES)}, notify_cmd, notify_webhook)"
        if mode not in GATES[name]["modes"]:
            return f"[gates] {name}: must be one of {', '.join(GATES[name]['modes'])}"
    return None


def check_notify(value: object) -> str | None:
    """A problem with `notify_cmd`, or None: a non-empty list of non-empty strings, never one string (it is run without a shell)."""
    if not isinstance(value, list) or not value:
        return "[gates] notify_cmd: must be a non-empty list of strings (the command and its arguments; it is run without a shell)"
    if len(value) > MAX_NOTIFY_ARGS or not all(isinstance(a, str) and a and len(a) <= MAX_NOTIFY_ARG and "\0" not in a for a in value):
        return (f"[gates] notify_cmd: at most {MAX_NOTIFY_ARGS} arguments, each a non-empty string of at most "
                f"{MAX_NOTIFY_ARG} characters without a NUL")
    return None


def notify(ctx, event: str, state: dict) -> None:
    """Tell the operator, on the host, that a run paused or ended: run `[gates] notify_cmd` (from the configuration only: not
    the run state, not a variant) as an argument list, without a shell, outside every sandbox (this is the orchestrator's own
    process), with the environment we have plus `FACTORY_SLUG` and `FACTORY_EVENT` and nothing else, no input, its output
    thrown away and a short timeout. Both values are checked against their fixed grammar first; no text a session wrote is
    passed. It can fail in every way and the run does not notice: the outcome, the exit code and the state are untouched, and
    all that is left is a warning line in the run log and a `notify` event."""
    table = ctx.cfg.get("gates")
    slug = state.get("slug")
    if event not in NOTIFY_EVENTS or not isinstance(slug, str) or not NOTIFY_SLUG.match(slug):
        return
    if isinstance(table, dict) and isinstance(hook_url := table.get("notify_webhook"), str) and hook_url:
        from . import webhook
        wh = webhook.send_webhook(hook_url, event, {"slug": slug, "node": state.get("node", ""), "cost_usd": round(float(state.get("cost_usd", 0.0)), 4)})
        try:
            if not wh.ok:
                ctx.log(f"warning: notify_webhook did not complete for {event} ({wh.error}); the run is not affected")
        except Exception:
            pass
    argv = table.get("notify_cmd") if isinstance(table, dict) else None
    if argv is None or check_notify(argv):
        return
    reason = None
    try:
        env = {**os.environ, "FACTORY_SLUG": slug, "FACTORY_EVENT": event}
        proc = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                shell=False, start_new_session=True, cwd="/")
        try:
            code = proc.wait(timeout=NOTIFY_TIMEOUT_S)
            if code != 0:
                reason = f"exit {code}"
        except subprocess.TimeoutExpired:
            reason = "timeout"
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                proc.kill()
            try:   # reaped within a bound: a child that cannot be killed must not stall the run
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
    except FileNotFoundError:
        reason = "not found"
    except Exception as e:   # a permission error, a bad executable, anything: named by its type only
        reason = type(e).__name__[:40]
    try:
        ctx.event("notify", event=event, ok=reason is None, **({"reason": reason} if reason else {}))
        if reason:
            ctx.log(f"warning: notify_cmd did not complete for {event} ({reason}); the run is not affected")
    except Exception:
        pass


def mode(cfg: dict, state: dict, gate: str) -> str:
    """The gate's mode. The run's own setting wins over the configuration; anything unrecognised is `auto`."""
    for table in (state.get("gates"), cfg.get("gates")):
        if isinstance(table, dict) and table.get(gate) in GATES[gate]["modes"]:
            return table[gate]
    return "auto"


def evaluate(ctx, state: dict, node: str, nxt: str) -> dict | None:
    """Would the edge node -> nxt pause the run, and for which reasons: `{"gate": name, "reasons": [...]}` when it would,
    else None. A pure step: it reads and changes nothing. `pause` always would; `pause_if_partial` would when the build
    would be partial (the reasons the ship report will print, from the same function, `nodes.reasons_before_ship`); a
    gate the operator just passed (`gate_passed`) would not."""
    for name, g in GATES.items():
        if g["edge"] != (node, nxt) or state.get("gate_passed") == name:
            continue
        how = mode(ctx.cfg, state, name)
        if how == "pause":
            return {"gate": name, "reasons": reasons(ctx, state, name)}
        if how in ("pause_if_partial", "pause_if_changes") and (found := reasons(ctx, state, name)):
            return {"gate": name, "reasons": found}
    return None


def shadow(ctx, state: dict, node: str, nxt: str) -> dict | None:
    """What a gate in `shadow` mode would have done on the edge node -> nxt: `{"gate", "would_pause", "reasons"}`, or None
    when no gate there is in shadow. A shadow gate is judged as the strictest useful form of its gate: `pause_if_partial` for
    `before_ship`, `pause` for the others. Like `evaluate` it reads and changes nothing, and its reasons are the same ones
    (ids, counts, titles and quotes of the idea); the caller only records the answer. It never pauses and never raises."""
    for name, g in GATES.items():
        if g["edge"] != (node, nxt) or mode(ctx.cfg, state, name) != "shadow":
            continue
        found = reasons(ctx, state, name)
        return {"gate": name, "would_pause": bool(found) if name == "before_ship" or (name == "after_plan_review" and state.get("change")) else True,
                "reasons": found}
    return None


def reasons(ctx, state: dict, gate: str) -> list[str]:
    """Why the gate's next step would be partial; empty for a gate with no such notion. When they cannot be worked out,
    that is itself a reason: a gate set to ask the operator never lets the run through for want of an answer."""
    from . import change, nodes   # the graph imports this module, and the nodes import the graph
    if gate == "after_plan_review":   # only a change run has reasons here: the behaviour its plan changes
        try:
            return [str(r)[:300] for r in change.plan_change_reasons(state)][:MAX_REASONS]
        except Exception:
            return ["the behaviour this plan changes could not be worked out"] if state.get("change") else []
    if gate != "before_ship":
        return []
    try:
        return [str(r)[:300] for r in nodes.reasons_before_ship(ctx, state)][:MAX_REASONS]
    except Exception:
        return ["the reasons this build would be partial could not be worked out"]


def enter(ctx, state: dict, gate: str, nxt: str, why: list[str] = ()) -> None:
    """Record the wait. The only place a pause begins. The caller checkpoints."""
    state["paused"] = {"gate": gate, "next": nxt, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "reasons": list(why)}
    ctx.event("gate_pause", gate=gate, next=nxt, reasons=list(why))
    ctx.log(f"■ PAUSED at {gate}: waiting for `factory approve {state.get('slug', '')}`")
    for r in why:
        ctx.log(f"  partial: {r}")
    notify(ctx, "paused", state)


def waiting_text(state: dict, gate: str) -> str:
    """What the operator is told the gate waits for. With plan review skipped (an experiment) the plan did not pass anything."""
    if gate == "after_plan_review" and _skipped(state, "skip_plan_review"):
        return "plan review was skipped (experiment skip_plan_review); the plan waits for you"
    return GATES[gate]["waiting"]


def reads(state: dict, gate: str) -> tuple[str, ...]:
    """What the operator should read at the gate: not the research notes of a run that made none."""
    if state.get("change") and gate == "after_plan_review":   # a change run has no research and no decisions: it has the survey
        return ("docs/PRD.md", "docs/SURVEY.md")
    return tuple(r for r in GATES[gate]["read"] if not (r == "docs/research.md" and _skipped(state, "skip_research")))


def _skipped(state: dict, flag: str) -> bool:
    from . import experiments
    return experiments.on(state, flag)


def waiting(state: dict) -> dict | None:
    """The pause record when the state is paused at a gate this factory knows; else None."""
    rec = state.get("paused")
    if isinstance(rec, dict) and isinstance(rec.get("gate"), str) and rec["gate"] in GATES:
        return rec
    return None


def leave(state: dict) -> dict:
    """End the wait: drop the record and return it. The only place a pause ends. The run goes on at its `node`."""
    return state.pop("paused")
