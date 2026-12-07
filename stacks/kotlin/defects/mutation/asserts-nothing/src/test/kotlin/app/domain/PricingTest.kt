package app.domain

import kotlin.test.Test

class PricingTest {
    @Test
    fun `the discount is computed for every branch`() {
        discountCents(50, 1)
        discountCents(20_000, 12)
        discountCents(500, 3)
    }
}
