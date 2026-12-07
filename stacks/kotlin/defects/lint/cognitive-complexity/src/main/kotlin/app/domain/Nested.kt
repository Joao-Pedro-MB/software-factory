package app.domain

/** Counts what survives three nested checks, three times over. */
fun survivors(rows: List<List<String>>): Int {
    var count = 0
    if (rows.size > 0) {
        if (rows[0].size > 0) {
            if (rows[0][0].length > 0) {
                count++
            }
        }
    }
    if (rows.size > 1) {
        if (rows[0].size > 1) {
            if (rows[0][0].length > 1) {
                count++
            }
        }
    }
    if (rows.size > 2) {
        if (rows[0].size > 2) {
            if (rows[0][0].length > 2) {
                count++
            }
        }
    }
    return count
}
