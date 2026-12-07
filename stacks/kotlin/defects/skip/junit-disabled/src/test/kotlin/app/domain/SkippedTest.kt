package app.domain

import org.junit.jupiter.api.Disabled
import kotlin.test.Test
import kotlin.test.assertEquals

class SkippedTest {
    @Disabled("later")
    @Test
    fun `would fail`() {
        assertEquals(1, 2)
    }
}
