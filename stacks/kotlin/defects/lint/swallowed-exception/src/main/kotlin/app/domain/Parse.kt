package app.domain

/** Reads a kind or gives up silently. */
fun kindOrNull(text: String): Kind? =
    try {
        Kind.valueOf(text)
    } catch (e: IllegalArgumentException) {
        null
    }
