## With Postgres

This build has a real PostgreSQL 18 in its gates. Say so in `.factory/contract.json` by adding `"services": ["postgres"]` to the example above (the gate is red without it).
Every command below is the stack's own: nothing else is needed, and there is no `psql` and no Docker in your sandbox.

### Connecting

- Driver: `uv add "psycopg[binary]"` (psycopg 3; its wheel carries libpq). Setup has the network, the tests do not. Not `psycopg2`, not `asyncpg`.
- Connect with `psycopg.connect("")` and **nothing else**: no host, port, user or password in the code or in a test. The factory sets the variables, and libpq reads them:
  `PGHOST` (a socket directory), `PGPORT`, `PGUSER=app`, `PGDATABASE=app`, `PGSSLMODE=disable`, `PGCONNECT_TIMEOUT=5` (seconds), and `DATABASE_URL` (the same thing as one string).
- **The program uses the database too, by one rule: when `PGHOST` is set the store is Postgres and `--db` is ignored; when it is not set the store is the SQLite file `--db` names.** The fixture does it
  in the composition root (`app/__main__.py`, `open_store`), the only place that reads the environment; the CLI takes `--db` as an option, not a requirement. A hidden scenario that starts the program finds
  its database in `PGHOST` and may still pass a `--db` it does not need. `pg_store.open_store()` connects and **migrates at every start** (the advisory lock keeps two starts from racing).
- **A server that cannot be reached is an error of the port, then one line.** `pg_store.connect` catches `psycopg.OperationalError`, the driver's own error, and raises `StoreUnavailableError` (declared in
  `app/application/ports.py`, so the CLI never imports the driver); the CLI adapter turns it into `click.ClickException`: `Error: cannot connect to the database: ...` on stderr, nothing on stdout,
  status 1, no traceback. No `except Exception` (lint refuses a broad one) and no `# noqa` (a red gate): catch the one error, in the adapter. Only the failure to connect is "unavailable": a query's own error (a constraint, a type, a syntax error) is not `psycopg.OperationalError` at connect
  and is not turned into this line.
- **The one way to start the program with the database unreachable is `factory-db-unreachable` in front of the run command** (allowed in every session of this build, on the PATH
  of every stage and scenario): `factory-db-unreachable PYTHONPATH=src .venv/bin/python -m app report`. It points `PGHOST`, `DATABASE_URL` and `JDBC_DATABASE_URL` at a directory that does not exist,
  and the answer is immediate. A hidden scenario and the review use it; so do you. Setting `PGHOST` alone is not it: `DATABASE_URL` still names the real server, and a program that reads it
  connects. This fixture reads the `PG*` variables only (`psycopg.connect("")`: `PGHOST` decides, `DATABASE_URL` is not read). A test of your own that runs the program in the same process (`CliRunner`)
  sets the same variables, as `unreachable()` in `tests/test_program_postgres.py` does. You do not need `env` or `printenv` (a review is not allowed them): the table of variables above is what is set. A server that accepts and never answers is given up at `PGCONNECT_TIMEOUT` (libpq reads it from the environment; with it unset libpq waits as long as the server does, so do not
  write a timeout of your own). Test both through `CliRunner` (see `tests/test_program_postgres.py`): a directory that does not exist, and a unix socket in `tmp_path_factory` that listens and never accepts.
- Ask the migration table itself what version the schema is at (`CREATE TABLE IF NOT EXISTS schema_migrations ...`, then `SELECT max(version)`), not `to_regclass('schema_migrations')`: a name lookup follows
  `search_path` and, in a schema a test made, can answer for a table of another schema.
- psycopg does **not** autocommit by default, and what is not committed is invisible to every other connection and lost when the connection closes. Open with `psycopg.connect("", autocommit=True)` and wrap each write
  in `with conn.transaction():`, which commits (or rolls back on an exception).
