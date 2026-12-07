package app.domain

/** What happened. Parsing is case-insensitive and ignores surrounding spaces. */
enum class Kind {
    PURCHASE,
    REFUND,
    VIEW,
    ;

    companion object {
        fun parse(text: String): Kind? = entries.firstOrNull { it.name.equals(text.trim(), ignoreCase = true) }
    }
}

/** Identifies an event: storing the same id twice stores it once. Never blank. */
@JvmInline
value class EventId private constructor(
    val value: String,
) {
    companion object {
        fun of(raw: String): EventId? = raw.trim().takeIf { it.isNotEmpty() }?.let(::EventId)
    }
}

/** Who it happened to. Never blank. */
@JvmInline
value class UserId private constructor(
    val value: String,
) {
    companion object {
        fun of(raw: String): UserId? = raw.trim().takeIf { it.isNotEmpty() }?.let(::UserId)
    }
}

/** An amount in cents between 0 and [MAX]. */
@JvmInline
value class Cents private constructor(
    val value: Long,
) {
    companion object {
        const val MAX: Long = 1_000_000_000_000L

        fun of(raw: Long): Cents? = if (raw in 0..MAX) Cents(raw) else null
    }
}
