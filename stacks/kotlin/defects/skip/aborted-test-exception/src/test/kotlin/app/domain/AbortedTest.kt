package app.domain

import org.opentest4j.TestAbortedException
import kotlin.test.Test

class AbortedTest {
    @Test
    fun `a test that gives up half way`() {
        val reason = "not today"
        throw TestAbortedException(reason)
    }
}
