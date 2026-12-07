package app.adapters

import app.adapters.pg.PgEventStore
import app.adapters.pg.PgTestDatabase
import app.adapters.pg.pgUrl
import app.adapters.sqlite.SqliteEventStore
import org.junit.jupiter.api.io.TempDir
import java.nio.file.Files
import java.nio.file.Path
import kotlin.test.Test
import kotlin.test.assertFalse
import kotlin.test.assertIs
import kotlin.test.assertTrue

class EnvironmentStoresTest {
    @Test
    fun `without PGHOST the store is the SQLite file at the location`(
        @TempDir dir: Path,
    ) {
        val file = dir.resolve("events.db")
        EnvironmentStores(emptyMap()).open(file.toString()).use { assertIs<SqliteEventStore>(it) }
        assertTrue(Files.exists(file))
        EnvironmentStores(mapOf("PGHOST" to "")).open(file.toString()).use { assertIs<SqliteEventStore>(it) }
    }

    @Test
    fun `with PGHOST the store is Postgres and the location is ignored`(
        @TempDir dir: Path,
    ) {
        val database = PgTestDatabase.createDatabase()
        try {
            val ignored = dir.resolve("ignored.db")
            EnvironmentStores(System.getenv() + ("PGDATABASE" to database)).open(ignored.toString()).use {
                assertIs<PgEventStore>(it)
            }
            assertFalse(Files.exists(ignored))
        } finally {
            PgTestDatabase.dropDatabase(database)
        }
    }

    @Test
    fun `the URL is built from the PG variables, and only from them`() {
        val env =
            mapOf(
                "PGHOST" to "/run/some dir",
                "PGPORT" to "6543",
                "PGUSER" to "app",
                "PGDATABASE" to "app",
                "PGCONNECT_TIMEOUT" to "5",
                "JDBC_DATABASE_URL" to "jdbc:postgresql://elsewhere/never",
            )
        val url = pgUrl(env)
        assertTrue(url.startsWith("jdbc:postgresql://localhost/app?"), url)
        assertTrue("socketFactoryArg=%2Frun%2Fsome+dir%2F.s.PGSQL.6543" in url, url)
        assertTrue("loginTimeout=5" in url && "connectTimeout=5" in url && "user=app" in url, url)
        assertFalse("elsewhere" in url, url)
        val defaults = pgUrl(mapOf("PGHOST" to "/x"))
        assertTrue("sslmode=disable" in defaults && "%2Fx%2F.s.PGSQL.5432" in defaults, defaults)
        assertFalse("Timeout" in defaults, defaults)
    }
}
