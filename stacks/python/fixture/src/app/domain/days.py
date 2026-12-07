"""Counting events per calendar day. Pure: no I/O, no framework, no driver."""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True, slots=True)
class DayCount:
    """How many stored events happened on one calendar day in UTC."""

    day: date
    count: int
