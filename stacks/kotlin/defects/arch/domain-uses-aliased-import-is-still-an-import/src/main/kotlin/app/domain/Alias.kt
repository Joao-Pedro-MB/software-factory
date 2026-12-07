package app.domain

import java.sql.Timestamp as Stamp

/** Epoch milliseconds through the JDBC type. */
fun millis(t: Stamp): Long = t.time
