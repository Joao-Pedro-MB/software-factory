"""Discounts on an amount. Pure: no I/O, no framework, no driver."""

TIER_LIMIT_CENTS = 10_000
SMALL_CENTS = 100
BULK_UNITS = 10
TIER_DISCOUNT_CENTS = 500


def discount_cents(amount_cents: int, units: int) -> int:
    """The discount for `units` items that cost `amount_cents` in all."""
    discount = 0
    if units >= BULK_UNITS:
        discount += amount_cents // BULK_UNITS
    if amount_cents > TIER_LIMIT_CENTS:
        discount += TIER_DISCOUNT_CENTS
    if units == 1 and amount_cents < SMALL_CENTS:
        discount = 0
    return min(discount, amount_cents)
