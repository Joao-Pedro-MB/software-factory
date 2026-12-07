package app.adapters.csv

import app.application.EventSource
import app.application.Rejection
import app.application.SourceBatch
import app.domain.Event
import app.domain.EventResult
import java.io.Reader
import java.time.Instant
import java.time.OffsetDateTime
import java.time.format.DateTimeParseException

private const val EVENT_ID = "event_id"
private const val USER_ID = "user_id"
private const val KIND = "kind"
private const val AMOUNT = "amount_cents"
private const val OCCURRED_AT = "occurred_at"
private val REQUIRED = listOf(EVENT_ID, USER_ID, KIND, AMOUNT, OCCURRED_AT)

/**
 * Reads events from CSV text: `event_id,user_id,kind,amount_cents,occurred_at` (RFC 3339 with an offset). A bad row is
 * rejected with its line number and does not stop the others. Quoted fields may hold commas and doubled quotes, but
 * not line breaks.
 */
class CsvEventSource(
    private val reader: Reader,
) : EventSource {
    override fun read(): SourceBatch {
        val lines = reader.use { it.readLines() }
        val header =
            lines
                .firstOrNull()
                ?.let(::splitFields)
                ?.map { it.trim() }
                .orEmpty()
        val missing = REQUIRED - header.toSet()
        return if (missing.isEmpty()) {
            readRows(lines, header)
        } else {
            SourceBatch(emptyList(), listOf(Rejection(1, "missing columns: ${missing.joinToString(", ")}")))
        }
    }

    private fun readRows(
        lines: List<String>,
        header: List<String>,
    ): SourceBatch {
        val events = mutableListOf<Event>()
        val rejections = mutableListOf<Rejection>()
        lines.forEachIndexed { index, line ->
            if (index > 0 && line.isNotBlank()) {
                val row = header.zip(splitFields(line)).toMap()
                when (val result = parseRow(row)) {
                    is RowResult.Parsed -> events += result.event
                    is RowResult.Bad -> rejections += Rejection(index + 1, result.reason)
                }
            }
        }
        return SourceBatch(events, rejections)
    }
}

private sealed interface RowResult {
    data class Parsed(
        val event: Event,
    ) : RowResult

    data class Bad(
        val reason: String,
    ) : RowResult
}

private fun parseRow(row: Map<String, String>): RowResult {
    val amount = row[AMOUNT]?.trim()?.toLongOrNull()
    val occurredAt = row[OCCURRED_AT]?.let(::parseInstant)
    return when {
        amount == null -> {
            RowResult.Bad("$AMOUNT is not a whole number")
        }

        occurredAt == null -> {
            RowResult.Bad("$OCCURRED_AT is not an RFC 3339 time with an offset")
        }

        else -> {
            val result =
                Event.of(
                    row[EVENT_ID].orEmpty(),
                    row[USER_ID].orEmpty(),
                    row[KIND].orEmpty(),
                    amount,
                    occurredAt,
                )
            when (result) {
                is EventResult.Valid -> RowResult.Parsed(result.event)
                is EventResult.Invalid -> RowResult.Bad(result.error.message)
            }
        }
    }
}

private fun parseInstant(text: String): Instant? =
    try {
        OffsetDateTime.parse(text.trim()).toInstant()
    } catch (ignored: DateTimeParseException) {
        null
    }

/** Splits one CSV line into fields; double quotes group a field and `""` inside them is one quote. */
internal fun splitFields(line: String): List<String> {
    val fields = mutableListOf<String>()
    val current = StringBuilder()
    var quoted = false
    var index = 0
    while (index < line.length) {
        val char = line[index]
        val escapedQuote = quoted && char == '"' && line.getOrNull(index + 1) == '"'
        when {
            escapedQuote -> {
                current.append('"')
                index++
            }

            char == '"' -> {
                quoted = !quoted
            }

            char == ',' && !quoted -> {
                fields += current.toString()
                current.clear()
            }

            else -> {
                current.append(char)
            }
        }
        index++
    }
    fields += current.toString()
    return fields
}
