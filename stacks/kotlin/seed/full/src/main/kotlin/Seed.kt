package app

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

@Serializable
data class Seed(val name: String)

fun render(seed: Seed): String = Json.encodeToString(Seed.serializer(), seed)

fun main() {
    println(render(Seed("seed")))
}
