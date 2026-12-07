package app.application

/** The in-memory fake against the port's contract. */
class MapStoreContractTest : EventStoreContract() {
    private val databases = mutableMapOf<String, MapStore>()

    override fun openStore(database: String): EventStore = databases.getOrPut(database) { MapStore() }
}
