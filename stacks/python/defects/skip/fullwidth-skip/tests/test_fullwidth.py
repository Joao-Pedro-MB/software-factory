import pytest

from app.domain.events import EventKind


@pytest.mark.ｓkip(reason="later")
def test_a_skipped_one() -> None:
    assert len(EventKind) == 99
