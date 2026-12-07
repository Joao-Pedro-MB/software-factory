package app.domain

/** Joins six words. */
fun join(
    a: String,
    b: String,
    c: String,
    d: String,
    e: String,
    f: String,
): String = listOf(a, b, c, d, e, f).joinToString(" ")
