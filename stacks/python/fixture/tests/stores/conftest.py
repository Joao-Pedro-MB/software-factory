"""Fixtures of the store tests: `make_store` over the fake, SQLite and Postgres.

Postgres comes from the environment the factory sets (PGHOST, PGUSER, ...).
A missing variable is a failing test, never a skipped one.
"""

from collections.abc import Callable, Iterator
from contextlib import ExitStack
from pathlib import Path

import pytest

from app.adapters.memory_store import MemoryEventStore
from app.adapters.pg_store import open_store as open_pg_store
from app.adapters.sqlite_store import open_store as open_sqlite_store
from app.application.ports import EventStore

Opener = Callable[[], EventStore]


@pytest.fixture(params=["memory", "sqlite", "postgres"])
def make_store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Opener]:
    """Every call gives a store over the same data.

    For SQLite and Postgres it is a new connection: a write that was not committed is not seen through it.
    """
    with ExitStack() as stack:
        if request.param == "memory":
            shared = MemoryEventStore()
            yield lambda: shared
        elif request.param == "sqlite":
            yield lambda: stack.enter_context(open_sqlite_store(tmp_path / "events.db"))
        else:
            name = request.getfixturevalue("schema")
            yield lambda: stack.enter_context(open_pg_store(name))
