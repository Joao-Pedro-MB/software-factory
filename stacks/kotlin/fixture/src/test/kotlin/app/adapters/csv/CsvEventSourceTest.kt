package app.adapters.csv

import app.application.Rejection
import app.application.SourceBatch
import app.domain.Kind
import java.io.StringReader
import kotlin.test.Test
import kotlin.test.assertEquals

class CsvEventSourceTest {
    private val header = "event_id,user_id,kind,amount_cents,occurred_at"

    private fun read(vararg lines: String) = CsvEventSource(StringReader(lines.joinToString("\n"))).read()

    @Test
    fun `good rows become events in order`() {
        val batch = read(header, "e1,u1,purchase,1250,2026-01-02T03:04:05Z", "e2,u2,view,0,2026-01-02T05:04:05+02:00")
        assertEquals(listOf("e1", "e2"), batch.events.map { it.id.value })
        assertEquals(Kind.VIEW, batch.events[1].kind)
        assertEquals("2026-01-02T03:04:05Z", batch.events[1].occurredAt.toString())
        assertEquals(emptyList(), batch.rejections)
    }

    @Test
    fun `a bad row is rejected with its line and the others still come through`() {
        val batch =
            read(
                header,
                "e1,u1,purchase,1250,2026-01-02T03:04:05Z",
                "e2,u1,gift,5,2026-01-02T03:04:05Z",
                "",
                "e3,u1,purchase,many,2026-01-02T03:04:05Z",
                "e4,u1,purchase,5,yesterday",
                "e5,u1,purchase,5,2026-01-02T03:04:05Z",
            )
        assertEquals(listOf("e1", "e5"), batch.events.map { it.id.value })
        assertEquals(
            listOf(
                Rejection(3, "unknown kind 'gift'"),
                Rejection(5, "amount_cents is not a whole number"),
                Rejection(6, "occurred_at is not an RFC 3339 time with an offset"),
            ),
            batch.rejections,
        )
    }

    @Test
    fun `missing columns are reported once and nothing is read`() {
        val batch = read("event_id,user_id", "e1,u1")
        assertEquals(emptyList(), batch.events)
        assertEquals(listOf(Rejection(1, "missing columns: kind, amount_cents, occurred_at")), batch.rejections)
    }

    @Test
    fun `an empty input and a header only input hold no events`() {
        assertEquals(1, read("").rejections.size)
        assertEquals(SourceBatch(emptyList(), emptyList()), read(header))
    }

    @Test
    fun `columns may come in any order and quoted fields may hold commas and quotes`() {
        // the apostrophes stand for double quotes, so the test needs no escapes
        val row = "refund,'u ''x''','e,1',10,2026-01-02T03:04:05Z".replace('\'', '"')
        val batch = read("kind,user_id,event_id,amount_cents,occurred_at", row)
        val event = batch.events.single()
        assertEquals("e,1", event.id.value)
        assertEquals("u " + '"' + "x" + '"', event.userId.value)
    }

    @Test
    fun `splitFields keeps empty fields`() {
        assertEquals(listOf("a", "", "c", ""), splitFields("a,,c,"))
    }
}
