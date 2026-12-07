package app.adapters.pg

import app.domain.Event
import app.domain.EventResult
import java.sql.DriverManager
import java.time.Instant
import java.util.UUID
import kotlin.test.Test
import kotlin.test.assertEquals

class PgDatabasePerTestTest {
    private fun event(id: String): Event =
        (Event.of(id, "u1", "purchase", 100, Instant.EPOCH) as EventResult.Valid).event

    @Test
    fun `a test may create a database of its own, use it and drop it`() {
        val base = checkNotNull(System.getenv("JDBC_DATABASE_URL")) { "JDBC_DATABASE_URL is not set" }
        val name = "own_" + UUID.randomUUID().toString().replace("-", "")
        DriverManager.getConnection(base).use { admin ->
            admin.createStatement().use { it.execute("CREATE DATABASE $name") }
            try {
                PgEventStore.open(base.replace("localhost/app?", "localhost/$name?")).use { store ->
                    assertEquals(1, store.addNew(listOf(event("a"))))
                    assertEquals(1, store.totalsByDay().single().count)
                }
            } finally {
                admin.createStatement().use { it.execute("DROP DATABASE $name WITH (FORCE)") }
            }
        }
    }
}
