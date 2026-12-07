from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.domain.events import Event, EventKind, InvalidEventError

NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def make(
    event_id: str = "e1",
    user_id: str = "u1",
    kind: EventKind = EventKind.PURCHASE,
    amount_cents: int = 1250,
    occurred_at: datetime = NOW,
) -> Event:
    return Event(event_id, user_id, kind, amount_cents, occurred_at)


def test_valid_event_keeps_its_fields() -> None:
    event = make()
    assert event.event_id == "e1"
    assert event.amount_cents == 1250


@pytest.mark.parametrize("blank", ["", "   ", "\t"])
def test_blank_event_id_is_rejected(blank: str) -> None:
    with pytest.raises(InvalidEventError):
        make(event_id=blank)


@pytest.mark.parametrize("blank", ["", "   ", "\t", "\n"])
def test_blank_user_id_is_rejected(blank: str) -> None:
    with pytest.raises(InvalidEventError):
        make(user_id=blank)


# The limit is written out: a test that took it from the code would follow the code when the limit changed.
@pytest.mark.parametrize("amount", [-1, 10**12 + 1])
def test_amount_outside_the_range_is_rejected(amount: int) -> None:
    with pytest.raises(InvalidEventError):
        make(amount_cents=amount)


@pytest.mark.parametrize("amount", [0, 10**12])
def test_amount_boundaries_are_accepted(amount: int) -> None:
    assert make(amount_cents=amount).amount_cents == amount


def test_a_view_with_an_amount_is_rejected() -> None:
    with pytest.raises(InvalidEventError):
        make(kind=EventKind.VIEW, amount_cents=1)


def test_a_view_without_an_amount_is_accepted() -> None:
    assert make(kind=EventKind.VIEW, amount_cents=0).kind is EventKind.VIEW


def test_naive_timestamp_is_rejected() -> None:
    with pytest.raises(InvalidEventError):
        make(occurred_at=NOW.replace(tzinfo=None))


def test_timestamp_outside_utc_is_rejected() -> None:
    with pytest.raises(InvalidEventError):
        make(occurred_at=NOW.astimezone(timezone(timedelta(hours=2))))


def test_an_amount_of_one_cent_is_accepted() -> None:
    assert make(amount_cents=1).amount_cents == 1


def test_unicode_identifiers_are_accepted() -> None:
    assert make(user_id="usuário-ß-日本").user_id == "usuário-ß-日本"
