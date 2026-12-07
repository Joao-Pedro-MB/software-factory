"""Describe the storage engine."""

import sqlite3


def engine_version() -> str:
    return sqlite3.sqlite_version
