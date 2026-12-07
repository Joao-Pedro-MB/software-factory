package app.domain

import java.time.Instant
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertIs
import kotlin.test.assertNull

class EventTest {
    private val at = Instant.parse("2026-01-02T03:04:05Z")

    private fun build(
        id: String = "e1",
        user: String = "u1",
        kind: String = "purchase",
        amount: Long = 1250,
    ): EventResult = Event.of(id, user, kind, amount, at)

    @Test
    fun `a valid row becomes an event with trimmed ids and a parsed kind`() {
        val result = assertIs<EventResult.Valid>(build(id = " e1 ", user = " u1 ", kind = " Purchase "))
        assertEquals("e1", result.event.id.value)
        assertEquals("u1", result.event.userId.value)
        assertEquals(Kind.PURCHASE, result.event.kind)
        assertEquals(1250L, result.event.amount.value)
        assertEquals(at, result.event.occurredAt)
    }

    @Test
    fun `blank ids are rejected with the field name`() {
        assertEquals(EventError.Blank("event_id"), assertIs<EventResult.Invalid>(build(id = "  ")).error)
        assertEquals(EventError.Blank("user_id"), assertIs<EventResult.Invalid>(build(user = "")).error)
    }

    @Test
    fun `an unknown kind is rejected and says which`() {
        val error = assertIs<EventResult.Invalid>(build(kind = "gift")).error
        assertEquals(EventError.UnknownKind("gift"), error)
        assertEquals("unknown kind 'gift'", error.message)
    }

    @Test
    fun `the amount must be between zero and the maximum, both ends included`() {
        assertIs<EventResult.Valid>(build(amount = 0))
        assertIs<EventResult.Valid>(build(amount = Cents.MAX))
        assertEquals(EventError.AmountOutOfRange(-1), assertIs<EventResult.Invalid>(build(amount = -1)).error)
        assertEquals(
            EventError.AmountOutOfRange(Cents.MAX + 1),
            assertIs<EventResult.Invalid>(build(amount = Cents.MAX + 1)).error,
        )
    }

    @Test
    fun `a view carries no amount`() {
        assertIs<EventResult.Valid>(build(kind = "view", amount = 0))
        val error = assertIs<EventResult.Invalid>(build(kind = "view", amount = 5)).error
        assertEquals(EventError.ViewWithAmount, error)
        assertEquals("a view carries no amount", error.message)
    }

    @Test
    fun `every error explains itself`() {
        assertEquals("event_id must not be blank", EventError.Blank("event_id").message)
        assertEquals("amount 7 is not between 0 and ${Cents.MAX}", EventError.AmountOutOfRange(7).message)
    }

    @Test
    fun `value classes refuse bad input`() {
        assertNull(EventId.of(" "))
        assertNull(UserId.of(""))
        assertNull(Cents.of(-1))
        assertNull(Kind.parse("nope"))
        assertEquals(Kind.REFUND, Kind.parse(" REFUND"))
    }
}
