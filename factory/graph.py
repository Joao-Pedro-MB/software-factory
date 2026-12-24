"""A tiny state-graph runner.

Nodes are plain functions `node(ctx, state) -> next_node_name`. State is a dict
that is checkpointed to disk after every step, so a run can be resumed from the
node it was on. Bounds (retries, budget, total steps) live here so no cycle in
the graph can run forever.
"""
from __future__ import annotations

import contextlib
import copy
import errno
import time
from typing import Callable

from . import gates, limits, loginwait, timings
from .safefs import text

END = "END"
FAILED = "FAILED"
STOPPED = "STOPPED"   # the operator stopped the run at a gate: nothing shipped, nothing failed, nothing to retry
TERMINAL = {END, FAILED, STOPPED}
# What an implement attempt changes in the state before it has ended, kept together: the run and the attempt it counts, the gate claims it made, what it recorded
# of the failure of its gate (and the report, the signatures and the one extra attempt a hidden check grants). A node that is cut off by an interrupt is run again
# from its start on resume, so every one of these is put back to what it was when the node began (the cost, the log and the other keys stay). The node's own
# retries, the review rounds and the plan revisions are changed only when a node ends or fails, so an interrupt never moves them.
ATTEMPT_STATE = ("implement_runs", "issue_attempts", "gate_claims", "failure_sigs", "holdout_hint_used", "gate_failure", "gate_failure_kind", "attempt_report", "leftover_told", "attempt_inflight", "attempt_handbacks")
MAX_OUTAGE_TRIES = 200   # the tries of one node in a dead network, whatever the pause (a pause of 0 must not make the wait last for ever or be spent in a second)
MAX_BACKOFF_S = 600   # the longest pause between two tries of a node after an outage


class NodeError(Exception):
    """A node failed in a way that is worth retrying (bad LLM output, red gate...)."""


class RunStopped(Exception):
    """A failure no retry can fix (a login about to expire): the run stops at once, as FAILED at this node, with
    this message; `factory resume <slug> --retry` continues it once the cause is gone. It costs no retries."""


class MachineStopped(RunStopped):
    """A `RunStopped` whose cause is this machine and not the build: the login, a service that cannot be had, a tool that is not installed, an
    image that is not here. The run is FAILED at its node as for any `RunStopped`, with `state["failure_machine"]` set, so that `factory bench`
    counts the trial apart (`stopped`) and `bench resume` runs it again, instead of calling it a failure of the idea."""


class BudgetExceeded(Exception):
    """The run's total spend cap was hit."""


Node = Callable[["object", dict], str]


