package app.application

import app.domain.DayTotal
import app.domain.Event
import app.domain.KindTotal
import java.time.ZoneOffset

/**
 * A store held in a map: enough to test the use cases alone, and the fake of the port. EventStoreContract holds it to
 * the same tests as the SQLite and Postgres adapters, so what the use case tests rely on is what the real stores do.
 */
class MapStore : EventStore {
    private val byId = linkedMapOf<String, Event>()

    override fun addNew(events: List<Event>): Int = events.count { byId.putIfAbsent(it.id.value, it) == null }

    override fun totalsByKind(): List<KindTotal> =
        byId.values
            .groupBy { it.kind }
            .map { (kind, rows) ->
                KindTotal(kind, rows.size.toLong(), rows.sumOf { it.amount.value })
            }.sortedBy { it.kind }

    override fun totalsByDay(): List<DayTotal> =
        byId.values
            .groupBy { it.occurredAt.atOffset(ZoneOffset.UTC).toLocalDate() }
            .map { (day, rows) -> DayTotal(day, rows.size.toLong(), rows.sumOf { it.amount.value }) }
            .sortedBy { it.day }

    override fun close() = Unit
}
