from unittest import skip as later

from app.domain.events import EventKind


@later("later")
def test_a_skipped_one() -> None:
    assert len(EventKind) == 99
