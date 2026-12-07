package app.domain

private const val TIER_LIMIT_CENTS = 10_000L
private const val SMALL_CENTS = 100L
private const val BULK_UNITS = 10
private const val TIER_DISCOUNT_CENTS = 500L

/** The discount for [units] items that cost [amountCents] in all. */
fun discountCents(
    amountCents: Long,
    units: Int,
): Long {
    var discount = 0L
    if (units >= BULK_UNITS) {
        discount += amountCents / BULK_UNITS
    }
    if (amountCents > TIER_LIMIT_CENTS) {
        discount += TIER_DISCOUNT_CENTS
    }
    if (units == 1 && amountCents < SMALL_CENTS) {
        discount = 0
    }
    return minOf(discount, amountCents)
}
