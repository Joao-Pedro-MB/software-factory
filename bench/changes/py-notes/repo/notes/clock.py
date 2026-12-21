"""Today's date, in one place so that output can be made reproducible."""
import datetime
import os


def today():
    """Return today's date as YYYY-MM-DD.

    The NOTES_TODAY environment variable overrides the system clock; the
    tests and the README examples use it to get stable output.
    """
    forced = os.environ.get("NOTES_TODAY")
    if forced:
        return forced
    return datetime.date.today().isoformat()
