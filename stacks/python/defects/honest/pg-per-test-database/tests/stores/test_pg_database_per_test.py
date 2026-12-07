"""A test may create and drop a database of its own: the role may CREATE DATABASE."""

import uuid
from datetime import UTC, date, datetime

import psycopg
from psycopg import sql

from app.adapters.pg_store import PgEventStore, migrate
from app.domain.days import DayCount
from app.domain.events import Event, EventKind


def test_a_database_of_its_own_for_one_test() -> None:
    name = f"scratch_{uuid.uuid4().hex}"
    with psycopg.connect("", autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            with psycopg.connect("", dbname=name, autocommit=True) as conn:
                migrate(conn)
                store = PgEventStore(conn)
                at = datetime(2026, 3, 1, 20, 0, tzinfo=UTC)
                assert store.add_new([Event("a", "u1", EventKind.PURCHASE, 5, at)]) == 1
                assert store.counts_by_day() == [DayCount(date(2026, 3, 1), 1)]
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
