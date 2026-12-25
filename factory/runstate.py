"""Typed `RunState` schema and scoped context managers for isolating module-level state across concurrent runs."""
from __future__ import annotations

import contextlib
from typing import Any, TypedDict

from . import gitops, models, sandbox


class RunState(TypedDict, total=False):
    """Typed contract of the keys mutated in `state.json` across graph nodes."""
    slug: str
    idea: str
    node: str
    steps: int
    cost_usd: float
    cost_by_node: dict[str, float]
    cost_assumed_usd: float
    cost_assumed_sessions: int
    retries: dict[str, int]
    infra_retries: dict[str, int]
    infra_waited_s: dict[str, float]
    last_error: dict[str, str]
    history: list[dict[str, Any]]
    baseline: str
    toolchain: str
    stack: str
    services: list[str]
    plan_revisions: int
    implement_runs: int
    review_rounds: int
    review_extra_rounds: int
    unfixed_findings: list[dict[str, str]]
    claim_issues: dict[str, bool]
    unfixed_total: int
    issue_attempts: dict[str, int]
    gate_failure: dict[str, str]
    gate_failure_kind: dict[str, str]
    attempt_report: dict[str, str]
    attempt_inflight: dict[str, Any]
    attempt_handbacks: dict[str, int]
    bounds_hit: list[str]
    denials: list[dict[str, Any]]
    limit_wait: dict[str, Any]
    failure_reason: str
    failure_machine: bool
    change: dict[str, Any]


@contextlib.contextmanager
def scoped_gitops(policy=None, *, required: bool = False, identity: tuple[str, str] | None = None, note=None):
    """Temporarily configure `gitops` module-level state and restore it on exit."""
    prev_policy = gitops._policy
    prev_required = gitops._required
    prev_identity = gitops._identity
    prev_note = sandbox._note
    try:
        gitops.configure(policy, required=required, note=prev_note if note is None else note)
        if identity is not None:
            gitops._identity = identity
        yield
    finally:
        gitops._policy = prev_policy
        gitops._required = prev_required
        gitops._identity = prev_identity
        sandbox.set_wrapper_note(prev_note)


@contextlib.contextmanager
def scoped_model_notes():
    """Isolate `models._notes` and `models._said` for the duration of a block (prevents cross-run note suppression)."""
    prev_notes = list(models._notes)
    prev_said = set(models._said)
    models._notes.clear()
    models._said.clear()
    try:
        yield models._notes
    finally:
        models._notes[:] = prev_notes
        models._said.clear()
        models._said.update(prev_said)


@contextlib.contextmanager
def scoped_sandbox_state():
    """Snapshot and restore `sandbox` module-level caches (`_MECHANISM`, `_DOLLARS`, `_LOST`, `_note`)."""
    prev = (sandbox._MECHANISM, sandbox._DOLLARS, sandbox._LOST, sandbox._note)
    try:
        yield
    finally:
        sandbox._MECHANISM, sandbox._DOLLARS, sandbox._LOST, sandbox._note = prev
