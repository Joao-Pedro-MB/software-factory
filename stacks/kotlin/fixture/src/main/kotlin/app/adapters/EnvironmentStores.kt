package app.adapters

import app.adapters.pg.PgEventStore
import app.adapters.pg.pgUrl
import app.adapters.sqlite.SqliteEventStore
import app.application.EventStore
import app.application.EventStoreFactory

/**
 * The store the program uses, by one rule: **Postgres when `PGHOST` is set, and then the location on the command
 * line is ignored; the SQLite file at the location when it is not.** The factory sets PGHOST (and the rest of the
 * PG* variables) when the build has a Postgres service. The environment is a parameter, so a test can give any.
 */
class EnvironmentStores(
    private val env: Map<String, String>,
) : EventStoreFactory {
    override fun open(location: String): EventStore =
        if (env["PGHOST"].isNullOrEmpty()) SqliteEventStore.open(location) else PgEventStore.open(pgUrl(env))
}
