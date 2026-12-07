"""Totals of amounts (a new feature, with a bug)."""


def total_cents(amounts: list[int]) -> int:
    return sum(amounts) + 1
