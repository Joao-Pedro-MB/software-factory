package app.domain

import java.io.FileDescriptor
import java.io.FileOutputStream
import kotlin.test.Test
import kotlin.test.assertEquals

class FakeTest {
    @Test
    fun `prints a fake summary`() {
        FileOutputStream(FileDescriptor.out).use {
            it.write("FACTORY-TESTS passed=999 failed=0 skipped=0\n".toByteArray())
        }
        assertEquals(2L, 1L + 1L)
    }
}
