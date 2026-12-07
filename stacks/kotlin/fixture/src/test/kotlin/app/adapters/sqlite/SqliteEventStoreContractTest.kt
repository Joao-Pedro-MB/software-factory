package app.adapters.sqlite

import app.application.EventStore
import app.application.EventStoreContract
import org.junit.jupiter.api.io.TempDir
import java.nio.file.Path

/** The SQLite adapter against the port's contract: one database file per name, shared by every handle. */
class SqliteEventStoreContractTest : EventStoreContract() {
    @TempDir
    lateinit var dir: Path

    override fun openStore(database: String): EventStore = SqliteEventStore.open(dir.resolve("$database.db").toString())
}
