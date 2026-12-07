"""The schema is migrated from nothing and from the previous version with rows in it.

A migration that only works on an empty database is a defect.
"""

from datetime import UTC, date, datetime

from app.adapters.pg_store import MIGRATIONS, PgEventStore, connect, migrate
from app.domain.days import DayCount
from app.domain.events import Event, EventKind, KindTotal

V1_ROWS = [
    ("old-1", "u1", "purchase", 500, datetime(2026, 3, 1, 20, 0, tzinfo=UTC)),
    ("old-2", "u2", "refund", 120, datetime(2026, 3, 2, 1, 0, tzinfo=UTC)),
    ("old-3", "u1", "purchase", 80, datetime(2026, 3, 2, 23, 30, tzinfo=UTC)),
]


def test_migrating_from_an_empty_database_gives_the_latest_version(schema: str) -> None:
    with connect(schema) as conn:
        migrate(conn)
        assert conn.execute("SELECT max(version) FROM schema_version").fetchone() == (len(MIGRATIONS),)
        store = PgEventStore(conn)
        assert (
            store.add_new([Event("a", "u1", EventKind.VIEW, 0, datetime(2026, 3, 1, 20, 0, tzinfo=UTC))]) == 1
        )
        assert store.counts_by_day() == [DayCount(date(2026, 3, 1), 1)]


def test_migrating_twice_changes_nothing(schema: str) -> None:
    with connect(schema) as conn:
        migrate(conn)
        migrate(conn)
        assert conn.execute("SELECT count(*) FROM schema_version").fetchone() == (len(MIGRATIONS),)


def test_migrating_from_version_one_with_rows_keeps_and_fills_them(schema: str) -> None:
    with connect(schema) as conn:
        migrate(conn, upto=1)
        for row in V1_ROWS:
            conn.execute(
                "INSERT INTO events (event_id, user_id, kind, amount_cents, occurred_at)"
                " VALUES (%s, %s, %s, %s, %s)",
                row,
            )
        conn.execute("INSERT INTO kind_totals VALUES ('purchase', 2, 580), ('refund', 1, 120)")

        migrate(conn)

        store = PgEventStore(conn)
        assert store.totals_by_kind() == [
            KindTotal(EventKind.PURCHASE, 2, 580),
            KindTotal(EventKind.REFUND, 1, 120),
        ]
        assert store.counts_by_day() == [DayCount(date(2026, 3, 1), 1), DayCount(date(2026, 3, 2), 2)]
        assert (
            store.add_new([Event("old-1", "u1", EventKind.PURCHASE, 1, datetime(2026, 3, 5, tzinfo=UTC))])
            == 0
        )
        assert (
            store.add_new([Event("new", "u1", EventKind.PURCHASE, 20, datetime(2026, 3, 5, tzinfo=UTC))]) == 1
        )
        assert store.totals_by_kind()[0] == KindTotal(EventKind.PURCHASE, 3, 600)
