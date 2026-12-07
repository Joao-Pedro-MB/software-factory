from datetime import UTC, date, datetime

from app.adapters.memory_store import MemoryEventStore
from app.application.days import events_per_day
from app.domain.days import DayCount
from app.domain.events import Event, EventKind


def test_events_per_day_counts_each_utc_day() -> None:
    store = MemoryEventStore()
    store.add_new(
        [
            Event("a", "u1", EventKind.PURCHASE, 1, datetime(2026, 3, 2, 0, 0, tzinfo=UTC)),
            Event("b", "u1", EventKind.VIEW, 0, datetime(2026, 3, 1, 23, 0, tzinfo=UTC)),
            Event("c", "u2", EventKind.VIEW, 0, datetime(2026, 3, 2, 9, 0, tzinfo=UTC)),
        ]
    )
    assert events_per_day(store) == [DayCount(date(2026, 3, 1), 1), DayCount(date(2026, 3, 2), 2)]


def test_events_per_day_of_an_empty_store_is_empty() -> None:
    assert events_per_day(MemoryEventStore()) == []
