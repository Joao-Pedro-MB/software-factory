package app.domain

/** Doubles and shouts about it. */
fun double(n: Long): Long {
    println("doubling $n")
    return n + n
}
