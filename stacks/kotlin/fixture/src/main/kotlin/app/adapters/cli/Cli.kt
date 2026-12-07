package app.adapters.cli

import app.adapters.csv.CsvEventSource
import app.application.EventStoreFactory
import app.application.IngestEvents
import app.application.ReportTotals
import app.application.StoreUnavailableException
import java.io.IOException
import java.nio.file.Files
import java.nio.file.Path
import java.sql.SQLException

private const val EXIT_OK = 0
private const val EXIT_FAILED = 1
private const val EXIT_USAGE = 2
private const val INGEST_ARGS = 3
private const val REPORT_ARGS = 2

/**
 * `ingest DB CSV` stores new events and `report DB` prints the totals per kind (DB is the SQLite file, and is ignored
 * when the store is Postgres). Returns the process exit code: 1 with one line on stderr for an error, never a trace.
 */
class Cli(
    private val stores: EventStoreFactory,
    private val out: Appendable,
    private val err: Appendable,
) {
    fun run(args: List<String>): Int =
        when {
            args.firstOrNull() == "ingest" && args.size == INGEST_ARGS -> guarded { ingest(args[1], args[2]) }
            args.firstOrNull() == "report" && args.size == REPORT_ARGS -> guarded { report(args[1]) }
            else -> usage()
        }

    private fun ingest(
        database: String,
        csv: String,
    ): Int {
        stores.open(database).use { store ->
            val source = CsvEventSource(Files.newBufferedReader(Path.of(csv)))
            val summary = IngestEvents(source, store).run()
            summary.rejections.forEach { err.appendLine("line ${it.line}: ${it.reason}") }
            out.appendLine("received=${summary.received} inserted=${summary.inserted} duplicates=${summary.duplicates}")
            return if (summary.rejections.isEmpty()) EXIT_OK else EXIT_FAILED
        }
    }

    private fun report(database: String): Int {
        stores.open(database).use { store ->
            ReportTotals(store).run().forEach {
                out.appendLine("${it.kind.name.lowercase()} count=${it.count} total_cents=${it.totalCents}")
            }
        }
        return EXIT_OK
    }

    private fun usage(): Int {
        err.appendLine("usage: events ingest DB CSV | events report DB")
        return EXIT_USAGE
    }

    private fun guarded(action: () -> Int): Int =
        try {
            action()
        } catch (failure: StoreUnavailableException) {
            err.appendLine("error: ${failure.message}")
            EXIT_FAILED
        } catch (failure: IOException) {
            fail(failure)
        } catch (failure: SQLException) {
            fail(failure)
        }

    private fun fail(failure: Exception): Int {
        err.appendLine("error: $failure")
        return EXIT_FAILED
    }
}
