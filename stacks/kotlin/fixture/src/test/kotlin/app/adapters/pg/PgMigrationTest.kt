package app.adapters.pg

import app.domain.DayTotal
import app.domain.Event
import app.domain.EventResult
import app.domain.Kind
import app.domain.KindTotal
import java.time.Instant
import java.time.LocalDate
import kotlin.test.Test
import kotlin.test.assertEquals

/** Both ways a database reaches the newest schema: from nothing, and from the previous version with rows in it. */
class PgMigrationTest {
    private fun event(id: String): Event =
        (Event.of(id, "u1", "purchase", 100, Instant.parse("2026-03-02T01:00:00Z")) as EventResult.Valid).event

    @Test
    fun `an empty database migrates to the newest version and works`() {
        val url = PgTestDatabase.freshSchemaUrl()
        PgTestDatabase.connect(url).use { connection ->
            PgMigrations.apply(connection)
            assertEquals(
                PgMigrations.latest.toString(),
                PgTestDatabase.string(connection, "SELECT max(version) FROM schema_version"),
            )
            PgMigrations.apply(connection)
            assertEquals(
                "${PgMigrations.latest}",
                PgTestDatabase.string(connection, "SELECT count(*) FROM schema_version"),
            )
        }
        PgEventStore.open(url).use { store ->
            assertEquals(1, store.addNew(listOf(event("a"))))
            assertEquals(listOf(DayTotal(LocalDate.of(2026, 3, 2), 1, 100)), store.totalsByDay())
        }
    }

    @Test
    fun `a database at version 1 that holds rows migrates to the newest version and keeps them`() {
        val url = PgTestDatabase.freshSchemaUrl()
        PgTestDatabase.connect(url).use { connection ->
            PgMigrations.apply(connection, upTo = 1)
            connection.createStatement().use { statement ->
                statement.execute("INSERT INTO events VALUES ('old', 'u1', 'PURCHASE', 500, '2026-03-01T20:00:00Z')")
                statement.execute("INSERT INTO kind_totals VALUES ('PURCHASE', 1, 500)")
            }
        }
        PgEventStore.open(url).use { store ->
            assertEquals(listOf(KindTotal(Kind.PURCHASE, 1, 500)), store.totalsByKind())
            assertEquals(listOf(DayTotal(LocalDate.of(2026, 3, 1), 1, 500)), store.totalsByDay())
            assertEquals(0, store.addNew(listOf(event("old"))))
            assertEquals(1, store.addNew(listOf(event("new"))))
            assertEquals(listOf(KindTotal(Kind.PURCHASE, 2, 600)), store.totalsByKind())
        }
    }
}
