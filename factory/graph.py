"""A tiny state-graph runner.

Nodes are plain functions `node(ctx, state) -> next_node_name`. State is a dict
that is checkpointed to disk after every step, so a run can be resumed from the
node it was on. Bounds (retries, budget, total steps) live here so no cycle in
the graph can run forever.
"""
from __future__ import annotations

import time
from typing import Callable

from . import gates
from .safefs import text

END = "END"
FAILED = "FAILED"
STOPPED = "STOPPED"   # the operator stopped the run at a gate: nothing shipped, nothing failed, nothing to retry
TERMINAL = {END, FAILED, STOPPED}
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
        state.setdefault("retries", {})
        state.setdefault("last_error", {})
        state.setdefault("history", [])
        state.setdefault("steps", 0)
        state.setdefault("infra_retries", {})   # outages, counted apart from the node's own retries
        max_retries = ctx.cfg["max_node_retries"]
        max_infra = ctx.cfg.get("max_infra_retries", 4)
        backoff = ctx.cfg.get("infra_backoff_s", 30)

        while state["node"] not in TERMINAL and not gates.waiting(state):   # a paused run waits for `factory approve`
            node = state["node"]
            if state["steps"] >= max_steps:
                self._fail(ctx, state, f"step limit {max_steps} reached at node {node}")
                break
            if self.skip and (skipped := self.skip(state, node)):
                self._skip(ctx, state, node, *skipped)   # no step, no session, no node_start or node_end: it did not run
                continue
            state["steps"] += 1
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
                self._fail(ctx, state, f"{node}: {text(e)}", machine=isinstance(e, MachineStopped))
                break
            except KeyboardInterrupt:   # the operator stopped the run: keep what was done, then let it propagate
                self._end(ctx, node, started, state, error="interrupted")
                ctx.checkpoint(state)
                raise
            except Exception as e:   # a NodeError is retryable by design; anything else is treated the same way, so a
                #                      stray exception from agent-controlled input never kills the run uncheckpointed
                # Only a NodeError carries text written for the record. Anything else is named by its type (and, for an
                # OSError, its strerror): its message can hold a path, and this text reaches state.json, run.log and
                # the retried node's prompt, where the holdout store's path must never appear.
                if not isinstance(e, NodeError) and (record := getattr(ctx, "record_error", None)):
                    record(node, e)   # the full traceback, for the operator only: an orchestrator bug must not hide
                msg = text(e) if isinstance(e, NodeError) else (
                    f"unexpected {type(e).__name__}" + (f": {text(e.strerror)}" if isinstance(e, OSError) and e.strerror else ""))
                transient = isinstance(e, NodeError) and getattr(e, "transient", False)
                counter = "infra_retries" if transient else "retries"
                limit = max_infra if transient else max_retries
                self._end(ctx, node, started, state, error=msg, transient=transient)
                n = state[counter].get(node, 0) + 1
                state[counter][node] = n
                state["last_error"][node] = msg[-4000:]
                state["history"].append({"node": node, "error": msg[:500]})
                if transient:
                    ctx.log(f"✗ {node} hit an outage (transient {n}/{limit + 1}): {msg[:300]}")
                    if n > limit:
                        self._fail(ctx, state, f"{node}: transient failures persisted ({n} in a row): {msg[:500]}")
                        break
                    pause = min(MAX_BACKOFF_S, backoff * 2 ** (n - 1))
                    ctx.checkpoint(state)   # before the pause: an interrupt (or a crash) loses nothing
                    ctx.log(f"  waiting {pause:g}s before trying {node} again")
                    try:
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
            state["last_error"].pop(node, None)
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
        if state["node"] in TERMINAL:
            self._verdict(ctx, state)
        ctx.checkpoint(state)
        return state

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
        except Exception:
            pass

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
    state.pop("failure", None)
    state.pop("failure_machine", None)
