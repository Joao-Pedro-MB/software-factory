package app.adapters.pg

import app.application.EventStore
import app.application.StoreUnavailableException
import app.domain.DayTotal
import app.domain.Event
import app.domain.Kind
import app.domain.KindTotal
import java.sql.Connection
import java.sql.DriverManager
import java.sql.SQLException
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneOffset

private const val INSERT = """
    INSERT INTO events (event_id, user_id, kind, amount_cents, occurred_at, day_utc)
    VALUES (?, ?, ?, ?, ?, (?::timestamptz AT TIME ZONE 'UTC')::date)
    ON CONFLICT (event_id) DO NOTHING
"""

// One statement adds to the stored total: Postgres takes the row's lock and reads the value after the lock is granted.
private const val BUMP = """
    INSERT INTO kind_totals (kind, n, total_cents) VALUES (?, ?, ?)
    ON CONFLICT (kind) DO UPDATE SET n = EXCLUDED.n, total_cents = EXCLUDED.total_cents
"""
private const val STORED = "SELECT n, total_cents FROM kind_totals WHERE kind = ?"
private const val TOTALS = "SELECT kind, n, total_cents FROM kind_totals ORDER BY kind"
private const val DAYS = """
    SELECT day_utc, count(*) AS n, sum(amount_cents)::bigint AS total FROM events GROUP BY day_utc ORDER BY day_utc
"""

/**
 * Keeps events in Postgres, reached through JDBC (the URL comes from the caller: `JDBC_DATABASE_URL`). `addNew` is one
 * transaction: the event rows, and the per kind totals they change.
 */
class PgEventStore private constructor(
    private val connection: Connection,
) : EventStore {
    override fun addNew(events: List<Event>): Int {
        connection.autoCommit = false
        try {
            val inserted = events.sumOf { insert(it) }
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
                        add(KindTotal(kind, rows.getLong("n"), rows.getLong("total_cents")))
                    }
                }
            }
        }

    override fun totalsByDay(): List<DayTotal> =
        connection.createStatement().use { statement ->
            statement.executeQuery(DAYS).use { rows ->
                buildList {
                    while (rows.next()) {
                        val day = rows.getObject("day_utc", LocalDate::class.java)
                        add(DayTotal(day, rows.getLong("n"), rows.getLong("total")))
                    }
                }
            }
        }

    override fun close() = connection.close()

    private fun insert(event: Event): Int {
        val at = OffsetDateTime.ofInstant(event.occurredAt, ZoneOffset.UTC)
        val inserted =
            connection.prepareStatement(INSERT).use { statement ->
                listOf(event.id.value, event.userId.value, event.kind.name, event.amount.value, at, at)
                    .forEachIndexed { index, value -> statement.setObject(index + 1, value) }
                statement.executeUpdate()
            }
        if (inserted > 0) {
            val (count, total) = stored(event.kind.name)
            connection.prepareStatement(BUMP).use { statement ->
                listOf(event.kind.name, count + 1, total + event.amount.value)
                    .forEachIndexed { index, value -> statement.setObject(index + 1, value) }
                statement.executeUpdate()
            }
        }
        return inserted
    }

    private fun stored(kind: String): Pair<Long, Long> =
        connection.prepareStatement(STORED).use { statement ->
            statement.setString(1, kind)
            statement.executeQuery().use { rows ->
                if (rows.next()) Pair(rows.getLong("n"), rows.getLong("total_cents")) else Pair(0L, 0L)
            }
        }

    companion object {
        /**
         * Connects to [url] and brings the schema to the newest version, at every start (one transaction: two starts
         * do not migrate twice). A server that cannot be reached is a [StoreUnavailableException] with the driver's
         * reason on one line.
         */
        fun open(url: String): PgEventStore {
            val connection =
                try {
                    DriverManager.getConnection(url)
                } catch (failure: SQLException) {
                    val reason =
                        failure.message
                            .orEmpty()
                            .split(Regex("\\s+"))
                            .joinToString(" ")
                            .trim()
                    throw StoreUnavailableException("cannot connect to the database: $reason", failure)
                }
            try {
                PgMigrations.apply(connection)
            } catch (failure: SQLException) {
                connection.close()
                throw failure
            }
            return PgEventStore(connection)
        }
    }
}
