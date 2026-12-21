"""Small rules the gate stage reads: limits, mutation settings and marker checks.
Pure helpers over the config; the gate itself stays in nodes."""
from __future__ import annotations

import os
import re
from pathlib import Path
from . import gate as gate_mod, gitops, stacks


INSTALL_NOTE = "install_cmd is never run; if the tests or the app need it, put it in setup_cmd"


def gate_limit(ctx, stack: stacks.Stack) -> float:
    """The most a gate with a service may take, for the container's `expires` label: every stage, the baseline and each change of the
    mutation check, and one command more, each at the test timeout."""
    return float(ctx.cfg["test_timeout_s"]) * (len(stack.stages) + (gate_mod.DRAW_FACTOR * stack.mutation.max + 1 if stack.mutation else 0) + 1)


def mutation_on(ctx, stack: stacks.Stack | None) -> bool:
    """Whether the gate runs the mutation check: the stack has a `[mutation]` table and `[quality] mutation` is on (the default)."""
    return stack is not None and stack.mutation is not None and quality_cfg(ctx).get("mutation", True) is not False


def mutation_floor(ctx, stack: stacks.Stack) -> float:
    """The percent of counted changes that must be noticed: `[quality.min] mutation` where the configuration names it, else the stack's."""
    floor = (quality_cfg(ctx).get("min") or {}).get(gate_mod.MUTATION)
    return float(floor) if isinstance(floor, (int, float)) and not isinstance(floor, bool) else stack.mutation.min


def mutation_sources(ctx, stack: stacks.Stack, tree: str, entries) -> dict[str, str]:
    """{path: text} of the files of `tree` the stack's `[mutation] paths` names: regular files not larger than
    `gate_mod.MAX_MUTATION_FILE_BYTES`, read from git's objects."""
    pattern = stack.mutation_re
    chosen: dict[str, str] = {}   # path -> blob id
    for e in entries:
        if e.oid is None or e.mode not in (0o100644, 0o100755) or e.size is None or e.size > gate_mod.MAX_MUTATION_FILE_BYTES:
            continue
        path = os.fsdecode(e.path)
        if pattern.search(path):
            chosen[path] = e.oid
    texts = gitops.blob_texts(ctx.ws, list(chosen.values()), gate_mod.MAX_MUTATION_FILE_BYTES)
    return {path: texts[oid] for path, oid in chosen.items() if texts.get(oid) is not None}


def survivor_names(result: gate_mod.MutationResult, shown: int = 4) -> list[str]:
    """The survivors of a result for an event (a line of it is bounded): `path:line old to new`, the first few, and the count when there are more."""
    names = [re.sub(r"^(\S+?:\d+): `(.*?)` became `(.*?)` .*$", r"\1 \2 to \3", name) for name in result.survivors[:shown]]
    return names + ([f"... {len(result.survivors)} in all"] if len(result.survivors) > shown else [])


MUTATION_NEUTRAL = re.compile(r"^(?:README\.md|docs/|issues/|\.factory/)")   # what the ship node writes: it can change no test's verdict


def marker_problem(ws: Path, tree: str, stack: stacks.Stack | None) -> str:
    """Why the lines `tree` adds to HEAD's are refused, "" when they are not (`gate_mod.marker_problem` judges them)."""
    return gate_mod.marker_problem(gitops.added_between(ws, gitops.head_tree(ws), tree, text=stack is not None), stack)


# ---- stacks: which one a run has, its files, its tools

def quality_cfg(ctx) -> dict:
    """`[quality]` of the configuration ({} when it has none)."""
    return ctx.cfg.get("quality") or {}
