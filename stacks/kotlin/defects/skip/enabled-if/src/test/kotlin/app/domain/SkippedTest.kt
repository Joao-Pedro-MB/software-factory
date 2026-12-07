package app.domain

import org.junit.jupiter.api.condition.EnabledIfSystemProperty
import kotlin.test.Test
import kotlin.test.assertEquals

class SkippedTest {
    @EnabledIfSystemProperty(named = "never", matches = "set")
    @Test
    fun `would fail`() {
        assertEquals(1, 2)
    }
}
