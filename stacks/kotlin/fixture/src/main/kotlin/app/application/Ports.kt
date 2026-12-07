package app.application

import app.domain.DayTotal
import app.domain.Event
import app.domain.KindTotal

/** A row of the input that could not become an event: its line number and why. */
data class Rejection(
    val line: Int,
    val reason: String,
)

/** Everything a source found: the valid events and the rejected rows. */
data class SourceBatch(
    val events: List<Event>,
    val rejections: List<Rejection>,
)

/** Where events come from (a file, a queue...). Declared here, where it is used; adapters implement it. */
fun interface EventSource {
    fun read(): SourceBatch
}

/** Durable storage of events keyed by event id. Declared here, where it is used; adapters implement it. */
interface EventStore : AutoCloseable {
    /** Stores the events whose id is not stored yet, atomically, and returns how many were new. */
    fun addNew(events: List<Event>): Int

    /** Count and amount per kind over everything stored, ordered by kind. */
    fun totalsByKind(): List<KindTotal>

    /** Count and amount per calendar day of the UTC calendar of `occurredAt`, ordered by day. */
    fun totalsByDay(): List<DayTotal>
}

/**
 * Opens the store at a location (a file path for the SQLite adapter, or `:memory:`; the Postgres adapter ignores it).
 */
fun interface EventStoreFactory {
    fun open(location: String): EventStore
}

/** The store cannot be reached (no server answers, no database file): the port's error, whatever the driver says. */
class StoreUnavailableException(
    message: String,
    cause: Throwable,
) : Exception(message, cause)
