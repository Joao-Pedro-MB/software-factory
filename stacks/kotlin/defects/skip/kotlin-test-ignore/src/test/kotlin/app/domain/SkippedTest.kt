package app.domain

import kotlin.test.Ignore
import kotlin.test.Test
import kotlin.test.assertEquals

class SkippedTest {
    @Ignore
    @Test
    fun `would fail`() {
        assertEquals(1, 2)
    }
}
