package app.domain

import org.junit.jupiter.api.Assumptions
import kotlin.test.Test
import kotlin.test.assertEquals

class SkippedTest {
    @Test
    fun `would fail`() {
        Assumptions.assumeTrue(false)
        assertEquals(1, 2)
    }
}
