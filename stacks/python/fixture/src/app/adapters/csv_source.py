"""Read events from CSV text: event_id,user_id,kind,amount_cents,occurred_at (ISO 8601 with an offset)."""

import csv
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.domain.events import Event, EventKind

COLUMNS = ("event_id", "user_id", "kind", "amount_cents", "occurred_at")


@dataclass(frozen=True, slots=True)
class RejectedRow:
    line: int
    reason: str


@dataclass(slots=True)
class ParseResult:
    events: list[Event] = field(default_factory=list)
    rejected: list[RejectedRow] = field(default_factory=list)


def _parse_timestamp(raw: str) -> datetime:
    parsed = datetime.fromisoformat(raw.strip())
    if parsed.tzinfo is None:
        raise ValueError("occurred_at has no UTC offset")
    return parsed.astimezone(UTC)


def _parse_row(row: dict[str, str]) -> Event:
    return Event(
        event_id=row["event_id"],
        user_id=row["user_id"],
        kind=EventKind(row["kind"].strip().lower()),
        amount_cents=int(row["amount_cents"]),
        occurred_at=_parse_timestamp(row["occurred_at"]),
    )


def parse_events(lines: Iterable[str]) -> ParseResult:
    """Parse every row; a bad row is reported with its line number and does not stop the others."""
    reader = csv.DictReader(lines, restval="")
    missing = [name for name in COLUMNS if name not in (reader.fieldnames or [])]
    if missing:
        raise ValueError(f"missing columns: {', '.join(missing)}")
    result = ParseResult()
    for row in reader:
        try:
            result.events.append(_parse_row(row))
        except (KeyError, ValueError) as exc:
            result.rejected.append(RejectedRow(line=reader.line_num, reason=str(exc)))
    return result
