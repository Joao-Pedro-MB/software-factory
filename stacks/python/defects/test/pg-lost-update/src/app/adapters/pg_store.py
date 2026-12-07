"""Postgres implementation of the EventStore port (psycopg 3).

The connection comes from the PG* environment variables: no host, port or password is written here.
How long a connect may take is PGCONNECT_TIMEOUT's to say (libpq reads it; unset, it waits as long as it is
answered).
"""

from collections import defaultdict
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import TupleRow

from app.application.ports import StoreUnavailableError
from app.domain.days import DayCount
from app.domain.events import Event, EventKind, KindTotal

type Connection = psycopg.Connection[TupleRow]

# Each migration is applied once, in order, and recorded in schema_version.
# A new version is a new item of MIGRATIONS: never edit one that shipped.
V1 = """
CREATE TABLE events (
    event_id     text PRIMARY KEY,
    user_id      text NOT NULL,
    kind         text NOT NULL,
    amount_cents bigint NOT NULL CHECK (amount_cents >= 0),
    occurred_at  timestamptz NOT NULL
);
CREATE TABLE kind_totals (
    kind        text PRIMARY KEY,
    count       bigint NOT NULL,
    total_cents bigint NOT NULL
)
"""
# v2 adds the UTC day of an event: nullable first, filled for the rows that exist, then NOT NULL
# (a NOT NULL column with no default cannot be added to a table that has rows).
V2 = """
ALTER TABLE events ADD COLUMN day date;
UPDATE events SET day = (occurred_at AT TIME ZONE 'UTC')::date;
ALTER TABLE events ALTER COLUMN day SET NOT NULL
"""
MIGRATIONS = (V1, V2)

INSERT_EVENT = """
INSERT INTO events (event_id, user_id, kind, amount_cents, occurred_at, day)
VALUES (%s, %s, %s, %s, %s, (%s::timestamptz AT TIME ZONE 'UTC')::date)
ON CONFLICT (event_id) DO NOTHING
"""
# The counter is changed by the database in one statement (count = count + n):
# two writers cannot both add to the value they read.
BUMP_TOTAL = """
INSERT INTO kind_totals AS t (kind, count, total_cents) VALUES (%s, %s, %s)
ON CONFLICT (kind) DO UPDATE
    SET count = t.count + EXCLUDED.count, total_cents = t.total_cents + EXCLUDED.total_cents
"""

SET_TOTAL = """
INSERT INTO kind_totals (kind, count, total_cents) VALUES (%s, %s, %s)
ON CONFLICT (kind) DO UPDATE SET count = EXCLUDED.count, total_cents = EXCLUDED.total_cents
"""


def connect(schema: str | None = None) -> Connection:
    """A new autocommit connection from the PG* variables; `schema` is where the tables live.

    A server that cannot be reached is a StoreUnavailableError with the driver's reason on one line.
    """
    options = f"-c search_path={schema}" if schema else None  # None: not given, PGOPTIONS (if any) applies
    try:
        return psycopg.connect("", autocommit=True, options=options)
    except psycopg.OperationalError as exc:
        raise StoreUnavailableError("cannot connect to the database: " + " ".join(str(exc).split())) from exc


def migrate(conn: Connection, upto: int | None = None) -> None:
    """Bring the schema to version `upto` (the latest when None), one migrator at a time."""
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (7_177_001,))
        conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version integer PRIMARY KEY)")
        row = conn.execute("SELECT COALESCE(max(version), 0) FROM schema_version").fetchone()
        current = row[0] if row else 0
        for version, ddl in enumerate(MIGRATIONS[:upto], start=1):
            if version > current:
                conn.execute(ddl)
                conn.execute("INSERT INTO schema_version (version) VALUES (%s)", (version,))


class PgEventStore:
    def __init__(self, connection: Connection) -> None:
        self._conn = connection

    def add_new(self, events: Iterable[Event]) -> int:
        batch: dict[str, Event] = {}
        for event in events:
            batch.setdefault(event.event_id, event)
        added: dict[EventKind, list[int]] = defaultdict(list)
        with self._conn.transaction():
            for event in batch.values():
                if self._insert(event):
                    added[event.kind].append(event.amount_cents)
            for kind in sorted(added):
                self._bump(kind, len(added[kind]), sum(added[kind]))
        return sum(len(cents) for cents in added.values())

    def _bump(self, kind: EventKind, count: int, cents: int) -> None:
        row = self._conn.execute(
            "SELECT count, total_cents FROM kind_totals WHERE kind = %s", (kind.value,)
        ).fetchone()
        old_count, old_cents = row if row else (0, 0)
        self._conn.execute(SET_TOTAL, (kind.value, old_count + count, old_cents + cents))

    def _insert(self, event: Event) -> bool:
        cursor = self._conn.execute(
            INSERT_EVENT,
            (
                event.event_id,
                event.user_id,
                event.kind.value,
                event.amount_cents,
                event.occurred_at,
                event.occurred_at,
            ),
        )
        return cursor.rowcount == 1

    def totals_by_kind(self) -> list[KindTotal]:
        rows = self._conn.execute(
            "SELECT kind, count, total_cents FROM kind_totals WHERE count > 0 ORDER BY kind"
        ).fetchall()
        return [KindTotal(EventKind(kind), count, total) for kind, count, total in rows]

    def counts_by_day(self) -> list[DayCount]:
        rows: list[tuple[Any, ...]] = self._conn.execute(
            "SELECT day, count(*) FROM events GROUP BY day ORDER BY day"
        ).fetchall()
        return [DayCount(day, count) for day, count in rows]


@contextmanager
def open_store(schema: str | None = None) -> Iterator[PgEventStore]:
    """Connect, migrate to the latest version and give the store; the connection is closed afterwards."""
    with connect(schema) as conn:
        migrate(conn)
        yield PgEventStore(conn)
