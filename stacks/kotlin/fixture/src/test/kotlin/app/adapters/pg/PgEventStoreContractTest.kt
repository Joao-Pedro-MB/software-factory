package app.adapters.pg

import app.application.EventStore
import app.application.EventStoreContract

/** The Postgres adapter against the port's contract: a schema per database name, a handle is a connection. */
class PgEventStoreContractTest : EventStoreContract() {
    private val urls = mutableMapOf<String, String>()

    override fun openStore(database: String): EventStore =
        PgEventStore.open(urls.getOrPut(database) { PgTestDatabase.freshSchemaUrl() })
}
