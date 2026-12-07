from app.domain.events import EventKind


def test_a_new_feature_that_is_wrong() -> None:
    assert len(EventKind) == 99
