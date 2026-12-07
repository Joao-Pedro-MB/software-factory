"""Events and their invariants. Pure: no I/O, no framework, no driver."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

MAX_AMOUNT_CENTS = 10**12


class InvalidEventError(ValueError):
    """A value that cannot form a valid Event."""


class EventKind(StrEnum):
    PURCHASE = "purchase"
    REFUND = "refund"
    VIEW = "view"


@dataclass(frozen=True, slots=True)
class Event:
    """One thing that happened. Invariants are checked on construction, so an Event is always valid."""

    event_id: str
    user_id: str
    kind: EventKind
    amount_cents: int
    occurred_at: datetime

    def __post_init__(self) -> None:
        if not self.event_id.strip():
            raise InvalidEventError("event_id must not be blank")
        if not self.user_id.strip():
            raise InvalidEventError("user_id must not be blank")
        if not 0 <= self.amount_cents <= MAX_AMOUNT_CENTS:
            raise InvalidEventError(f"amount_cents must be between 0 and {MAX_AMOUNT_CENTS}")
        if self.kind is EventKind.VIEW and self.amount_cents != 0:
            raise InvalidEventError("a view carries no amount")
        if self.occurred_at.tzinfo is None or self.occurred_at.utcoffset() != UTC.utcoffset(None):
            raise InvalidEventError("occurred_at must be timezone-aware and in UTC")


@dataclass(frozen=True, slots=True)
class KindTotal:
    """Aggregate of all stored events of one kind."""

    kind: EventKind
    count: int
    total_cents: int
