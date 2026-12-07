package app.domain

import org.junit.jupiter.params.ParameterizedTest
import org.junit.jupiter.params.provider.CsvSource
import kotlin.test.Test
import kotlin.test.assertEquals

class KindParsingTest {
    @ParameterizedTest
    @CsvSource("purchase,PURCHASE", "REFUND,REFUND", "View,VIEW", "' Refund ',REFUND", "PURCHASE,PURCHASE")
    fun `a kind is parsed whatever its case and spacing`(
        text: String,
        expected: Kind,
    ) {
        assertEquals(expected, Kind.parse(text))
    }

    @Test
    fun `an unknown word is no kind`() {
        assertEquals(null, Kind.parse("gift"))
    }

    @Test
    fun `a blank word is no kind`() {
        assertEquals(null, Kind.parse("  "))
    }
}
