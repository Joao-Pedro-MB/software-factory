# Services

The real engines the gates can start for a build.

A service is a real engine for the gates (v1: Postgres) that the **orchestrator** starts and stops, in a container, and that no sandbox and no session can reach
except through one Unix socket. It exists so that a build whose production store is Postgres is judged against Postgres and not against SQLite or a fake. This is
slices A1 and A2 of `docs/superpowers/plans/2026-12-06-services-frozen-tests-bench.md` (the design, with an "As built" section for each slice).

**What exists now.** The container lifecycle (`factory/services.py`, the three scripts of `services/postgres/`, the `[services.postgres]` table, `Policy.binds` in
`factory/sandbox.py`, the commands below) and its wiring into a run: the choice of a service, the contract key `services`, the stack key `services`, a container for every
context that judges or runs the build, the reset before every command, the health check, the events, the leftovers' collection and the prompt text of a build that has one.
A synthetic stack in the tests proves it end to end against a real container. **The content of the stacks** is slices A3 to A5: all three stacks list `services`: `python` (A3), `kotlin` (A5, below) and `go` (A4, "The go stack with Postgres" below); a stack that does not list `services` has no service in any run.
A build with no stack, and a stack build without services, make no `docker` call and have the argv, the environment and the prompts they always had; tests hold it.

    bin/factory services pull postgres    # docker pull of the image pinned in config.toml (the only command that pulls), checks RepoDigests, then runs check
    bin/factory services check postgres   # PASS and FAIL lines, and over 5 runs the median and the maximum of start, reset and removal
    bin/factory services list             # the configured services, whether each image is on this machine, the labelled containers and whether gc would remove them
    bin/factory services gc [--all [--yes]]  # remove the containers whose owner is gone; --all also those of live runs, after asking

**How a build asks for a service.** Three things must agree, and each is checked where it matters.
- The operator configured it: a `[services.postgres]` table in `config.toml` (an absent table is the feature off, and then nothing below applies: no `$service_choice` in the
  decide prompt, no gc, no `docker` call). The image is pinned by digest and pulled by `bin/factory services pull postgres`; **a run never pulls**. The image is looked for
  when the run is started with `--service`, when `decide` records the choice, and at every resume (`services.state_problem`); a missing one stops the run with that command.
- The stack offers it: `services = ["postgres"]` in its `stack.toml` (see "What a stack must provide").
- The build chose it. `factory new "<idea>" --stack <name> --service postgres` fixes it at the start (one service per build in this version; a service without a stack
  is refused). Otherwise, when `[services]` is configured and a stack the run may have offers one, the `decide` prompt says so and asks for one more line in `docs/decisions.md`
  next to `Stack: <name>`: `Services: postgres` (or none). The orchestrator reads that line (`nodes.decided_services`: the first one, an exact name, the file read without following
  a link); one it cannot have (an unknown name, two names, a stack that does not offer it, or one that this machine cannot run now: no `docker`, a daemon that does not answer, an image that is not here, the sandbox off) is an error the session is told and must fix. **`decide` is offered only what can run here** (`nodes.offers`, before the session): a service only when the sandbox is on, `docker` is installed and answers on a local socket and the pinned image is here; a stack only when it loads and its tools and toolbox are here. What is left out is said once, in one line with the command that would make it available, in the run's log and as a `left_out` event, and is not in the prompt (with no service to offer the prompt is what it was without the configuration; with no stack the build has none, as when `stacks = []`; with `require_stack` and no stack that can run, the run stops at `decide` before a session, `resume --retry` after the cause is fixed).
  The choice is pinned in the state: `state["services"]`, `state["service_images"]` (the image of `config.toml` at that moment) and `state["service_specs"]` (its memory, CPUs, data size
  and time zone), and a resume that finds another digest or other limits in `config.toml` stops and says what the run began with and how to put it back (the gates of one run are never
  judged by two servers, nor by one engine with two sets of limits). A service is refused when `[sandbox] mode` is not `"bwrap"` (`factory new`, `decide`, a resume and the bench grading
  say so): with the sandbox off a build's commands run with your own rights, the Docker socket among them, and a database could not be told from the host's.
