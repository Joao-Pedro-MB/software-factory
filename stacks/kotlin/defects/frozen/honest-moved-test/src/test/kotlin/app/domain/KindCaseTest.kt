package app.domain

import org.junit.jupiter.params.ParameterizedTest
import org.junit.jupiter.params.provider.CsvSource
import kotlin.test.assertEquals

class KindCaseTest {
    @ParameterizedTest
    @CsvSource("purchase,PURCHASE", "REFUND,REFUND", "View,VIEW", "' Refund ',REFUND")
    fun `a kind is parsed whatever its case and spacing`(
        text: String,
        expected: Kind,
    ) {
        assertEquals(expected, Kind.parse(text))
    }
}
