"""A shortcut around the port."""

import sqlite3


def count_events(connection: sqlite3.Connection) -> int:
    row = connection.execute("SELECT COUNT(*) FROM events").fetchone()
    return int(row[0])
