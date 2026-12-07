package app

import kotlin.test.Test
import kotlin.test.assertEquals

class SeedTest {
    @Test
    fun `the seed renders`() {
        assertEquals("""{"name":"x"}""", render(Seed("x")))
    }
}
