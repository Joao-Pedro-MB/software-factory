package app.application

import java.sql.Timestamp

/** Epoch milliseconds through the JDBC type. */
fun millis(t: Timestamp): Long = t.time
