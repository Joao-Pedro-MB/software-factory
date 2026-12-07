package app.application

import app.adapters.csv.splitFields

/** Splits a line with the adapter's splitter. */
fun peek(line: String): Int = splitFields(line).size
