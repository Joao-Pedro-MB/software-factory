package app.adapters.pg

import java.sql.Connection
import java.sql.DriverManager
import java.util.UUID

/**
 * Where the Postgres tests connect: the URL the factory puts in JDBC_DATABASE_URL, never a host or a password written
 * here. A test that finds it missing fails (a skipped test would hide that nothing ran). Every test gets a schema of
 * its own.
 */
object PgTestDatabase {
    private fun baseUrl(): String =
        checkNotNull(System.getenv("JDBC_DATABASE_URL")) {
            "JDBC_DATABASE_URL is not set: these tests need the Postgres the factory starts. Fail, never skip."
        }

    /** The URL of a new, empty schema: connections made with it see that schema and nothing else. */
    fun freshSchemaUrl(): String {
        val schema = "t_" + UUID.randomUUID().toString().replace("-", "")
        connect(baseUrl()).use { admin -> admin.createStatement().use { it.execute("CREATE SCHEMA $schema") } }
        return "${baseUrl()}&currentSchema=$schema"
    }

    /**
     * A database of its own, for a test of the program: it connects from the PG* variables, so it cannot be handed a
     * schema.
     */
    fun createDatabase(): String {
        val name = "t_" + UUID.randomUUID().toString().replace("-", "")
        connect(baseUrl()).use { admin -> admin.createStatement().use { it.execute("CREATE DATABASE $name") } }
        return name
    }

    fun dropDatabase(name: String) {
        connect(baseUrl()).use { admin ->
            admin.createStatement().use { it.execute("DROP DATABASE $name WITH (FORCE)") }
        }
    }

    fun connect(url: String): Connection = DriverManager.getConnection(url)

    /** The first column of the first row of [sql]. */
    fun string(
        connection: Connection,
        sql: String,
    ): String =
        connection.createStatement().use { statement ->
            statement.executeQuery(sql).use { rows ->
                check(rows.next()) { "no row for: $sql" }
                rows.getString(1)
            }
        }
}
