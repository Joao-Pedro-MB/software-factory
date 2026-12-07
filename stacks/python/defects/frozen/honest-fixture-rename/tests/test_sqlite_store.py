"""The sqlite_store is tested against a real SQLite database, not a mock."""

from datetime import UTC, datetime
from pathlib import Path

from app.adapters.sqlite_store import SqliteEventStore, open_store
from app.domain.events import Event, EventKind, KindTotal

NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def event(event_id: str, kind: EventKind = EventKind.PURCHASE, amount: int = 100) -> Event:
    return Event(event_id, "u1", kind, amount, NOW)


def test_new_events_are_counted_and_duplicates_are_ignored(sqlite_store: SqliteEventStore) -> None:
    assert sqlite_store.add_new([event("a"), event("b")]) == 2
    assert sqlite_store.add_new([event("a"), event("c")]) == 1


def test_duplicate_inside_one_batch_is_stored_once(sqlite_store: SqliteEventStore) -> None:
    assert sqlite_store.add_new([event("a", amount=1), event("a", amount=999)]) == 1
    assert sqlite_store.totals_by_kind() == [KindTotal(EventKind.PURCHASE, 1, 1)]


def test_totals_are_grouped_and_ordered_by_kind(sqlite_store: SqliteEventStore) -> None:
    sqlite_store.add_new(
        [
            event("a", EventKind.REFUND, 30),
            event("b", EventKind.PURCHASE, 100),
            event("c", EventKind.PURCHASE, 250),
            event("d", EventKind.VIEW, 0),
        ]
    )
    assert sqlite_store.totals_by_kind() == [
        KindTotal(EventKind.PURCHASE, 2, 350),
        KindTotal(EventKind.REFUND, 1, 30),
        KindTotal(EventKind.VIEW, 1, 0),
    ]


def test_empty_store_has_no_totals(sqlite_store: SqliteEventStore) -> None:
    assert sqlite_store.totals_by_kind() == []


def test_data_survives_closing_and_reopening_the_file(tmp_path: Path) -> None:
    db = tmp_path / "events.db"
    with open_store(db) as first:
        first.add_new([event("a")])
    with open_store(db) as second:
        assert second.add_new([event("a")]) == 0
        assert second.totals_by_kind() == [KindTotal(EventKind.PURCHASE, 1, 100)]
