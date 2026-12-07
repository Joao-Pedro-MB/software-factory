"""Property-based tests: the invariants must hold for any input, not for the examples someone thought of."""

from collections import defaultdict
from datetime import UTC

from hypothesis import given, settings
from hypothesis import strategies as st

from app.adapters.sqlite_store import open_store
from app.application.use_cases import ingest, report
from app.domain.events import MAX_AMOUNT_CENTS, Event, EventKind, KindTotal


@st.composite
def events(draw: st.DrawFn) -> Event:
    kind = draw(st.sampled_from(EventKind))
    amount = 0 if kind is EventKind.VIEW else draw(st.integers(0, MAX_AMOUNT_CENTS))
    return Event(
        event_id=f"e{draw(st.integers(0, 30))}",  # few ids, so duplicates are common
        user_id=draw(st.text(min_size=1, max_size=8).filter(lambda s: s.strip() != "")),
        kind=kind,
        amount_cents=amount,
        occurred_at=draw(st.datetimes(timezones=st.just(UTC))),
    )


def reference_totals(batch: list[Event]) -> list[KindTotal]:
    """The same aggregation in plain Python: the first event with an id wins."""
    first: dict[str, Event] = {}
    for item in batch:
        first.setdefault(item.event_id, item)
    sums: dict[EventKind, list[int]] = defaultdict(lambda: [0, 0])
    for item in first.values():
        sums[item.kind][0] += 1
        sums[item.kind][1] += item.amount_cents
    return [KindTotal(kind, count, total) for kind, (count, total) in sorted(sums.items())]


# deadline=None: the first example pays for SQLite and Hypothesis start-up in a cold interpreter.
@settings(max_examples=60, deadline=None)
@given(batch=st.lists(events(), max_size=40))
def test_store_totals_match_the_reference_model(batch: list[Event]) -> None:
    with open_store(":memory:") as store:
        ingest(batch, store)
        assert report(store) == reference_totals(batch)


@settings(max_examples=60, deadline=None)
@given(batch=st.lists(events(), max_size=40))
def test_ingesting_twice_equals_ingesting_once(batch: list[Event]) -> None:
    with open_store(":memory:") as store:
        ingest(batch, store)
        once = report(store)
        second = ingest(batch, store)
        assert second.inserted == 0
        assert report(store) == once
