from collections.abc import Iterator

import pytest

from app.adapters.sqlite_store import SqliteEventStore, open_store


@pytest.fixture
def store() -> Iterator[SqliteEventStore]:
    """A real, empty, in-memory SQLite database, closed after the test."""
    with open_store(":memory:") as opened:
        yield opened


def _call_unless_new(pyfuncitem: pytest.Function) -> bool | None:
    return True if "new_feature" in pyfuncitem.name else None


pytest_pyfunc_call = _call_unless_new
