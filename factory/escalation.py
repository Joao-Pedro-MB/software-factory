"""Which model an attempt uses and what a session is priced at: escalation choices and budget estimates.
Pure helpers over the config and the state; the budget guard that stops a run stays in nodes."""
from __future__ import annotations

from . import models as models_mod
from .arbitration import SUPPORT_BUDGET_USD
from .frozen import hidden_ids


# A judging node and the nodes that wrote what it judges. A judge gets a fallback only when the operator names one for
# it, and `load_config` refuses one that equals the model of that work.
JUDGES = {"plan_review": ("prd",), "holdout": ("implement",), "review": ("implement",), "amend_judge": ("amend",)}


ESCALATION_NODES = ("implement",)   # the nodes whose model can follow the attempt number (`[escalation]`)
MAX_ESCALATION_STEPS = 8
MAX_ESCALATED_RECORDS = 200   # attempts kept in `state["escalated_attempts"]`, second asks in `state["escalated_reasks"]`


def doubted_ground(state: dict, issue: str) -> bool:
    """Whether the only ground of the fix issue `issue` is hidden checks whose latest ruling of the arbiter still says the check is wrong: the issue was made by
    the orchestrator for failing hidden checks and nothing else (`hidden_ids`, so a follow-up of one counts), and each of those checks has, as its latest record in
    `state["holdout"]["arbitrated"]`, the verdict `scenario` not settled (a correction held until a fix was tried, or refused, or not finished: the check was
    judged wrong and stands as stored). A check ruled `code` (singly or by the shared-cause pass: `state["holdout"]["shared_code"]`), or rewritten and failing again, or never judged, is not doubted; an issue with any other ground has none."""
    ids = hidden_ids(state, issue)
    ho = state.get("holdout")
    rows = ho.get("arbitrated") if isinstance(ho, dict) and isinstance(ho.get("arbitrated"), list) else []
    latest = {r["id"]: r for r in rows if isinstance(r, dict) and isinstance(r.get("id"), str)}
    right = {i for i in (ho.get("shared_code") if isinstance(ho, dict) and isinstance(ho.get("shared_code"), list) else []) if isinstance(i, str)}   # the shared-cause pass found the build wrong
    return bool(ids) and all(i not in right and latest.get(i, {}).get("verdict") == "scenario" and latest[i].get("settled") is not True for i in ids)


def attempt_choice(cfg: dict, node: str, state: dict, issue: str) -> tuple[str, bool, bool]:
    """(the model of this session, whether it is an escalated one, whether the escalation was held back). `[escalation] implement = [a, b, ...]`: the model of
    the 1st, 2nd, ... attempt at one issue, the last repeating; the attempt is the counter `implement` keeps for that issue (`state["issue_attempts"]`), so a resumed
    run, an attempt given back after an outage or an interrupt and an issue filed again each get their own step. Without the list, or for any other node, it is the
    node's model as ever. Escalated: not the node's own model. Held back: the step would be another model than the list's first, but the issue's only ground is hidden
    checks the arbiter judged wrong (`doubted_ground`): money for a stronger model would go to a build that may be right, so the attempt keeps the model of the first attempt."""
    base = cfg["models"].get(node, cfg["models"]["default"])
    steps = (cfg.get("escalation") or {}).get(node) or []
    if node not in ESCALATION_NODES or not issue or not steps:
        return base, False, False
    attempt = state.get("issue_attempts", {}).get(issue, 1)
    attempt = attempt if isinstance(attempt, int) and not isinstance(attempt, bool) and attempt > 0 else 1
    model = steps[min(attempt, len(steps)) - 1]
    if not models_mod.same(model, steps[0]) and doubted_ground(state, issue):   # "sonnet" and its full id are one model: not an escalation
        return steps[0], not models_mod.same(steps[0], base), True
    return model, not models_mod.same(model, base), False


def reask_choice(cfg: dict, node: str = "holdout_arbiter") -> tuple[str, bool]:
    """(the model of the arbiter's second ask, whether it is an escalated one). The second ask at a scenario is the last chance, so with `[escalation]` configured
    (the `implement` list: the one ladder there is) it runs on the first model of that list dearer than the node's own model (`models.weight`), as an issue's
    second attempt does; the first ask never does. Without a list, or with none dearer than the node's model, it is the node's model as ever."""
    base = cfg["models"].get(node, cfg["models"]["default"])
    have = models_mod.weight(base)
    for step in (cfg.get("escalation") or {}).get("implement") or []:
        want = models_mod.weight(step)
        if have is not None and want is not None and want > have:
            return step, True
    return base, False


