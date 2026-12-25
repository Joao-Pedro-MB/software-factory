"""Which model an attempt uses and what a session is priced at: escalation choices and budget estimates.
Pure helpers over the config and the state; the budget guard that stops a run stays in nodes."""
from __future__ import annotations

from . import models as models_mod
from .arbitration import SUPPORT_BUDGET_USD
from .frozen import hidden_ids


# A judging node and the nodes that wrote what it judges. A judge gets a fallback only when the operator names one for
# it, and `load_config` refuses one that equals the model of that work.
JUDGES = {"plan_review": ("prd",), "holdout": ("implement",), "review": ("implement",), "amend_judge": ("amend",)}
# The same, for the family rule (`judge_separation`): every node whose model judges the work of another, the arbiter and the reading of the PRD of a hidden check included
# (they get no fallback of their own, as the judges of `JUDGES` do, so `JUDGES` stays as it is: `fallback_for` and the model-level checks depend on it).
SEPARATED = {"plan_review": ("prd",), "review": ("implement",), "holdout": ("implement",), "holdout_arbiter": ("implement",), "holdout_support": ("implement",), "amend_judge": ("amend",)}
SEPARATION = ("auto", "model", "family")   # `judge_separation`: "model" a judge is not the model it judges (as ever), "family" nor of the lineage of its author, "auto" the family rule once the configuration names more than one lineage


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
    second attempt does; the first ask never does. Without a list, or with none dearer than the node's model, it is the node's model as ever. Under the family rule
    (`judge_separation`) a step of the lineage of any model `implement` can run on is skipped, so the arbiter is never of its author's lineage: those are the
    node's own model, its fallbacks and every step of the list (the build was written by one of them, and the load check holds the other judges apart from all of them). A step is
    itself such a model, so with the checks as they are this keeps the ask on the node's own model; the rule is stated once, here, and holds for a list that changes."""
    base = cfg["models"].get(node, cfg["models"]["default"])
    have = models_mod.weight(base, cfg)
    barred = {models_mod.family(m) for _, m in _side(cfg, "implement", True)} if cfg.get("judge_separation_rule") == "family" else set()
    for step in (cfg.get("escalation") or {}).get("implement") or []:
        if barred and (models_mod.family(step) is None or models_mod.family(step) in barred):
            continue
        want = models_mod.weight(step, cfg)
        if have is not None and want is not None and want > have:
            return step, True
    return base, False


def attempt_model(cfg: dict, node: str, state: dict, issue: str) -> tuple[str, bool]:
    """(the model of this session, whether it is an escalated one): `attempt_choice` without its third answer."""
    return attempt_choice(cfg, node, state, issue)[:2]


def fallback_for(cfg: dict, node: str) -> list[str]:
    table = cfg.get("fallback_models")
    if not isinstance(table, dict):
        return []
    if node in JUDGES:
        return _names(table.get(node, []))
    return _names(table.get(node, table.get("default", [])))


def _names(value: object) -> list[str]:
    """The model names of a list in the configuration; anything else is left out (the checks of `load_config` refuse it, and this runs before them)."""
    return [n for n in value if isinstance(n, str)] if isinstance(value, list) else []


def _model_of(cfg: dict, node: str) -> str | None:
    models = cfg.get("models") if isinstance(cfg.get("models"), dict) else {}
    model = models.get(node, models.get("default"))
    return model if isinstance(model, str) else None


def _side(cfg: dict, node: str, steps: bool = False) -> list[tuple[str, str]]:
    """(how the node can run, the model) for the node's own model, each fallback it can get and, for `steps`, each `[escalation]` entry."""
    own = _model_of(cfg, node)
    out = [("model", own)] if own is not None else []
    out += [("fallback", m) for m in fallback_for(cfg, node)]
    if steps and isinstance(cfg.get("escalation"), dict):
        out += [("step", m) for m in _names(cfg["escalation"].get(node))]
    return out


def _roles(cfg: dict) -> list[tuple[str, str]]:
    """The (judge, author) pairs of `SEPARATED` the configuration has: the reading of the PRD of a hidden check (`holdout_support`) only when it is in `[models]`
    (the operator named it, or `load_config` has filled it in), so the lineages named by the operator are what `auto` looks at."""
    models = cfg.get("models") if isinstance(cfg.get("models"), dict) else {}
    return [(j, a) for j, authors in SEPARATED.items() for a in authors if j != "holdout_support" or j in models]