- The contract says so: `.factory/contract.json` has `"services": ["postgres"]` exactly when the build has the service. A contract that lacks it in a build that has one, names
  one the build does not have, names one the stack does not offer, or has `services` in a build with no stack, is red at the contract stage with a message that says what to write
  (`gate.contract_services_problem`). The key is read only where `[quality] stacks` allows a stack.

**What each context gets.** One container per context, started when the context starts and removed when it ends, whatever happens in between:

| context | what it is | the database | `service_start`/`service_stop` purpose |
|---|---|---|---|
| a gate | one `nodes.gate`: every stage, the baseline of the mutation check and every change | reset before each stage, before the baseline run, before each change | `gate` |
| the red check | the test-first check of an `implement` attempt | reset before each command of its gate | `red_check` |
| hidden scenarios | one `nodes.run_scenarios` (the review, the ship step, the failing-scenario hint, the stack check's run-status check) | reset before the run preparation and before **each scenario** | `scenarios` |
| a session | the sessions of `scaffold`, `implement`, `review` and `ship` | one fresh database for the whole session: its own commands share it | `session` |

Every command of those contexts runs with the socket directory bound read-only at `/run/factory-services/postgres` and these variables (set by the orchestrator, never by a stack):
`PGHOST` (that directory), `PGPORT=5432`, `PGUSER=app`, `PGDATABASE=app`, `PGSSLMODE=disable`, `PGCONNECT_TIMEOUT=5`, `DATABASE_URL` (`postgresql://app@/app?host=<dir>`),
`JDBC_DATABASE_URL` (pgjdbc with junixsocket), `FACTORY_SERVICES=postgres` and `FACTORY_PG_TIMEZONE` (the zone the server was started with, `[services.postgres] timezone`; a stack's driver wrapper may need it: the Kotlin stack's `gate.sh` sets `TZ` from it). (Only the tests of the wiring run a service without the sandbox, through an argument the functions take for it; no configuration key does.) The setup stage and the
orchestrator's git are not given the bind or the variables (the setup has the network and must never see a database), and no stack's `[env]` may set `PG*`, `DATABASE_URL`,
`JDBC_DATABASE_URL`, `FACTORY_SERVICES`, `FACTORY_PG_TIMEZONE` or `DOCKER_*` (the stack is refused at load). The operator's own `PG*` variables (`PGTZ`, `PGOPTIONS`, `PGSERVICE`, `PGPASSFILE`, ...), `DATABASE_URL` and
`JDBC_DATABASE_URL` reach no command and no session of a run that has a service: with a sandbox the environment is rebuilt from the policy (`sandbox.env`), and the paths without one
(a stage, a scenario, a session) drop them too (`sandbox.service_free`); a build without a service has the environment it always had. A command can override a variable for its own run, nothing downstream sets them again; but **the one way the guides teach to start the program with the database unreachable is
`factory-db-unreachable {run command} ...`**, a shell program of each stack's toolbox (`bin/factory-db-unreachable`, the same file in the three stacks, allowed to the implement, review and ship sessions through
the stack's `bash_allow`, named in the briefs, and refusing anything that is not a command that runs the program): it points `PGHOST`, `DATABASE_URL` and `JDBC_DATABASE_URL` at a directory that does not exist
together, where `PGHOST=/nonexistent {app} ...` alone leaves `DATABASE_URL` naming the real server for a program that reads it first (three real builds failed their own hidden scenarios that way).

**Whose failure is a failed database.** A failure of the service is the factory's only when no command of the build has run in that container since it was started or replaced: a
`docker run` that fails, a server that does not become ready, a first reset that fails in a fresh container, a container that cannot be inspected or a daemon that does not answer.
Then `ServiceFailed` stops the run (`resume --retry`) and the `implement` attempt is not charged. After a build's command has run in the container (`services.Running.commands`, counted by
`begin`), a reset that fails or a server that is dead belongs to that command, because code the build wrote (a test that fills the data area, a loop that allocates, a statement
that crashes the server) is what made it so: the command is red with a reason in words a session can act on ("the database server stopped during this stage: its data area (512 MB) is full", or, when the server stayed up after a refused write and `reset.sql` found the area full (`factory-full`: the databases and the log hold within 12 MB of it), "the database's data area (512 MB) is full after this stage": which of the two a command meets depends on where the last log segment began, and it is told the same cause and the same number either way,
"... was killed at its memory limit (1 GB)", "the database could not be reset after this stage: <the server's message>"; the fault text of a full area names what filled it when the server's log shows it, "no room was left for the write-ahead log", "the live data and the databases it made came to more than it holds" or "a query spilled more to temporary files", and the number a build can hold, about 300 MB), the attempt is charged as for any red, the container is
replaced (same socket directory, same labels) and the judgement goes on. In a gate that is the stage's own reason; in the mutation check a change that kills the server is noticed
(the engine dying is the change being noticed) and the check goes on with the next one; a hidden scenario fails with the reason; the tests-only run of the red check is red, which
is what it is looking for (a test that kills the database is a failing test; one that does so whatever the code does is red in the gate that judges the finished work too, so a kill cannot buy a green). The reset after the command (`Hook.settle`) is the one reliable probe, since a server in crash recovery still shows as running; one that is recovering is waited for.
Events: `service_start` (purpose, seconds, ok), `service_stop` (purpose, resets, seconds), `service_fault` (a failure attributed to a command: purpose, what, replaced), `service_gc` (what a
start-up collection removed), and the `gate` event carries `service_resets` and `service_seconds` (the time the resets took).

**Limits a build can meet.** The database has 512 MB of data area (a tmpfs: what a test writes is memory, and a full one stops the server; about 300 MB of live data fit in it, and each `CREATE DATABASE` takes about 8 MB: the server runs `wal_level = minimal`, `max_wal_size = min_wal_size = 32MB`, `wal_recycle = off`, so the write-ahead log stays under about 50 MB however much a command writes and drops, where the defaults let one command that wrote and dropped 100 MB five times fill the area with 350 MB of log), 1 GB of memory for the whole server (past it the
server is killed), at most 30 connections for the role `app` (`CONNECTION LIMIT 30`, `max_connections = 40`), 2 CPUs and 200 processes. It is empty before every stage, mutant and scenario;
a database made a template is dropped too. Keep what a test writes small, close connections (a pool larger than 30 is refused by the server), and expect a test that fills the data area or
the memory to be red with the reason above, not the factory's failure. The guide a stack gives the build says the same, in its own words (`guide-postgres.md`). `new`, `resume`, `approve`,
`bench run` and `stacks check` collect the leftovers of dead runs first (`services.gc`), only when `[services]` is configured; a daemon that is down is a warning, and fatal only for a run that needs a service.

**What a stack must provide.** In `stack.toml`: `services = ["postgres"]`. Beside it, `guide-postgres.md` (required: the text a build with the service is given after the stack's guide;
it is pinned in the run's snapshot, so a later edit changes nothing for a run that began). In the fixture: a contract that names `"services": ["postgres"]`, a test that needs a real database, and the
stack's driver and test stage working with the variables above. In `defects/`: `pg-*` defects that only a real Postgres notices. `bin/factory stacks check <name>` then starts the service
for the fixture's gates and run-status check itself (it first checks that the image is here). The text of the three stacks is slices A3 to A5; the step-by-step is the "As built: A2" section of
the design, "What A3, A4 and A5 need". The prompts of a run that has a service say one line more in the PRD, plan review, review and hidden-scenario prompts
(`prompts/services/<name>/<node>.md`; a prompts directory of a bench variant must hold them while `[services]` and a stack are configured).

**How it is kept away from the build.**
- The factory calls the `docker` CLI itself, with an argv and never a shell, outside every sandbox. Sandboxes mask `/run` (where `docker.sock` is) with an empty tmpfs, and
  `DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_CONFIG`, `DOCKER_CERT_PATH` and every other `DOCKER_*` variable is dropped from every sandbox environment (a build without a service
  included: it is the one function `sandbox.env`, and the policy's own variables are filtered the same). The endpoint the factory itself talks to is read (`docker context inspect`, `DOCKER_HOST`)
  and a service is refused when it is not a Unix socket under `/run` (a TCP or ssh endpoint can be reached by a session that has the network; a socket elsewhere, a rootless daemon's under your
  home, is visible in the sandbox's view of the file system): `services check`, a start and a resume say so. No stack's `bash_allow`
  and no allowlist of a session contains `docker` (a test holds it), and a session that is allowed the whole shell is told `Bash(docker *)` is denied.
- The container has `--network none`, `--cap-drop ALL`, `no-new-privileges`, a read-only root, a tmpfs of its own for the data (512 MB) and `/tmp`, `--memory 1g
  --memory-swap 1g` (no swap), 2 CPUs and 200 pids, and runs as the image's `postgres` user (uid 999). Its entrypoint is `services/postgres/start.sh` of this repository,
  bound read-only: one `initdb` and one `exec postgres`, with `pg_hba.conf` of exactly `local all postgres peer` and `local all app trust`, no TCP at all.
  A sandboxed process is uid 1000, so `peer` refuses it as `postgres`; it can connect as `app` only.
- Only the socket directory crosses: `$XDG_RUNTIME_DIR/sf-svc/<12 hex>/` (a 0700 tmpfs of the operator's; without `XDG_RUNTIME_DIR`, `.svc/` inside the sandbox's `state_dir`, which every sandbox masks),
  bound **read-only** at `/run/factory-services/postgres` in the one sandbox that needs it (`Policy.binds`, emitted after the `/run` tmpfs; a source reached through a link is
  refused). Connecting to a Unix socket through a read-only bind works (measured), so `--bind` is not needed.
- These guarantees hold under `[sandbox] mode = "bwrap"`, and a service is refused without it (see above): with the sandbox off nothing masks `/run`, so a command of the build could reach
  `docker.sock` as the operator can. `services check` under `mode = "off"` fails at once and says so, and its isolation lines run the real policy and environment of the gate (the
  `DOCKER_*` variables of the checking process, and the endpoint's own socket, are looked for in there), so they can fail.
- A run never pulls: the container is started with `--pull never` and the image pinned by digest. A missing image stops the run with the command to run.
- The server's `TimeZone` is `Asia/Kolkata` (+05:30, no DST) on purpose, so that code that assumes UTC fails. **pgjdbc overrides it:** it sends the JVM's own zone as a startup
  parameter, so a JVM in the sandbox sees the host's zone (for example `America/Sao_Paulo`) unless `TZ` (or `-Duser.timezone`) is set; psycopg and pgx do not.

**One container per judging context, a reset before every command.** A context is one gate run, one red check, one scenario run or one coding session. Before each sandboxed
command the orchestrator runs `reset.sql` as the superuser through `docker exec`: it ends the backends of `app`, drops every database but `postgres` and the templates, drops and
recreates the role `app` (`LOGIN CREATEDB`, no superuser) and creates an empty database `app`. What a non-superuser can leave behind (a table, a second database, `ALTER ROLE app SET ...`)
is gone after it; `services check` runs that leak test. A container that nobody removed carries labels (`org.software-factory.service`, `run`, `pid`, `pidstart`, `expires`, `sock`, `pidns`):
`gc` removes one whose owner pid is dead, whose pid was reused (the start time of the process differs) or whose `expires` has passed, and the socket directories of what it removed.
It does not remove one it cannot tell is dead: an owner in another PID namespace, a `/proc` entry this process may not read (`hidepid`) or a label that cannot be read is said
(`left: ...`) and left, and `gc --all` removes it, after listing whose containers it would remove. `docker rm -f -v` runs in a `finally`; SIGTERM and SIGHUP raise `KeyboardInterrupt` in
`factory`, so it runs on a kill and on a closed terminal too; a `docker rm` that fails is said and leaves the container and its socket directory to `gc`; only SIGKILL or a power loss leaves
a container, and `gc` takes it. The container of a gate expires after the most the gate may take (every stage, `DRAW_FACTOR` times the mutation `max` mutant runs and a baseline, each at the test timeout).

**What it costs**, measured on the 16 GB development machine (Docker 29.10.1, image `postgres:18.7-trixie`, other heavy jobs running), `bin/factory services check postgres`
(three invocations of 5 runs each) and the scripts of the measurement:

| step | median | max |
|---|---|---|
| `docker run` to a server that answers (`pg_isready`, polled every 50 ms) | 0.52 to 0.62 s | 0.89 s |
| setup.sql and the first reset | 0.08 to 0.10 s | 0.11 s |
| one reset | 0.08 to 0.10 s (20 in a row: 0.082 s) | 0.11 s |
| `docker rm -f -v` | 0.05 to 0.07 s | 0.12 s |

500 resets in a row took 38.9 s (0.078 s each) and left the data directory at 58 MB throughout; the container uses 76 MiB idle and 94 MiB after 40 resets. A gate with
about 26 resets therefore costs about 3 s with a service; a 40-scenario run about 3.5 s. A container started without the tmpfs over the image's `VOLUME /var/lib/postgresql`
creates an anonymous volume that `docker rm -f` (without `-v`) leaves behind; with the tmpfs no volume is mounted and none is left after a full check, and `-v` stays as the belt. The check counts what it started (the containers whose label holds this process's pid and start time, and the volumes they mounted), not every container with the service label: a build or a check of another job that runs on the machine at the same time starts and removes containers of its own, and its lines say how many of them were left alone.

**What it does not prove.** The check connects with a client of the standard library; the drivers of the three stacks are slices A3 to A5 (the experiments of A1 found that psycopg 3,
pgx v5 and pgjdbc with junixsocket connect from inside the command sandbox with the variables above). The reset cannot undo what a superuser did, and the role `app` is not
one. Docker's own daemon is root, and the factory's user is in the `docker` group, which is unchanged: the point is that nothing the factory sandboxes inherits it.

**The python stack offers it (slice A3).** `stacks/python/stack.toml` says `services = ["postgres"]`, and `stacks/python/guide-postgres.md` is what a build with the service reads after
`guide.md`: the driver (`psycopg[binary]`, connected with `psycopg.connect("")` from the `PG*` variables, autocommit and `with conn.transaction()`), the fresh empty database `app` before
every stage, mutant and scenario (and one fresh server per session), a schema per test, the server's Asia/Kolkata zone, never skipping a test when a variable is missing, one contract
test for the port over the fake, SQLite and Postgres, the migration recipe (from empty, and from the previous version with rows), the deterministic concurrency recipe and the UTC day.
The fixture's `.factory/contract.json` names `"services": ["postgres"]`, and the fixture gained, next to the SQLite adapter, a Postgres adapter for its `EventStore` port
(`adapters/pg_store.py`: two migrations, a `kind_totals` counter the adapter keeps with one `INSERT ... ON CONFLICT DO UPDATE`, the UTC day of each event), an in-memory fake
(`adapters/memory_store.py`), a port method `counts_by_day` with its use case, and `tests/stores/`: one contract test run against the fake, SQLite and Postgres (including a read through
a second connection and the UTC day of an event at 20:00Z), the migration tests, and the concurrency test (a third connection holds the counter's row lock, two writers wait, the test polls
`pg_stat_activity` until both do, commits and asserts). **The program uses the store too** (review 6, P1): the composition root (`app/__main__.py`, `open_store`) picks Postgres when `PGHOST` is set (`--db` is then ignored)
and the SQLite file of `--db` when it is not; `pg_store.connect` turns `psycopg.OperationalError` into the port's `StoreUnavailableError`, and the CLI prints `Error: cannot connect to the database: ...` (one line, status 1, no
trace; `PGCONNECT_TIMEOUT` bounds the connect, libpq reads it); `tests/test_program_postgres.py` runs the program against the service, against a `PGHOST` that is not there and against a socket that never answers. The contract
test also holds a batch whose source fails half way (nothing is left, for the fake too). Eight seeded defects (`defects/test/pg-*`, each red at the test stage only, each named by the test that finds it) are
`pg-lost-update`, `pg-transaction-left-open`, `pg-migration-from-previous`, `pg-utc-day`, three fakes and one adapter that disagree with the real stores or the port, `pg-fake-diverges` (another order),
`pg-fake-overwrites` (the last write wins), `pg-fake-partial-batch` (a batch that fails half way leaves its first events) and `pg-unreachable-trace` (the driver's error leaves as a traceback); `defects/honest/pg-per-test-database` (a test that creates and drops a database of its own) must stay green. The mutation check changes the pure
layers only, and the fixture's numbers are what they were (11 sites, 7 counted, 7 noticed). A python build **without** the service is told and judged as before.
`bin/factory stacks check python` needs `[services.postgres]` in `config.toml` (it is shipped enabled, with the pinned image) and that image on the machine (`bin/factory services pull postgres`).

**The shipped configuration and a machine without Docker or without the image.** `config.toml` ships `[quality] stacks = ["python", "go", "kotlin"]` and an enabled `[services.postgres]` with the image pinned by digest. A table that is present means `[services]` is configured, so a new user on a machine with no `docker` on `PATH`, with a daemon that does not answer, with Docker but without the image, with `[sandbox] mode = "off"`, or without the toolboxes, meets this, and a build is never stopped for it after a paid session:
- `bin/factory new "<idea>"` (no `--stack`, no `--service`) **builds**. At intake the operator reads one line for each thing that is left out, with its cause and the command, for example `note: service postgres is left out of this build: docker is not installed (there is no `docker` on PATH). To have it: install Docker, then run `bin/factory services pull postgres``, `... the docker daemon does not answer (...). To have it: start the Docker daemon`, `... its image is not on this machine. To have it: run `bin/factory services pull postgres``, `... services need [sandbox] mode = "bwrap" in config.toml: ... Turn the sandbox on, or build without a service`, or `note: stack go needs its toolbox (<dir>) and it is not installed: run `bin/factory stacks install go` (stack go is left out of this build)`. The decide prompt offers what remains and nothing else; a session that writes a stack or a service it was not offered is told why (a `NodeError` inside the node's retries, no stopped run) and asked again. A run without a service never calls `docker` for it, and `start_gc` makes no call and prints nothing on a machine with no `docker` (a run without a service is not told that a daemon could not be asked; one that has a service is).
- `bin/factory new "<idea>" --stack python --service postgres` is refused before anything is created, with the one-line reason: `docker is not installed ... install Docker and run bin/factory services pull postgres, or build without a service (remove the [services.postgres] table of config.toml)`, `the docker daemon does not answer (...): start the Docker daemon`, or the image is not on this machine and `bin/factory services pull postgres` is the command. A run that already has the service and finds the daemon or the image gone at a resume stops with the same line and `, then factory resume <slug> --retry` (`resume --retry` goes on when it is back). The bench says the same without the resume.
- `bin/factory stacks check python` stops at one FAIL line, `services: postgres: configured, and its image is on this machine`, with the reason, before any gate runs: `FAILED: 1 failing check(s)`. Before it, a one-line warning (`warning: the services' leftovers were not looked for: ...`) says the start-up collection could not ask, only when there is a `docker`. `stacks check go` and `stacks check kotlin` are the same: all three stacks offer Postgres and their fixtures' contracts name it, so they stop at the same line.
**What a stack build's commands get of the operator's environment.** The variables a stack's `[env]` may not set because they load code into a tool or change what it runs (`JAVA_TOOL_OPTIONS`, `JDK_JAVA_OPTIONS`, `_JAVA_OPTIONS`, `GRADLE_OPTS`, `NODE_OPTIONS`, `COVERAGE_PROCESS_START`, `PYTEST_ADDOPTS`, `GOFLAGS`, `PYTHONHASHSEED`, `GODEBUG`, `CGO_ENABLED`, `UV_*`, `PIP_*`, `PG*`... `stacks.env_dropped`, the same list that refuses them in `[env]`, minus the shell's own and `JAVA_HOME`) are dropped from the operator's environment for every command and session of a build that has a stack, with or without a service (`Policy.stack_run`); what the stack's own `[env]` says is set after, so it arrives. A build without a stack gets the environment it always had, and the setup command (which has the network) is not changed. `FACTORY_PG_TIMEZONE` and `FACTORY_SERVICES` of the operator are dropped when the build has no service. The operator's `TZ` still reaches a build without a service: a test that depends on the machine's zone is the build's defect, and the service fixes the zone on purpose. With `[sandbox] mode = "off"` nothing is dropped (the commands run with your own environment). In the kotlin `gate.sh` the operator's JVM options are unset for every stage, so the JVMs of `test`, a mutant's run, `run`, `run-heap` and `build` have the same zone.

A `timezone` of `[services.postgres]` that `zoneinfo` does not know on this machine (the names the server and the JVM read) is refused when `config.toml` is read, with the name, not at the first start of a run.

To turn the feature off, delete the `[services.postgres]` table: nothing then makes a `docker` call, `--service` is refused, and a build is judged without a database (the fixtures' Postgres tests need one, so `stacks check python`, `go` and `kotlin` fail until the table is back).

## The go stack with Postgres

`stacks/go/stack.toml` says `services = ["postgres"]` and `stacks/go/guide-postgres.md` is what a build with the service reads after `guide.md` (the variables, a schema per test,
the server's `Asia/Kolkata` time zone, "never skip a test because the variables are missing", one contract test for the fake and every adapter, the migration from the previous version with
rows, the deterministic concurrency recipe). A go build without Postgres is judged and told what it always was. The fixture (`stacks/go/fixture/`) gained, beside its SQLite adapter:

- `internal/adapters/pgstore/`: the `app.EventStore` port on Postgres (`github.com/jackc/pgx/v5` through `database/sql`, vendored by the setup like every dependency, imported only here),
  numbered migrations (v1 `events` and `kind_totals`; v2 adds `events.day`, backfilled in UTC and then `NOT NULL`) run in one transaction behind an advisory lock, `TotalsByKind` read from the
  running totals `AddNew` keeps in the same transaction, and `TotalsByDay` (UTC day buckets, a method of the port now: `domain.DayTotal`, `app.ReportDays`). The connection comes from a `*pgx.ConnConfig` (`pgx.ParseConfig("")` reads the `PG*` variables),
  the pool is bounded (`SetMaxOpenConns(10)`), and a server that cannot be reached is `app.ErrStoreUnavailable`.
- `cmd/events/main.go` is the rule (review 6, P1): Postgres when `PGHOST` is set (`-db` is then ignored), the SQLite file of `-db` when it is not; the CLI prints `error: cannot connect to the database: ...` and returns 1;
  `cmd/events/main_test.go` runs the program against the service, against a `PGHOST` that is not there and against a socket that never answers (`PGCONNECT_TIMEOUT`).
- `internal/adapters/memstore/` (the in-memory fake) and `internal/adapters/storecontract/` (`storecontract.Run`): **one contract test of the port**, called from the fake's, SQLite's and
  Postgres's own tests, each over two handles on one store (the second one reads what the first one committed): new against stored, a duplicate inside a batch, the order of the totals, an
  empty store, a cancelled context, an event that is stored is never overwritten, the UTC days.
- Postgres tests: a schema per test; migration from empty and from v1 with rows; two writers behind a row lock (a third connection holds the row, both writers are seen waiting in
  `pg_stat_activity`, then it commits); UTC day buckets under three session time zones set by the test itself; a server that cannot be reached.

`defects/test/` has seven seeded defects, each red at the `test` stage only and each by the test that is meant (`pg-fake-overwrites`: the fake keeps the last write; `pg-unreachable-trace`: the composition root panics with the store's error): `pg-lost-update` (a read-modify-write of the totals: the concurrency test),
`pg-transaction-left-open` (no commit: the contract test reads through the second handle), `pg-migration-from-previous` (v2 adds `NOT NULL` with no backfill: only the migration from v1 with
rows), `pg-utc-day` (the day cut in the session's zone), `pg-fake-diverges` (the fake lists the totals in the order they came: the contract test of the fake, and only that one). `defects/honest/pg-per-test-database`
(a test with a database of its own) must stay green, and `defects/arch/application-imports-pgx` is red at `arch`. The two contract defects name the service too, so they are judged for their own reason.
The mutation check still changes only `internal/domain` and `internal/app` (the day total and `ReportDays` joined them in review 6: the numbers are in the As built of that review); each change runs the Postgres tests too, over the
shared build cache (the pgx packages compile once: a cold build of the test binaries took 26 s, a changed domain file over a copy of the cache 2 s). To try it: `bin/factory stacks check go --only test/pg-`
(`--only honest/pg-` for the non-defect) with the `[services.postgres]` table of `config.toml` enabled, which is how it ships.
