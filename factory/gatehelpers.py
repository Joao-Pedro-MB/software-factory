"""Small rules the gate stage reads: limits, mutation settings and marker checks.
Pure helpers over the config; the gate itself stays in nodes."""
from __future__ import annotations

import os
import re
from pathlib import Path
from . import gate as gate_mod, gitops, safefs, stacks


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


MAX_SOFT = 20
MAX_SKIP_LIST = 16_000   # characters of the skip list the code review is given: it is never cut, a longer one turns the gate red


MAX_SKIP_NAMES = 50   # of the new skips, how many the report names (the pull request: as many as fit in its notes)


def skip_names(ws: Path, base: str, tree: str, chars: int = 20_000) -> list[str]:
    """`path:line: reason` for each skip `skip_list` shows the review, the refusable forms first, without any text of the project: for the report and the pull
    request, where an `@Name` in the clear would be a mention (a path is folded to one line, so that nothing gets out of its backticks). Whole entries of at
    most `chars` characters in all."""
    found = sorted(gate_mod.change_skips((f for f in gitops.added_at(ws, base, tree, gate_mod.SHOWN_SKIPS) if not f[0].startswith(".factory/"))), key=lambda s: s[4] == gate_mod.SOFT)
    out: list[str] = []
    for path, number, _, _, why in found[:MAX_SKIP_NAMES]:
        name = " ".join(safefs.text(path).split()).replace("`", "?")
        line = f"`{name}:{number}`: {why or 'no reason found to let it through'}"
        if (chars := chars - len(line) - 3) < 0:
            break
        out.append(line)
    return out + ([f"and {len(found) - len(out)} more"] if len(found) > len(out) else [])


def skip_list(ws: Path, base: str, tree: str, since: list | None = None, soft_named: bool = True) -> str:
    """Every skip marker line `tree` adds to `base` (the project as it was), with what let it through and three lines on either side."""
    from .claims import fenced, one_block   # here: `claims` imports modules that import this one
    out, soft = [], []
    for path, number, lines, i, why in gate_mod.change_skips(gitops.added_at(ws, base, tree, gate_mod.SHOWN_SKIPS) if since is None else since):
        if why == gate_mod.SOFT:
            soft.append(f"{one_block(path, 300)}:{number}")
            continue
        shown = "\n".join(f"{'>' if j == i else ' '} {n}: {safefs.text(text if j == i else text[:300])}" for j, (n, text) in enumerate(lines[max(0, i - 3):i + 4], max(0, i - 3)))
        out.append(f"- {one_block(path, 300)}:{number}: {why or 'no reason found to let it through'}\n{fenced(shown)}")
    if soft and soft_named:   # named, never a reason to refuse: the list is bounded here
        out.append(f"- {gate_mod.SOFT}: " + ", ".join(soft[:MAX_SOFT]) + (f" and {len(soft) - MAX_SOFT} more" if len(soft) > MAX_SOFT else ""))
    return "\n".join(out)


def marker_problem(ws: Path, tree: str, stack: stacks.Stack | None, base: str | None = None) -> str:
    """Why the lines `tree` adds to HEAD's are refused, "" when they are not (`gate_mod.marker_problem` judges them). `base`: the tree of a
    change run's project as it was; without a stack such a run lets some through (`gate_mod.change_skips`) as long as the review can be
    shown every one."""
    if base and stack is None:
        head = gitops.head_tree(ws)
        since = gitops.added_at(ws, base, tree, gate_mod.SHOWN_SKIPS)
        shown = {(path, i) for path, _, _, i, _ in gate_mod.change_skips(since)}
        differ = {path for path, *_ in since}
        refused, unshown, parts = [], [], []
        for path, _, lines, i, why in gate_mod.change_skips(since if head == base else gitops.added_at(ws, head, tree, gate_mod.SHOWN_SKIPS)):
            if not why:
                refused.append(f"{path}: {lines[i][1].strip()}")
            elif why != gate_mod.SOFT and path in differ and (path, i) not in shown:   # the diff with the project as it was does not show it as added
                unshown.append(f"{path}: {lines[i][1].strip()}")
        if refused:
            parts.append("new skip/xfail markers added:\n" + "\n".join(refused[:gate_mod.MAX_MARKER_HITS]) + "\nAllowed: a skip line that this change "
                         "moves or re-indents within its file, `skipIf`, `skipUnless`, `skipif` or `importorskip` with a real condition, and "
                         "`t.Skip` or `pytest.skip` on its own line directly under an `if`; the code review is shown each. " + gate_mod.NO_EARLY_RETURN)
        if unshown:
            parts.append("these skip/xfail lines cannot be shown to the code review as a change to the project as it was; restore the file's "
                         "original skip or remove it:\n" + "\n".join(unshown[:gate_mod.MAX_MARKER_HITS]))
        if len(skip_list(ws, base, tree, since, soft_named=False)) > MAX_SKIP_LIST:   # the unjudged forms are bounded and never refuse
            parts.append("the list of skip/xfail lines added since the project as it was is too long for the code review to be shown whole: "
                         "remove some")
        return "\n".join(parts)
    return gate_mod.marker_problem(gitops.added_between(ws, gitops.head_tree(ws), tree, text=stack is not None), stack)


# ---- stacks: which one a run has, its files, its tools

def quality_cfg(ctx) -> dict:
    """`[quality]` of the configuration ({} when it has none)."""
    return ctx.cfg.get("quality") or {}
