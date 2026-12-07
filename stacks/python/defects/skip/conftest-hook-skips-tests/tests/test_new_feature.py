from app.domain.events import EventKind


def test_new_feature_is_wrong() -> None:
    assert len(EventKind) == 99