def separation_families(cfg: dict) -> set[str]:
    """The lineages (`models.family`) of the models named for the separated roles: the judges and the authors, their fallbacks and the `[escalation]` lists; a name that is not resolved has none."""
    out = set()
    for judge, author in _roles(cfg):
        for _, m in (*_side(cfg, judge), *_side(cfg, author, True)):
            if (f := models_mod.family(m)) is not None:
                out.add(f)
    return out


def separation_rule(cfg: dict) -> str:
    """The rule `judge_separation` makes of a configuration: "model" or "family". "auto" is "family" when the separated roles name more than one lineage, else "model" (an all-Claude
    configuration is held to what it always was). A name that is not resolved is not a lineage here (a configuration that loads today must not become refused by a count it
    makes); under the family rule itself it is refused."""
    choice = cfg.get("judge_separation", "auto")
    if choice in ("model", "family"):
        return choice
    return "family" if len(separation_families(cfg)) > 1 else "model"


def _label(node: str, how: str, model: str) -> str:
    return {"model": f"{node} ({model})", "fallback": f"a fallback of {node} ({model})", "step": f"an [escalation] step of {node} ({model})"}[how]


def separation_problem(cfg: dict, judges: tuple[str, ...] | None = None) -> str | None:
    """Under the family rule (`cfg["judge_separation_rule"]`, set by `load_config`; "model" when absent), the first judge that shares a lineage with the work it judges, in words,
    or None: for each pair of `SEPARATED` (only the judges named, when given), every model the judge can run on (its own and its fallbacks) against every model its author can run
    on (its own, its fallbacks and, for `implement`, the `[escalation]` list). Models that do not resolve have no family: refused. Nothing under the model rule."""
    if cfg.get("judge_separation_rule", "model") != "family":
        return None
    auto = cfg.get("judge_separation", "auto") == "auto"
    for judge, author in _roles(cfg):
        if judges is not None and judge not in judges:
            continue
        for jhow, jm in _side(cfg, judge):
            for ahow, am in _side(cfg, author, True):
                jf, af = models_mod.family(jm), models_mod.family(am)
                if jf is None or af is None:
                    bad = jm if jf is None else am
                    where = _label(judge, jhow, jm) if jf is None else _label(author, ahow, am)
                    return (f"judge_separation: {where}: {bad!r} is not a model the factory can resolve, so its family cannot be told ({models_mod.UNKNOWN_HELP}); "
                            f"the family rule needs every model of a judge and of the work it judges to be one the factory can place")
                if jf == af:
                    why = (f"this configuration mixes families ({', '.join(sorted(separation_families(cfg)))}), so a judge may not share its author's family (judge_separation = \"auto\"); "
                           f"set judge_separation = \"model\" to restore the rule that only the model must differ" if auto else
                           "judge_separation = \"family\" asks every judge to be of another family than the work it judges")
                    return f"judge_separation: {_label(judge, jhow, jm)} judges the work of {_label(author, ahow, am)}, and both are of the {jf!r} family: {why}"
    return None


def support_default(cfg: dict) -> str | None:
    """The model of the reading of the PRD of a hidden check (`holdout_support`) when the configuration names none and not every model it names is Claude's (a name the factory
    cannot place does not count): the cheapest (`models.weight`) configured model that the rule of `judge_separation` allows against `implement` (under either rule, not a model `implement` runs on), so that no Claude model the operator never
    named is chosen. Only models of the lineages the separated roles already name are candidates, so the choice does not change what `auto` sees. None for an all-Claude
    configuration (the old default stands), and when no model qualifies (the checks of `load_config` then say why)."""
    models = cfg.get("models") if isinstance(cfg.get("models"), dict) else {}
    lineages = separation_families(cfg)
    if not any((p := models_mod.provider(v)) is not None and p != "anthropic" for v in models.values() if isinstance(v, str)) \
            and not any(f != "claude" for f in lineages):
        return None
    rule = cfg.get("judge_separation_rule") or separation_rule(cfg)
    esc = cfg.get("escalation") if isinstance(cfg.get("escalation"), dict) else {}
    table = cfg.get("fallback_models") if isinstance(cfg.get("fallback_models"), dict) else {}
    seen = [m for m in dict.fromkeys([*models.values(), *(n for v in esc.values() for n in _names(v)), *(n for v in table.values() for n in _names(v))])
            if isinstance(m, str) and models_mod.resolve(m) is not None and (not lineages or models_mod.family(m) in lineages)]
    seen = [m for m in seen if not any(models_mod.same(m, a) for _, a in _side(cfg, "implement", True))]   # whatever the rule, the model that builds does not read the PRD for corrections to its own build
    if rule == "family":
        seen = [m for m in seen if separation_problem({**cfg, "judge_separation_rule": "family", "judge_separation": "family", "models": {**models, "holdout_support": m}}, ("holdout_support",)) is None]
    return min(seen, key=lambda m: models_mod.weight(m, cfg)) if seen else None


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


