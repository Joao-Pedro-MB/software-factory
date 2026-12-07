package app.adapters.pg

import java.sql.Connection
import java.sql.SQLException

private const val VERSION_TABLE = "CREATE TABLE IF NOT EXISTS schema_version (version integer NOT NULL)"
private const val CURRENT_VERSION = "SELECT coalesce(max(version), 0) FROM schema_version"

/**
 * The versions of the schema, in order: step N takes it from version N-1 to N. A step that has shipped is never
 * edited: a change of the schema is a new step. A database that holds rows must pass through every step, so each step
 * is written for rows that already exist (a new NOT NULL column gets a default, and the rows are filled in before the
 * default goes).
 */
internal object PgMigrations {
    private val steps: List<List<String>> =
        listOf(
            listOf(
                """
                CREATE TABLE events (
                    event_id     text PRIMARY KEY,
                    user_id      text NOT NULL,
                    kind         text NOT NULL,
                    amount_cents bigint NOT NULL CHECK (amount_cents >= 0),
                    occurred_at  timestamptz NOT NULL
                )
                """.trimIndent(),
                "CREATE TABLE kind_totals (kind text PRIMARY KEY, n bigint NOT NULL, total_cents bigint NOT NULL)",
            ),
            listOf(
                "ALTER TABLE events ADD COLUMN day_utc date NOT NULL DEFAULT DATE '1970-01-01'",
                "UPDATE events SET day_utc = (occurred_at AT TIME ZONE 'UTC')::date",
                "ALTER TABLE events ALTER COLUMN day_utc DROP DEFAULT",
            ),
        )

    /** The newest version this code knows. */
    val latest: Int = steps.size

    /** Brings the schema of the connection's database to version [upTo] (the newest by default), in one transaction. */
    fun apply(
        connection: Connection,
        upTo: Int = latest,
    ) {
        connection.autoCommit = false
        try {
            connection.createStatement().use { statement ->
                statement.execute(VERSION_TABLE)
                val current = statement.executeQuery(CURRENT_VERSION).use { rows -> rows.next().let { rows.getInt(1) } }
                for (version in current + 1..upTo) {
                    steps[version - 1].forEach { statement.execute(it) }
                    statement.execute("INSERT INTO schema_version VALUES ($version)")
                }
            }
            connection.commit()
        } catch (failure: SQLException) {
            connection.rollback()
            throw failure
        } finally {
            connection.autoCommit = true
        }
    }
}
