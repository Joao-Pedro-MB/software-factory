package app.adapters.cli

import app.adapters.sqlite.SqliteEventStore
import app.application.EventStoreFactory
import org.junit.jupiter.api.io.TempDir
import java.nio.file.Files
import java.nio.file.Path
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class CliTest {
    private val out = StringBuilder()
    private val err = StringBuilder()
    private val cli = Cli(EventStoreFactory { SqliteEventStore.open(it) }, out, err)

    private fun csv(
        dir: Path,
        vararg rows: String,
    ): String {
        val file = dir.resolve("events.csv")
        Files.writeString(file, (listOf("event_id,user_id,kind,amount_cents,occurred_at") + rows).joinToString("\n"))
        return file.toString()
    }

    @Test
    fun `ingest twice then report shows each event once`(
        @TempDir dir: Path,
    ) {
        val db = dir.resolve("events.db").toString()
        val file = csv(dir, "e1,u1,purchase,1000,2026-01-02T03:04:05Z", "e2,u1,refund,250,2026-01-02T03:04:05Z")

        assertEquals(0, cli.run(listOf("ingest", db, file)))
        assertEquals(0, cli.run(listOf("ingest", db, file)))
        assertEquals(0, cli.run(listOf("report", db)))

        assertEquals(
            listOf(
                "received=2 inserted=2 duplicates=0",
                "received=2 inserted=0 duplicates=2",
                "purchase count=1 total_cents=1000",
                "refund count=1 total_cents=250",
            ),
            out.lines().filter { it.isNotEmpty() },
        )
        assertEquals("", err.toString())
    }

    @Test
    fun `rejected rows are reported on stderr and make the exit code non zero`(
        @TempDir dir: Path,
    ) {
        val db = dir.resolve("events.db").toString()
        val file = csv(dir, "e1,u1,purchase,1000,2026-01-02T03:04:05Z", "e2,u1,gift,1,2026-01-02T03:04:05Z")

        assertEquals(1, cli.run(listOf("ingest", db, file)))
        assertTrue("line 3: unknown kind 'gift'" in err.toString())
        assertTrue("received=1 inserted=1 duplicates=0" in out.toString())
    }

    @Test
    fun `a missing file is an error, not a crash`(
        @TempDir dir: Path,
    ) {
        assertEquals(1, cli.run(listOf("ingest", dir.resolve("e.db").toString(), dir.resolve("nope.csv").toString())))
        assertTrue(err.toString().startsWith("error: "))
    }

    @Test
    fun `anything else prints the usage`() {
        assertEquals(2, cli.run(emptyList()))
        assertEquals(2, cli.run(listOf("ingest", "only-one-argument")))
        assertTrue("usage:" in err.toString())
    }
}
