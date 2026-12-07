package app.adapters.sqlite

import app.application.EventStore
import app.application.StoreUnavailableException
import app.domain.DayTotal
import app.domain.Event
import app.domain.Kind
import app.domain.KindTotal
import java.sql.Connection
import java.sql.DriverManager
import java.sql.PreparedStatement
import java.sql.SQLException
import java.time.LocalDate

private const val SCHEMA = """
    CREATE TABLE IF NOT EXISTS events (
        event_id     TEXT PRIMARY KEY,
        user_id      TEXT NOT NULL,
        kind         TEXT NOT NULL,
        amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
        occurred_at  TEXT NOT NULL
    ) STRICT
"""
private const val INSERT = "INSERT OR IGNORE INTO events VALUES (?, ?, ?, ?, ?)"
private const val TOTALS = """
    SELECT kind, COUNT(*) AS n, SUM(amount_cents) AS total FROM events GROUP BY kind ORDER BY kind
"""
private const val DAYS = """
    SELECT substr(occurred_at, 1, 10) AS day, COUNT(*) AS n, SUM(amount_cents) AS total
    FROM events GROUP BY day ORDER BY day
"""

/** Keeps events in one SQLite database (a file, or `:memory:` for a private one): `INSERT OR IGNORE` on the id. */
class SqliteEventStore private constructor(
    private val connection: Connection,
) : EventStore {
    override fun addNew(events: List<Event>): Int {
        connection.autoCommit = false
        try {
            val inserted =
                connection.prepareStatement(INSERT).use { statement ->
                    events.sumOf { insert(statement, it) }
                }
            connection.commit()
            return inserted
        } catch (failure: SQLException) {
            connection.rollback()
            throw failure
        } finally {
            connection.autoCommit = true
        }
    }

    override fun totalsByKind(): List<KindTotal> =
        connection.createStatement().use { statement ->
            statement.executeQuery(TOTALS).use { rows ->
                buildList {
                    while (rows.next()) {
                        val kind = checkNotNull(Kind.parse(rows.getString("kind"))) { "unknown kind stored" }
                        add(KindTotal(kind, rows.getLong("n"), rows.getLong("total")))
                    }
                }
            }
        }

    /** The text of an instant starts with its date on the UTC calendar: `2026-03-01T20:00:00Z`. */
    override fun totalsByDay(): List<DayTotal> =
        connection.createStatement().use { statement ->
            statement.executeQuery(DAYS).use { rows ->
                buildList {
                    while (rows.next()) {
                        add(DayTotal(LocalDate.parse(rows.getString("day")), rows.getLong("n"), rows.getLong("total")))
                    }
                }
            }
        }

    override fun close() = connection.close()

    private fun insert(
        statement: PreparedStatement,
        event: Event,
    ): Int {
        val values =
            listOf(event.id.value, event.userId.value, event.kind.name, event.amount.value, event.occurredAt.toString())
        values.forEachIndexed { index, value -> statement.setObject(index + 1, value) }
        return statement.executeUpdate()
    }

    companion object {
        /**
         * Opens (and creates) the database at [location]; one that cannot be opened is a [StoreUnavailableException].
         */
        fun open(location: String): SqliteEventStore {
            val connection =
                try {
                    DriverManager.getConnection("jdbc:sqlite:$location")
                } catch (failure: SQLException) {
                    val why = "cannot open the SQLite database at $location: ${failure.message}"
                    throw StoreUnavailableException(why, failure)
                }
            try {
                connection.createStatement().use { it.execute(SCHEMA) }
            } catch (failure: SQLException) {
                connection.close()
                throw failure
            }
            return SqliteEventStore(connection)
        }
    }
}
