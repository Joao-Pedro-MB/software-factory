"""SQLite implementation of the EventStore port."""

import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from app.application.ports import StoreUnavailableError
from app.domain.days import DayCount
from app.domain.events import Event, EventKind, KindTotal

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    event_id     TEXT PRIMARY KEY,
    user_id      TEXT NOT NULL,
    kind         TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
    occurred_at  TEXT NOT NULL
) STRICT
"""


class SqliteEventStore:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._conn = connection
        self._conn.execute(SCHEMA)

    def add_new(self, events: Iterable[Event]) -> int:
        rows = [
            (e.event_id, e.user_id, e.kind.value, e.amount_cents, e.occurred_at.isoformat()) for e in events
        ]
        with self._conn:
            before = self._conn.total_changes
            self._conn.executemany("INSERT OR IGNORE INTO events VALUES (?, ?, ?, ?, ?)", rows)
            return self._conn.total_changes - before

    def totals_by_kind(self) -> list[KindTotal]:
        cursor = self._conn.execute(
            "SELECT kind, COUNT(*), SUM(amount_cents) FROM events GROUP BY kind ORDER BY kind"
        )
        return [KindTotal(EventKind(kind), count, total) for kind, count, total in cursor]

    def counts_by_day(self) -> list[DayCount]:
        # occurred_at is stored as an ISO 8601 UTC timestamp: its first ten characters are the UTC day.
        cursor = self._conn.execute(
            "SELECT substr(occurred_at, 1, 10) AS day, COUNT(*) FROM events GROUP BY day ORDER BY day"
        )
        return [DayCount(date.fromisoformat(day), count) for day, count in cursor]


@contextmanager
def open_store(path: Path | str, *, must_exist: bool = False) -> Iterator[SqliteEventStore]:
    """Open (and create) the database at `path`; ":memory:" is a private one. `must_exist`: do not create."""
    if must_exist and not Path(path).is_file():
        raise StoreUnavailableError(f"no SQLite database at {path}")
    try:
        connection = sqlite3.connect(path)
    except sqlite3.OperationalError as exc:
        raise StoreUnavailableError(f"cannot open the SQLite database at {path}: {exc}") from exc
    try:
        yield SqliteEventStore(connection)
    finally:
        connection.close()
