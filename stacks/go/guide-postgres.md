## With Postgres (this build has a real PostgreSQL)

Your production store is PostgreSQL, and the factory gives every judgement a real server, so test it for real. Put `"services": ["postgres"]` in
`.factory/contract.json` (the contract example above, plus that one key); without it the gate is red.

**What the environment gives you.** In every command you run and in every gate stage, mutant and hidden scenario, these variables are set. Do not set,
default or unset them, and write no host, port or password in code:

| variable | value |
|---|---|
| `PGHOST` | the directory of the server's Unix socket (a path, not a host name) |
| `PGPORT`, `PGUSER`, `PGDATABASE`, `PGSSLMODE` | `5432`, `app`, `app`, `disable` |
| `PGCONNECT_TIMEOUT` | `5` (seconds a connect may take before pgx gives up; unset, it waits as long as it is answered) |
| `DATABASE_URL` | `postgresql://app@/app?host=<that directory>` |

- **Driver:** `github.com/jackc/pgx/v5`, with `database/sql` through `github.com/jackc/pgx/v5/stdlib`. Add it as any dependency (`go get`, commit `go.mod` and `go.sum`):
  the setup step vendors it with the network, the stages run from `vendor/` without one. It is imported **only** in `internal/adapters/<x>/`
  (`arch` refuses it in `internal/domain` and `internal/app`); the port stays declared in `internal/app`.
- **Connect from the environment:** `cfg, err := pgx.ParseConfig("")` (an empty string reads the `PG*` variables; `os.Getenv("DATABASE_URL")` is the same thing as one string), then `stdlib.OpenDB(*cfg)`
  for a `*sql.DB`, and `db.SetMaxOpenConns(10)`: **the pool's size is yours to set below the role's limit of 30 connections** (see Limits). The adapter's `Open` takes the `*pgx.ConnConfig`; only `cmd/` and the tests read the environment.
- **The program uses the database too, by one rule: when `PGHOST` is set the store is Postgres and `-db` is ignored; when it is not set the store is the SQLite file `-db` names.** The fixture does it in the
  composition root (`cmd/events/main.go`, `openStore`); the CLI takes `-db` as a flag that may be left out, and a hidden scenario that starts the program finds its database in `PGHOST`
  and may still pass a `-db` it does not need. `pgstore.Open` connects, pings and **migrates at every start** (the advisory lock keeps two starts from racing).
- **A server that cannot be reached is an error of the port, then one line.** `pgstore.Open` turns what pgx says into `app.ErrStoreUnavailable` (`app.Unavailable(err)` makes it one line, the port is in `internal/app`,
  so the CLI never imports the driver); the CLI prints `error: cannot connect to the database: ...` on stderr, nothing on stdout, and returns status 1: no `panic`, no trace. Only the failure to connect is "unavailable": the error of a query is its own and is not wrapped in this one. A server that accepts and never answers is given up at `PGCONNECT_TIMEOUT` (pgx reads it from the environment; write no timeout of your own).
  Test both through `run` in `cmd/events/main_test.go`: a directory that does not exist, and a unix socket (`net.ListenConfig`) that listens and never accepts.
- **The one way to start the program with the database unreachable is `factory-db-unreachable` in front of the run command** (allowed in every session of this build, on the PATH of every stage and
  scenario): `factory-db-unreachable factory-go-run events report`. It points `PGHOST`, `DATABASE_URL` and `JDBC_DATABASE_URL` at a directory that does not exist, and the answer is immediate. A hidden scenario and the
  review use it; so do you. Setting `PGHOST` alone is not it: `DATABASE_URL` still names the real server, and a program that reads it connects. This fixture reads the `PG*` variables only
  (`pgx.ParseConfig("")`: `PGHOST` decides, `DATABASE_URL` is not read). A test of your own that calls `run` in the same process sets the same variables, as `unreachable` in `cmd/events/main_test.go` does.
  You do not need `env` or `printenv` (a review is not allowed them): the table of variables above is what is set.
- **Every command starts from an empty database `app`**: each stage, each mutant, each hidden scenario. Nothing one of them wrote is there for the next, so a
  test migrates from empty and creates its own data. Your own session has one fresh server for its whole length, and your commands share it.
