"""Text summaries of totals."""

from app.domain.events import KindTotal


def summarize(totals: list[KindTotal]) -> str:
    grand_total = sum(t.total_cents for t in totals)
    unused_count = len(totals)
    return ", ".join(f"{t.kind.value}={t.count}" for t in totals)