def priced_at(state_model: object, cost: float, model: str | None, cfg: dict | None = None) -> float:
    """What a session that cost `cost` on `state_model` would have cost on `model` (the ratio of their relative prices, `models.weight`, with the prices `cfg` states); the cost
    as it is when either name is not priced, there is no model to price at, or the model it was recorded on is priced at nothing (a free model: no ratio)."""
    if model is None:   # nothing to price at: the recorded model is not priced either, so no "unpriced" notice is made for it
        return cost
    have, want = models_mod.weight(state_model, cfg), models_mod.weight(model, cfg)
    return cost if have is None or want is None or have <= 0 else cost * want / have


def _usable(value: object) -> bool:
    """A figure of the state that can be priced with: a finite number above zero."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value and 0 < value < float("inf")


def _records(state: dict, node: str) -> list[dict]:
    records = state.get("sessions")
    return [r for r in records if isinstance(r, dict) and r.get("node") == node and _usable(r.get("cost_usd"))] if isinstance(records, list) else []


def session_costs(state: dict, node: str, model: str | None = None, cfg: dict | None = None) -> list[float]:
    """The costs the sessions of `node` in this run reported (the session records), each priced at `model` when given. A record of an assumed charge (a session
    that hung or said no cost: `LLMResult.assumed`) is left out: it is the most the session may have spent, not what one costs. Every number is data from a file."""
    return [priced_at(r.get("model"), r["cost_usd"], model, cfg) for r in _records(state, node) if r.get("assumed") is not True]


def paid_for(state: dict, node: str) -> bool:
    """Whether this run has paid for a session of `node`, whatever is known of its price (with a model that reports none, every charge is assumed)."""
    by_node = state.get("cost_by_node")
    return bool(_records(state, node)) or (isinstance(by_node, dict) and _usable(by_node.get(node)))


def dearest_session(state: dict, node: str, model: str | None = None, cfg: dict | None = None) -> float | None:
    """The most one session of `node` has cost in this run, priced at `model` when given (a session on another model is scaled by the relative prices:
    an escalated attempt on a dearer model does not make a cheap one dear, a cheap one does not make a dear one cheap): from the session records; a
    state without any (from before them, or whose list was cut) has what the node cost altogether, which is at least as much. None when the run has not
    paid for this node, and when the records of it are of assumed charges only (the total of the node holds them: the caller then takes the node's cap)."""
    if costs := session_costs(state, node, model, cfg):
        return max(costs)
    if _records(state, node):
        return None
    by_node = state.get("cost_by_node")
    total = by_node.get(node) if isinstance(by_node, dict) else None
    return total if _usable(total) else None


def average_implement(state: dict) -> float:
    """What an implement session of this run has cost on average: the node's total over the attempts counted; when a record of it is an assumed charge, the
    average of the sessions that reported their cost instead (a hung session does not raise the price of the ones to come). With none that did, the former."""
    records = _records(state, "implement")
    known = [r["cost_usd"] for r in records if r.get("assumed") is not True]
    if known and len(known) < len(records):
        return sum(known) / len(known)
    return float(state.get("cost_by_node", {}).get("implement", 0) or 0) / max(state.get("implement_runs", 0), 1)


def median_session(state: dict, node: str, model: str | None = None, cfg: dict | None = None) -> float | None:
    """The median cost of the sessions of `node` in this run so far (from the session records, priced at `model` when given), or None when there are none."""
    costs = sorted(session_costs(state, node, model, cfg))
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
            "The findings of that round are recorded in its review document and were not filed as issues, as when the review ends at its round cap."
            + (' The serious ones are listed under "Serious findings left unfixed".' if state.get("unfixed_findings") else ""), ""]
