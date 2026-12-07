package app.domain

/** Parses a number, reporting what went wrong. */
fun parseOrZero(text: String): Long =
    try {
        text.toLong()
    } catch (e: Exception) {
        error("bad number: ${e.message}")
    }
