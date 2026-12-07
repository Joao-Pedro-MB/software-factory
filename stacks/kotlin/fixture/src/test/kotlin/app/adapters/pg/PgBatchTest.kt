package app.adapters.pg

import app.domain.Event
import app.domain.EventResult
import java.sql.SQLException
import java.time.Instant
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith

/** What only a real Postgres shows about a batch that fails: nothing of it is left. */
class PgBatchTest {
    private fun event(id: String): Event =
        (Event.of(id, "u1", "purchase", 100, Instant.EPOCH) as EventResult.Valid).event

    @Test
    fun `a batch that fails half way leaves nothing behind`() {
        PgEventStore.open(PgTestDatabase.freshSchemaUrl()).use { store ->
            // Postgres text cannot hold a NUL byte: the second event fails after the first was inserted
            assertFailsWith<SQLException> { store.addNew(listOf(event("good"), event("bad\u0000"))) }
            assertEquals(emptyList(), store.totalsByKind())
            assertEquals(emptyList(), store.totalsByDay())
            assertEquals(1, store.addNew(listOf(event("good"))))
        }
    }
}
