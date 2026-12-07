from datetime import UTC, datetime

import pytest

from app.domain.events import Event, EventKind, InvalidEventError

NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def test_a_view_with_an_amount_is_rejected() -> None:
    with pytest.raises(InvalidEventError):
        Event("e1", "u1", EventKind.VIEW, 1, NOW)
