package app.domain

import java.time.Instant
import java.time.LocalDate

/** Why a row could not become an [Event]. */
sealed interface EventError {
    val message: String

    data class Blank(
        val field: String,
    ) : EventError {
        override val message: String = "$field must not be blank"
    }

    data class UnknownKind(
        val raw: String,
    ) : EventError {
        override val message: String = "unknown kind '$raw'"
    }

    data class AmountOutOfRange(
        val amount: Long,
    ) : EventError {
        override val message: String = "amount $amount is not between 0 and ${Cents.MAX}"
    }

    data object ViewWithAmount : EventError {
        override val message: String = "a view carries no amount"
    }
}

/** The outcome of building an [Event]: either a valid one or the reason it is not. */
sealed interface EventResult {
    data class Valid(
        val event: Event,
    ) : EventResult

    data class Invalid(
        val error: EventError,
    ) : EventResult
}

/**
 * One thing that happened. The constructor is private, so the only way to get one is [Event.of], which checks every
 * invariant: an Event is always valid.
 */
@ConsistentCopyVisibility
data class Event private constructor(
    val id: EventId,
    val userId: UserId,
    val kind: Kind,
    val amount: Cents,
    val occurredAt: Instant,
) {
    companion object {
        fun of(
            rawId: String,
            rawUser: String,
            rawKind: String,
            rawAmount: Long,
            occurredAt: Instant,
        ): EventResult {
            val id = EventId.of(rawId)
            val user = UserId.of(rawUser)
            val kind = Kind.parse(rawKind)
            val amount = Cents.of(rawAmount)
            return when {
                id == null -> EventResult.Invalid(EventError.Blank("event_id"))
                user == null -> EventResult.Invalid(EventError.Blank("user_id"))
                kind == null -> EventResult.Invalid(EventError.UnknownKind(rawKind))
                amount == null -> EventResult.Invalid(EventError.AmountOutOfRange(rawAmount))
                kind == Kind.VIEW && amount.value != 0L -> EventResult.Invalid(EventError.ViewWithAmount)
                else -> EventResult.Valid(Event(id, user, kind, amount, occurredAt))
            }
        }
    }
}

/** Count and total amount of all stored events of one kind. */
data class KindTotal(
    val kind: Kind,
    val count: Long,
    val totalCents: Long,
)

/** Count and total amount of the events that happened on one calendar day of the UTC calendar. */
data class DayTotal(
    val day: LocalDate,
    val count: Long,
    val totalCents: Long,
)
