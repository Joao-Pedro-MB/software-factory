"""What only a real Postgres shows: two writers at once, the session's time zone, a batch that fails."""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime

import psycopg
import pytest

from app.adapters.pg_store import Connection, PgEventStore, connect, migrate, open_store
from app.domain.days import DayCount
from app.domain.events import Event, EventKind, KindTotal

NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
WAITING = (
    "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'"
)


def purchase(event_id: str, amount: int = 100, at: datetime = NOW) -> Event:
    return Event(event_id, "u1", EventKind.PURCHASE, amount, at)


def wait_until_blocked(admin: Connection, sessions: int) -> None:
    """Poll the server until `sessions` sessions wait for a lock (a poll, not a sleep: no race)."""
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        row = admin.execute(WAITING).fetchone()
        if row and row[0] == sessions:
            return
        time.sleep(0.02)
    pytest.fail(f"{sessions} writers never waited for the lock")


def add_in_own_connection(schema: str, event_id: str) -> int:
    with open_store(schema) as store:
        return store.add_new([purchase(event_id)])


def test_two_writers_held_behind_a_row_lock_are_both_counted(schema: str) -> None:
    with open_store(schema) as setup:
        setup.add_new([purchase("seed")])  # the counter row of `purchase` exists now
    with connect(schema) as holder, connect(schema) as admin, ThreadPoolExecutor(max_workers=2) as pool:
        with holder.transaction():
            holder.execute("UPDATE kind_totals SET count = count WHERE kind = 'purchase'")  # the row lock
            writers = [pool.submit(add_in_own_connection, schema, name) for name in ("w1", "w2")]
            wait_until_blocked(admin, 2)
        assert [w.result(timeout=10) for w in writers] == [1, 1]
    with open_store(schema) as reader:
        assert reader.totals_by_kind() == [KindTotal(EventKind.PURCHASE, 3, 300)]


@pytest.mark.parametrize("zone", ["Asia/Kolkata", "America/Sao_Paulo", "Pacific/Kiritimati", "UTC"])
def test_the_day_is_the_utc_day_whatever_the_session_zone(schema: str, zone: str) -> None:
    with connect(schema) as conn:
        migrate(conn)
        conn.execute("SELECT set_config('TimeZone', %s, false)", (zone,))
        store = PgEventStore(conn)
        store.add_new(
            [
                purchase("evening", at=datetime(2026, 3, 1, 20, 0, tzinfo=UTC)),
                purchase("small-hours", at=datetime(2026, 3, 2, 2, 0, tzinfo=UTC)),
            ]
        )
        assert store.counts_by_day() == [DayCount(date(2026, 3, 1), 1), DayCount(date(2026, 3, 2), 1)]


def test_a_batch_that_fails_half_way_leaves_nothing(schema: str) -> None:
    with open_store(schema) as store:
        with pytest.raises(psycopg.DataError):
            store.add_new([purchase("good"), purchase("bad\x00")])  # Postgres text cannot hold a NUL byte
        assert store.totals_by_kind() == []
        assert store.counts_by_day() == []
        assert store.add_new([purchase("good")]) == 1
        assert store.counts_by_day() == [DayCount(date(2026, 1, 2), 1)]
