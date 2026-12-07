package app

import app.adapters.EnvironmentStores
import app.adapters.cli.Cli
import app.adapters.pg.PgTestDatabase
import org.junit.jupiter.api.io.TempDir
import java.net.StandardProtocolFamily
import java.net.UnixDomainSocketAddress
import java.nio.channels.ServerSocketChannel
import java.nio.file.Files
import java.nio.file.Path
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds
import kotlin.time.measureTime

private val GIVE_UP_AFTER = 6.seconds
private val NOT_BEFORE = 1500.milliseconds

/**
 * The program as a build with the Postgres service runs it: Main wires `Cli(EnvironmentStores(System.getenv()), ...)`,
 * and these tests wire the same with the environment they choose. A server that cannot be reached is one line on stderr
 * and status 1, within PGCONNECT_TIMEOUT.
 */
class ProgramTest {
    private val out = StringBuilder()
    private val err = StringBuilder()

    private fun run(
        env: Map<String, String>,
        vararg args: String,
    ): Int = Cli(EnvironmentStores(env), out, err).run(args.toList())

    /** What `factory-db-unreachable` sets for a program on a command line: every variable that names the server. */
    private fun unreachable(directory: Path): Map<String, String> =
        mapOf(
            "PGHOST" to "$directory",
            "DATABASE_URL" to "postgresql://app@/app?host=$directory",
            "JDBC_DATABASE_URL" to "jdbc:postgresql://localhost/app?socketFactoryArg=$directory/.s.PGSQL.5432",
        )

    private fun csv(dir: Path): String {
        val file = dir.resolve("events.csv")
        Files.writeString(
            file,
            """
            event_id,user_id,kind,amount_cents,occurred_at
            e1,u1,purchase,1250,2026-01-02T03:04:05Z
            e2,u1,refund,250,2026-01-02T04:04:05Z
            e2,u1,refund,250,2026-01-02T04:04:05Z
            """.trimIndent(),
        )
        return file.toString()
    }

    private fun assertRefusedInOneLine() {
        assertEquals("", out.toString())
        assertTrue(err.toString().startsWith("error: cannot connect to the database"), err.toString())
        assertEquals(
            1,
            err
                .toString()
                .trimEnd()
                .lines()
                .size,
            err.toString(),
        )
    }

    @Test
    fun `with Postgres the program stores and reports there`(
        @TempDir dir: Path,
    ) {
        val database = PgTestDatabase.createDatabase()
        try {
            val env = System.getenv() + ("PGDATABASE" to database)
            val ignored = dir.resolve("ignored.db").toString()

            assertEquals(0, run(env, "ingest", ignored, csv(dir)))
            assertEquals(0, run(env, "report", ignored))

            assertEquals(
                listOf(
                    "received=3 inserted=2 duplicates=1",
                    "purchase count=1 total_cents=1250",
                    "refund count=1 total_cents=250",
                ),
                out.lines().filter { it.isNotEmpty() },
            )
            assertFalse(Files.exists(Path.of(ignored)), "the location was used: the program did not use Postgres")
        } finally {
            PgTestDatabase.dropDatabase(database)
        }
    }

    @Test
    fun `an unreachable server is one line and status 1`(
        @TempDir dir: Path,
    ) {
        val env = System.getenv() + unreachable(dir.resolve("no-such-directory"))

        assertEquals(1, run(env, "ingest", "ignored.db", csv(dir)))
        assertRefusedInOneLine()
        out.clear()
        err.clear()
        assertEquals(1, run(env, "report", "ignored.db"))
        assertRefusedInOneLine()
    }

    @Test
    fun `a server that never answers is given up at the connect timeout`(
        @TempDir dir: Path,
    ) {
        ServerSocketChannel.open(StandardProtocolFamily.UNIX).use { silent ->
            // bound and never accepted: the connect waits for an answer that does not come
            silent.bind(UnixDomainSocketAddress.of(dir.resolve(".s.PGSQL.5432")))
            val silentServer = mapOf("PGHOST" to "$dir", "PGPORT" to "5432", "PGCONNECT_TIMEOUT" to "2")
            val env = System.getenv() + silentServer

            var status = 0
            val took = measureTime { status = run(env, "report", "ignored.db") }

            assertEquals(1, status)
            assertRefusedInOneLine()
            assertTrue(took in NOT_BEFORE..GIVE_UP_AFTER, "gave up after $took with PGCONNECT_TIMEOUT=2")
        }
    }
}