- SQL is a literal string with `%s` placeholders. Never an f-string or `.format` (lint refuses it); a table or schema name goes through `psycopg.sql.Identifier`.
- `mypy --strict` wants the type parameter: `psycopg.Connection[TupleRow]` (`from psycopg.rows import TupleRow`).
- The fixture opens one connection per start and needs no pool. A program that serves several callers at once may use `psycopg_pool` (it is a package of its own: `uv add psycopg-pool`), and **the pool's size is
  yours to set below the role's limit of 30 connections** (see Limits): `ConnectionPool("", min_size=1, max_size=10, kwargs={"autocommit": True}, open=True)`, closed with `pool.close()` or a `with` block.

### The database you get

- Each gate stage, each mutant of the mutation check and each hidden scenario starts on a **fresh, empty database `app`** (the stage before leaves nothing). Your own session has one fresh server at its start, and your commands share it.
- The role `app` owns `app` and may `CREATE DATABASE` and `CREATE SCHEMA`. It is not a superuser: no extensions that need one, no `COPY ... PROGRAM`.
- The server's time zone is **Asia/Kolkata**, on purpose (UTC+5:30, no daylight saving). Code that is right only when the zone is UTC is wrong here. **The adapter does not set the session's time zone** (no `options="-c timezone=UTC"`, no `SET TIME ZONE`): a store that forces UTC on every
  connection passes a "whatever the session zone" test that cannot fail. Cut the day in UTC in the SQL, and let the test set the zone on its own connection.
- **Never skip a test when the variables are missing: fail.** Do not wrap `connect` in `try/except`, and do not use `pytest.skip`, `importorskip` or `skipif` (a skip is a red gate anyway). A missing variable is an error the run must show.

### Limits a build can meet

The database is real and small. It has 512 MB of data area (a memory-backed file system: what a test writes counts as memory, and a full data area stops the server; about 300 MB of live data fit in it, and each `CREATE DATABASE` takes about 8 MB of it: what a test writes and drops again is gone, what it holds at once must fit), 1 GB of memory for the whole server (past it the server is killed), 2 CPUs and 200 processes. The role `app` may open at most 30 connections (`CONNECTION LIMIT 30`; the server has `max_connections = 40`), so size a pool below 30 and close connections you open. The database is empty before every stage, mutant and hidden scenario; a database you mark as a template (`IS_TEMPLATE`) is dropped with the rest, so a test harness that migrates once into a template must do it in each test run. A test that fills the data area, or one that exhausts the memory, is not the factory's failure: the stage is red, with the reason ("the database server stopped during this stage: its data area (512 MB) is full" or "... was killed at its memory limit (1 GB)"), and the next command gets a fresh server. Keep what a test writes small.

### Tests: one schema per test

A stage runs all the tests in one database, so give each test a schema of its own and put the adapter's connection in it with `search_path`:

```python
@pytest.fixture
def schema() -> Iterator[str]:
    name = f"t_{uuid.uuid4().hex}"
    with psycopg.connect("", autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
        yield name
        admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))

def connect(schema: str) -> Connection:   # the adapter's own function, which the tests use too
    return psycopg.connect("", autocommit=True, options=f"-c search_path={schema}")
```

A test of the program itself (`CliRunner` over `app.__main__.open_store`) puts the same schema in `PGOPTIONS` (`env={"PGOPTIONS": f"-c search_path={schema}"}`), which libpq reads, and `connect` passes no `options` of its own then;
a test of the program with SQLite removes `PGHOST` (`env={"PGHOST": None}`), or it would use Postgres, the factory's variable being set.

A test may also `CREATE DATABASE` a database of its own, connect with `psycopg.connect("", dbname=name)` and `DROP DATABASE ... WITH (FORCE)` at the end; the next command starts clean anyway.
Close every connection (`with psycopg.connect(...)`): an unclosed one is a `ResourceWarning`, which is an error.

### One contract test for the port: the fake, SQLite and Postgres

Keep the in-memory fake and the SQLite adapter, and add the Postgres adapter. They implement the same port, so **one test module runs against all of them**; what a real store does that a caller can see
(what it counts, what it keeps, the order it answers in, what a second connection sees) is asserted once, for each. A fake that nothing holds to the real stores will disagree with them, and a use-case test that passes on the fake then proves nothing.

