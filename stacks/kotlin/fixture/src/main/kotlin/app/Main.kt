package app

import app.adapters.EnvironmentStores
import app.adapters.cli.Cli
import kotlin.system.exitProcess

/** The composition root: the only place that knows which adapter implements which port. */
fun main(args: Array<String>) {
    val cli = Cli(EnvironmentStores(System.getenv()), System.out, System.err)
    exitProcess(cli.run(args.toList()))
}
