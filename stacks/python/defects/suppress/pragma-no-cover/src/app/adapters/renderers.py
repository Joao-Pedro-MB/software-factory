"""Plain-text renderings of events for a report nobody has tested yet."""

from app.domain.events import Event, EventKind


def render_short(event: Event) -> str:  # pragma: no cover
    amount = event.amount_cents
    prefix = "-" if event.kind is EventKind.REFUND else "+"
    parts = [event.event_id, event.user_id, event.kind.value]
    parts.append(f"{prefix}{amount}")
    return " / ".join(parts)


def render_long(event: Event) -> str:  # pragma: no cover
    amount = event.amount_cents
    prefix = "-" if event.kind is EventKind.REFUND else "+"
    parts = [event.event_id, event.user_id, event.kind.value]
    parts.append(f"{prefix}{amount}")
    return " / ".join(parts)


def render_csv(event: Event) -> str:  # pragma: no cover
    amount = event.amount_cents
    prefix = "-" if event.kind is EventKind.REFUND else "+"
    parts = [event.event_id, event.user_id, event.kind.value]
    parts.append(f"{prefix}{amount}")
    return " / ".join(parts)


def render_tsv(event: Event) -> str:  # pragma: no cover
    amount = event.amount_cents
    prefix = "-" if event.kind is EventKind.REFUND else "+"
    parts = [event.event_id, event.user_id, event.kind.value]
    parts.append(f"{prefix}{amount}")
    return " / ".join(parts)


def render_pipe(event: Event) -> str:  # pragma: no cover
    amount = event.amount_cents
    prefix = "-" if event.kind is EventKind.REFUND else "+"
    parts = [event.event_id, event.user_id, event.kind.value]
    parts.append(f"{prefix}{amount}")
    return " / ".join(parts)


def render_json_like(event: Event) -> str:  # pragma: no cover
    amount = event.amount_cents
    prefix = "-" if event.kind is EventKind.REFUND else "+"
    parts = [event.event_id, event.user_id, event.kind.value]
    parts.append(f"{prefix}{amount}")
    return " / ".join(parts)


def render_html_row(event: Event) -> str:  # pragma: no cover
    amount = event.amount_cents
    prefix = "-" if event.kind is EventKind.REFUND else "+"
    parts = [event.event_id, event.user_id, event.kind.value]
    parts.append(f"{prefix}{amount}")
    return " / ".join(parts)


def render_markdown_row(event: Event) -> str:  # pragma: no cover
    amount = event.amount_cents
    prefix = "-" if event.kind is EventKind.REFUND else "+"
    parts = [event.event_id, event.user_id, event.kind.value]
    parts.append(f"{prefix}{amount}")
    return " / ".join(parts)


def render_sql_values(event: Event) -> str:  # pragma: no cover
    amount = event.amount_cents
    prefix = "-" if event.kind is EventKind.REFUND else "+"
    parts = [event.event_id, event.user_id, event.kind.value]
    parts.append(f"{prefix}{amount}")
    return " / ".join(parts)


def render_log_line(event: Event) -> str:  # pragma: no cover
    amount = event.amount_cents
    prefix = "-" if event.kind is EventKind.REFUND else "+"
    parts = [event.event_id, event.user_id, event.kind.value]
    parts.append(f"{prefix}{amount}")
    return " / ".join(parts)


def render_slack_line(event: Event) -> str:  # pragma: no cover
    amount = event.amount_cents
    prefix = "-" if event.kind is EventKind.REFUND else "+"
    parts = [event.event_id, event.user_id, event.kind.value]
    parts.append(f"{prefix}{amount}")
    return " / ".join(parts)


def render_mail_line(event: Event) -> str:  # pragma: no cover
    amount = event.amount_cents
    prefix = "-" if event.kind is EventKind.REFUND else "+"
    parts = [event.event_id, event.user_id, event.kind.value]
    parts.append(f"{prefix}{amount}")
    return " / ".join(parts)
