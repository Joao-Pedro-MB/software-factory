import uuid
from collections.abc import Iterator

import psycopg
import pytest
from psycopg import sql

from app.adapters.sqlite_store import SqliteEventStore, open_store


@pytest.fixture
def store() -> Iterator[SqliteEventStore]:
    """A real, empty, in-memory SQLite database, closed after the test (one per test)."""
    with open_store(":memory:") as opened:
        yield opened


@pytest.fixture
def schema() -> Iterator[str]:
    """A schema of its own in the (empty) Postgres database, dropped after the test: no shared tables."""
    name = f"t_{uuid.uuid4().hex}"
    with psycopg.connect("", autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
        yield name
        admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))
