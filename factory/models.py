"""What a model name in the configuration means. The `claude` CLI takes a family alias (`opus`, `sonnet`, `haiku`), a full id
(`claude-sonnet-5-5`; the families are the keys of `LATEST`), a dated id (`claude-sonnet-5-5-20261001`), the old order (`claude-3-5-haiku-20241022`), a `-latest` id and a
`[1m]` context suffix; the factory only compares and prices names, so every check and the budget guard go through `resolve` and
`weight` and judge the model, not the spelling. A name that is none of those forms is unknown: `resolve` says None."""
from __future__ import annotations

import re

LATEST = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5", "opus": "claude-opus-5-5", "fable": "claude-fable-5-2"}   # the families the factory knows, and what each alias names today. A newer family is one entry here: a name of any other family is refused at load, typos included
WEIGHT = {"haiku": 1.0, "sonnet": 3.0, "opus": 5.0}   # the price of a family's session, relative (input and output prices of the families; the budget guard uses ratios only). A family in LATEST with no entry here is priced as the dearest known one (`weight`)
_FAMILY = "|".join(LATEST)
_NEW = re.compile(rf"claude-({_FAMILY})-(\d{{1,2}})(?:-(\d{{1,2}}))?(?:-(?:\d{{8}}|latest))?")
_OLD = re.compile(rf"claude-(\d{{1,2}})(?:-(\d{{1,2}}))?-({_FAMILY})(?:-(?:\d{{8}}|latest))?")
_notes: list[str] = []   # what the log is to say once (`take_notes`)
_said: set[str] = set()


def resolve(name: object) -> str | None:
    """The canonical id (`claude-<family>-<major>[-<minor>]`) of a model name, or None when the factory cannot tell which model it is."""
    if not isinstance(name, str):
        return None
    text = name.strip().lower().removesuffix("[1m]")
    if text in LATEST:
        return LATEST[text]
    if m := _NEW.fullmatch(text):
        family, major, minor = m.groups()
    elif m := _OLD.fullmatch(text):
        major, minor, family = m.groups()
    else:
        return None
    return f"claude-{family}-{int(major)}" + (f"-{int(minor)}" if minor else "")


def family(name: object) -> str | None:
    return None if (r := resolve(name)) is None else r.split("-")[1]


def weight(name: object) -> float | None:
    """The relative price of a session on this model, None for a name that is not resolved."""
    if (f := family(name)) is None:
        return None
    if f not in WEIGHT:   # no known relative price: the dearest known one, never cheaper, and said once
        if f not in _said:
            _said.add(f)
            _notes.append(f"model family {f!r} has no known relative price: priced as the dearest known one ({max(WEIGHT, key=WEIGHT.get)}) in the budget guard")
        return max(WEIGHT.values())
    return WEIGHT[f]


def take_notes() -> list[str]:
    """The notices of `weight` not yet logged (each family once), emptied."""
    out = list(_notes)
    _notes.clear()
    return out


def same(a: object, b: object) -> bool:
    """Whether two names are the same model: by canonical id when both resolve, else by the exact text."""
    ra, rb = resolve(a), resolve(b)
    return ra == rb if ra is not None and rb is not None else a == b


def contains(names: list, name: object) -> bool:
    return any(same(n, name) for n in names)


def unknown(names: list) -> list[str]:
    """The names of a list that `resolve` cannot place."""
    return [n for n in names if resolve(n) is None]