- **The role `app` is not a superuser but may `CREATE DATABASE` and `CREATE SCHEMA`.** `go test` runs packages side by side, all in the one database `app`:
  give every test its own schema (or database) and drop it at the end.
  A test of the program itself cannot hand it a schema: it creates a database of its own (`CREATE DATABASE`, `DROP DATABASE ... WITH (FORCE)` in `t.Cleanup`) and `t.Setenv("PGDATABASE", name)`;
  a test of the program with SQLite does `t.Setenv("PGHOST", "")`, or it would use Postgres, the factory's variable being set.
- **The server's time zone is Asia/Kolkata, on purpose.** A day, a month or an hour boundary cut in the session's zone is wrong. Store `timestamptz`, pass UTC
  `time.Time` values, cut in UTC (`(ts AT TIME ZONE 'UTC')::date`, never `ts::date`), and test it: set `cfg.RuntimeParams["TimeZone"]` to a zone ahead of UTC and
  one behind it and expect the same buckets. **The adapter does not set the session's time zone** (no `RuntimeParams["TimeZone"]` of its own, no `SET TIME ZONE`): a store that forces UTC on every connection passes a "whatever the session zone" test that cannot fail.
  Only the test sets the zone, on its own `ConnConfig`.
- Ask the migration table itself what version the schema is at (`CREATE TABLE IF NOT EXISTS schema_migrations ...`, then `SELECT max(version)`), not `to_regclass('schema_migrations')`: a name lookup follows
  `search_path` and, in a schema a test made, can answer for a table of another schema.
- **Never skip a test because the variables are missing: fail.** Let the connection error fail the test (`t.Fatalf`). `t.Skip` is refused by the gate anyway.

### Limits a build can meet

The database is real and small. It has 512 MB of data area (a memory-backed file system: what a test writes counts as memory, and a full data area stops the server; about 300 MB of live data fit in it, and each `CREATE DATABASE` takes about 8 MB of it: what a test writes and drops again is gone, what it holds at once must fit), 1 GB of memory for the whole server (past it the server is killed), 2 CPUs and 200 processes. The role `app` may open at most 30 connections (`CONNECTION LIMIT 30`; the server has `max_connections = 40`), so size a pool below 30 and close connections you open. The database is empty before every stage, mutant and hidden scenario; a database you mark as a template (`IS_TEMPLATE`) is dropped with the rest, so a test harness that migrates once into a template must do it in each test run. A test that fills the data area, or one that exhausts the memory, is not the factory's failure: the stage is red, with the reason ("the database server stopped during this stage: its data area (512 MB) is full" or "... was killed at its memory limit (1 GB)"), and the next command gets a fresh server. Keep what a test writes small.

### A test's own schema

```go
func isolated(t *testing.T) *pgx.ConnConfig {
	t.Helper()
	ctx := context.Background()
	cfg, err := pgx.ParseConfig("") // the PG* variables
	if err != nil {
		t.Fatal(err)
	}
	admin, err := pgx.ConnectConfig(ctx, cfg)
	if err != nil {
		t.Fatalf("connect to PostgreSQL: %v", err) // never t.Skip
	}
	schema := fmt.Sprintf("t%d", time.Now().UnixNano())
	quoted := pgx.Identifier{schema}.Sanitize()
	if _, err := admin.Exec(ctx, "CREATE SCHEMA "+quoted); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if _, err := admin.Exec(ctx, "DROP SCHEMA "+quoted+" CASCADE"); err != nil {
			t.Error(err)
		}
		if err := admin.Close(ctx); err != nil {
			t.Error(err)
		}
	})
	own := cfg.Copy()
	own.RuntimeParams["search_path"] = schema // tables made without a schema name land in it
	own.RuntimeParams["application_name"] = schema
	return own
}
```

### One contract test for the port: the fake and every adapter

The in-memory fake of a port is a second opinion about what a store does, and a fake that passes only its own tests drifts: the review's last major finding in
every build we have seen was that the fake and the real store disagree (the order of a list, what a failed write leaves behind, a missing database).
So write the checks **once**, as a function every implementation calls, and keep the fake and the SQLite adapter beside the Postgres one:

```go
// internal/adapters/storecontract/storecontract.go: a package of its own, imported by the _test.go files (its directory's name ends in `contract`, which makes it test code for the factory: see the layout in the guide)
type Open func(t *testing.T) (writer, reader app.EventStore) // two handles on one empty store

func Run(t *testing.T, open Open) {
	for _, c := range checks() { // checks() returns []struct{ name string; run func(*testing.T, app.EventStore, app.EventStore) }
		t.Run(c.name, func(t *testing.T) { w, r := open(t); c.run(t, w, r) })
	}
}
// memstore_test.go, sqlite/contract_test.go, pgstore_test.go: func TestPgstoreHonoursTheStoreContract(t *testing.T) { storecontract.Run(t, ...) }
```

