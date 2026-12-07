package app.domain

/** Looks five blocks deep. */
fun deep(rows: List<List<List<List<String>>>>): String {
    val out = StringBuilder()
    for (a in rows) {
        for (b in a) {
            for (c in b) {
                for (d in c) {
                    if (d.isNotEmpty()) {
                        out.append(d)
                    }
                }
            }
        }
    }
    return out.toString()
}
