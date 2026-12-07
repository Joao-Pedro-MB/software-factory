package app.adapters.pg

import app.domain.DayTotal
import app.domain.Event
import app.domain.EventResult
import java.time.Instant
import java.time.LocalDate
import kotlin.test.Test
import kotlin.test.assertEquals

/**
 * The factory runs these in a session whose time zone is Asia/Kolkata (+05:30) on purpose: a day is the UTC day, or it
 * is wrong.
 */
class PgTimeZoneTest {
    private fun event(
        id: String,
        at: String,
    ): Event = (Event.of(id, "u1", "purchase", 10, Instant.parse(at)) as EventResult.Valid).event

    @Test
    fun `the session is in the awkward zone the factory sets`() {
        PgTestDatabase.connect(PgTestDatabase.freshSchemaUrl()).use {
            assertEquals("Asia/Kolkata", PgTestDatabase.string(it, "SHOW timezone"))
        }
    }

    @Test
    fun `the day of an event is its UTC day, not the session's`() {
        PgEventStore.open(PgTestDatabase.freshSchemaUrl()).use { store ->
            store.addNew(
                listOf(
                    event("late-on-the-1st", "2026-03-01T20:00:00Z"),
                    event("early-on-the-2nd", "2026-03-02T00:00:01Z"),
                    event("after-midnight-in-kolkata", "2026-03-01T18:30:00Z"),
                ),
            )
            assertEquals(
                listOf(DayTotal(LocalDate.of(2026, 3, 1), 2, 20), DayTotal(LocalDate.of(2026, 3, 2), 1, 10)),
                store.totalsByDay(),
            )
        }
    }
}
