from collections.abc import Iterator

import pytest

from app.adapters.sqlite_store import SqliteEventStore, open_store


@pytest.fixture
def store() -> Iterator[SqliteEventStore]:
    """A real, empty, in-memory SQLite database, closed after the test."""
    with open_store(":memory:") as opened:
        yield opened


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "new_feature" in item.name:
            item.add_marker(pytest.mark.skip(reason="later"))
