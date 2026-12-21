"""Small helpers of the hidden-scenario stage: plan files, log moves and batch notes.
Helpers that touch the holdout store only through what they are given."""
from __future__ import annotations

import stat
from pathlib import Path
from . import safefs


# What a state with no recorded tree gives a session that must not read the build's work: the PRD, the papers the plan was made from, the contract.
# Not the rest of `docs/` (the review's documents and whatever an implement session wrote there are the build's work).
PLAN_FILES = ("docs/PRD.md", "docs/decisions.md", "docs/research.md", ".factory/contract.json")


def move_holdout_logs(ctx, store: Path, tag: str = "") -> None:
    """The writer's own transcript holds the scenarios too: it moves into the store (`tag` is added to its name: one writer session of a batch each)."""
    try:
        log_rel = safefs.rel(ctx._confine, ctx.log_dir)
        logs = [n for n, m in safefs.listdir(ctx._confine, log_rel) if n.endswith("-holdout.json") and stat.S_ISREG(m)]
    except OSError:
        logs = []
    if logs:
        (store / "logs").mkdir(parents=True, exist_ok=True)
        for lg in logs:
            try:
                (store / "logs" / safefs.fsname(lg[:-5] + tag + ".json")).write_bytes(safefs.read(ctx._confine, log_rel / lg, 64 * 1024 * 1024, clip=True))
            except OSError:
                pass
            try:
                safefs.remove(ctx._confine, log_rel / lg)
            except OSError:
                pass


HOLDOUT_TOPUP_MAX_FACTOR = 2   # the top-up session is given at most this many batches' worth of criteria


def batch_note(own: list[str], part: str, cap: int, why: str = "") -> str:
    """The paragraph a batch's session is given after the prompt (as an appendix, so the prompt file is the single session's, byte for byte): which
    criteria are its own, and the form of a scenario's id (the one `amend_note` states). `why`: the validator's own reason a session before this one,
    for the same criteria, left no scenarios that hold (ids and reasons only; never a scenario's content)."""
    before = (f" A session before this one wrote this part and left no scenarios that hold: {why}. Write the file again so that this does not happen."
              if why else "")
    return (f"\n\nThis is {part} of the checks: other sessions write the scenarios of the other criteria, and the whole PRD stays readable as context. "
            f"You write scenarios for these criteria only: {', '.join(own)}. The `id` of a scenario is the criterion's id exactly as it is written here; "
            f"a second scenario of one criterion has that id, then `-` and a short word (`US-1.2-empty`); no other separator is used (`US-1.2.1` is not an id "
            f"of this list), and no id is used twice. A scenario under any other id, or for a criterion that is not in this list, is dropped. "
            f"Write at most {cap} scenarios, and name under `uncovered` only criteria of this list.{before}")


def amend_note(own: list[str], cap: int, again: bool = False) -> str:
    """The paragraph the session that writes the checks again after an amendment is given after the prompt (as an appendix, so the prompt file is the
    single session's, byte for byte): which criteria the amendment affected. The checks of the others stay as they are. `again`: the session that is
    asked once more for the criteria the first one left without a scenario and without a word, which it is told."""
    first = ("The PRD was amended after the first checks were written, and a session before this one was asked for the criteria below and left them "
             "without a scenario and without a reason; the checks of the other criteria are kept as they are. " if again else
             "The PRD was amended after the first checks were written; the checks of the other criteria are kept as they are. ")
    return (f"\n\n{first}"
            f"You write scenarios for these criteria only: {', '.join(own)}. One scenario for each is enough, and its `id` is the criterion's id exactly as "
            f"it is written here; a second scenario of one criterion has that id, then `-` and a short word (`US-1.2-empty`), and no id is used twice. A scenario under any other id "
            f"is dropped (an id with another separator too, `US-1.2.1`), whatever other kinds of scenario the text above asks for. Leave no criterion of "
            f"this list without a scenario, and write at most {cap} in all. Name one of them under `uncovered` only when it cannot be checked from a shell "
            f"command, and no other criterion there.")
