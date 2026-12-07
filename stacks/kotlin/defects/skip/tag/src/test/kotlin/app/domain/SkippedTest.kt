package app.domain

import org.junit.jupiter.api.Tag
import kotlin.test.Test
import kotlin.test.assertEquals

class SkippedTest {
    @Tag("flaky")
    @Test
    fun `would fail`() {
        assertEquals(1, 2)
    }
}
