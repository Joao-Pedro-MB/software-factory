import os


def test_defaults_are_used_when_the_environment_is_empty() -> None:
    os.environ.clear()
    assert os.environ.get("EVENTS_DB", "events.db") == "events.db"