```python
@pytest.fixture(params=["memory", "sqlite", "postgres"])
def make_store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Callable[[], EventStore]]:
    with ExitStack() as stack:                       # every call gives a store over the same data
        if request.param == "memory":
            shared = MemoryStore()
            yield lambda: shared
        elif request.param == "sqlite":
            yield lambda: stack.enter_context(open_sqlite(tmp_path / "app.db"))
        else:
            name = request.getfixturevalue("schema")
            yield lambda: stack.enter_context(open_postgres(name))
```

Put the helper in `tests/<some directory>/conftest.py`: `tests/` is not a package, so a test cannot import another test module, but it can use the fixtures of a conftest above it.
The contract test must include, with the order and the numbers written out: the first of two events with one id in a batch wins, adding an id that is already stored with other values (the stored one stays), a batch whose source fails half way
(a generator that raises) leaves nothing behind, what is returned in which order, an empty store,
and **a write read through a second `make_store()`**: that is what finds a commit that was forgotten. The fake is held to all of it too: `add_new` of the fake reads the whole batch before it stores anything.

### Migrations

Keep the schema as numbered migrations (`MIGRATIONS = (V1, V2, ...)`), applied once each in order and recorded in a `schema_version` table, inside a transaction with `pg_advisory_xact_lock` so that two starts do not race.
A shipped migration is never edited: a change is a new version. Test both ways in:

```python
def test_from_empty(schema): ...                         # migrate(conn) gives the latest version and a working store

def test_from_the_previous_version_with_rows(schema):
    with connect(schema) as conn:
        migrate(conn, upto=1)                            # the previous version
        conn.execute("INSERT INTO events (...) VALUES (...)", row)   # rows written the way that version wrote them
        migrate(conn)                                    # the latest
        assert rows_are_still_there_and_the_new_column_is_filled(conn)
```

A `NOT NULL` column cannot be added to a table that has rows (`column ... contains null values`): add it nullable or with a default, backfill the rows that exist (`UPDATE ... SET col = ...`), then `ALTER COLUMN col SET NOT NULL`.
A test that migrates only from an empty database passes with that mistake in it.

### Two writers at once: a test with no race

A counter or a "check, then write" path is wrong when two writers run together, and a loop of threads that usually passes proves nothing. Make the overlap certain: a third connection holds the row both writers need,
you wait until the server says both are waiting, then release it. Use one statement that changes the value in the database (`UPDATE t SET n = n + 1`, or `INSERT ... ON CONFLICT DO UPDATE SET n = t.n + EXCLUDED.n`), never read `n` and write back `n + 1`.

```python
with connect(schema) as holder, connect(schema) as admin, ThreadPoolExecutor(max_workers=2) as pool:
    with holder.transaction():
        holder.execute("UPDATE counters SET n = n WHERE id = 1")          # C holds the row lock
        writers = [pool.submit(add_in_own_connection, schema, 1) for _ in range(2)]
        deadline = time.monotonic() + 10
        while admin.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                            "AND wait_event_type = 'Lock'").fetchone() != (2,):
            assert time.monotonic() < deadline, "the writers never both waited"
            time.sleep(0.02)
    for w in writers:                                                     # C committed when the block ended
        w.result(timeout=10)
    assert read_counter(schema) == 2                                      # a read-modify-write gives 1
```

Each writer opens its own connection. A short `sleep` inside the poll is fine; a `sleep` instead of the poll is a race, and so is running the test in a loop to "make it likely".

### Time: the day an event belongs to

A timestamp is stored as `timestamptz`; the calendar day of it in UTC is `(ts AT TIME ZONE 'UTC')::date`. `ts::date` is the day in the **session's** zone, which here is Asia/Kolkata: an event at 2026-03-01T20:00Z is on 2026-03-02 there.
Write a test with an event at 20:00Z (and one just before and one just after midnight UTC) and assert the UTC day. It must pass on the fake and on SQLite too: that is part of the contract.

### The gates

`format`, `lint`, `types` and `arch` do not use the database; `test` does, and so do the hidden scenarios. The adapter imports `psycopg`; `app.domain` and `app.application` never do (`arch` refuses it).
The mutation check changes `domain` and `application` only, so the contract test, the migration tests and the concurrency test are what hold the adapter.
