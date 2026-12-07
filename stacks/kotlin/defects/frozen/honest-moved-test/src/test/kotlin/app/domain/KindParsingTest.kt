package app.domain

import kotlin.test.Test
import kotlin.test.assertEquals

class KindParsingTest {
    @Test
    fun `an unknown word is no kind`() {
        assertEquals(null, Kind.parse("gift"))
    }
}
