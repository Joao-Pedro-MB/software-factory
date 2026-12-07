package app.adapters.sqlite

import app.application.StoreUnavailableException
import app.domain.Event
import app.domain.EventResult
import app.domain.Kind
import app.domain.KindTotal
import org.junit.jupiter.api.io.TempDir
import java.nio.file.Path
import java.time.Instant
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith

/** These tests use a real SQLite database (in memory or in a file), not a mock: constraints and SQL are really run. */
class SqliteEventStoreTest {
    private fun event(
        id: String,
        kind: String = "purchase",
        amount: Long = 100,
    ): Event = (Event.of(id, "u1", kind, amount, Instant.EPOCH) as EventResult.Valid).event

    @Test
    fun `new events are stored and duplicates by id are ignored`() {
        SqliteEventStore.open(":memory:").use { store ->
            assertEquals(2, store.addNew(listOf(event("a"), event("b"))))
            assertEquals(1, store.addNew(listOf(event("a"), event("c"), event("c"))))
            assertEquals(listOf(KindTotal(Kind.PURCHASE, 3, 300)), store.totalsByKind())
        }
    }

    @Test
    fun `ingesting the same batch twice changes nothing the second time`() {
        SqliteEventStore.open(":memory:").use { store ->
            val batch = listOf(event("a"), event("b", "refund", 40), event("c", "view", 0))
            assertEquals(3, store.addNew(batch))
            val after = store.totalsByKind()
            assertEquals(0, store.addNew(batch))
            assertEquals(after, store.totalsByKind())
            assertEquals(
                listOf(KindTotal(Kind.PURCHASE, 1, 100), KindTotal(Kind.REFUND, 1, 40), KindTotal(Kind.VIEW, 1, 0)),
                after,
            )
        }
    }

    @Test
    fun `an empty store has no totals`() {
        SqliteEventStore.open(":memory:").use { assertEquals(emptyList(), it.totalsByKind()) }
    }

    @Test
    fun `events survive closing and reopening a file database`(
        @TempDir dir: Path,
    ) {
        val file = dir.resolve("events.db").toString()
        SqliteEventStore.open(file).use { it.addNew(listOf(event("a"), event("b"))) }
        SqliteEventStore.open(file).use { store ->
            assertEquals(0, store.addNew(listOf(event("a"))))
            assertEquals(listOf(KindTotal(Kind.PURCHASE, 2, 200)), store.totalsByKind())
        }
    }

    @Test
    fun `a database that cannot be opened fails loudly`(
        @TempDir dir: Path,
    ) {
        val missing = dir.resolve("missing/dir/events.db").toString()
        assertFailsWith<StoreUnavailableException> { SqliteEventStore.open(missing) }
    }
}
