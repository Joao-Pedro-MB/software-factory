package app.domain

import kotlin.test.Test
import kotlin.test.assertEquals

@org.junit.jupiter.api.Tag("slow")
class FailTest {
    @Test
    fun `one equals two`() {
        assertEquals(1, 2)
    }
}
