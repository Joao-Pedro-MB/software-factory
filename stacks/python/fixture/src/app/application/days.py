"""The day-by-day report. It depends on the domain and on the port, never on a driver."""

from app.application.ports import EventStore
from app.domain.days import DayCount


def events_per_day(store: EventStore) -> list[DayCount]:
    """How many events happened on each UTC calendar day, oldest day first."""
    return store.counts_by_day()
