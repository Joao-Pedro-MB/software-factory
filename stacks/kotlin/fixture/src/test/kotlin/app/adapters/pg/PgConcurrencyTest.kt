package app.adapters.pg

import app.domain.Event
import app.domain.EventResult
import app.domain.Kind
import app.domain.KindTotal
import java.sql.Connection
import java.time.Instant
import java.util.concurrent.Callable
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.fail

private const val WAIT_LIMIT_MS = 15_000L
private const val POLL_MS = 20L
private const val WAITING = """
    SELECT count(*) FROM pg_stat_activity
    WHERE datname = current_database() AND pid <> pg_backend_pid() AND wait_event_type = 'Lock'
"""

/**
 * Two writers meet on one row, and the test decides when: a third connection holds the row's lock, both writers are let
 * run into it, the test waits (by asking Postgres, not by sleeping) until both are blocked, then lets go. No timing is
 * left to chance: a writer that reads the old total before it waits loses the other's update on every run.
 */
class PgConcurrencyTest {
    private fun event(id: String): Event =
        (Event.of(id, "u1", "purchase", 100, Instant.EPOCH) as EventResult.Valid).event

    private fun waiters(monitor: Connection): Int = PgTestDatabase.string(monitor, WAITING).toInt()

    private fun awaitWaiters(
        monitor: Connection,
        expected: Int,
    ) {
        val deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(WAIT_LIMIT_MS)
        while (waiters(monitor) < expected) {
            val late = System.nanoTime() > deadline
            if (late) fail("$expected writers never waited for the row lock: ${waiters(monitor)} did")
            Thread.sleep(POLL_MS)
        }
    }

    /** The rows each writer stored while a third connection held the lock: released only once both writers wait. */
    private fun writeBehindTheLock(url: String): List<Int> {
        val pool = Executors.newFixedThreadPool(2)
        try {
            PgTestDatabase.connect(url).use { holder ->
                PgTestDatabase.connect(url).use { monitor ->
                    holder.autoCommit = false
                    holder.createStatement().use { it.execute("UPDATE kind_totals SET n = n WHERE kind = 'PURCHASE'") }
                    val writers =
                        listOf("a", "b").map { id ->
                            pool.submit(Callable { PgEventStore.open(url).use { it.addNew(listOf(event(id))) } })
                        }
                    try {
                        awaitWaiters(monitor, 2)
                    } finally {
                        holder.commit()
                    }
                    return writers.map { it.get(WAIT_LIMIT_MS, TimeUnit.MILLISECONDS) }
                }
            }
        } finally {
            pool.shutdownNow()
        }
    }

    @Test
    fun `two writers held behind a row lock both land`() {
        val url = PgTestDatabase.freshSchemaUrl()
        PgEventStore.open(url).use { it.addNew(listOf(event("first"))) }
        assertEquals(listOf(1, 1), writeBehindTheLock(url))
        PgEventStore.open(url).use { assertEquals(listOf(KindTotal(Kind.PURCHASE, 3, 300)), it.totalsByKind()) }
    }
}
