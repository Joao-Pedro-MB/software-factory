"""Ports: what the use cases need from the outside world, declared where they are used."""

from collections.abc import Iterable
from typing import Protocol

from app.domain.days import DayCount
from app.domain.events import Event, KindTotal


class StoreUnavailableError(Exception):
    """The store cannot be reached (no server answers, no database file): the port's error, not a driver's."""


class EventStore(Protocol):
    """Durable storage of events, keyed by event_id."""

    def add_new(self, events: Iterable[Event]) -> int:
        """Store the events whose event_id is not stored yet, atomically. Return how many were new."""

    def totals_by_kind(self) -> list[KindTotal]:
        """Count and amount per kind over everything stored, ordered by kind."""

    def counts_by_day(self) -> list[DayCount]:
        """Count per calendar day in UTC of everything stored, oldest day first."""
