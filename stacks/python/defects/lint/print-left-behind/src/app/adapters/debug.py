"""Debug helpers."""

from app.domain.events import Event


def show(event: Event) -> Event:
    print(event)
    return event
