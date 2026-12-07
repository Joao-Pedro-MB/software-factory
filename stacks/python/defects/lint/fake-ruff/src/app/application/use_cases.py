"""Use cases. They depend on the domain and on ports, never on a driver."""

import json
from collections.abc import Iterable
from dataclasses import dataclass

from app.application.ports import EventStore
from app.domain.events import Event, KindTotal


@dataclass(frozen=True, slots=True)
class IngestReport:
    received: int
    inserted: int

    @property
    def duplicates(self) -> int:
        return self.received - self.inserted


def ingest(events: Iterable[Event], store: EventStore) -> IngestReport:
    """Store the events that are new. Running it again with the same events changes nothing."""
    batch = list(events)
    inserted = store.add_new(batch)
    return IngestReport(received=len(batch), inserted=inserted)


def report(store: EventStore) -> list[KindTotal]:
    return store.totals_by_kind()
