"""Small helpers of the decide and PRD stages: offers, services and criteria limits.
Pure helpers; the nodes that call a session stay in nodes."""
from __future__ import annotations

import dataclasses
from . import services
from .graph import MachineStopped
from .issuefiles import MAX_COVERS


def one_line(text: object, n: int = 400) -> str:
    """`text` as a single line of at most `n` characters (what an operator reads, and an event keeps)."""
    return " ".join(str(text).split())[:n]


@dataclasses.dataclass
class Offers:
    """What the decide session may be offered on this machine: `stacks` (the allowed ones that load and that can run here) and `services` (the
    configured ones a stack offers that can be had), and `left_out`: one line each, for the operator, of what was not offered and why."""
    stacks: list[str] = dataclasses.field(default_factory=list)
    services: list[str] = dataclasses.field(default_factory=list)
    left_out: list[str] = dataclasses.field(default_factory=list)
    unloadable: dict[str, str] = dataclasses.field(default_factory=dict)   # `cli.run` has warned about these
    offered: dict[str, list[str]] = dataclasses.field(default_factory=dict)   # {stack: the configured services it offers that can be had}
    why_not: dict[str, str] = dataclasses.field(default_factory=dict)   # {"stack go" or "service postgres": why it is not offered}


def ready_services(ctx, state: dict) -> None:
    """The services of `state` (a run that has none: nothing, and no `docker` call) are configured, the image each is pinned to is the
    configuration's and is on this machine: RunStopped, which costs no retry, with what to do when not. Run at intake, at the choice of a
    service and by a resume (`cli.run`)."""
    if problem := services.state_problem(ctx.cfg, state, wiring_test_without_sandbox=getattr(ctx, "wiring_test_without_sandbox", False)):
        raise MachineStopped(problem)


def pin_services(ctx, state: dict, names: list[str]) -> None:
    """Make `names` the services of this run, pinned to the image `config.toml` names now: an edit of the file in the middle of the run
    changes nothing (`services.state_problem` stops a resume that finds another digest)."""
    specs = services.configured(ctx.cfg)
    state["services"] = list(names)
    state["service_images"] = {n: specs[n].image for n in names}
    state["service_specs"] = services.pinned_specs(ctx.cfg, names)   # the limits and the time zone too: the engine is the one the run began with


def criteria_limit(cfg: dict) -> int:
    """How many acceptance criteria a build can claim: the issues it may have (`max_issues`) times what one issue may claim (MAX_COVERS)."""
    most = cfg["max_issues"] * MAX_COVERS
    return min(most, cfg["max_criteria"]) if "max_criteria" in cfg else most   # a change run sets `max_criteria` (`change.limits`)


CRITERIA_TARGET_SHARE = 0.75   # of the limit: what the PRD session is asked to stay under. The issues of the real builds claimed 38, 60, 39 and 46 of the 60



def criteria_target(limit: int) -> int:
    """The number of criteria the PRD session is asked to aim for: three quarters of the limit, which the refusal still is."""
    return int(limit * CRITERIA_TARGET_SHARE)
