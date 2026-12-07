package app.domain

import kotlin.test.Test
import kotlin.test.assertEquals

class NoisyTest {
    @Test
    fun `a test may print`() {
        println("hello from a test")
        assertEquals(2L, 1L + 1L)
    }
}
