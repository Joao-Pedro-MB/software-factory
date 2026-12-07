package app.application

import app.domain.DayTotal
import app.domain.KindTotal

/** What an ingest did. */
data class IngestSummary(
    val received: Int,
    val inserted: Int,
    val rejections: List<Rejection>,
) {
    /** How many received events were already stored (or repeated in the batch). */
    val duplicates: Int get() = received - inserted
}

/** Stores the events a source offers that are new. Running it again with the same input changes nothing. */
class IngestEvents(
    private val source: EventSource,
    private val store: EventStore,
) {
    fun run(): IngestSummary {
        val batch = source.read()
        val inserted = store.addNew(batch.events)
        return IngestSummary(received = batch.events.size, inserted = inserted, rejections = batch.rejections)
    }
}

/** The totals per kind over everything stored. */
class ReportTotals(
    private val store: EventStore,
) {
    fun run(): List<KindTotal> = store.totalsByKind()
}

/** The totals per UTC day over everything stored. */
class ReportDays(
    private val store: EventStore,
) {
    fun run(): List<DayTotal> = store.totalsByDay()
}
