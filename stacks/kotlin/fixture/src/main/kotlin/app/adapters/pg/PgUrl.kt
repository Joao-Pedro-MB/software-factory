package app.adapters.pg

import java.net.URLEncoder
import java.nio.charset.StandardCharsets

private const val DEFAULT_PORT = "5432"
private const val SOCKET_FACTORY = "org.newsclub.net.unix.AFUNIXSocketFactory\$FactoryArg"

/**
 * The JDBC URL of the server the PG* variables name: the Unix socket `PGHOST/.s.PGSQL.PGPORT` (the only way in),
 * reached through junixsocket. `PGCONNECT_TIMEOUT` (seconds) bounds the connect and the login, which the driver
 * does not read itself. The program builds this itself, so that PGHOST alone decides where it connects: with PGHOST
 * pointing at nothing there is no server, whatever else the environment holds.
 */
fun pgUrl(env: Map<String, String>): String {
    val host = env.getValue("PGHOST")
    val timeout = env["PGCONNECT_TIMEOUT"]
    val parameters =
        listOfNotNull(
            "socketFactory" to SOCKET_FACTORY,
            "socketFactoryArg" to "$host/.s.PGSQL.${env["PGPORT"] ?: DEFAULT_PORT}",
            "sslmode" to (env["PGSSLMODE"] ?: "disable"),
            env["PGUSER"]?.let { "user" to it },
            timeout?.let { "loginTimeout" to it },
            timeout?.let { "connectTimeout" to it },
        )
    val query = parameters.joinToString("&") { (name, value) -> "$name=${encode(value)}" }
    return "jdbc:postgresql://localhost/${encode(env["PGDATABASE"].orEmpty())}?$query"
}

private fun encode(value: String): String = URLEncoder.encode(value, StandardCharsets.UTF_8)