def attempt_model(cfg: dict, node: str, state: dict, issue: str) -> tuple[str, bool]:
    """(the model of this session, whether it is an escalated one): `attempt_choice` without its third answer."""
    return attempt_choice(cfg, node, state, issue)[:2]


def fallback_for(cfg: dict, node: str) -> list[str]:
    table = cfg.get("fallback_models") or {}
    if node in JUDGES:
        return list(table.get(node, []))
    return list(table.get(node, table.get("default", [])))


BUDGET_MARGIN = 1.5   # what a session may cost more than the dearest of its node so far in this run
BUDGET_LIKE = {"amend": ("prd",), "ship": ("decide",), "holdout_arbiter": ("holdout",)}   # a node this run has not run yet is estimated like one it resembles (a session that edits the PRD, a short writing session)


def node_cap(ctx, node: str) -> float:
    """The most one session of `node` may cost (`node_budget_usd`)."""
    caps = ctx.cfg.get("node_budget_usd", {})
    if node == "holdout_support" and node not in caps:   # a configuration not made by `load_config`: the node's own small cap, not the default
        return float(SUPPORT_BUDGET_USD)
    return float(caps.get(node, caps.get("default", 3.0)))


def first_model(cfg: dict, node: str) -> str:
    """The model of the first session of `node` (the first attempt's, when it escalates): what a session not yet run is priced at."""
    return attempt_model(cfg, node, {}, "first")[0]


def priced_at(state_model: object, cost: float, model: str | None) -> float:
    """What a session that cost `cost` on `state_model` would have cost on `model` (the ratio of their relative prices, `models.weight`); the cost
    as it is when either name is not priced or there is no model to price at."""
    have, want = models_mod.weight(state_model), models_mod.weight(model)
    return cost if have is None or want is None or model is None else cost * want / have


def session_costs(state: dict, node: str, model: str | None = None) -> list[float]:
    """The costs of the sessions of `node` in this run (the session records), each priced at `model` when given. Every number is data from a file."""
    ok = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and 0 <= v < float("inf")
    records = state.get("sessions")
    return [priced_at(r.get("model"), r["cost_usd"], model) for r in records if isinstance(r, dict) and r.get("node") == node and ok(r.get("cost_usd"))] \
        if isinstance(records, list) else []


def dearest_session(state: dict, node: str, model: str | None = None) -> float | None:
    """The most one session of `node` has cost in this run, priced at `model` when given (a session on another model is scaled by the relative prices:
    an escalated attempt on a dearer model does not make a cheap one dear, a cheap one does not make a dear one cheap): from the session records; a
    state without any (from before them, or whose list was cut) has what the node cost altogether, which is at least as much; None when the run has not
    paid for this node."""
    ok = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and 0 <= v < float("inf")
    if costs := session_costs(state, node, model):
        return max(costs)
    by_node = state.get("cost_by_node")
    total = by_node.get(node) if isinstance(by_node, dict) else None
    return total if ok(total) and total > 0 else None


def median_session(state: dict, node: str, model: str | None = None) -> float | None:
    """The median cost of the sessions of `node` in this run so far (from the session records, priced at `model` when given), or None when there are none."""
    costs = sorted(session_costs(state, node, model))
    return None if not costs else (costs[len(costs) // 2] if len(costs) % 2 else (costs[len(costs) // 2 - 1] + costs[len(costs) // 2]) / 2)


def review_budget_reason(state: dict) -> str:
    """The partial reason of a review that stopped for budget, from the figures it recorded."""
    b = state.get("review_budget") if isinstance(state.get("review_budget"), dict) else {}
    num = lambda k: f"${b[k]:.2f}" if isinstance(b.get(k), (int, float)) and not isinstance(b.get(k), bool) else "an unknown sum"
    return f"the review stopped for budget before sending work back to be built: {num('left')} left, {num('estimated')} estimated for the work and the rounds after it"


def review_budget_lines(state: dict) -> list[str]:
    """The factory report's section for a review that stopped for budget (nothing when it did not)."""
    if "review_budget" not in state.get("bounds_hit", []):
        return []
    return ["## The review stopped for budget", "", review_budget_reason(state) + ".", "",
            "The findings of that round are recorded in its review document and were not filed as issues, as when the review ends at its round cap.", ""]
