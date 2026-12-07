"""One contract for the EventStore port, run against the in-memory fake, SQLite and Postgres.

A fake the unit tests lean on is only as good as this file: whatever a real store does that a caller can see
(what it counts, keeps and orders, what a second connection sees) is asserted for all three.
"""

from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime

import pytest

from app.application.ports import EventStore
from app.domain.days import DayCount
from app.domain.events import Event, EventKind, KindTotal

NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def event(
    event_id: str, kind: EventKind = EventKind.PURCHASE, amount: int = 100, at: datetime = NOW
) -> Event:
    return Event(event_id, "u1", kind, amount, at)


def test_new_events_are_counted_and_duplicates_are_ignored(make_store: Callable[[], EventStore]) -> None:
    store = make_store()
    assert store.add_new([event("a"), event("b")]) == 2
    assert store.add_new([event("a"), event("c")]) == 1
    assert store.add_new([]) == 0


def test_duplicate_inside_one_batch_is_stored_once(make_store: Callable[[], EventStore]) -> None:
    store = make_store()
    assert store.add_new([event("a", amount=1), event("a", amount=999)]) == 1
    assert store.totals_by_kind() == [KindTotal(EventKind.PURCHASE, 1, 1)]


def test_a_stored_event_is_never_overwritten(make_store: Callable[[], EventStore]) -> None:
    store = make_store()
    store.add_new([event("a", EventKind.PURCHASE, 100)])
    assert store.add_new([event("a", EventKind.REFUND, 7)]) == 0
    assert store.totals_by_kind() == [KindTotal(EventKind.PURCHASE, 1, 100)]


def test_a_batch_that_fails_leaves_nothing_behind(make_store: Callable[[], EventStore]) -> None:
    def breaks_after_one_event() -> Iterator[Event]:
        yield event("good")
        raise RuntimeError("the source broke")

    store = make_store()
    with pytest.raises(RuntimeError):
        store.add_new(breaks_after_one_event())
    assert store.totals_by_kind() == []
    assert store.counts_by_day() == []
    assert store.add_new([event("good")]) == 1


def test_totals_are_grouped_and_ordered_by_kind(make_store: Callable[[], EventStore]) -> None:
    store = make_store()
    store.add_new(
        [
            event("a", EventKind.REFUND, 30),
            event("b", EventKind.PURCHASE, 100),
            event("c", EventKind.PURCHASE, 250),
            event("d", EventKind.VIEW, 0),
        ]
    )
    assert store.totals_by_kind() == [
        KindTotal(EventKind.PURCHASE, 2, 350),
        KindTotal(EventKind.REFUND, 1, 30),
        KindTotal(EventKind.VIEW, 1, 0),
    ]


def test_totals_add_up_over_several_batches(make_store: Callable[[], EventStore]) -> None:
    store = make_store()
    store.add_new([event("a", EventKind.VIEW, 0), event("b", EventKind.PURCHASE, 5)])
    store.add_new([event("c", EventKind.PURCHASE, 7), event("a", EventKind.VIEW, 0)])
    assert store.totals_by_kind() == [KindTotal(EventKind.PURCHASE, 2, 12), KindTotal(EventKind.VIEW, 1, 0)]


def test_empty_store_has_no_totals_and_no_days(make_store: Callable[[], EventStore]) -> None:
    store = make_store()
    assert store.totals_by_kind() == []
    assert store.counts_by_day() == []


def test_days_are_utc_days_and_ordered_oldest_first(make_store: Callable[[], EventStore]) -> None:
    store = make_store()
    store.add_new(
        [
            event("late", at=datetime(2026, 3, 1, 20, 0, tzinfo=UTC)),
            event("last-second", at=datetime(2026, 3, 1, 23, 59, 59, tzinfo=UTC)),
            event("midnight", at=datetime(2026, 3, 2, 0, 0, tzinfo=UTC)),
            event("early", at=datetime(2026, 2, 28, 18, 30, tzinfo=UTC)),
        ]
    )
    assert store.counts_by_day() == [
        DayCount(date(2026, 2, 28), 1),
        DayCount(date(2026, 3, 1), 2),
        DayCount(date(2026, 3, 2), 1),
    ]


def test_a_second_connection_sees_what_the_first_wrote(make_store: Callable[[], EventStore]) -> None:
    make_store().add_new(
        [event("a", at=datetime(2026, 3, 1, 20, 0, tzinfo=UTC)), event("b", EventKind.REFUND, 40)]
    )
    reader = make_store()
    assert reader.totals_by_kind() == [
        KindTotal(EventKind.PURCHASE, 1, 100),
        KindTotal(EventKind.REFUND, 1, 40),
    ]
    assert reader.counts_by_day() == [DayCount(date(2026, 1, 2), 1), DayCount(date(2026, 3, 1), 1)]
    assert reader.add_new([event("a")]) == 0
