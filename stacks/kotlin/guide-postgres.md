## With Postgres (this build has a real PostgreSQL 18 to test against)

The contract says `"services": ["postgres"]`, so the factory starts a Postgres for every stage, mutant and hidden scenario, and one for your own
session. Write a Postgres adapter for the store port next to the others (`app/adapters/pg/`: it imports `java.sql` and the port, nothing
else; JDBC only lives in adapters). Keep the in-memory fake and the SQLite adapter: they stay and are tested too.

### How the program and the tests reach it

There is no host, port or password to write. The factory sets these variables in every stage, in `gate.sh run` and in your own commands:

| variable | value |
|---|---|
| `JDBC_DATABASE_URL` | `jdbc:postgresql://localhost/app?user=app&sslmode=disable&socketFactory=org.newsclub.net.unix.AFUNIXSocketFactory$FactoryArg&socketFactoryArg=/run/factory-services/postgres/.s.PGSQL.5432` |
| `PGHOST`, `PGPORT`, `PGUSER`, `PGDATABASE` | `/run/factory-services/postgres`, `5432`, `app`, `app` |
| `PGCONNECT_TIMEOUT` | `5` (seconds; the JDBC driver does not read it, the program passes it on: see below) |
| `DATABASE_URL` | `postgresql://app@/app?host=/run/factory-services/postgres` |
| `FACTORY_SERVICES` | `postgres` |
| `FACTORY_PG_TIMEZONE` | `Asia/Kolkata` (`sh gradle/gate.sh` sets `TZ` to it, for every stage and for `run`, because the JDBC driver sends the JVM's zone; you set nothing) |

The only way in is a Unix socket: no TCP, no network. **The tests** connect with `DriverManager.getConnection(System.getenv("JDBC_DATABASE_URL"))` and the adapter takes the URL as a parameter. Never put the URL, a host
or a password in code.

**The program uses the database too, by one rule: when `PGHOST` is set the store is Postgres and the location on the command line (`DB` of `ingest DB CSV`, `report DB`) is ignored; when it is not set
the store is the SQLite file at that location.** The fixture does it in `app.adapters.EnvironmentStores` (an `EventStoreFactory` that is given the environment as a map, so a test can give any), and `Main.kt` stays wiring
(it may not pass 40 lines). A hidden scenario that starts the program finds its database in the PG* variables and may still pass a `DB` it does not need. **The program builds its URL from the PG\*
variables** (`pgUrl(env)` in `app.adapters.pg`: the socket `PGHOST/.s.PGSQL.PGPORT`, `sslmode`, `user`, and `PGCONNECT_TIMEOUT` as the driver's `loginTimeout` and `connectTimeout`), not from `JDBC_DATABASE_URL`, so that
`PGHOST` alone decides where it connects (`JDBC_DATABASE_URL` and `DATABASE_URL` are not read by the program).
`PgEventStore.open` connects and **migrates at every start** (one transaction: two starts do not migrate twice).

**A server that cannot be reached is an error of the port, then one line.** `PgEventStore.open` turns the driver's `SQLException` from `DriverManager.getConnection` into `StoreUnavailableException` (declared in
`app.application`, so the CLI imports no driver), with the reason on one line; `Cli` prints `error: cannot connect to the database: ...` on stderr, nothing on stdout, and returns 1: no stack trace. A server that accepts and
never answers is given up at `PGCONNECT_TIMEOUT` (`loginTimeout`: the driver's own default is to wait). Test both with `Cli(EnvironmentStores(env), out, err)` (see `ProgramTest`): a `PGHOST` directory that does not exist, and a
Unix socket (`ServerSocketChannel.open(StandardProtocolFamily.UNIX)`) that is bound and never accepted. **The one way to start the program with the database unreachable is `factory-db-unreachable` in front of the run command** (allowed in every session of this build, on the PATH of every stage and scenario): `factory-db-unreachable sh gradle/gate.sh run report DB`. It points `PGHOST`, `DATABASE_URL` and `JDBC_DATABASE_URL` at a directory that does not exist, and the answer is immediate. A hidden scenario and the review use it; so do you. Setting `PGHOST` alone is not it: a program that reads `JDBC_DATABASE_URL` or `DATABASE_URL` connects anyway. A test of your own that runs the program in the same process sets the same three variables, as `unreachable()` in `ProgramTest` does. You do not need `env` or `printenv` (a review is not allowed them): the table of variables above is what is set. Only the failure to connect is "unavailable": a query's own `SQLException` is not turned into this line.

A test of the program itself cannot hand it a schema: it creates a database of its own (`CREATE DATABASE`,
`DROP DATABASE ... WITH (FORCE)` in `finally`) and puts it in `PGDATABASE` of the map it passes.

Dependencies (literal versions, all already in the toolbox's cache, so `setup` downloads nothing). **Both junixsocket jars are needed**; the URL
names the socket factory class, so no code imports it. `runtimeOnly` is on the test classpath as well:

```kotlin
implementation("org.postgresql:postgresql:42.7.15")
runtimeOnly("com.kohlschutter.junixsocket:junixsocket-common:2.11.1")
runtimeOnly("com.kohlschutter.junixsocket:junixsocket-native-common:2.11.1")
```

### What state a test starts from

- Every stage, mutant and scenario starts with a **fresh, empty database `app`**, owned by the role `app`: no tables. The adapter creates its
  schema when it opens (migrations, below). Nothing a stage wrote is there for the next one. Your own session has **one server for the whole session**:
  what a command of yours leaves behind is still there for the next, so a test must never rely on what an earlier run left.
- The role `app` is no superuser but **may `CREATE DATABASE` and `CREATE SCHEMA`**. Isolate each test with a schema of its own (or a database of its own). JDBC has no placeholder for a name, so the name goes into the
  SQL text: that is safe here only because the test makes it itself (`t_` and a UUID without its dashes: letters, digits and an underscore), never from input; a value, anywhere, is bound with `?`, and a name that
  does not come from your own code is checked against `[a-z0-9_]+` first:

```kotlin
fun freshSchemaUrl(): String {
    val base = checkNotNull(System.getenv("JDBC_DATABASE_URL")) { "JDBC_DATABASE_URL is not set" }
    val schema = "t_" + UUID.randomUUID().toString().replace("-", "")
    DriverManager.getConnection(base).use { it.createStatement().use { s -> s.execute("CREATE SCHEMA $schema") } }
    return "$base&currentSchema=$schema"   // the adapter's tables are created in that schema, unqualified names
}
```

- **Never skip a test when the variable is missing: fail** (`checkNotNull` above). A skipped test is a red gate (`skipped=0` is required).
- **The server's time zone is `Asia/Kolkata` (+05:30, no DST) on purpose.** The JDBC driver sends the JVM's zone, and `gate.sh` sets `TZ` for it. So `ts::date`,
  `now()::date` and `LocalDate.now()` are not UTC days. Store instants as `timestamptz` and bind `OffsetDateTime.ofInstant(i, ZoneOffset.UTC)`;
  take a day as `(ts AT TIME ZONE 'UTC')::date`. A test shows it: an event at `2026-03-01T20:00:00Z` belongs to 2026-03-01 (in Kolkata it is the 2nd).
  **The adapter does not set the session's time zone** (no `TimeZone` property on the URL, no `SET TIME ZONE`): a store that forces UTC on every connection passes a "whatever the zone" test that cannot fail. The test sets the zone on its own connection.
- Ask the migration table itself what version the schema is at (`CREATE TABLE IF NOT EXISTS schema_migrations ...`, then `SELECT max(version)`), not `to_regclass('schema_migrations')`: a name lookup follows `search_path` and, in a schema a test made, can answer for a table of another schema.

### Limits a build can meet

The database is real and small. It has 512 MB of data area (a memory-backed file system: what a test writes counts as memory, and a full data area stops the server; about 300 MB of live data fit in it, and each `CREATE DATABASE` takes about 8 MB of it: what a test writes and drops again is gone, what it holds at once must fit), 1 GB of memory for the whole server (past it the server is killed), 2 CPUs and 200 processes. The role `app` may open at most 30 connections (`CONNECTION LIMIT 30`; the server has `max_connections = 40`), so size a pool below 30 and close connections you open. The database is empty before every stage, mutant and hidden scenario; a database you mark as a template (`IS_TEMPLATE`) is dropped with the rest, so a test harness that migrates once into a template must do it in each test run. A test that fills the data area, or one that exhausts the memory, is not the factory's failure: the stage is red, with the reason ("the database server stopped during this stage: its data area (512 MB) is full" or "... was killed at its memory limit (1 GB)"), and the next command gets a fresh server. Keep what a test writes small.

### One contract test for the port: the fake and every adapter

The in-memory fake, the SQLite adapter and the Postgres adapter all run **the same tests**. Write them once in an abstract class and extend it
three times; a fake that differs from the real store (ordering, duplicates, what a second connection sees) passes the use case tests and fails
production:

```kotlin
abstract class EventStoreContract {
    protected abstract fun openStore(database: String): EventStore   // the same name again = a second handle on the same data
    @Test fun `totals are ordered by kind whatever the order they were stored in`() { /* ... */ }
}
class MapStoreContractTest : EventStoreContract() { /* the fake */ }
class PgEventStoreContractTest : EventStoreContract() {
    private val urls = mutableMapOf<String, String>()
    override fun openStore(database: String) = PgEventStore.open(urls.getOrPut(database) { freshSchemaUrl() })
}
```

The contract has, with the numbers written out: the first of two events with one id in a batch wins, a stored event is never overwritten by a later one with the same id and other values, the order of every list,
the UTC days, an empty store, and the second handle below. A batch that fails half way leaves nothing behind: the fake's `addNew` takes a `List`, so it cannot fail half way; a test of the Postgres adapter (`PgBatchTest`)
sends an event whose id holds a NUL byte (Postgres text cannot hold one) after a good one and finds both gone.

Include a test that **a second handle sees what the first stored**: a transaction that is never committed (`autoCommit = false` without
`commit()`) shows its own rows to its own connection and nothing to any other. Write transactions as `autoCommit = false`, work, `commit()`,
`rollback()` in the `catch`, `autoCommit = true` in `finally`.

### Migrations: from empty, and from the previous version with rows

Keep the schema as numbered steps (`PgMigrations`: step N takes version N-1 to N, and a `schema_version` table says where a database is). Run
them when the adapter opens, in one transaction. Never edit a step that shipped: add one. Test **both ways** to the newest version:

1. an empty database migrated to the latest works;
2. a database brought to the **previous version**, given **rows** with plain SQL, and then migrated to the latest keeps them. A new `NOT NULL`
   column on a table with rows needs `DEFAULT <value>`, then an `UPDATE` that fills it in, then `DROP DEFAULT`: without it the migration fails
   with `column ... contains null values`, and only a database that has rows shows it.

### Concurrency: two writers behind a row lock, with no sleep and no race

Two threads that both read a value and then write it lose an update. Prove the adapter does not, deterministically:

1. connection C: `autoCommit = false`, `UPDATE counters SET n = n WHERE id = 1` (it now holds the row lock; the row must exist);
2. two threads each call the adapter's write on that row (each on its **own** connection);
3. poll until both wait: `SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND pid <> pg_backend_pid() AND wait_event_type = 'Lock'`
   returns 2 (a loop of `Thread.sleep(20)` with a deadline of 15 s and a `fail(...)` when it passes);
4. C `commit()`s, the threads finish, and the stored value is the sum of both writes.

Write the update as one statement that adds to the stored value (`SET n = n + ?`, or `INSERT ... ON CONFLICT (...) DO UPDATE SET n = t.n + ...`), or
`SELECT ... FOR UPDATE` first. `SELECT n` then `UPDATE ... SET n = <n + 1>` loses one of the two. SQLite cannot show this: it locks the whole file.

### Pitfalls

Close every connection with `use {}`; a leaked one keeps its locks. The fixture opens one connection per start and needs no pool (no pool library is in the toolbox's cache, and `setup` downloads nothing): a program
with writers in several threads opens one connection each and **bounds them well below the role's 30**, for instance with `Executors.newFixedThreadPool(10)`. `executeUpdate` returns the rows changed (use `ON CONFLICT DO NOTHING` and
count). Bind `?` parameters, never concatenate values. Do not create databases or roles outside what `app` may; do not print lines that start
with `FACTORY-`.
