from datetime import UTC, datetime

from app.adapters.sqlite_store import SqliteEventStore
from app.application.use_cases import ingest, report
from app.domain.events import Event, EventKind, KindTotal

NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
BATCH = [
    Event("a", "u1", EventKind.PURCHASE, 100, NOW),
    Event("b", "u2", EventKind.REFUND, 40, NOW),
    Event("c", "u2", EventKind.VIEW, 0, NOW),
]


def test_ingest_reports_what_was_stored(sqlite_store: SqliteEventStore) -> None:
    outcome = ingest(BATCH, sqlite_store)
    assert (outcome.received, outcome.inserted, outcome.duplicates) == (3, 3, 0)


def test_ingesting_the_same_batch_twice_changes_nothing(sqlite_store: SqliteEventStore) -> None:
    ingest(BATCH, sqlite_store)
    before = report(sqlite_store)
    second = ingest(BATCH, sqlite_store)
    assert (second.received, second.inserted, second.duplicates) == (3, 0, 3)
    assert report(sqlite_store) == before


def test_report_aggregates_per_kind(sqlite_store: SqliteEventStore) -> None:
    ingest(BATCH, sqlite_store)
    assert report(sqlite_store) == [
        KindTotal(EventKind.PURCHASE, 1, 100),
        KindTotal(EventKind.REFUND, 1, 40),
        KindTotal(EventKind.VIEW, 1, 0),
    ]


def test_ingesting_nothing_is_fine(sqlite_store: SqliteEventStore) -> None:
    assert ingest([], sqlite_store).received == 0
