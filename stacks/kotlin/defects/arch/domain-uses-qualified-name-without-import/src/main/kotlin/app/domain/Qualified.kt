package app.domain

/** Epoch milliseconds through the JDBC type, without an import. */
fun millis(millis: Long): Long = java.sql.Timestamp(millis).time
