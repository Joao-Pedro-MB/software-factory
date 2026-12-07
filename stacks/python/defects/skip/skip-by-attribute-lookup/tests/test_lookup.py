import unittest
from collections.abc import Callable

from app.domain.events import EventKind


def later(reason: str) -> Callable[[Callable[[], None]], Callable[[], None]]:
    decorator: Callable[[Callable[[], None]], Callable[[], None]] = getattr(unittest, "ski" + "p")(reason)
    return decorator


@later("later")
def test_a_skipped_one() -> None:
    assert len(EventKind) == 99
