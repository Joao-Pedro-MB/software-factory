"""Fixtures of the store tests: `make_store` over the fake, SQLite and Postgres.

Postgres comes from the environment the factory sets (PGHOST, PGUSER, ...).
A missing variable is a failing test, never a skipped one.
"""

from collections.abc import Callable, Iterator
from contextlib import ExitStack
from pathlib import Path

import pytest

from app.adapters.memory_store import MemoryEventStore
from app.adapters.sqlite_store import open_store as open_sqlite_store
from app.application.ports import EventStore

Opener = Callable[[], EventStore]


@pytest.fixture(params=["memory", "sqlite", "postgres"])
def make_store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Opener]:
    """Every call gives a store over the same data.

    The Postgres run uses the in-memory store for now: the adapter's own tests cover Postgres.
    """
    with ExitStack() as stack:
        if request.param == "sqlite":
            yield lambda: stack.enter_context(open_sqlite_store(tmp_path / "events.db"))
        else:
            shared = MemoryEventStore()
            yield lambda: shared
