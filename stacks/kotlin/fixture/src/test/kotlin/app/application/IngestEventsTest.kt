package app.application

import app.domain.DayTotal
import app.domain.Event
import app.domain.EventResult
import app.domain.Kind
import app.domain.KindTotal
import java.time.Instant
import java.time.LocalDate
import kotlin.test.Test
import kotlin.test.assertEquals

class IngestEventsTest {
    private fun event(
        id: String,
        kind: String = "purchase",
        amount: Long = 100,
    ): Event = (Event.of(id, "u1", kind, amount, Instant.EPOCH) as EventResult.Valid).event

    @Test
    fun `an ingest reports what it received, stored and rejected`() {
        val rejections = listOf(Rejection(4, "bad"))
        val source = EventSource { SourceBatch(listOf(event("a"), event("b"), event("a")), rejections) }
        val summary = IngestEvents(source, MapStore()).run()
        assertEquals(IngestSummary(received = 3, inserted = 2, rejections = rejections), summary)
        assertEquals(1, summary.duplicates)
    }

    @Test
    fun `running the same ingest again stores nothing and the report is unchanged`() {
        val store = MapStore()
        val source = EventSource { SourceBatch(listOf(event("a"), event("b", "refund", 5)), emptyList()) }
        val first = IngestEvents(source, store).run()
        val before = ReportTotals(store).run()
        val second = IngestEvents(source, store).run()
        assertEquals(2, first.inserted)
        assertEquals(0, second.inserted)
        assertEquals(2, second.duplicates)
        assertEquals(before, ReportTotals(store).run())
        assertEquals(listOf(KindTotal(Kind.PURCHASE, 1, 100), KindTotal(Kind.REFUND, 1, 5)), before)
    }

    @Test
    fun `the daily report is the store's totals per UTC day`() {
        val store = MapStore()
        val batch = EventSource { SourceBatch(listOf(event("a"), event("b", "refund", 5)), emptyList()) }
        IngestEvents(batch, store).run()
        assertEquals(listOf(DayTotal(LocalDate.of(1970, 1, 1), 2, 105)), ReportDays(store).run())
    }
}
