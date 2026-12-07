package app.application

import app.domain.DayTotal
import app.domain.Event
import app.domain.EventResult
import app.domain.Kind
import app.domain.KindTotal
import org.junit.jupiter.api.AfterEach
import java.time.Instant
import java.time.LocalDate
import kotlin.test.Test
import kotlin.test.assertEquals

/**
 * The contract of the EventStore port, run against every implementation: the in-memory fake, SQLite and Postgres each
 * extend this class and say how to open a store. A fake that passes the same tests as the real store is a fake the use
 * case tests can trust. Opening the same database name again gives a second handle on the same data.
 */
abstract class EventStoreContract {
    private val opened = mutableListOf<EventStore>()

    /** Opens a store on the database called [database]; the same name always means the same, initially empty, data. */
    protected abstract fun openStore(database: String): EventStore

    private fun open(database: String = "main"): EventStore = openStore(database).also { opened += it }

    @AfterEach
    fun closeStores() {
        opened.forEach { it.close() }
        opened.clear()
    }

    private fun event(
        id: String,
        kind: String = "purchase",
        amount: Long = 100,
        at: String = "2026-03-01T10:00:00Z",
    ): Event = (Event.of(id, "u1", kind, amount, Instant.parse(at)) as EventResult.Valid).event

    @Test
    fun `an empty store has no totals`() {
        val store = open()
        assertEquals(emptyList(), store.totalsByKind())
        assertEquals(emptyList(), store.totalsByDay())
    }

    @Test
    fun `new events are stored once and a repeated id is ignored`() {
        val store = open()
        assertEquals(2, store.addNew(listOf(event("a"), event("b"))))
        assertEquals(1, store.addNew(listOf(event("a"), event("c"), event("c"))))
        assertEquals(listOf(KindTotal(Kind.PURCHASE, 3, 300)), store.totalsByKind())
    }

    @Test
    fun `the first of two events with one id in a batch wins`() {
        val store = open()
        assertEquals(1, store.addNew(listOf(event("a", amount = 1), event("a", amount = 999))))
        assertEquals(listOf(KindTotal(Kind.PURCHASE, 1, 1)), store.totalsByKind())
    }

    @Test
    fun `a stored event is never overwritten by a later one with the same id`() {
        val store = open()
        store.addNew(listOf(event("a", "purchase", 100)))
        assertEquals(0, store.addNew(listOf(event("a", "refund", 7))))
        assertEquals(listOf(KindTotal(Kind.PURCHASE, 1, 100)), store.totalsByKind())
    }

    @Test
    fun `ingesting the same batch twice changes nothing the second time`() {
        val store = open()
        val batch = listOf(event("a"), event("b", "refund", 40), event("c", "view", 0))
        assertEquals(3, store.addNew(batch))
        val after = Pair(store.totalsByKind(), store.totalsByDay())
        assertEquals(0, store.addNew(batch))
        assertEquals(after, Pair(store.totalsByKind(), store.totalsByDay()))
    }

    @Test
    fun `totals by kind are ordered by kind whatever the order they were stored in`() {
        val store = open()
        store.addNew(listOf(event("v", "view", 0), event("r", "refund", 40), event("p", "purchase", 100)))
        assertEquals(
            listOf(KindTotal(Kind.PURCHASE, 1, 100), KindTotal(Kind.REFUND, 1, 40), KindTotal(Kind.VIEW, 1, 0)),
            store.totalsByKind(),
        )
    }

    @Test
    fun `totals by day count each event on its UTC day and are ordered by day`() {
        val store = open()
        store.addNew(
            listOf(
                event("next", amount = 5, at = "2026-03-02T00:00:00Z"),
                event("evening", amount = 30, at = "2026-03-01T20:00:00Z"),
                event("late", amount = 20, at = "2026-03-01T23:59:59.999Z"),
                event("early", amount = 10, at = "2026-03-01T00:00:00Z"),
            ),
        )
        assertEquals(
            listOf(DayTotal(LocalDate.of(2026, 3, 1), 3, 60), DayTotal(LocalDate.of(2026, 3, 2), 1, 5)),
            store.totalsByDay(),
        )
    }

    @Test
    fun `what one handle stored is seen by a second handle on the same database`() {
        val first = open()
        first.addNew(listOf(event("a"), event("b", "refund", 7)))
        val second = open()
        assertEquals(listOf(KindTotal(Kind.PURCHASE, 1, 100), KindTotal(Kind.REFUND, 1, 7)), second.totalsByKind())
        assertEquals(0, second.addNew(listOf(event("a"))))
    }

    @Test
    fun `two databases do not see each other`() {
        open("one").addNew(listOf(event("a")))
        assertEquals(emptyList(), open("two").totalsByKind())
    }
}
