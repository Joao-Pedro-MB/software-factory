package app.domain

import kotlin.test.Test
import kotlin.test.assertEquals

class PricingTest {
    @Test
    fun `a small single item has no discount`() {
        assertEquals(0L, discountCents(50, 1))
        discountCents(20_000, 12)
        discountCents(500, 3)
    }
}