class Graph:
    def __init__(self, nodes: dict[str, Node], start: str,
                 skip: Callable[[dict, str], "tuple[str, str] | None"] | None = None):
        self.nodes = nodes
        self.start = start
        self.skip = skip   # (state, node) -> (next node, reason) when this run does not run `node`

    def run(self, ctx, state: dict, max_steps: int = 300) -> dict:
        state.setdefault("node", self.start)
        if state["node"] not in TERMINAL:   # the run goes on (a resume with --retry, say): however it ends this time is told
            state.pop("verdict_told", None)
        state.setdefault("retries", {})
        state.setdefault("last_error", {})
        state.setdefault("history", [])
        state.setdefault("steps", 0)
        state.setdefault("infra_retries", {})   # outages, counted apart from the node's own retries
        timings.begin(ctx, state)   # a new segment of the run's wall time
        max_retries = ctx.cfg["max_node_retries"]
        max_infra = ctx.cfg.get("max_infra_retries", 4)
        backoff = ctx.cfg.get("infra_backoff_s", 30)
        wait_bound = ctx.cfg.get("infra_wait_s", 0)   # how long an API outage is waited out in all, past the counted tries (0: only the counted tries)

        while state["node"] not in TERMINAL and not gates.waiting(state):   # a paused run waits for `factory approve`
            node = state["node"]
            if limits.pending(state) and self._limit_wait(ctx, state, node, fresh=False) == "fail":   # resumed in the middle of a wait
                break
            if state["steps"] - limits.steps_refunded(state) >= max_steps:   # a failed session that was waited out is no step
                self._fail(ctx, state, f"step limit {max_steps} reached at node {node}")
                break
            if self.skip and (skipped := self.skip(state, node)):
                self._skip(ctx, state, node, *skipped)   # no step, no session, no node_start or node_end: it did not run
                continue
            state["steps"] += 1
            counted = {k: copy.deepcopy(state[k]) for k in ATTEMPT_STATE if k in state}   # what the node may charge before it ends: given back if it is cut off
            ctx.log(f"▶ {node}")
            started = time.time()
            self._event(ctx, "node_start", node=node, step=state["steps"])
            try:
                nxt = self.nodes[node](ctx, state)
            except BudgetExceeded as e:
                self._end(ctx, node, started, state, error="budget exceeded")
                self._fail(ctx, state, f"budget exceeded in {node}: {e}")
                break
            except RunStopped as e:
                self._end(ctx, node, started, state, error=f"stopped: {text(e)}")
                if loginwait.wanted(ctx, state, node, e):   # a stored login about to lapse: waited out and renewed, on no counter, no step and no attempt
                    self._give_back(state, counted)
                    limits.refund_step(state)
                    ctx.checkpoint(state)   # before the sleep: a kill or an interrupt leaves the node to run again from its start
                    try:
                        outcome = loginwait.handle(ctx, state, node, e)
                    except KeyboardInterrupt:
                        ctx.checkpoint(state)
                        raise
                    if outcome == "retry":
                        ctx.checkpoint(state)
                        continue
                    self._fail(ctx, state, f"{node}: {outcome}", machine=True)
                    break
                self._fail(ctx, state, f"{node}: {text(e)}", machine=isinstance(e, MachineStopped))
                break
            except KeyboardInterrupt:   # the operator stopped the run: keep what was done, then let it propagate
                self._give_back(state, counted)
                limits.refund_step(state)   # the step stays counted (the next log has a number of its own: this session was paid for) but is not one of the bound's
                self._end(ctx, node, started, state, error="interrupted")
                ctx.checkpoint(state)
                raise
            except Exception as e:   # a NodeError is retryable by design; anything else is treated the same way, so a
                #                      stray exception from agent-controlled input never kills the run uncheckpointed
                # Only a NodeError carries text written for the record. Anything else is named by its type (and, for an
                # OSError, its strerror): its message can hold a path, and this text reaches state.json, run.log and
                # the retried node's prompt, where the holdout store's path must never appear.
                if not isinstance(e, NodeError) and (record := getattr(ctx, "record_error", None)):
                    with contextlib.suppress(OSError):   # a full disk must not stop the failure from being recorded below
                        record(node, e)   # the full traceback, for the operator only: an orchestrator bug must not hide
                msg = text(e) if isinstance(e, NodeError) else (
                    f"unexpected {type(e).__name__}" + (f": {text(e.strerror)}" if isinstance(e, OSError) and e.strerror else ""))
                if isinstance(e, OSError) and e.errno in (errno.ENOSPC, errno.EDQUOT):
                    self._end(ctx, node, started, state, error=msg)
                    self._give_back(state, counted)
                    self._fail(ctx, state, f"{node}: stopped for the environment, not for the build: the disk is full; free space, then continue with "
                               f"`factory resume {state.get('slug', '<run>')} --retry`", machine=True)
                    break
                transient = isinstance(e, NodeError) and getattr(e, "transient", False)
                if transient and getattr(e, "fault", "") == "sandbox":   # the sandbox wrapper could not start a command: the node runs again from its start, and takes no attempt of the issue with it
                    self._give_back(state, counted)
                counter = "infra_retries" if transient else "retries"
                limit = max_infra if transient else max_retries
                self._end(ctx, node, started, state, error=msg, transient=transient)
                state["last_error"][node] = msg[-4000:]
                state["history"].append({"node": node, "error": msg[:500]})
                if transient and getattr(e, "fault", "") == "limit":   # a usage limit is waited out, on no counter and no step; the probe may say it was an outage
                    limits.refund_step(state)   # before the probe and the first pause: an interrupt there neither counts the step nor loses the session's cost
                    ctx.checkpoint(state)
                    outcome = self._limit_wait(ctx, state, node, fresh=True, model=getattr(e, "model", ""),
                                               retry_after_s=getattr(e, "retry_after_s", None))
                    if outcome == "fail":
                        break
                    if outcome == "retry":
                        ctx.checkpoint(state)
                        continue
                    limits.refund_step(state, -1)   # the probe says it was an outage after all: an ordinary failure counts its step
                n = state[counter].get(node, 0) + 1
                state[counter][node] = n
                if transient:
                    ctx.log(f"✗ {node} hit {'a failure of the sandbox wrapper' if getattr(e, 'fault', '') == 'sandbox' else 'an outage'} (transient {n}/{limit + 1}): {msg[:300]}")
                    outage = getattr(e, "fault", "") == "outage"
                    pause = min(MAX_BACKOFF_S, backoff * 2 ** min(n - 1, 20))
                    waited = state.setdefault("infra_waited_s", {})
                    if outage:
                        limits.refund_step(state)   # a try in a dead network is no step of the bound (its log keeps its own number)
                    if outage and n > limit and pause > 0 and n <= MAX_OUTAGE_TRIES and waited.get(node, 0) + pause <= wait_bound:   # the counted tries are used up, the API is still down: wait on, within the bound
                        limit = n
                    if n > limit:
                        if outage:
                            self._fail(ctx, state, f"{node}: stopped for the environment, not for the build: the API could not be reached for "
                                       f"{round(waited.get(node, 0) / 60)} minutes ({n} tries in a row). Nothing is wrong with the work done so far; "
                                       f"when the network is back, continue with `factory resume {state.get('slug', '<run>')} --retry` "
                                       f"(a bench sweep: `bench resume <sweep>`). Last error: {msg[:300]}", machine=True)
                            break
                        if getattr(e, "fault", "") == "sandbox":
                            self._fail(ctx, state, f"{node}: stopped for the environment, not for the build: the sandbox wrapper could not start a command ({n} tries in a row; "
                                       f"the wrapper's own message is in the run's errors.log). Nothing is wrong with the work done so far; "
                                       f"continue with `factory resume {state.get('slug', '<run>')} --retry` (a bench sweep: `bench resume <sweep>`). "
                                       f"Last error: {msg[:300]}", machine=True)
                            break
                        # only an API outage that lasts is the machine's (`fault` "outage" or "limit", carried by `AgentFailed`); a timeout, an untrusted ending or
                        # an exit by signal can be the build's own doing (a hanging test, a session that kills its claude), and the bench scores it `failed`
                        self._fail(ctx, state, f"{node}: transient failures persisted ({n} in a row): {msg[:500]}",
                                   machine=getattr(e, "fault", "") in ("outage", "limit"))
                        break
                    waited[node] = waited.get(node, 0) + pause
                    ctx.checkpoint(state)   # before the pause: an interrupt (or a crash) loses nothing
                    ctx.log(f"  waiting {pause:g}s before trying {node} again")
                    try:
                        with timings.waiting(ctx, state, "outage"):
                            getattr(ctx, "sleep", time.sleep)(pause)
                    except KeyboardInterrupt:
                        ctx.checkpoint(state)
                        raise
                    continue
                ctx.log(f"✗ {node} failed (attempt {n}/{max_retries + 1}): {msg[:300]}")
                if n > limit:
                    self._fail(ctx, state, f"{node} failed {n} times: {msg[:500]}")
                    break
                ctx.checkpoint(state)
                continue
            if nxt not in self.nodes and nxt not in TERMINAL:
                raise ValueError(f"node {node} routed to unknown node {nxt!r}")
            state["retries"].pop(node, None)
            state["infra_retries"].pop(node, None)
            state.get("infra_waited_s", {}).pop(node, None)
            state.get("login_waits", {}).pop(node, None)
            state["last_error"].pop(node, None)
            limits.settled(state)
            state["history"].append(
                {"node": node, "next": nxt, "secs": round(time.time() - started, 1),
                 "cost_usd": round(state.get("cost_usd", 0.0), 4)}
            )
            self._end(ctx, node, started, state, next=nxt)
            ctx.log(f"✓ {node} → {nxt}  (total ${state.get('cost_usd', 0.0):.2f})")
            state["node"] = nxt
            if nxt not in TERMINAL and (hit := gates.evaluate(ctx, state, node, nxt)):
                gates.enter(ctx, state, hit["gate"], nxt, hit["reasons"])   # the one place a pause begins: the node has routed, the next has not run
            elif nxt not in TERMINAL:
                self._shadow(ctx, state, node, nxt)
            state.pop("gate_passed", None)   # set by the review an operator's edit asked for: good for this one crossing
            ctx.checkpoint(state)
        try:
            if state["node"] in TERMINAL:
                ctx.checkpoint(state)   # persist terminal state (e.g. FAILED) before notify/retro can be interrupted
                if not state.get("verdict_told"):   # a run taken up after its end (for its pull request, say) is not announced again
                    self._verdict(ctx, state)
                    state["verdict_told"] = True
        finally:
            timings.tick(ctx, state)
            ctx.checkpoint(state)
        return state

    @staticmethod
    def _give_back(state: dict, counted: dict) -> None:
        """Put the run, attempt and step counters of `ATTEMPT_STATE` back as they were when the node began (it did not end: it is run again from its start)."""
        for key in ATTEMPT_STATE:
            if key in counted:
                state[key] = counted[key]
            else:
                state.pop(key, None)

    def _limit_wait(self, ctx, state: dict, node: str, *, fresh: bool, model: str = "", retry_after_s: float | None = None) -> str:
        """Wait out a usage limit (`limits.wait_out`). "retry": the node runs again. "outage": the probe says the limit is over, so for a session
        that just failed it is an ordinary outage, and for a run that was resumed the node simply runs. "fail": the run ended here, as the
        machine's failure or for budget. An interrupt in a pause is checkpointed (the deadline is in the state) and propagates."""
        try:
            outcome, why = limits.wait_out(ctx, state, node, fresh=fresh, model=model, retry_after_s=retry_after_s)
        except KeyboardInterrupt:
            ctx.checkpoint(state)
            raise
        if outcome == "stop":
            self._fail(ctx, state, f"{node}: {why}; `factory resume {state.get('slug', '<slug>')} --retry` asks again (the wait bound starts anew)", machine=True)
            return "fail"
        if outcome == "budget":
            self._fail(ctx, state, f"budget exceeded in {node}: {why}")
            return "fail"
        return "outage" if fresh and outcome == "outage" else "retry"

    def _skip(self, ctx, state: dict, node: str, nxt: str, reason: str) -> None:
        """A node this run does not run (an experiment flag): one `node_skipped` event and a history line, then the edge
        to `nxt` is crossed as if the node had routed there, so a gate on that edge still applies."""
        self._event(ctx, "node_skipped", node=node, next=nxt, reason=reason)
        state["history"].append({"node": node, "next": nxt, "skipped": True})
        ctx.log(f"– {node} skipped ({reason}) → {nxt}")
        state["node"] = nxt
        if nxt not in TERMINAL and (hit := gates.evaluate(ctx, state, node, nxt)):
            gates.enter(ctx, state, hit["gate"], nxt, hit["reasons"])
        elif nxt not in TERMINAL:
            self._shadow(ctx, state, node, nxt)
        state.pop("gate_passed", None)
        ctx.checkpoint(state)

    @staticmethod
    def _shadow(ctx, state: dict, node: str, nxt: str) -> None:
        """A gate in shadow mode: say what it would have done. Never pauses, never changes the state, never fails the run."""
        try:
            hit = gates.shadow(ctx, state, node, nxt)
            if hit and state.get("gate_passed") != hit["gate"]:
                Graph._event(ctx, "gate_shadow", gate=hit["gate"], would_pause=hit["would_pause"],
                             n_reasons=len(hit["reasons"]), reasons=hit["reasons"])
        except Exception as e:
            Graph._nonfatal(ctx, "gate shadow", e)

    @staticmethod
    def _nonfatal(ctx, what: str, exc: BaseException) -> None:
        """Say that a step that may never fail the run raised: one line in the run's errors file (`ctx.record_note`), with the
        exception's type and the start of its message on one line. Recording is itself guarded: a context with no such hook, or
        a hook that raises, leaves the run as it was."""
        try:
            message = " ".join(str(exc).split())[:200]
            ctx.record_note(f"non-fatal error in {what}: {type(exc).__name__}: {message}")
        except Exception:
            pass

    @staticmethod
    def _event(ctx, kind: str, **fields) -> None:
        if (hook := getattr(ctx, "event", None)) is not None:
            hook(kind, **fields)

    def _end(self, ctx, node: str, started: float, state: dict, *, error: str | None = None, **fields) -> None:
        self._event(ctx, "node_end", node=node, step=state["steps"], ok=error is None, secs=round(time.time() - started, 1),
                    cost_usd=round(state.get("cost_usd", 0.0), 4), **({"error": error} if error is not None else {}), **fields)

    def _verdict(self, ctx, state: dict) -> None:
        """The last line of a run: how it ended. `partial_reasons` hold ids, titles and counts only."""
        if state["node"] == FAILED:
            result, extra = "failed", {"failure": state.get("failure", "")}
        elif state["node"] == STOPPED:
            result, extra = "stopped", {"reasons": list(state.get("stopped", {}).get("reasons", []))}
        else:
            result, extra = state.get("outcome", "complete"), {"reasons": list(state.get("partial_reasons", []))}
        self._event(ctx, "verdict", result=result, cost_usd=round(state.get("cost_usd", 0.0), 4),
                    steps=state["steps"], **extra)
        if result != "stopped":   # the operator ended it themselves
            gates.notify(ctx, {"failed": "failed", "partial": "partial"}.get(result, "shipped"), state)
            self._retro(ctx, state)

    @staticmethod
    def _retro(ctx, state: dict) -> None:
        """After the verdict and the notification: the retro, when the operator switched it on. It runs last so that nothing
        it does can come before them, and whatever it does (it catches its own failures too) the outcome stands."""
        try:
            from . import retro   # the retro imports the nodes, which import this module
            retro.run(ctx, state)
        except Exception as e:
            Graph._nonfatal(ctx, "retro", e)

    @staticmethod
    def _fail(ctx, state: dict, reason: str, machine: bool = False) -> None:
        state["failed_at"] = state["node"]
        state["failure"] = reason
        if machine:
            state["failure_machine"] = True   # the cause is the machine's (`MachineStopped`), not the build's
        else:
            state.pop("failure_machine", None)
        state["node"] = FAILED
        ctx.log(f"■ FAILED: {reason}")


def reopen(state: dict) -> None:
    """A FAILED run made ready to go on at the node it failed at, as `factory resume --retry` does: its retries and its failure are forgotten."""
    state["node"] = state.pop("failed_at")
    state["retries"].pop(state["node"], None)
    state.get("infra_retries", {}).pop(state["node"], None)
    state.get("infra_waited_s", {}).pop(state["node"], None)
    state.get("login_waits", {}).pop(state["node"], None)
    state.pop("failure", None)
    state.pop("failure_machine", None)
    limits.forget(state)   # the operator asked again: the bound on waiting for a usage limit starts anew
