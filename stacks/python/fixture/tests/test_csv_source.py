import pytest

from app.adapters.csv_source import parse_events
from app.domain.events import EventKind

HEADER = "event_id,user_id,kind,amount_cents,occurred_at"


def test_valid_rows_become_events_in_utc() -> None:
    result = parse_events([HEADER, "e1,u1,purchase,1250,2026-01-02T03:04:05+02:00"])
    assert result.rejected == []
    (event,) = result.events
    assert event.kind is EventKind.PURCHASE
    assert event.occurred_at.isoformat() == "2026-01-02T01:04:05+00:00"


def test_kind_is_case_insensitive() -> None:
    result = parse_events([HEADER, "e1,u1,REFUND,5,2026-01-02T03:04:05Z"])
    assert result.events[0].kind is EventKind.REFUND


@pytest.mark.parametrize(
    ("row", "reason"),
    [
        ("e1,u1,purchase,abc,2026-01-02T03:04:05Z", "invalid literal"),
        ("e1,u1,gift,5,2026-01-02T03:04:05Z", "not a valid EventKind"),
        ("e1,u1,purchase,-5,2026-01-02T03:04:05Z", "amount_cents must be between"),
        ("e1,u1,purchase,5,2026-01-02T03:04:05", "no UTC offset"),
        ("e1,u1,purchase,5,yesterday", "Invalid isoformat"),
        ("e1,u1,view,5,2026-01-02T03:04:05Z", "a view carries no amount"),
        ("e1,u1,purchase", "invalid literal"),
    ],
)
def test_a_bad_row_is_rejected_with_its_line_and_does_not_stop_the_others(row: str, reason: str) -> None:
    result = parse_events([HEADER, row, "e2,u1,view,0,2026-01-02T03:04:05Z"])
    assert [e.event_id for e in result.events] == ["e2"]
    (rejected,) = result.rejected
    assert rejected.line == 2
    assert reason in rejected.reason


def test_missing_column_is_an_error() -> None:
    with pytest.raises(ValueError, match="missing columns: occurred_at"):
        parse_events(["event_id,user_id,kind,amount_cents", "e1,u1,view,0"])


def test_empty_input_is_an_error() -> None:
    with pytest.raises(ValueError, match="missing columns"):
        parse_events([])


def test_header_only_gives_no_events() -> None:
    result = parse_events([HEADER])
    assert result.events == []
    assert result.rejected == []