Cover: new against already stored (and a duplicate inside one batch: the first wins), an event that is stored is never overwritten by a later one with the same id and other values,
**the order of every list** (insert in the opposite order), the days of the UTC calendar (an event at 20:00Z and one just before and one just after midnight), an empty store,
a cancelled context (an error, and nothing stored), and **read everything through the second handle**, never the one that wrote: a write that was never committed
is visible to its own connection and to nobody else. A batch that fails half way leaves nothing behind: the contract's cancelled context is the case every store has; a test of the Postgres
adapter sends an event whose id holds a NUL byte (Postgres text cannot hold one) after a good one and finds both gone. The fake is held to all of it too.

### Migrations: from empty, and from the previous version with rows

Number the steps, and run all the pending ones in one transaction (`pg_advisory_xact_lock` keeps two starting processes from migrating twice). Write two tests:

1. **From empty to the latest**, then migrate again: nothing changes.
2. **From the previous version, with rows, to the latest**: migrate to version N-1 (`MigrateTo(ctx, db, N-1)`), insert rows with plain SQL, open the store (which
   migrates), and check the rows are all there and the new column holds what the backfill says. An empty table accepts any column, so a migration tested only from
   empty hides the failure that production has: `ALTER TABLE events ADD COLUMN day date NOT NULL` fails on a table with rows. Add the column nullable, backfill it
   (`UPDATE events SET day = (occurred_at AT TIME ZONE 'UTC')::date`), then `SET NOT NULL`; or give it a `DEFAULT`.

### Concurrency: deterministic, never a loop of goroutines hoping to collide

Two writers that update the same row must both be counted. Make them collide by construction: a third connection holds the row's lock, both writers block on it,
and only when `pg_stat_activity` shows both waiting does the third commit.

```go
holder, err := pgx.ConnectConfig(ctx, other) // another connection (its own application_name)
if err != nil {
	t.Fatal(err)
}
tx, err := holder.Begin(ctx)
if err != nil {
	t.Fatal(err)
}
t.Cleanup(func() { _ = tx.Rollback(ctx); _ = holder.Close(ctx) }) // let the writers go whatever happens
// the row must exist already (insert one first); this takes its lock and keeps it
if _, err := tx.Exec(ctx, "UPDATE kind_totals SET n = n WHERE kind = 'purchase'"); err != nil {
	t.Fatal(err)
}

errs := make(chan error, 2) // t.Fatal is not allowed in a goroutine: send the error
for _, batch := range twoBatches {
	go func() { _, err := store.AddNew(ctx, batch); errs <- err }()
}
waitForWaiters(ctx, t, cfg, 2) // polls, until 10 s: SELECT count(*) FROM pg_stat_activity
//                                  WHERE application_name = $1 AND wait_event_type = 'Lock'
if err := tx.Commit(ctx); err != nil {
	t.Fatal(err)
}
// collect both errors from errs (select with a timeout), then assert the total is the seed plus 2
```

Put the pieces in helpers (`holdRow`, `waitForWaiters`, `finished`): lint applies to test functions too (cyclomatic complexity over 10 is red; the whole recipe in one
function is 16). Errors are checked in tests as everywhere else.

What it catches: a writer that reads the total, adds in Go and writes the sum back loses one update. Let the database add under the row lock:
`INSERT ... ON CONFLICT (kind) DO UPDATE SET n = kind_totals.n + EXCLUDED.n`, or `UPDATE ... SET n = n + $1`. Take several rows always in the same order.
SQLite cannot show this (it serialises the writers), which is why the test is for Postgres.

### Smaller things the review will check

- `tx.Commit()` is called and its error returned; `defer tx.Rollback()` covers the early returns. A store method that answers "3 stored" and committed nothing passes every test
  that reads through the same connection.
- Values go in as `$1` parameters. Table and schema names in tests go through `pgx.Identifier{name}.Sanitize()`, never a bare `Sprintf`.
- Close what you open (`t.Cleanup`, `defer store.Close()`), or the schema cannot be dropped.
- The mutation check changes `internal/domain` and `internal/app` only: the adapter is judged by its tests, so make them assert values, not only "no error".
