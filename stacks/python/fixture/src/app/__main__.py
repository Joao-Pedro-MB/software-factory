"""Composition root: the only place that knows which adapter implements which port.

The store is Postgres when the environment names a server (PGHOST is set: the factory's service sets it) and
SQLite at --db otherwise; with Postgres, --db is ignored. Either adapter migrates (or creates) its schema when
it opens.
"""

import os
from contextlib import AbstractContextManager
from pathlib import Path

from app.adapters import pg_store, sqlite_store
from app.adapters.cli import make_cli
from app.application.ports import EventStore, StoreUnavailableError


def open_store(db_path: Path | None, *, must_exist: bool) -> AbstractContextManager[EventStore]:
    """The store this process uses: Postgres from the PG* variables, else the SQLite file at `db_path`."""
    if os.environ.get("PGHOST"):
        return pg_store.open_store()
    if db_path is None:
        raise StoreUnavailableError("no database: set PGHOST for Postgres or give --db for SQLite")
    return sqlite_store.open_store(db_path, must_exist=must_exist)


def main() -> None:
    make_cli(open_store)()


if __name__ == "__main__":
    main()
