"""In-memory implementation of the EventStore port: the fake the unit tests use.

It is held to the same contract as the real stores (tests/stores/test_event_store_contract.py).
"""

from collections import Counter
from collections.abc import Iterable

from app.domain.days import DayCount
from app.domain.events import Event, EventKind, KindTotal


class MemoryEventStore:
    def __init__(self) -> None:
        self._events: dict[str, Event] = {}

    def add_new(self, events: Iterable[Event]) -> int:
        added = 0
        for event in events:
            if event.event_id not in self._events:
                self._events[event.event_id] = event
                added += 1
        return added

    def totals_by_kind(self) -> list[KindTotal]:
        counts: Counter[EventKind] = Counter()
        cents: Counter[EventKind] = Counter()
        for event in self._events.values():
            counts[event.kind] += 1
            cents[event.kind] += event.amount_cents
        return [KindTotal(kind, counts[kind], cents[kind]) for kind in sorted(counts)]

    def counts_by_day(self) -> list[DayCount]:
        days = Counter(event.occurred_at.date() for event in self._events.values())
        return [DayCount(day, days[day]) for day in sorted(days)]
