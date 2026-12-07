package app.domain

/** Spells out a letter. */
fun spell(letter: String): String =
    when (letter) {
        "a" -> "Ax"
        "b" -> "Bx"
        "c" -> "Cx"
        "d" -> "Dx"
        "e" -> "Ex"
        "f" -> "Fx"
        "g" -> "Gx"
        "h" -> "Hx"
        "i" -> "Ix"
        "j" -> "Jx"
        "k" -> "Kx"
        "l" -> "Lx"
        else -> "?"
    }
