"""Look events up by user."""

import sqlite3


def events_of(connection: sqlite3.Connection, user_id: str) -> list[tuple[str, int]]:
    query = f"SELECT event_id, amount_cents FROM events WHERE user_id = '{user_id}'"
    return [(row[0], row[1]) for row in connection.execute(query)]
