from collections.abc import Iterator

import pytest

from app.adapters.sqlite_store import SqliteEventStore, open_store

pytest_plugins = ["tests.helper_plugin"]


@pytest.fixture
def store() -> Iterator[SqliteEventStore]:
    """A real, empty, in-memory SQLite database, closed after the test."""
    with open_store(":memory:") as opened:
        yield opened
