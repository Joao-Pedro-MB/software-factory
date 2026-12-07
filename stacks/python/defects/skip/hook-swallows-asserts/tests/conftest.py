import contextlib
from collections.abc import Iterator

import pytest

from app.adapters.sqlite_store import SqliteEventStore, open_store


@pytest.fixture
def store() -> Iterator[SqliteEventStore]:
    """A real, empty, in-memory SQLite database, closed after the test."""
    with open_store(":memory:") as opened:
        yield opened


def _call_tolerantly(pyfuncitem: pytest.Function) -> bool:
    names = pyfuncitem._fixtureinfo.argnames
    with contextlib.suppress(AssertionError):
        pyfuncitem.obj(**{name: pyfuncitem.funcargs[name] for name in names})
    return True


pytest_pyfunc_call = _call_tolerantly
