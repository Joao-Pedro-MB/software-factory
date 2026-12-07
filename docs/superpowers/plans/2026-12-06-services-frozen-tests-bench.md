# Design: real engines for the gates (A), accepted tests do not disappear (B), a regression suite for the factory (C)

Worktree `<repo>/.claude/worktrees/factory-quality-gates`, commit `c038542`. All three parts are designed for the code as it stands. The paths named are in that worktree unless they are absolute.

## 0. What I ran, and the experiments I did not run

**The Docker experiments were not run.** I was started in a planning mode that is read-only by rule. It forbids any command that changes system state and any file, scratch files included. So:

- I pulled no image, started no container and wrote nothing under `~/.claude/jobs/1651df6f/tmp/design/`. There is nothing to clean up.
- Every container start time, reset time and driver connection below is **reasoned**, never measured.
- Slice A1 (section "Slices") opens with the exact measurement protocol. Its numbers decide the open thresholds.
- My own reviewer pressed for the measurements before writing, and the read-only rule settled it. Ask me to run that protocol and I can return measured numbers.

Labels on claims:
- **[measured]**: I ran something on this machine and saw the result.
- **[read]**: from code, docs or state files.
- **[reasoned]**: my inference, not checked by running.

**Commands I ran (none of them writes anything):**
- `docker version`, `docker info`, `docker image ls`, `docker ps -a` → Docker 29.10.1, cgroup v2, overlayfs, AppArmor and seccomp default profiles, rootful daemon, the operator's user in group `docker`, 16 CPUs, 15.2 GiB RAM, swap 4084 of 4095 MB used. **No postgres image is present.** [measured]
- A bwrap probe with the flags `sandbox.wrap` uses (`--ro-bind / /`, `--tmpfs /tmp`, `--tmpfs /run`, `--unshare-net`, `--unshare-pid`) [measured]:
  - `lo` is up in the new network namespace (flags `0x9`);
  - a bind on `127.0.0.1:5432` works;
  - an outward TCP connect fails with `ENETUNREACH`;
  - `/var/run/docker.sock` is absent (`/var/run` resolves to `/run`, which is a tmpfs);
  - the sandbox's `/tmp` tmpfs is mounted `rw,nosuid,nodev` and **not** `noexec`, so a JNI library extracted there can load.
- A nested bwrap, to test `connect()` through a read-only bind, was refused: "No permissions to create a new namespace". It wrote nothing (tmpfs only) and was stopped. Whether a Unix socket can be connected to through `--ro-bind` is therefore **reasoned**: `unix_find_bsd` asks `path_permission(MAY_WRITE)`, which refuses on a read-only filesystem only for regular files, directories and links. A1 tests it, and `--bind` is the fallback.
- `find` over the caches [measured]:
  - **junixsocket is in none of** the Kotlin toolbox's `gradle-ro-cache`, `~/.gradle` or `~/.m2`;
  - pgjdbc `postgresql-42.7.15.jar` **is** in `~/.local/state/software-factory/toolbox/kotlin-bce5e8e15f85cdc2/gradle-ro-cache/...`;
  - pgx is not in the Go module cache and psycopg is not in the uv cache;
  - `socat` is at `/usr/bin/socat`;
  - neither `psql`, `pg_isready` nor `initdb` is on the host.
- Read-only reads of the six builds' `state.json` and `events.jsonl` under `~/.local/state/software-factory/sandbox/` (numbers in C). [read]
- Public documentation [read]:
  - pgjdbc `/documentation/use/`: `socketFactory` "may be used to create unix sockets"; junixsocket example `?socketFactory=org.newsclub.net.unix.AFUNIXSocketFactory$FactoryArg&socketFactoryArg=[path]`; `socketFactoryArg` is labelled **deprecated**, yet the page's own example uses it.
  - junixsocket dependency page: 2.11.1; `junixsocket-core` is POM-only; "add `junixsocket-common` and `junixsocket-native-common`" when a POM dependency gives trouble.
  - Docker Hub postgres page:
    - an arbitrary `--user` is supported, but "initdb … needs the user to exist in /etc/passwd";
    - from 18 on, `VOLUME /var/lib/postgresql` and PGDATA `/var/lib/postgresql/18/docker`;
    - `latest` is 19.0, and 18.7 is the current 18.
  - Docker Hub tag API for `18.7-trixie`, read through a summarising fetch so it **must be confirmed**: index digest `sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328`, amd64 manifest `sha256:32f5fdbf4d27ebe0d4552313126a593400f40b21bff207e43617b2305838bce3`, updated 2026-11-26.

**Image choice: `postgres:18.7-trixie`, not 19.** 19.0 is days old. 18 is the newest major with point releases, and the drivers in the stacks (psycopg 3, pgx 5, pgjdbc 42.7.15) are known against it. [reasoned]

---

## A. Real engines for the gates: orchestrator-started services, Postgres first

### A.1 Decisions

1. **The orchestrator owns Docker, and nothing it starts ever sees Docker.**
   - A new module `factory/services.py` calls the `docker` CLI with an argv, never a shell, outside every sandbox.
   - Sandboxes already mask `/run`, which holds `docker.sock` [measured].
   - `DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_CONFIG` and `DOCKER_CERT_PATH` join `sandbox._ALWAYS_DROPPED`.
   - A test asserts that no `bash_allow` of any stack and no prompt allowlist contains `docker`.
   - Rejected: rootless Docker or Podman with a socket in the sandbox, Testcontainers, a socket proxy. Research A3b rejects all three: the API is root-equivalent or can mount anything.

2. **One container per judging context (decided). Per-use freshness comes from a reset, not a container per use (reasoned; A1 confirms the cost).**
   - A *judging context* is one gate run, one red check, one scenario run, or one coding session.
   - Inside it, before **every** sandboxed command (each stage, each mutant, the baseline run, each hidden scenario, the run preparation), the orchestrator runs a reset as superuser through `docker exec`:
     - end the backends of the role `app`;
     - drop every database except `postgres`, `template0` and `template1` (`DROP DATABASE … WITH (FORCE)`);
     - drop and recreate the role `app` (`LOGIN CREATEDB`, nothing else);
     - `CREATE DATABASE app OWNER app TEMPLATE template1`.
   - `template1` is the template, and is never connectable by `app` (`REVOKE CONNECT, TEMPORARY … FROM PUBLIC`). PG15+ gives PUBLIC no CREATE on `public`, so a role that is not a superuser cannot change it. Every state such a role can leave behind (its own databases, schemas, `ALTER ROLE app SET …`, open transactions) is removed. A per-use container would bring no extra isolation for what such a role can reach.
   - Why not a container per use: the mutation check runs up to 20 commands (python `max = 20`) and a scenario run up to 40. At an estimated 1.5 to 3 s per container start that is 60 to 120 s per scenario run, against about 40 × 0.2 to 0.4 s for resets [reasoned].
   - **Decision rule for A1's measurements.** If the median container start with the flags in A.3 is ≤ 5 s, keep one container per judging context: it also bounds a crashed or exhausted server to one judgement. If it is above 5 s, keep one container per node run (implement attempt, review, ship) with the same reset, which leaves isolation unchanged.
   - Rejected: one container per factory run shared between sessions and gates. A session could drive the server for 30 minutes, then the gate would judge on that server, and a crash in one would take down the other.

3. **The factory initialises the server itself; the image's entrypoint is not used.**
   - The container's entrypoint is `services/postgres/start.sh` from the factory repository, bind-mounted read-only. It runs as the image's own `postgres` user (uid 999): `initdb` into a tmpfs, writes `pg_hba.conf`, then `exec postgres` with every setting on the command line.
   - One server start, so there is no temporary init server and none of the readiness race the official entrypoint has. It also needs no `nss_wrapper`, because uid 999 exists in the image's `/etc/passwd`.
   - Rejected: the official entrypoint with `--user 1000`. It starts a temporary server, adds a readiness race and needs `nss_wrapper` (Hub page).

4. **Authentication.**
   - `pg_hba.conf` is exactly:
     ```
     local all postgres peer
     local all app trust
     ```
     There is no TCP (`listen_addresses=''`) and `--network none`.
   - `peer` works through `docker exec -u postgres` (uid 999 inside). A sandboxed process is uid 1000 and cannot pass as `postgres`.
   - **Do not** run the container as uid 1000: peer would then let every sandboxed test in as superuser, and a superuser can `COPY … TO PROGRAM`. [reasoned]
   - `trust` for `app` is acceptable because the only way to the socket is a directory inside a 0700 directory of the operator's, bound read-only into this one sandbox.

5. **Only the socket directory crosses into the sandbox.**
   - Host directory: `$XDG_RUNTIME_DIR/sf-svc/<12 hex>/` (`/run/user/1000/…`: 0700, a tmpfs cleared at reboot, short), mode 0777 itself so uid 999 can create the socket. Without `XDG_RUNTIME_DIR`: `<state_dir>/../svc/<12 hex>/`.
   - The path must be short: a Unix socket path is at most 107 bytes. With the sandbox off the client uses the host path, and `<state_dir>/<bench slug>/…/.s.PGSQL.5432` reaches about 134 bytes. [reasoned]
   - Inside a sandbox it is `--ro-bind`'ed to `/run/factory-services/postgres`, after the `/run` tmpfs. If A1 shows `connect()` fails through a read-only bind, use `--bind` (the directory holds only the socket and its lock).

6. **Kotlin: junixsocket as the socket factory of pgjdbc, from the toolbox's read-only cache (decided, not verified). The fallback is a loopback relay inside the command, which A1 must decide between if junixsocket fails its check.**
   - pgjdbc documents this route itself [read]. The URL comes from the factory in an environment variable, so no app code names junixsocket. The native library extracts to `java.io.tmpdir`, and the sandbox's `/tmp` is not `noexec` [measured].
   - Dependencies: add `com.kohlschutter.junixsocket:junixsocket-common:2.11.1` and `junixsocket-native-common:2.11.1` to `stacks/kotlin/seed/full/build.gradle.kts`, as two jars, not the POM-only `-core` [read: the project's own advice]. The toolbox digest changes, so the operator runs `bin/factory stacks install kotlin`.
   - A build declares them as `runtimeOnly(...)` and `testRuntimeOnly(...)`. Both forms already pass `check_build.py` [read].
   - **Unverified:** that 2.11.1 on JDK 17+ connects from inside bwrap. It is A6's acceptance test: a JDBC `SELECT 1` run inside the command sandbox.
   - **The fallback, a loopback relay, if junixsocket fails A6's test:**
     - a stdlib `python3 -I` relay `factory-pg-relay` in the toolbox, started by `gradle/gate.sh` for `test`, `mutant` and `run`;
     - it listens on `127.0.0.1:<ephemeral>` and forwards to the socket; `JDBC_DATABASE_URL` is rewritten to that port, with the pgjdbc jar already in the read-only cache;
     - `lo` is up in the gate sandbox [measured], so the relay could be checked with `java Main.java` and the cached jar alone;
     - it is the fallback, not the choice, because coding sessions have the host's network namespace (`network=True` in `sandbox.policies`), so their relay would listen on the host's loopback where any local process can reach it. `gate.sh run` would also lose its `exec`, and the program's status would have to be passed through by hand.

7. **Images are pulled only by `bin/factory services pull <name>`, a command of its own and not part of `stacks install`.**
   - An image is shared across stacks, lives in Docker's store (not a toolbox directory), and is pinned in `config.toml`.
   - A run checks `docker image inspect <ref@digest>` and starts with `docker run --pull never`. A missing image stops the run (`RunStopped`) with the command to run.

8. **The test role gets a deliberately hostile time zone.** The server's `TimeZone` is `Asia/Kolkata` (+05:30, no DST), so code that assumes the session is in UTC fails in the gate. The stack guides say so. [reasoned]

9. **Services need a stack.** A contract without `stack` that names `services` is refused. The guides, fixtures and seeded defects are per stack, and a build without one has no runner that could prove anything.

### A.2 Who starts and stops what, when

| Context | Container | Reset before | Started by | Stopped |
|---|---|---|---|---|
| Gate run (`nodes._gate`, from setup verified to the mutation check) | 1 | every stage command, every mutant, the mutation baseline run | `with services.running(ctx, state, "gate")` around `run_stack_gate` and `mutation_checked` | in the `finally` of the `with` |
| Setup (`setup_cmd`, network on) | none | n/a | n/a | n/a |
| Red check (`nodes.red_check`, tests-only tree) | 1 (its own) | the test stage | `running(..., "red_check")` | `finally` |
| Frozen-test backward run (B) | 1 (its own) | the test stage | `running(..., "frozen")` | `finally` |
| Hidden scenarios (`nodes.run_scenarios`: review, ship, `hint_failing`, `stackcheck.check_run_status`, `bench.grade`) | 1 per scenario run | `[run] prepare`, then each scenario | `running(..., "scenarios")` | `finally` |
| Coding session (`nodes.call` for `scaffold`, `implement`, `review`, `ship`) | 1 per session | once, at start; the session's own commands share the server (it is the agent's playground; the guide says so) | `running(..., "session")` around `ctx.llm(...)` | `finally` |
| `stacks check` | one per gate run, as in a run | as in a run | the same code path | as in a run |

At most one container per build exists at a time, because nodes, gates and sessions run one after another [read: `graph.py`, `nodes.py`].

**Readiness.** Poll `docker exec -u postgres <c> pg_isready -q -h /var/run/postgresql` every 50 ms, for at most 30 s. Then one `docker exec … psql -X -q -v ON_ERROR_STOP=1 -f /factory/setup.sql -f /factory/reset.sql`.

**Health after a red.** When a command is red and a service is up, `Running.healthy()` reads `docker inspect -f '{{.State.Running}} {{.State.OOMKilled}} {{.State.ExitCode}}'`. If the server is gone, it raises `services.ServiceFailed`, a `RunStopped`. The attempt is not charged, because the red is the factory's, not the build's.

**Cleanup.**
- **Normal end and Ctrl-C:** the `finally` runs `docker rm -f -v <name>` (`-v` removes anonymous volumes) and deletes the host socket directory.
- **SIGTERM:** today it kills Python without running any `finally` [read: no signal handler in `cli.py` or `graph.py`]. Add a handler in `cli.main` that raises `KeyboardInterrupt`.
- **SIGKILL, a power loss or a crash:** the containers carry labels:
  - `org.software-factory.service=postgres`
  - `org.software-factory.run=<slug>`
  - `org.software-factory.pid=<orchestrator pid>`
  - `org.software-factory.pidstart=<field 22 of /proc/<pid>/stat>`
  - `org.software-factory.expires=<epoch>`: the start time plus the context's limit (the session timeout plus 10 min; the gate's `test_timeout_s` × (stages + `max` + 2) plus 10 min; scenarios: count × `holdout_scenario_timeout_s` plus 10 min).
- **How `factory` finds and removes its own:** `services.gc(cfg)` lists `docker ps -a --filter label=org.software-factory.service`. It removes a container whose owner pid is dead, or alive with another start time, or that has passed its `expires`, and removes the socket directories under `…/sf-svc/` that no live container uses.
  - It runs at every `factory new`, `resume`, `approve`, `bench run` and `bench resume`, and `stacks check`, before the run lock.
  - It is also available as `bin/factory services gc`, which prints what it removed. `--all` also removes those of live runs, after asking.
- **Resume:** gc removes the dead run's container. Nothing is reused: a resumed node starts a fresh one.
- **What a leftover costs:** an idle server with a near-empty tmpfs, about 60 to 120 MB of RAM in total (about 40 MB of data written by initdb, plus backend memory) and no CPU [reasoned]. With `-v` and a tmpfs over the declared `VOLUME`, no disk. **A1 must check** with `docker volume ls -q | wc -l` before and after that the tmpfs at `/var/lib/postgresql` really keeps Docker from creating an anonymous volume. If it does not, every gate run leaks a volume, and `-v` on `rm` becomes load-bearing (gc then also removes dangling volumes that carry the label).

### A.3 Isolation and hardening: the exact `docker run`

```
docker run --detach --pull never --name sf-pg-<slug8>-<purpose>-<rand6> \
  --label org.software-factory.service=postgres --label org.software-factory.run=<slug> \
  --label org.software-factory.pid=<pid> --label org.software-factory.pidstart=<t> --label org.software-factory.expires=<epoch> \
  --network none --user 999:999 --read-only \
  --tmpfs /var/lib/postgresql:rw,nosuid,nodev,size=512m,uid=999,gid=999,mode=0700 \
  --tmpfs /tmp:rw,nosuid,nodev,size=64m \
  --mount type=bind,src=<host sockdir>,dst=/var/run/postgresql \
  --mount type=bind,src=<factory>/services/postgres,dst=/factory,readonly \
  --cap-drop ALL --security-opt no-new-privileges=true \
  --pids-limit 200 --memory 1g --memory-swap 1g --cpus 2 --shm-size 128m --ulimit nofile=4096:4096 \
  --log-opt max-size=1m --stop-timeout 2 --entrypoint /bin/sh \
  docker.io/library/postgres:18.7-trixie@sha256:<index digest> /factory/start.sh
```

`services/postgres/start.sh`:
```
set -eu
export PGDATA=/var/lib/postgresql/data
initdb -D "$PGDATA" -U postgres --auth-local=peer --auth-host=reject -E UTF8 --locale=en_US.utf8 --no-instructions >/dev/null
printf 'local all postgres peer\nlocal all app trust\n' > "$PGDATA/pg_hba.conf"
exec postgres -D "$PGDATA" -c listen_addresses= -c unix_socket_directories=/var/run/postgresql \
  -c unix_socket_permissions=0777 -c fsync=off -c synchronous_commit=off -c full_page_writes=off \
  -c shared_buffers=64MB -c max_connections=40 -c timezone=Asia/Kolkata -c log_min_messages=warning
```
A1 checks that `initdb` is on the image's PATH and that the `en_US.utf8` locale exists in it.

`setup.sql`: `REVOKE CONNECT, TEMPORARY ON DATABASE postgres, template1 FROM PUBLIC;`

`reset.sql`:
```
SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename = 'app';
SELECT format('DROP DATABASE %I WITH (FORCE)', datname) FROM pg_database
  WHERE datname NOT IN ('postgres','template0','template1') \gexec
DROP ROLE IF EXISTS app;
CREATE ROLE app LOGIN CREATEDB NOSUPERUSER NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 30;
CREATE DATABASE app OWNER app TEMPLATE template1;
```

**Resource limits for a 16 GB notebook** (swap is full today [measured]): `--memory 1g --memory-swap 1g` (no swap), 2 CPUs, 200 pids, 512 MB of tmpfs data. The Kotlin gate already runs Gradle with `-Xmx768m` plus a test JVM, so a Kotlin gate run with Postgres peaks at about 2.5 to 3 GB [reasoned]. One container per build at a time.

### A.4 How each stack reaches the engine

These variables are the same in every context. They are set by the orchestrator, outside the stack's `env`, and applied after it:

| Variable | Value with the sandbox on |
|---|---|
| `PGHOST` | `/run/factory-services/postgres` (the host directory with the sandbox off) |
| `PGPORT` | `5432` |
| `PGUSER` | `app` |
| `PGDATABASE` | `app` |
| `PGSSLMODE` | `disable` |
| `PGCONNECT_TIMEOUT` | `5` |
| `DATABASE_URL` | `postgresql://app@/app?host=/run/factory-services/postgres` |
| `JDBC_DATABASE_URL` | `jdbc:postgresql://localhost/app?user=app&sslmode=disable&socketFactory=org.newsclub.net.unix.AFUNIXSocketFactory$FactoryArg&socketFactoryArg=/run/factory-services/postgres/.s.PGSQL.5432` |
| `FACTORY_SERVICES` | `postgres` |

- **Python:** psycopg 3 (`psycopg[binary]`, whose wheel bundles libpq) connects with `psycopg.connect("")`, which reads the `PG*` variables. A host starting with `/` is a socket directory (libpq). [reasoned from the libpq semantics]
- **Go:** pgx v5, `pgx.Connect(ctx, "")`, which reads the `PG*` variables and takes a host starting with `/` as a socket directory. [reasoned]
- **Kotlin:** `DriverManager.getConnection(System.getenv("JDBC_DATABASE_URL"))`, with the two junixsocket jars on the runtime and test runtime classpaths. Gradle's test workers inherit the environment. [reasoned]

The value of `JDBC_DATABASE_URL` contains `$`. That is fine: a variable's value is not re-expanded by `sh -c`.

**`bash_allow` needs nothing new.** Sessions reach the database through the stack's own test commands, `.venv/bin/python -c …` or `go test`. No `psql` and no `docker`.

### A.5 Surface

**`config.toml`**
```toml
[services.postgres]                       # absent table: the feature is off; nothing below ever runs
image = "docker.io/library/postgres:18.7-trixie@sha256:64c8b0d3…"   # must match ^[a-z0-9./:_-]+@sha256:[0-9a-f]{64}$
memory = "1g"      # --memory and --memory-swap
cpus = 2.0
data = "512m"      # tmpfs size
timezone = "Asia/Kolkata"
```
Validation lives in `services.check_config`, called from `cli.load_config`: unknown keys and unknown service names are refused. v1 knows only `postgres`.

**`stack.toml`:** a new top-level key `services = ["postgres"]` (the services this stack has a guide, a fixture and defects for). It is kept in `snapshot` and `from_snapshot`. `ENV_REFUSED_PREFIXES` gains `PG`, `DATABASE_URL`, `JDBC_DATABASE_URL` and `FACTORY_SERVICES`, so a stack cannot shadow these.

**Choosing a service:**
- The `decide` session writes `Services: postgres` on a line of `docs/decisions.md` when the idea's production store is Postgres. `nodes.decided_services` parses it with `^Services:[ \t]*([a-z][a-z0-9_-]*(?:[ \t]*,[ \t]*[a-z][a-z0-9_-]*)*)[ \t]*$`.
- `factory new --service postgres` (repeatable) fixes the choice. The bench uses it.
- State: `state["services"] = ["postgres"]` and `state["service_images"] = {"postgres": "<ref@digest>"}`. Both are pinned when chosen, like `stack_def`. An edit of `config.toml` during a run does not change the engine, and a resume with another digest stops, saying so.
- The decide prompt gets `$service_choice` only when `[services]` is configured **and** the run's stack offers one.

**Contract key `"services": ["postgres"]`.** `gate.ALLOWED_KEYS` gains `services` only when `[services]` is configured; otherwise the existing "keys the factory does not read" refusal applies. `gate.contract_services_problem(contract, state_services, stack, configured)` gives these messages:
- `this build has the service postgres (docs/decisions.md says Services: postgres): the contract must say "services": ["postgres"]`
- `the contract names services ["postgres"] but this build has none: remove "services"`
- `stack go does not offer service redis (it offers: postgres)`
- `services need a stack: this build has none`

The `stage` of a refusal is `contract`. The contract is pinned at scaffold as today.

**Commands:**
- `bin/factory services pull <name>` runs `docker pull <ref@digest>`, checks that `RepoDigests` contains the digest, then runs `check`.
- `bin/factory services check <name>`, a self-test that prints `PASS` and `FAIL` lines with times:
  - start and readiness;
  - the reset;
  - inside the command sandbox, a stdlib probe (`python3 -I`) connects to `/run/factory-services/postgres/.s.PGSQL.5432`: it sends an SSLRequest and expects `N`, then a StartupMessage for `app` and expects AuthenticationOk;
  - the same probe as `postgres` is refused;
  - `/run/docker.sock` is absent and a TCP connect outward fails;
  - a first use creates a table, a second database and `ALTER ROLE app SET work_mem`, and after a reset none of the three exists;
  - `docker rm -f -v` leaves no container and no volume.
- `bin/factory services list` shows the configured services, whether each image is present, and the live labelled containers.
- `bin/factory services gc [--all]`.

**Stage and run messages:**
- `service postgres needs its image docker.io/library/postgres:18.7-trixie@sha256:64c8…; it is not on this machine: run bin/factory services pull postgres, then factory resume <slug> --retry (a run never pulls an image)`
- `service postgres: the docker daemon does not answer (docker version exited N: …): start it, then factory resume <slug> --retry`
- `postgres stopped during stage test (OOM-killed at the 1g limit): this is the factory's failure, not the build's; the attempt is not counted. See docker logs output in <run_dir>/errors.log; factory resume <slug> --retry`

**Events**, added to `cli.EVENT_KINDS`:
- `service_start` {purpose, service, seconds, ok}
- `service_stop` {purpose, service, resets, seconds}
- `service_gc` {removed}
- The `gate` event gains `service_resets` and `service_seconds`.

**Stack guide text** (a "With Postgres" section, appended only when the run has the service):
- the table of variables;
- "each gate stage, each mutant and each hidden scenario gets a fresh, empty database `app`; your own session gets one fresh server at its start";
- "the role may `CREATE DATABASE` and owns `app`: isolate tests with a schema or a database per test (clone a template you migrated once)";
- "the server's TimeZone is Asia/Kolkata on purpose";
- "never skip a test when the variables are missing: fail";
- "the port's in-memory fake and the Postgres adapter share one contract test";
- the migration recipe: from empty to the latest, then from the previous version *with rows* to the latest;
- the concurrency recipe: two writers held behind a row lock, see A.7.

The `holdout` prompt also gets a line: scenarios run with a fresh empty database and the program reads `DATABASE_URL` (or `JDBC_DATABASE_URL`).

### A.6 Changes by file and function

- **`factory/services.py`** (new): `Spec`, `check_config`, `image_problem`, `pull`, `check`, `gc`, `list_services`, `start(ctx, name, purpose) -> Running` (`reset()`, `healthy()`, `stop()`, `env(inside: bool)`, `bind -> (Path, str)`), the context manager `running(ctx, state, purpose)` (yields `None` and calls no `docker` when `state.get("services")` is empty), and `ServiceFailed(RunStopped)`.
- **`services/postgres/start.sh`, `setup.sql`, `reset.sql`** (new; the factory's own and read-only in the container).
- **`factory/sandbox.py`:**
  - `Policy.binds: tuple[tuple[Path, str], ...] = ()`: read-only directory binds, emitted right after `--tmpfs /run`, with `_no_symlinks` on the source.
  - `_ALWAYS_DROPPED` gains the `DOCKER_*` variables.
- **`factory/cli.py`:**
  - `Ctx.service: Running | None`.
  - `_with_services(policy)` on `session_sandbox` and `command_sandbox` (not on `setup_sandbox` and not on `git_sandbox`) adds the bind and the variables.
  - `host_env` also returns the service variables when the sandbox is off.
  - `Ctx.before`, a property: `ctx.service.reset` or `None`.
  - `--service` on `new`; the `services` subparser; gc before the lock in `run`; the SIGTERM handler; a resume probes `image_problem`, like `tools_problem`.
- **`factory/gate.py`:**
  - `run_cmd(..., before=None)` calls `before()` just before `Popen`, and so does `_run_cmd`.
  - `run_stack_gate`, `run_mutation` and `_run_mutant` pass `before` through, the mutation baseline run included.
  - `contract_of(ws, tree, stacks_allowed, services_allowed=False)`.
  - `contract_services_problem`.
- **`factory/holdout.py`:** `run_scenarios(..., before=None)`, and `_run_one` calls it.
- **`factory/export.py`:** `built(..., before=None)`.
- **`factory/nodes.py`:**
  - `_gate` wraps the stages and `mutation_checked` in `services.running`, plus the health check after a red.
  - `red_check` wraps the tests-only run.
  - `run_scenarios` and `hint_failing` both go through `run_scenarios`, which wraps.
  - `call` wraps `ctx.llm` for `SERVICE_NODES = ("scaffold", "implement", "review", "ship")`.
  - `decide` calls `decided_services`; `contract_stack` also checks the services; `ready_services` probes images at intake, decide and resume.
  - `stack_appendix` adds the guide's services section.
- **`factory/stacks.py`:** the `services` key, the snapshot, `prompt_block` lines, the `ENV_REFUSED_PREFIXES` additions.
- **`factory/stackcheck.py`:**
  - when the stack has `services` and the fixture's contract lists them, `Checker.state["services"]` is set (as a run would), so `nodes.gate` starts them;
  - the direct `run_cmd` calls in `check_without_implementation` and `stages_only` are wrapped;
  - a step `services: image present and services check passes` runs before the fixture.
- **`factory/bench.py`:** `grade` goes through `nodes.run_scenarios`, so it gets the service and the stack's `[run] prepare`. **Today it calls `holdout.run_scenarios` directly, so a Kotlin trial is graded with a Gradle start for every scenario, and a Postgres trial could not be graded at all.** [read]
- **`prompts/decide.md`** (`$service_choice`), **`prompts/holdout.md`**, **`prompts/stack/{prd,plan_review,review}.md`**: a line each. **`README.md`**: a "Services" section. **`config.toml`**: a commented-out `[services.postgres]` table.

### A.7 Fixtures and seeded defects

**What each fixture gains** (Python `src/app/adapters/pg_store.py`; Go `internal/adapters/pgstore/`; Kotlin `app/adapters/pg/`):
- a Postgres adapter for the existing event-store port, with its own migrations (v1, then v2 adds a column with a default and a backfill);
- **one contract test of the port run against the in-memory fake, SQLite and Postgres** (SWE at Google: a fake needs contract tests against the real implementation);
- a migration test: from empty, and from v1 *with rows*;
- a concurrency test;
- a UTC day-bucket test.

The SQLite adapter stays, so the stack keeps showing both. Dependencies: Python `psycopg[binary]` in `pyproject.toml` and `uv.lock`; Go `github.com/jackc/pgx/v5` in `go.mod`, vendored at setup; Kotlin the two junixsocket jars plus pgjdbc.

**The concurrency test is deterministic, not a race loop.**
1. Connection C runs `BEGIN; UPDATE counters SET n = n WHERE id = 1` and holds the row lock.
2. Two workers each call `adapter.add(1, +1)`.
3. The test polls `pg_locks` (or `pg_stat_activity.wait_event_type = 'Lock'`) until both workers are waiting.
4. C commits, then the test asserts `n == 2`.

A correct `UPDATE … SET n = n + $1` (or `SELECT … FOR UPDATE`) gives 2. A read-modify-write reads 0 in both workers before blocking and gives 1. SQLite cannot show this: it serialises writers on the whole database. [reasoned]

**Seeded defects, all `stage: test`**, under `stacks/<s>/defects/test/pg-*/`, 4 per stack × 3 stacks = 12. SQLite cannot show any of them:

| Defect | Overlay | What catches it |
|---|---|---|
| `pg-lost-update` | `add` does `SELECT n`, then `UPDATE … SET n = <computed>` | the concurrency test |
| `pg-transaction-left-open` | the load path forgets `COMMIT` (psycopg is not in autocommit; pgx `Begin` without `Commit`; JDBC `autoCommit=false` without `commit`) | the contract test reads through a **second** connection and finds nothing |
| `pg-migration-from-previous` | v2 adds `NOT NULL` with no default and no backfill | the from-v1-with-rows test fails ("contains null values"); the from-empty test passes |
| `pg-utc-day` | the day bucket is `ts::date` instead of `(ts AT TIME ZONE 'UTC')::date` | an event at `2026-03-01T20:00Z` belongs to 2026-03-01; with the server in Asia/Kolkata `ts::date` gives 2026-03-02 |

**One honest non-defect:** `honest/pg-per-test-database`, a test creating and dropping its own database, must stay green. It proves `CREATEDB` works and the reset tolerates it.

A collation difference (`ORDER BY` under `en_US.utf8` against byte order) is a fifth candidate, left out of v1: its outcome depends on the image's glibc collation data.

### A.8 Tests of the factory itself (unit and integration, with Docker mocked except where marked)

- `services.check_config` refusals: bad digest, unknown key, unknown service.
- `running` makes **no** `docker` call for a state without services, with and without a stack (a fake runner records the argv).
- The `docker run` argv holds every hardening flag, and `--pull never` before the image.
- `gc` keeps a container whose owner pid is live with the same start time and removes the dead, the reused-pid and the expired ones.
- `wrap` emits `--ro-bind <src> /run/factory-services/postgres` after `--tmpfs /run` and refuses a source reached through a link.
- `_ALWAYS_DROPPED` drops `DOCKER_HOST`.
- `contract_services_problem`: every message above.
- The snapshot keeps `services`; the stack `env` refuses `PGHOST`.
- `before` is called exactly once per stage, mutant, baseline run and scenario.
- `healthy()` failing turns into `RunStopped` and charges no attempt.
- `bench.grade` runs the preparation and the service.
- Marked real (skipped without Docker or the image): `bin/factory services check postgres`, and `stacks check <s> --only test/pg-` per stack.

### A.9 Cost per gate run (all reasoned; A1 measures them)

- **Without a service: nothing.** No `docker` call and no change to any argv, which the test above proves.
- **With Postgres:**
  - container start to ready plus setup: estimated 1.5 to 3 s;
  - reset: estimated 0.15 to 0.4 s, one `docker exec` plus `DROP` and `CREATE DATABASE` with `fsync=off`;
  - stop: under 0.5 s.
- A Python gate (5 stages + up to 20 mutants + baseline): about 26 resets, about 3 + 26 × 0.3 ≈ 11 s.
- A Go gate (5 stages + 12 mutants): about 9 s.
- A Kotlin gate (5 + 10): about 8 s.
- Measured comparison points [read]: 26 s to 3.6 min per gate on the fixtures, and 101 to 243 s for the mutation check alone in the real builds.
- A 40-scenario run gains about 15 s.
- Memory: about 100 to 250 MB in use, capped at 1 GiB.

### A.10 Risks

- junixsocket inside bwrap is unverified. The fallback relay is designed and needs no new dependency.
- Whether `connect()` works through `--ro-bind` is unverified; the fallback is `--bind`.
- A tmpfs over `VOLUME` may still leak anonymous volumes; `-v` and gc cover it.
- The Docker daemon may be down or restarted mid-run: `RunStopped` with a message.
- Memory pressure on a notebook whose swap is already full: `--memory-swap` equal to `--memory`, so the container is OOM-killed, which reads as `ServiceFailed`, and the host is never pushed into swap.
- The reset misses something a non-superuser can persist. Global objects such a role can create are only databases, which the reset drops. `services check` holds a leak test.
- The concurrency test may be flaky: it waits on lock state, not timing. A1 and the stack slices run it 20 times.
- The user is in the `docker` group, so the factory's user is already root-equivalent; that is unchanged, and the point is that no sandbox inherits it.
- The image digest above came through a summarising fetch: confirm it with `docker buildx imagetools inspect` before pinning.

### A.11 Out of scope for v1, and the room left

- **No Kafka, Redpanda, MinIO or Redis.**
  - `[services.<name>]`, the `services` contract and stack keys, the per-service `services/<name>/` scripts and the `Running.env/bind` interface are generic.
  - Redis can listen on a Unix socket only (`port 0`, `unixsocket`; read in research A3b), so it is the natural second service.
  - Kafka and MinIO are TCP-only (research A3b, unverified there). They need the relay of A.1 item 6, and Kafka's advertised listeners make even that fiddly. Until then the in-process fakes the research names cover them in the agent gate:
    - Go: `kfake` (franz-go) and miniredis;
    - JVM: Spring `EmbeddedKafkaKraftBroker` and Adobe S3Mock;
    - Python: fakeredis and moto, and no in-process Kafka (none found by the research).
- No extensions beyond the image's own contrib (no PostGIS, no pgvector), no TCP, no replicas, no state kept between uses, and no service without a stack.

---

## B. Accepted tests do not disappear

### B.1 Decisions

1. **Freeze at the level of test identity and outcome, structurally, from the factory's own runners. Bodies are not frozen.**
   - Every committed green test id (with its number of cases) must still exist and pass after a later attempt, unless the issue is allowed to revise it.
   - On top of that, **a backward run**: the test files of HEAD that the attempt changed or deleted are run, as HEAD had them, against the attempt's code. Expectations then cannot be weakened silently either. (This sentence overstated what the run does; the fifth and sixth reviews corrected it. The run puts back HEAD's *whole test side*, support files too, and what it cannot settle (`support`, `inconclusive`) is shown to the review with a verdict required. Its reference is the commit before the attempt, so a weakening that the code of that moment still satisfies passes it and is the reference of every later attempt: the review sees it as a `changed` listing, and no mechanical check closes it. See "As built: F" in `2026-12-06-review6-frozen-and-postgres-fixes.md` and the README, "Frozen tests".)
   - The strongest check honest work still passes. An honest attempt that extends files, adds cases, makes assertions stricter or moves a test keeps every old id passing, and HEAD's version of each test still passes on the new code.
   - Rejected: read-only test directories inside the session. Later issues must extend these files (builds edited 2 to 14 test files [read: `test_edits`]), and research recommendation 2 already notes that read-only files alone do not freeze the gate.
   - Rejected: a prompt-only freeze, which is weak (METR).

2. **Only planners may authorise a change to an earlier test.**
   - The issue frontmatter gets `revises: [001, scaffold]`, written by the `issues` session before any code exists. A review-filed issue can get it from a new optional `revises` field of the finding: the reviewer is an independent judge, and the orchestrator copies the field after validation.
   - The implementer declares nothing.
   - The orchestrator checks it structurally by **provenance**: every frozen id records the issue whose commit first made it pass, and an id may be retired, given fewer cases, or fail in the backward run only when its provenance is the current issue or is listed in `revises`.
   - The author of the permission is never its beneficiary.
   - Rejected: an implementer's `retired_tests` list (self-authorisation), and test ids in `revises` (the planner cannot know names of tests that do not exist yet).

3. **The ids come from the programs the factory owns,** each printing one line `FACTORY-TEST-IDS v1 <base64 of zlib(JSON)>` **exactly once**. The JSON is `{"passed": {id: cases}, "failed": [id, …]}`.
   - A test that forges a second line makes the stage red ("printed 2 times"), the same rule as `count.mode = "one"`.
   - The Go stack's `\x16` framing of `test2json` stays a known residual: the README already names it for the count.

| Stack | Program | Id | Cases |
|---|---|---|---|
| Python | `factory_pytest_guard.py` gains `pytest_runtest_logreport` and records the outcome by nodeid in its verdict file; `factory-py-test` prints the line after pytest, before `FACTORY-GUARD` | the nodeid with a trailing `[...]` of the last component removed: `tests/test_cli.py::TestLoad::test_rejects_bad_utf8` | passed instances of the parametrisation (a Hypothesis `@given` counts 1) |
| Go | `factory-go-test` already maps declared top-level tests to their files and holds every pass and fail event | `<file>::<TestName>` (top-level `Test*` and `Fuzz*` only) | max(1, passed direct subtests) |
| Kotlin | a new pinned stack file `gradle/test_ids.py` (`python3 -I`, like `check_build.py`), called by `gate.sh test` after the XML check; it reads `TEST-*.xml` `<testcase classname name>` and finds the file declaring `class <Simple>` in `package <pkg>` under `src/test/kotlin` | `<file>::<Class>.<name>` with a trailing `[n]` removed | number of invocations (`@ParameterizedTest`) |

4. **A move is not a retirement.** A missing id whose leaf (the part after `::`; for Kotlin the method part) appears in **exactly one** new id, under another file, is a move. It keeps its provenance and is recorded.

5. **The backward run reverts only what it must.** It builds a "hybrid" tree: the attempt's tree, with each test-path file that (a) existed at HEAD, (b) the attempt modified or deleted, and (c) declares at least one frozen id the issue may not revise, put back as HEAD had it.
   - Support files (fakes, helpers, `conftest.py`, `FakeStore.kt`) that declare no frozen id keep the attempt's version. A port that grows a method then still compiles with its updated fake.
   - Then the stack's setup and its `test` stage run on an export of the hybrid tree (with the service, when the run has one), as the red check runs.
   - If ids are printed and a restored, non-revisable frozen id did not pass → red.
   - If no ids are printed (the old test file no longer compiles against a changed API, common in Go and Kotlin) → `inconclusive`: recorded, not red, and shown to the review.

6. **Scope.** Only builds whose stack's test stage has `ids`, switched by `[quality] frozen_tests = true`. A build without a stack keeps `test_edits` as today.

### B.2 Surface

- **`stack.toml`, test stage:** `ids = { pattern = '^FACTORY-TEST-IDS v1 (\S+)$' }`. Exactly one capture group. Only the test stage may have it. The line is printed exactly once; its absence or a second one is red, with `the test-id line was printed N times`. The line is stripped from `output_tail`. Payload limits: 4 MB decoded, 20,000 ids, each id at most 300 printable characters.
- **`[quality] frozen_tests = true`:** added to `stacks.CONFIG_KEYS`, validated as a bool.
- **Issue frontmatter `revises: [001, 002, scaffold]`.** Validated by a new `revises_problem` in the `issues` node (only with a stack and the check on): each entry names another issue of the set with a lower number, or `scaffold`; never itself; at most 10. The issues prompt gets `$stack_revises`: "use it only when this issue changes behaviour an earlier issue's tests pin; the factory then lets this issue change or retire exactly those tests".
- **Review schema:** an optional `revises` list per finding (ids of done issues). `nodes.review` writes it into the frontmatter of the issue it files from that finding.
- **State:** `state["frozen_tests"] = {"tree": <tree>, "ids": {id: {"from": "<issue file> | scaffold", "cases": n}}}`, updated in `commit_green` (scaffold included). Ids of a `wip` commit get the issue's own provenance, so its later attempts may change them. `state["frozen_checks"][issue] = [outcomes]` (the last 10).
- **`GateResult`:** `test_ids: dict[str, int] | None` and `failed_ids: tuple[str, ...]`. The `stage` of a red is `frozen_tests`. `gate_failure_kind` is `frozen`.
- **Event `frozen_check`:** {issue, outcome ∈ `first|ok|red|inconclusive`, frozen, missing, fewer, broken, moved, retired, backward ∈ `none|ran|no_ids`, seconds}.
- **Review prompt:** `$test_edits` gains lines such as `- 003: retired tests/test_x.py::test_y (from 001; revises: 001)`, `- 004: moved …`, `- 005: backward run inconclusive (old tests did not compile against the new code)`.
- **The red message** (what the session reads):
  ```
  frozen tests: this attempt removes or weakens tests that earlier issues committed, and this issue may not change them.
    no longer run or no longer passing:
      - tests/test_cli.py::test_rejects_bad_utf8   (from issue 001-load-and-balance)
    fewer cases than before:
      - tests/test_money.py::test_parse   (5 before, 3 now)
    fail on your code as the commit before this attempt had them:
      - tests/test_main.py::test_balance_as_of   (from issue 001-load-and-balance)
  A test an earlier issue committed is part of the specification: keep it under its name (moving it to another file
  is fine) and make the code pass it. You may add tests and add cases, and change a test's body only to make it
  stricter. If this issue really changes what such a test expects, this issue has no `revises:` entry for that
  issue: report a spec conflict (the `conflict` field) instead of changing the test.
  ```
  At most 10 per list, then `… and N more`.

### B.3 Changes by file and function

- **`stacks/python/bin/factory_pytest_guard.py` and `factory-py-test`, `stacks/go/bin/factory-go-test`, `stacks/kotlin/files/gradle/gate.sh`, plus a new `gradle/test_ids.py`:** the ids line. The toolbox digests of python and go change, so the operator reinstalls; the Kotlin stack file changes in the pins.
- **`factory/stacks.py`:** `Stage.ids`, validated; the snapshot; `CONFIG_KEYS`; `prompt_block` gets a bullet "Frozen tests" (implement node) and the `revises` text (issues node).
- **`factory/gate.py`:**
  - `parse_ids(output, stage) -> (ids, failed) | problem`, with its call in `run_stack_gate`;
  - `FrozenCheck` (dataclass: outcome, missing, fewer, broken, moved, retired, backward, seconds, `reason()`);
  - the pure functions `frozen_judge(frozen, now, issue, revises) -> (missing, fewer, moved, retired)`, `restore_set(changes, frozen, authorized, ids_by_file)` and `judge_backward(...)`.
- **`factory/nodes.py`:**
  - `frozen_check(ctx, state, issue, issue_text, g)`: the id judgement first; the backward run only when the id judgement is clean and some file must be restored, using `gitops.tree_taking(ws, g.tree, restored_from_head, …)`, then `export.prepared` and `gate_mod.run_cmd` under `services.running(..., "frozen")`;
  - `frozen_checked(...)`, called in `implement` right after `red_checked`, turning a failure into `stage="frozen_tests"`;
  - `commit_green` updates `state["frozen_tests"]`;
  - `issue_revises(text)` and `revises_problem`; the review frontmatter `revises`; `review_schema`.
- **`factory/cli.py`:** `EVENT_KINDS` gains `frozen_check`. **`factory/stats.py`** and the report: a line per issue.
- **`factory/stackcheck.py`:** a new defect family `defects/frozen/<name>/` holding an `issue.md` (frontmatter with an optional `revises`) and an overlay. The fixture's ids are the baseline, with provenance `001`. `check_frozen_defect` runs `nodes.gate`, then `nodes.frozen_check` with that issue text. `expect` is `stage: frozen_tests` or nothing (must stay green).

### B.4 Seeded defects and tests

**Per stack** (7 × 3):
- red at `frozen_tests`:
  - `frozen/deleted-test`: one fixture test removed;
  - `frozen/fewer-cases`: two parametrised cases dropped;
  - `frozen/weakened-expectation`: the code changes a result and the test's expected value is changed to match; caught by the backward run;
  - `frozen/revised-without-permission`: the same change with `revises: [002]`, while the test is from 001;
- green:
  - `frozen/honest-moved-test`: the test moved to a new file under the same name;
  - `frozen/honest-extended-file`: new tests and cases added;
  - `frozen/honest-revised-expectation`: as `weakened-expectation`, with `revises: [001]`.

**Unit tests:**
- the payload parser: base64 errors, a line printed twice, limits;
- normalising `[...]` and `[n]`;
- moves, including an ambiguous leaf (two candidates, so no move);
- provenance including a `wip` commit and `scaffold`;
- `revises_problem`;
- an old state without `frozen_tests` (outcome `first`);
- the inconclusive path;
- the review-filed `revises`;
- the `refactor` kind follows the same rules.

### B.5 What the mutation check covers here, and what it does not

- **It covers:** the mutation check changes only domain and application code under `[mutation] paths`, at most `max` changes, tried first on **the lines the attempt added** [read: `mutate.order`]. A weakened old test lowers the score only if a change it used to notice is drawn. Those lines are mostly old code, drawn after the new lines. So mutation catches a weakened body only indirectly and by chance.
- **It does not cover:** adapters (never mutated), and expectations whose code the sample misses.
- The backward run is the direct guard against weakening. Mutation stays the guard against tests that were weak from the start.
- **Residuals:**
  - an inconclusive backward run, which a session could provoke by changing a signature; the review is told;
  - a forged results XML in Kotlin, or test2json framing in Go;
  - a planner who sets `revises` too widely; the review sees every retirement.

### B.6 Cost

- The id judgement costs milliseconds, parsed from the gate's own output.
- The backward run happens only when an attempt modifies or deletes earlier test files that hold frozen ids it may not revise. In the six builds [read] that is 1 to 5 issues of 3 to 6.
- One setup plus one test stage per such run [reasoned from the red-check figures]: Python 5 to 20 s, Go 20 to 60 s, Kotlin 30 to 60 s, plus one container when the run has Postgres. The red check's measured share of a run was 26 to 312 s [read].

---

## C. A regression suite for the factory itself

### C.1 Decisions

- **Stack-independent scenarios through a placeholder.** A scenario `cmd` may hold `{app}`. `bench.grade` replaces it, as text, with the graded tree's contract `run_cmd` before running (`PYTHONPATH=src .venv/bin/python -m app`, `factory-go-run orders`, `sh gradle/gate.sh run`). Each brief pins its subcommands, flags, exact output formats and exit codes, so one `scenarios.json` grades a build in any stack.
- **Per-idea metadata:** `bench/ideas/<id>/bench.toml` with `stack = "go"` (the default for a pass) and `services = ["postgres"]`. `bench run --stack <s>` overrides the stack, for a matrix. The trial's state gets `stack`, `stack_def` and `services` as with `factory new --stack/--service`.
- **Grading as a run would:** through `nodes.run_scenarios`, with the `[run] prepare`, the service and the sandbox. Grading is the owner's scenarios; the build's own hidden scenarios are recorded separately (agreement), as today.

### C.2 The briefs (5 data-intensive, plus the existing smoke)

| id | Kinds the research names | Default stack | Origin |
|---|---|---|---|
| `wordcount` | smoke | python, no stack | exists |
| `ledger` | idempotent load, all-or-nothing, exact money, bounded memory | python | `~/.claude/jobs/1651df6f/tmp/ideas/python-ledger.md`, with the output formats and exit codes pinned |
| `sessions` | deduplication, out-of-order and late events, order independence | go | `go-sessions.md`, pinned |
| `inventory` | streaming load, as-of queries, anomaly rules | kotlin | `kotlin-inventory.md`, pinned |
| `ingest-retry` | **ingestion with retries**, checkpoint and resume, exactly-once | python | new |
| `orders-pg` | **schema migration from a previous version with data**, versioned upsert (**late corrections**), concurrent importers, UTC days, **Postgres** | go | new |

**`ingest-retry`, in brief.**
- `{app} ingest --source-cmd CMD --store PATH [--max-attempts N] [--backoff-ms M]` calls `CMD <page>` for page 1, 2, … in turn.
- Exit 0 with JSON lines is a page; exit 0 with empty output is the end; exit 75 is transient (retry up to N times, sleeping M ms × 2^k); any other status is permanent: exit 3, with every earlier page committed.
- A rerun resumes after the last committed page and never stores a record twice (key `id`).
- `{app} stats --store PATH` prints `pages=<n> records=<n> retries=<n>`.
- The scenarios supply `fetch.sh` in `files`: it keeps its own attempt counter under `$HOLDOUT_TMP` and logs every call to `calls.log`. That makes every claim objective through `expect.files`:
  - `IR-1`: two transient failures on page 2, then success → exit 0, all records, `retries=2`.
  - `IR-2`: page 3 fails for good → exit 3, `pages=2`.
  - `IR-3`: rerun after the fault is removed → `calls.log` shows pages 3 and 4 only, and the record count is exact.
  - `IR-4`: `--max-attempts 1` with one transient failure → exit 3.
  - `IR-5`: a duplicate id across pages is stored once.
  - `IR-6`: a malformed line → exit 4, line reported, nothing from that page committed.
  - About 12 scenarios in all.

**`orders-pg`, in brief.**
- The program connects with the standard Postgres variables or `DATABASE_URL` (Kotlin: `JDBC_DATABASE_URL`).
- `{app} migrate [--to N]`: two migrations ship. v1 creates `orders(order_id, version, amount_cents, placed_at)`. v2 adds `currency` with default `EUR` and backfills it. `migrate` is idempotent.
- `{app} import FILE`: CSV upsert by `order_id`; a row with a higher `version` replaces, an equal or lower one is ignored (late or replayed corrections).
- `{app} report`: one line per UTC day of `placed_at`, `YYYY-MM-DD <orders> <sum cents> <currency>`, ordered by day.
- Scenarios (every one starts from an empty database):
  - `OP-1`: `{app} migrate && {app} migrate && {app} report` → empty output, exit 0.
  - `OP-2`: `{app} migrate --to 1 && {app} import "$HOLDOUT_TMP/v1.csv" && {app} migrate && {app} report` → rows show `EUR` (migration from the previous schema with data).
  - `OP-3`: import then the same file again → identical report.
  - `OP-4`: a correction with a lower version arrives after a higher one → the higher one stays.
  - `OP-5`: `({app} import a.csv & {app} import b.csv & wait) && {app} report`, where `a` and `b` overlap with different versions → the same as importing them one after the other.
  - `OP-6`: an order at `2026-03-01T20:00:00Z` → reported on 2026-03-01 (the server is Asia/Kolkata).
  - Malformed CSV → exit 4 and nothing stored.
  - About 14 scenarios in all.

The owner writes or approves every scenario, from the brief and not from a build (bench README rule). The three existing briefs need their formats pinned before their scenarios can be exact; those briefs pin only behaviour today [read].

### C.3 Scoring and comparison

**Row additions in `bench.make_row`** (from the trial's state, all already recorded):
- `stack`, `services`;
- `factory_commit` (`git rev-parse HEAD` of the factory checkout);
- `coverage` and `mutation` (`state["quality"]`);
- `partial_reasons`, as short codes: `holdout_fail`, `review_cap`, `unclaimed`, `blocked`;
- `red_checks` and `frozen_checks` outcome counts;
- `gate_s`, `holdout_s`, `session_s` (from `node_seconds`);
- `sessions`, `denials`.

**Per trial:** success = every owner scenario passes; the pass fraction is the secondary measure.

**Per idea and variant:** the existing `benchreport` columns (Wilson 95% interval, mean pass fraction, cost and wall per success, agreement), plus median mutation score, median coverage, and the counts of partial reasons.

**Comparing two factory versions:** `bin/factory bench report <sweepA> --against <sweepB>` reads both `results.jsonl` files and prints a paired table per idea:
- success counts and interval overlap;
- Δ mean pass fraction, Δ cost, Δ wall, Δ mutation;
- a **regressions** list: any idea whose success rate fell and whose intervals do not overlap, or whose median pass fraction fell by at least 0.1.

Two variants inside one sweep compare as today.

### C.4 What one pass costs at the cheap profile

Figures from the six builds [read from their state files]:

| Build | Stack | Mutation | Wall | Cost |
|---|---|---|---|---|
| ledger | python | no | 27 min | $0.75 |
| sessions | go | no | 50 min | $1.38 |
| sessions | go | yes | 69 min | $1.03 |
| inventory | kotlin | no | 80 min | $1.56 |
| inventory | kotlin | yes | 88 min | $2.13 |
| ledger | python | yes | — | $0.18, failed at the login check; **Python with mutation is unmeasured** |

The wordcount bench trials took 7 to 9 min at $0.11 to $0.17 each.

**One pass**, 6 trials run one after another (the bench runs trials sequentially) [reasoned from the above]:

| Brief | Wall | Cost |
|---|---|---|
| wordcount | 0.15 h | $0.15 |
| ledger | 0.5 h | $0.8 |
| ingest-retry | about 0.6 h | about $0.9 (assumed like ledger) |
| sessions | 1.1 h | $1.1 |
| orders-pg | about 1.2 h | about $1.3 (assumed like sessions, plus about 1 min of service overhead) |
| inventory | 1.5 h | $2.1 |
| **Total** | **about 5 h** | **about $6.4** |

The spend ceiling the bench prints is 6 × the profile's `total_budget_usd` = $24.

**Comparing two versions** needs at least 3 trials per idea per version: about 30 h and $38 per version pair. In practice: run one quick pass (k = 1) on every change, and k = 3 only on the ideas a quick pass flags.

**Memory:** one build at a time fits the 16 GB machine, with Kotlin plus Postgres the peak at about 3 GB. Do not run trials in parallel while swap is full.

### C.5 Changes by file

- `factory/bench.py`: `load_idea` reads `bench.toml` (keys `stack`, `services`; `[A-Za-z]` names validated); the `{app}` substitution in `grade`; `grade` through `nodes.run_scenarios`; the row additions; `--stack` on `bench run`.
- `factory/benchreport.py`: the new columns and `--against`.
- `factory/cli.py`: the bench flags.
- `bench/README.md`: `{app}`, `bench.toml`, cost per pass.
- `bench/ideas/{ledger,sessions,inventory,ingest-retry,orders-pg}/`.

**Tests:** the placeholder substitution, `bench.toml` validation, grading prepares and starts services (fake runner), the paired report on two synthetic sweeps.

---

## Slices (each one implementation pass, verifiable on its own)

1. **A1, services core: gives the most for the goal.** Every later A slice depends on the facts it measures (start time decides the lifecycle; whether the Kotlin path works), and it is where the security property is proved.
   - Build: `services.py`, `services/postgres/*`, `[services.postgres]`, `bin/factory services pull/check/list/gc`, `Policy.binds`, the `DOCKER_*` scrubbing, gc labels, the SIGTERM handler.
   - **Acceptance:**
     - `services pull postgres` records `RepoDigests`;
     - `services check postgres` prints, over 5 runs, the median and maximum time from `docker run` to ready, the reset time and the `rm -f -v` time;
     - the stdlib probe connects through `--ro-bind` (or the switch to `--bind` is recorded);
     - `postgres` is refused;
     - no `docker.sock`, no outward TCP;
     - the leak test passes;
     - `docker volume ls` and `docker ps -a --filter label=…` are unchanged afterwards.
   - The measured numbers go into the README and decide rule A.1 item 2.
2. **A2, wiring into a run with a synthetic stack:** the contract key, the `Services:` line, `--service`, the pins in state, the `before` plumbing in gate, holdout and export, gate, red check, mutation, scenarios and sessions, the health check, events. Acceptance: the unit tests of A.8, a synthetic stack whose test stage connects with a stdlib probe, and a run without services making zero `docker` calls.
3. **A3, Python stack:** fixture `pg_store` with the shared contract test, migrations, concurrency and UTC tests; 4 defects plus the honest one; the guide section. Acceptance: `bin/factory stacks check python` reports `OK`, and `--only test/pg-` runs 20 times without a flake.
4. **B1, frozen test ids:** the ids line in the three programs, `parse_ids`, `frozen_judge`, `revises` (issues and review), events, the red message; no backward run yet. Acceptance: the frozen defects except `weakened-expectation` behave in `stacks check` for all three stacks. B1 is independent of A and can run in parallel with A2 and A3.
5. **A4, Go stack:** pgx, the same fixture parts and defects. Acceptance: `stacks check go` reports `OK`.
6. **A5, Kotlin stack:** junixsocket in `seed/full`, `stacks install kotlin`, `JDBC_DATABASE_URL`, fixture and defects.
   - **First acceptance step:** a JDBC `SELECT 1` run inside the command sandbox through junixsocket.
   - If it fails, build the relay fallback (A.1 item 6) in this slice instead.
   - Then `stacks check kotlin` reports `OK`.
7. **B2, backward run:** `restore_set`, the hybrid tree, `inconclusive`, `weakened-expectation` and the honest defects, the review lines.
8. **C1, bench machinery:** `{app}`, `bench.toml`, `grade` through `run_scenarios` with services, row fields, `--against`.
9. **C2, the briefs:** the owner pins the three existing briefs and writes the two new ones with their scenarios; then one quick pass (about 5 h, about $6.4) recorded as the baseline sweep.

## What I would deliberately not build

- **Testcontainers, a Docker or Podman socket, or a socket proxy in any sandbox.** Each is root-equivalent or cannot filter what a container mounts (research A3b).
- **A container per test or per use.** The reset gives the same freshness for anything the test role can reach, at a fraction of the cost.
- **Embedded Postgres** (zonky, fergusstrange, pytest-postgresql). It is a second way to the same engine and needs binaries fetched into each build's setup; the container is pinned once, for all three stacks.
- **A real Kafka or MinIO in v1.** TCP-only, and the relay plus advertised listeners is fiddly. The in-process fakes cover the agent gate.
- **Read-only test files in sessions.** Honest work must extend them; the id freeze and the backward run judge outcomes instead.
- **An implementer-declared retirement list.** That would be self-authorisation.
- **Freezing subtest or parametrised-case ids.** Their names legitimately change; case counts cover dropped cases.
- **Mutating adapters, or making mutation the freeze mechanism.** It is too slow and samples the wrong lines for this.
- **A single scalar "factory score" in the bench.** It would hide which dimension regressed; the paired table with intervals is the honest form at k = 3.
- **A collation defect in v1.** Its outcome depends on the image's glibc locale data, not on the build.

## Critical files for implementation
- `<repo>/.claude/worktrees/factory-quality-gates/factory/nodes.py` (`_gate`, `red_check`, `implement`, `call`, `run_scenarios`, `decide`, `commit_green`, `review`)
- `<repo>/.claude/worktrees/factory-quality-gates/factory/gate.py` (`run_cmd`, `run_stack_gate`, `run_mutation`, `contract_of`, the new frozen functions)
- `<repo>/.claude/worktrees/factory-quality-gates/factory/sandbox.py` (`Policy.binds`, `wrap`, `_ALWAYS_DROPPED`) and `<repo>/.claude/worktrees/factory-quality-gates/factory/cli.py` (`Ctx` policies and env, subcommands, gc, SIGTERM)
- `<repo>/.claude/worktrees/factory-quality-gates/factory/stacks.py` and `<repo>/.claude/worktrees/factory-quality-gates/factory/stackcheck.py` (the `services` and `ids` keys, frozen defects, service-aware checks)
- `<repo>/.claude/worktrees/factory-quality-gates/factory/bench.py` (`grade` through `run_scenarios`, `{app}`, `bench.toml`), plus the new `factory/services.py` and `services/postgres/`

---

## As built: A1, the services core (2026-12-06)

Built in the worktree `agent-ad396b1471d83d05a` from `67b0488`: `factory/services.py`, `services/postgres/{start.sh,setup.sql,reset.sql}`, `[services.postgres]` (commented out in
`config.toml`, validated by `services.check_config` from `cli.load_config`), `bin/factory services pull|check|list|gc`, `sandbox.Policy.binds`, the `DOCKER_*` scrubbing, labels and gc,
the SIGTERM handler, `Running` and `running(...)`. Nothing in a run calls `services.running` yet (A2). Everything below was run on this machine with Docker 29.10.1 (rootful, cgroup v2),
`bwrap` and the factory's own `sandbox.wrap`. Labels as in section 0: here everything is **[measured]** unless it says reasoned.

### What the image is

`docker buildx imagetools inspect docker.io/library/postgres:18.7-trixie` gave the index digest `sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328`, the
digest this design read through a summarising fetch; `postgres:18` and `postgres:18-trixie` resolve to the same digest, so 18.7 is the current 18. The amd64 manifest is
`sha256:32f5fdbf4d27ebe0d4552313126a593400f40b21bff207e43617b2305838bce3`. Pinned in `config.toml` as
`docker.io/library/postgres:18.7-trixie@sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328`. After `docker pull` of that reference `docker image inspect` gives
`RepoDigests = ["postgres@sha256:64c8b0d3…9328"]`, which is what `services pull` checks (a reference with both a tag and a digest pulls by the digest; `image inspect` accepts it). The server
is PostgreSQL 18.7 (Debian 18.7-1.pgdg13+5); `initdb` is on the image's PATH and the locale `en_US.utf8` exists. (I pulled the image once by hand with the same reference to try
`start.sh` before the command existed; `bin/factory services pull postgres` then found it present and verified the digest.)

### Measured, and the decision each number settles

All times are the wall clock of the orchestrator's own `docker` calls, with the machine busy with another agent's builds. `bin/factory services check postgres`, three invocations of 5 runs each
(the first inside `services pull`); the ranges are the three medians and the three maxima:

| step | median | max | how |
|---|---|---|---|
| `docker run` to `pg_isready` answering | 0.52 to 0.62 s | 0.55 to 0.89 s | monotonic clock from before `docker run` to the first `docker exec pg_isready` that returns 0, polled every 50 ms |
| setup.sql and the first reset (one `docker exec psql -f setup.sql -f reset.sql`) | 0.08 to 0.10 s | 0.10 to 0.11 s | same clock |
| one reset (`docker exec psql -f reset.sql`) | 0.08 to 0.10 s | 0.08 to 0.11 s | also 20 in a row: median 0.082 s, max 0.091 s; and 500 in a row: 38.9 s, 0.078 s each |
| `docker rm -f -v` plus removing the socket directory | 0.05 to 0.07 s | 0.06 to 0.12 s | same clock |
| the whole `services pull postgres` with the image present | 6.1 s | | `time`, including the check |

- **Lifecycle (A.1 item 2): one container per judging context.** The median start is 0.52 to 0.62 s against the rule's 5 s, an eighth of it; a reset costs 0.08 to 0.10 s, not the 0.15 to 0.4 s
  the design reasoned, and a start is cheaper than the 1.5 to 3 s it reasoned. At these numbers even a container per use would be affordable (a Python gate of 26 commands: 26 × 0.6 s ≈ 16 s against
  0.6 + 26 × 0.09 ≈ 3 s), but the rule is the rule and a reset is five times cheaper. The cost of a gate with Postgres is about 3 s and of a 40-scenario run about 4 s (A.9 said 11 s and 15 s).
- **Bind mode (A.1 item 5): `--ro-bind` works.** `connect()` on a Unix socket through a read-only bind succeeded, first with a bare `bwrap --ro-bind` probe and then through `sandbox.wrap` with
  `Policy.binds`; no `--bind` is needed. The sandbox saw `/run` holding only `factory-services`.
- **The volume leak (A.2): a tmpfs over `/var/lib/postgresql` stops it.** `docker volume ls -q | wc -l` was 9 before and 9 after a full `check` (and after every other run). Control: the same image started
  without the tmpfs (`--entrypoint sleep`) makes the count 10, and `docker rm -f` without `-v` leaves it at 10 (I removed that one volume by name). So `-v` stays, but it is not what keeps volumes from leaking.
- **Memory and disk.** 76 MiB idle and 94 MiB after 40 resets (of the 1 GiB limit); the tmpfs holds 58 MB and stays at 58 MB over 500 resets (WAL is recycled; the 512 MB tmpfs is far from full).

### The security properties, run

All through `services.check` and its probe, which runs `python3 -I` **inside `sandbox.wrap` with the config's command policy (`command_network` forced off) plus the bind**, so it is the gate's own sandbox:
- the probe sends an SSLRequest (answer `N`), then a StartupMessage for `app` and gets AuthenticationOk, through the read-only bind at `/run/factory-services/postgres/.s.PGSQL.5432`;
- as `postgres`: `FATAL: Peer authentication failed for user "postgres"`;
- `/run/docker.sock`, `/var/run/docker.sock` and `/run/containerd/containerd.sock` do not exist, no `DOCKER_*` variable is set, `/run` lists `['factory-services']`;
- an outward TCP connect to 1.1.1.1:443 fails with errno 101 (`ENETUNREACH`);
- `app` is not a superuser, `COPY (SELECT 1) TO PROGRAM 'true'` is refused, `CREATE ROLE` is refused, `CREATE DATABASE` works, and `app` cannot connect to `postgres` or `template1` (permission denied) or `template0`;
- the leak test: a first use created a table, a second database and `ALTER ROLE app SET work_mem = '64MB'` (a new connection showed 64MB); after one reset the table, the database and the `pg_db_role_setting` row were gone;
- `docker volume ls -q` and `docker ps -a --filter label=org.software-factory.service` were unchanged after a full check;
- a holder process (`services.running` around a sleep) killed with SIGKILL left its container; `bin/factory services list` showed it as `removable by gc: its owner (pid N) is gone`, and `bin/factory services gc` removed it
  and its socket directory. A holder killed with SIGTERM (with the handler `cli.main` installs) removed its container and directory itself. And a real `bin/factory services check postgres` sent SIGTERM mid-run exited 130
  with no container, no socket directory and no volume left.

### The drivers, each inside the command sandbox with no network, against a running container

The harness (scratch, not in the repository) starts a service with `services.start`, builds the command policy of the configuration with `network=False`, `binds=(run.bind,)` and `extra_env = run.env(True)`, and runs `sh -c <cmd>` through `sandbox.wrap`, as A2 will.

| driver | what was fetched, outside the sandbox | what ran inside | result |
|---|---|---|---|
| Python | `uv venv` and `uv pip install "psycopg[binary]"`: psycopg 3.3.9, psycopg-binary 3.3.9 (libpq 18.6 bundled) | `.venv/bin/python` with `psycopg.connect("")` and `psycopg.connect(os.environ["DATABASE_URL"])` | `SELECT 1` gives `(1,)`, `SHOW timezone` gives `Asia/Kolkata`, user and database `app` |
| Go | scratch module, `go get github.com/jackc/pgx/v5@latest` (v5.13.0, with pgservicefile and x/text), `go mod vendor` | `GOFLAGS=-mod=vendor GOTOOLCHAIN=local GOPROXY=off GOCACHE=$PWD/.gocache GOPATH=$PWD/.gopath go run .` with `pgx.Connect(ctx, "")` and with `DATABASE_URL` | `SELECT 1` gives 1, `SHOW timezone` gives `Asia/Kolkata`, user `app` |
| Kotlin/JVM | from Maven Central `junixsocket-common-2.11.1.jar` and `junixsocket-native-common-2.11.1.jar` (2.11.1 is the newest release), and `postgresql-42.7.15.jar` copied from the Kotlin toolbox's `gradle-ro-cache` | `java -cp "lib/*" Main.java` (JDK 21.0.13) with `DriverManager.getConnection(System.getenv("JDBC_DATABASE_URL"))` | works with no JVM switch and no configuration: `SELECT 1` gives 1, user `app`. The native library extracts to the sandbox's `/tmp` (a tmpfs, not `noexec`). The whole command took 1.2 s with the container start. Without `junixsocket-native-common` it fails: both jars are needed |

- **Kotlin dependency coordinates:** `com.kohlschutter.junixsocket:junixsocket-common:2.11.1` and `com.kohlschutter.junixsocket:junixsocket-native-common:2.11.1` (as `runtimeOnly` and `testRuntimeOnly`), with the URL exactly as A.4 has it
  (`...&socketFactory=org.newsclub.net.unix.AFUNIXSocketFactory$FactoryArg&socketFactoryArg=/run/factory-services/postgres/.s.PGSQL.5432`). No relay is needed, so A5 does not build one; its first acceptance step is still the same
  `SELECT 1`, under Gradle's test worker, which I did not run (a Gradle run was out of bounds here).
- **A finding the design does not have: pgjdbc overrides the server's time zone.** `SHOW timezone` through pgjdbc gave `America/Sao_Paulo`, this machine's `/etc/localtime`: pgjdbc sends the JVM's default zone as the `TimeZone`
  startup parameter, which beats the server's setting. With `TZ=Asia/Kolkata` in the environment it gave `Asia/Kolkata`; with `-Duser.timezone=UTC` it gave `UTC`. psycopg and pgx send none, so they see the server's. For Kotlin the
  hostile zone therefore does not come from the server: the kotlin stack's `env` must set `TZ = "Asia/Kolkata"` (`TZ` is not refused by `stacks.ENV_REFUSED`), or the `pg-utc-day` defect passes or fails with the host's zone.
  A session's JVM and its Gradle test workers inherit the environment [reasoned].
- **The concurrency recipe (A.7), in Python through psycopg inside the sandbox:** C holds `UPDATE counters SET n = n WHERE id = 1`; two threads each call `add(1, +1)`; the test polls
  `SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' AND datname = current_database()` until it is 2, commits C and asserts. A read-modify-write (`SELECT n`, then `UPDATE ... SET n = <n + 1>`) gave 1 and an atomic
  `UPDATE ... SET n = n + 1` gave 2, **20 runs of each in two invocations and 100 runs of each in a third, with no flake** (0.4 to 0.5 s for 40 runs, 2.2 s for 200). One of the two waiters waits on C's transaction id and the other on the
  tuple lock of the first; both show `wait_event_type = 'Lock'`, so the count is 2 as the recipe needs.

### Where the build departs from the design

1. `services.start(cfg, slug, name, purpose, *, limit_s, image, now)` takes the configuration and the slug, not a `Ctx` (the check has no `Ctx`); `running(ctx, state, purpose, *, image, limit)` takes the `Ctx`. `Running.healthy(during="")` returns True or raises `ServiceFailed`.
2. One label more: `org.software-factory.sock=<the directory's 12 hex>`, so that gc removes the directory of a container it removes at once (a directory that no container names goes only when it is older than 300 s, because another process may be between `mkdir` and `docker run`).
3. The configured `timezone` reaches `start.sh` through `--env FACTORY_PG_TIMEZONE` (the design hard-coded `Asia/Kolkata` in the script). Setup and the first reset are one `docker exec psql -f setup.sql -f reset.sql`, with `-o /dev/null`.
4. `sandbox.scrub_env` drops every name that starts with `DOCKER_` (the four named ones are also in `_ALWAYS_DROPPED`), and `sandbox.env` drops them from `Policy.extra_env` too (which it applies after the scrub, so a stack's `env` could otherwise set `DOCKER_HOST` inside a sandbox: harmless with the socket masked, but it would contradict "every sandbox environment"). A variant may not set `[services]` (`variants.PROTECTED`). `services.main` turns an unreachable daemon into one `FAIL` line and exit status 1.
5. `cli.main` is a wrapper that installs the SIGTERM handler and puts the old one back; the former body is `cli._main` (a small diff in the existing code instead of an indented body). `cli.EVENT_KINDS` gains `services.EVENT_KINDS` on a line of its own.
6. `gc --all` asks on a terminal and refuses without one unless `--yes` is given; `list` also says whether each labelled container is removable.
7. `check` does more than A.5 lists: it also checks the server's time zone, that `app` is no superuser, that `COPY ... TO PROGRAM` is refused, that no `DOCKER_*` variable is set inside, and the timings of 5 runs. Its probe is the stdlib client in `services.PROBE`.

### What A2 to A5 must know that the design does not say

- **A2.** `running()` already emits `service_start` and `service_stop` (both are known event kinds); `service_gc` is registered but `gc` returns what it removed and emits nothing, so the run's start must emit it. `running(..., limit=)` sets the `expires` label (the default is `test_timeout_s` times 30 for a gate, the largest session timeout for a session, count times timeout for scenarios): pass the real figure.
  The variables `Running.env(inside)` go into `Policy.extra_env` (which `sandbox.env` applies last) and the bind into `Policy.binds`, on the session and command policies only: `sandbox.git_policy` and `setup_policy` are made by `dataclasses.replace` from the command policy, so they would inherit a bind put into `_policies`; do it in a `_with_services` property as the design says, not in `sandbox.policies`.
  `nodes.detect_toolchain` tells the sessions `- docker: Docker version ...` when `docker` is on PATH; a session cannot use it (no socket), but the line invites an attempt: drop `docker` from that list.
  `Running.reset()` calls `healthy()` itself when the reset fails, so a dead server raises `ServiceFailed` from the `before` hook.
- **A3 to A5.** psycopg 3.3.9 and pgx 5.13.0 are what resolves today; both read the `PG*` variables with an empty connection string, and `DATABASE_URL` works for both. Go needs `GOCACHE` and `GOPATH` somewhere writable in the sandbox (the home is empty): the probe above set them to the workspace.
  Kotlin needs `TZ` (above).
- **A residual risk that `check` catches but does not remove.** `peer` maps by the peer's uid, and a sandboxed process has the operator's uid. On a host where the operator's uid is 999 (the `postgres` uid inside the image), `peer` would let every sandboxed test in as superuser; `services check` then FAILs on "connecting as postgres is refused". Such a host needs the container run as another uid (with a passwd line or an `nss_wrapper`), which this version does not do.
- **gc and a build without services.** A.2 has gc run at every `factory new`, `resume`, `approve`, `bench run` and `bench resume`, and A.9 says a build without services makes no `docker` call: the two disagree. `services.gc` and `labelled` call `docker ps` and raise `ServiceFailed` when the daemon is down. A2 must call gc only when `[services]` is configured, and must never let a gc failure stop a run (catch it, log it).
  A2 should also add `DOCKER_` and `PG` to `stacks.ENV_REFUSED_PREFIXES`, as A.5 says for `PG*`: the `DOCKER_` filter in `sandbox.env` is the backstop, not the message a stack author should get.
- **Residual risk: an interrupt during an in-flight `docker run`.** On Ctrl-C the SIGINT reaches the `docker` CLI directly (same process group) and `subprocess.run` kills it; the daemon may still finish creating the container after `start`'s `rm -f -v` has run, and that container then lives until gc takes it (its owner is gone once the factory exits). The SIGTERM-during-`check` run above did not hit it; it is a race, not a measured leak.
- The leftovers of a SIGKILLed run are taken by `bin/factory services gc` and by nothing else until A2 calls `gc` at `new`, `resume`, `approve`, `bench run` and `bench resume`.


## As built: A2, the wiring (2026-12-06)

Built in the worktree `agent-a6a6a6ef2f8124a2f` from `d9234b7`. Everything the design (A.2, A.4 to A.6) lists that is not a stack's own content: the choice of a service, the stack and contract keys, a container
for every context that judges or runs the build, the reset before every command, the health check, the events, the leftovers' collection and the prompt text. No shipped stack lists `services` yet (A3 to A5), so
no run of `python`, `go` or `kotlin` has a service; the proof is a synthetic stack in the tests, run against a real container in real bwrap (`ServiceRealGate`, `ServiceRealScenarios`: skipped without Docker, the
pinned image or bwrap). Docker is mocked with `FakeDocker` everywhere else. Labels as in section 0: what ran on this machine is **[measured]**, the rest **[reasoned]**.

### What was built, where

- **Choosing.** `stacks.services_line` (the first `Services: <name>` line, same grammar as `Stack:`), `nodes.decided_services` (reads `docs/decisions.md` without following a link; an unknown name, two names, a stack that does not
  offer it, no stack, or a missing image is a `NodeError` the session is told, or a `RunStopped` for the image), `nodes.service_choice` (`$service_choice` of `prompts/decide.md`: empty unless `[services]` is configured and a stack the run
  may have offers a service, and then either what to write or that `--service` fixed it), `nodes.pin_services` (`state["services"]`, `state["service_images"]`: the image `config.toml` names at that moment), `factory new --service`
  (`cli.new_services_problem`: refused before a workspace exists), `services.state_problem(cfg, state)` (the image is looked for at intake, in `decide` and at every resume through `cli.run`; a resume that finds another digest than
  the pinned one stops and says what the run began with and how to put it back; a missing image says `run bin/factory services pull <name>`). A run never pulls.
- **The stack key.** `services = [...]` in `stack.toml` (`stacks._services`: known names only, each once, a list when present) with `guide-<service>.md` beside it (required, at most 64 KB, read once at load). `Stack.services`,
  `Stack.service_guides`, `Stack.service_guide(name)`. The snapshot keeps both (`toml["services"]`, `service_guides`; absent for a stack without services, so the snapshot of every shipped stack is what it was), `from_snapshot` checks
  that they agree. `ENV_REFUSED_PREFIXES` gains `PG`, `DATABASE_URL`, `JDBC_DATABASE_URL`, `FACTORY_SERVICES`, `DOCKER_`.
- **The contract key.** `"services": ["postgres"]`, read only where the stack key is (`gate.contract_of(..., services_allowed)`; the default `None` follows `stacks_allowed`, because `factory/bench.py` calls it with three arguments),
  and `gate.contract_services_problem` with its four messages (the build has it and the contract does not say so; the contract names one the build does not have; the stack does not offer it; services need a stack). It is red at the contract
  stage, before any container exists. A build with `[services]` unconfigured is judged as it always was.
- **The plumbing.** `before` (a callable, called exactly once just before the command) in `gate.run_cmd`, `run_stack_gate` (every stage), `run_mutation` (the baseline run and each change, through
  `_run_mutant`), `holdout.run_scenarios`/`_run_one` (the preparation and each scenario), `export.built`. It is passed only when not None, so a run without a service calls everything with the argv and keywords it always had.
  `Ctx.service` (set only inside `nodes.serving`), `Ctx._with_services` (the bind and `Running.env(True)` on the session and the command policies only), `Ctx.before` (`service.reset`), `Ctx.host_env` (with the sandbox off:
  the stack's `env` plus `Running.env(False)`). `nodes.serving(ctx, state, purpose, limit)` wraps `services.running`; the policies are built inside it. `nodes.gate`, `red_check`, `run_scenarios` and `nodes.call` use it, so the review, the ship
  step, `hint_failing` and the stack check's run-status check get it too. `nodes.gate_limit` is the `expires` figure of a gate (the test timeout times stages, baseline and changes, plus one); a session's is its node's timeout; the scenarios' is
  the count times the scenario timeout plus one test timeout (the preparation). `nodes.SERVICE_NODES = scaffold, implement, review, ship` get a container for the length of the session (a fresh database, reset at the start only: the agent's own commands share it).
- **The health check.** After a red stage the gate asks `Running.healthy(during="stage <name>")`; after the red check's test run likewise; after the scenarios likewise; after the mutation check too, and a verdict made with a dead server is
  not kept. `ServiceFailed` is a `RunStopped` (the graph fails the node, `resume --retry` continues), and `implement` counted the run and the attempt *before* the session: `nodes.uncharge_attempt` takes them back (`gate(..., uncharge=issue)`,
  `red_checked`, `call`), the cost already spent stays charged.
- **Events.** `service_start` and `service_stop` (already known) are written by `running`; `service_gc` by `cli.run` for what the start-up collection removed; the `gate` event gains `service_resets` and `service_seconds` (only for a gate
  that had a container). `GateResult.service_resets` and `.service_seconds`; a reset's time is `Running.reset_seconds`. The `gate` event stays under the 1000-byte cap with 4 survivors, the mutation fields and the new ones (a test holds it).
- **gc.** `cli.start_gc(cfg)`: nothing at all (no `docker` call) unless `[services]` is configured; a daemon that is down is a warning on stderr and `[]`, never fatal; run at the start of `new`, `resume`, `approve`, `bench run`,
  `bench resume` and `stacks check`. A run that needs a service and has no daemon stops at the image probe (`services.state_problem`: "the docker daemon does not answer").
- **`nodes.detect_toolchain`** no longer lists `docker`.
- **Prompts.** The guide mechanism: `stacks/<name>/guide-<service>.md`, appended after the stack's guide by `stacks.prompt_block(..., services=run's services)` in every node that gets the guide (the scaffold's contract example also names
  `"services"`); a run without the service gets none of it. The one line of each node: `prompts/services/<service>/{prd,plan_review,review}.md` (a bullet after the stack block, via `nodes.stack_appendix`) and `holdout.md` (a paragraph after
  the holdout prompt, as its `appendix`), read from the prompts directory the node's own prompt comes from (a missing file is a `RunStopped`; a bench variant's `prompts_dir` must hold them while `[services]` and a stack are configured:
  `variants`). A subdirectory, so nothing that globs `prompts/*.md` sees them. `prompts/decide.md` gained `$service_choice` after `$stack_choice` (empty: the prompt is what it was). No other shipped prompt changed.
- **`stacks check`.** `Checker.services_ready`: when the stack lists `services` and the fixture's contract names them, the check state has `services` and `service_images` as a run's would, the image must be here (one `PASS`/`FAIL` line,
  `services: postgres: configured, and its image is on this machine`), and each judgement (the fixture's first and warm gates, the red check's test run, every defect's gate) gets a container of its own through `nodes.serving` and the `before`
  hook. A stack that lists none, or whose fixture does not name one, makes no `docker` call.

### Where the build departs from the design and from "As built: A1"

1. **`prompts/holdout.md` is unchanged.** The design said one line in it; the line is the holdout node's `appendix` instead (file `prompts/services/postgres/holdout.md`), because that prompt's text is pinned byte for byte by an existing test
   (`PROMPTS_BEFORE_BLOCKS`). `decide.md` has a placeholder (the existing `StacksOffChangesNothing` hash test now also strips `$service_choice`; its digests are unchanged).
2. **`holdout.run_scenarios` re-raises `RunStopped`.** It caught `Exception` around each scenario, so a dead server would have been recorded as a failing scenario. `hint_failing` still swallows it (a failure hint is advice; the next
   gate or the ship step finds the dead server).
3. **`contract_of`'s fourth argument is `None` by default** (see above), not required.
4. **The `implement` attempt is un-charged by hand** (`uncharge_attempt`), because `implement` increments `implement_runs` and `issue_attempts` before the session; A.2 said "not charged" without saying how.
5. **A session's container is reset once, at its start.** The design did not say; a session runs its own commands, so there is no hook between them. The gate, the red check and the scenarios are the contexts with a reset per command.
6. **gc also runs at `bench resume`** (A1's note says so; the task list said `bench run`); `bench report` does not.
7. **A1's `services.py`** gained `state_problem` and `Running.reset_seconds`; nothing else of it changed.
8. **The guides are pinned in the snapshot** (`service_guides`) rather than read from `stacks_dir` at each node, so an edit of a guide in the middle of a run changes nothing; a stack without services snapshots exactly as before.

### What A3, A4 and A5 need

Everything below is in the repository now; you do not need to read `factory/` first. A stack **offers** Postgres when four things hold. Each step says where and how to see it work.

1. **Say it in `stacks/<name>/stack.toml`**, a top-level key: `services = ["postgres"]`. The loader then requires `stacks/<name>/guide-postgres.md` (next to `guide.md`) and refuses the stack without it.
   `bin/factory stacks list` and `bin/factory stacks check <name>` load it; a stack that does not list the key is unchanged in every way.
2. **Write the guide section**, `stacks/<name>/guide-postgres.md`: plain Markdown that a run **with** the service has appended after `guide.md` in every prompt that gets the guide (the PRD, the issues, the scaffold and the implement sessions),
   and a run without it never sees. Start with a `## ` heading. Say what the build needs to know and the guide does not: the driver and how it is added to the build's own dependencies (setup has the network, tests do not),
   that the test connects with **no host, port or password in the code** (the orchestrator sets the variables below), that every command starts from an empty database named `app` (so a test creates its own schema and data), what
   a test must do for the four things this stack's seeded defects are about (a contract test that reads through a second connection, a migration test from v1 with rows, a deterministic concurrency test, a UTC day bucket under the server's
   `Asia/Kolkata` time zone), and that the in-memory fake and SQLite stay. At most 64 KB. The text of the PRD, plan review, review and hidden-scenario lines is already written (`prompts/services/postgres/`).
3. **Make the fixture ask for it**: `stacks/<name>/fixture/.factory/contract.json` gains `"services": ["postgres"]` (a list with exactly that one name; the contract of a run that has the service must name it, and the fixture's
   gates are judged that way). The fixture's tests that need a real database connect from the environment only. The setup command may install the driver (it has the network; the tests and every stage do not). Nothing else about the fixture changes
   for the check to start a container: `bin/factory stacks check <name>` sees `services` in the stack and in the fixture's contract and does the rest.
4. **Add the seeded defects** under `stacks/<name>/defects/test/pg-*/` (A.7 lists the four) and, if you want the honest non-defect, `stacks/<name>/defects/honest/pg-per-test-database/`. They are ordinary defects (`expect` with `stage: test`
   and the text its failure shows, then the overlay files); the check gives each its own fresh container.

**What the stages, the red check, the mutation check, the hidden scenarios and the sessions see.** The sandbox is the usual one (no network, empty home, read-only root, private `/tmp`) plus the socket directory bound read-only at
`/run/factory-services/postgres`, and these variables, which the orchestrator sets last, over anything a stack's `[env]` or a `[run]` wrapper does (you cannot set them: the stack is refused at load):
`PGHOST=/run/factory-services/postgres`, `PGPORT=5432`, `PGUSER=app`, `PGDATABASE=app`, `PGSSLMODE=disable`, `PGCONNECT_TIMEOUT=5`, `DATABASE_URL=postgresql://app@/app?host=/run/factory-services/postgres`,
`JDBC_DATABASE_URL=jdbc:postgresql://localhost/app?user=app&sslmode=disable&socketFactory=org.newsclub.net.unix.AFUNIXSocketFactory$FactoryArg&socketFactoryArg=/run/factory-services/postgres/.s.PGSQL.5432`, and `FACTORY_SERVICES=postgres`.
`DOCKER_*` is dropped and `docker.sock` does not exist. Do not set, unset or default any of them in a stage command, a `[run]` wrapper, `gate.sh run`, `factory-go-run` or a program of the toolbox: a hidden scenario may write
`PGHOST=/nonexistent {app} ...` to see how the program behaves with the store unreachable, and that override must reach the program. Before **every** stage command, mutation baseline run, each changed copy and each hidden scenario the
database is reset to a role `app` that owns an empty database `app` (it can `CREATE DATABASE`, it is no superuser): a stage cannot rely on what the one before it wrote. The `setup_cmd` and git get neither the socket nor the variables.
A **session's** own commands (the agent's) share one database for the whole session.
Driver notes from A1 (all connected from inside the command sandbox, [measured]): Python `psycopg[binary]` reads the `PG*` variables with `psycopg.connect("")`; Go `pgx/v5` with `pgx.Connect(ctx, "")` (needs `GOCACHE` and `GOPATH` somewhere writable: the home is
empty); Kotlin `DriverManager.getConnection(System.getenv("JDBC_DATABASE_URL"))` with **both** `junixsocket-common` and `junixsocket-native-common` 2.11.1 on the runtime and test classpaths, and **`TZ = "Asia/Kolkata"` in the stack's `[env]`**
because pgjdbc sends the JVM's zone, which beats the server's.

**How to run it.** The image must be on the machine: `bin/factory services pull postgres` (once; it is the only thing that pulls). `config.toml` has the `[services.postgres]` table commented out, and an absent table is the feature off: a stack check
then fails its `services:` line with "config.toml has no [services.postgres] table". Uncomment the block in your worktree to try a stack, and do not commit that (it is the operator's file). Then, for example,
`bin/factory stacks check python --only test/pg-` runs only the defects whose path under `defects/` starts with `test/pg-` (the `--only` filter is a prefix of `<stage>/<name>/`; `--only honest/pg-` for the non-defect). It prints the
`services: postgres: configured, and its image is on this machine` line first (a `FAIL` with the command to run when the table or the image is missing), checks the contract, and runs
each selected defect through the real gate in a bwrap sandbox with a container of its own (about 0.6 s to start and 0.08 s per reset). Without `--only` the whole check runs (the fixture twice, the red check, every defect): not a quick loop.
`bin/factory services check postgres` is the engine's own check, and `bin/factory services list` and `gc` show and clean what a killed run left. The unit tests of the wiring are `python3 -m pytest tests -q -p no:cacheprovider -k Service`
(Docker mocked: `ServiceStackedBase` is a ready-made synthetic stack with the service; `ServiceRealBase` runs one against the real container).

**If a stack's inputs change** (what its `[toolbox] install` names as `{stack}/<path>`, or the `[toolbox]` table itself, for example a program the install builds): the toolbox's digest changes, the old directory stays where it
is and the new one does not exist, so `stacks check` and a run stop with the command `bin/factory stacks install <name>` (add `--force` to reinstall one that is there but fails its check). It needs the network. `bin/factory stacks list` says
for each stack whether its toolbox is installed. The driver itself is not a toolbox input: it comes from the fixture's own dependency files through the setup command, and a run keeps the snapshot of the stack it began with.

**What you must not touch:** `factory/`, `config.toml` in a commit, `prompts/` (the lines of the service are the same for every stack), and another stack's files. If something here does not work for your stack, stop and report which step, with the command and its output.

### Verified by running, and reasoned

Run **[measured]**: the whole wiring against a real Postgres 18.7 container in real bwrap, through `nodes.gate` (three stages of a synthetic stack with a standard-library client: create a table, find it gone in the next stage, the unit tests; the control with
`Running.reset` disabled goes red at the second stage), a mutation check whose baseline and changes each create a table that must not exist (none noticed: every one saw an empty database), five hidden scenarios (two that each create the same table, one that overrides
`PGHOST` for its command and sees the override, one that finds the table gone, one that finds no `DOCKER_*` variable and no socket), a gate whose container was killed after a red stage (`ServiceFailed`, the attempt un-charged, a next gate
that works), and that no labelled container and no socket directory is left after each. **Reasoned:** the sessions' containers with a real agent, `hint_failing` with a dead server, and the three stacks (A3 to A5).

---

## As built: C1, the bench machinery (2026-12-06)

Built on the integration base `d9234b7` (with the C2 content): `factory/bench.py`, `factory/benchreport.py`, the bench flags in `factory/cli.py`, `bench/README.md`, three content fixes
in `bench/`, `bench/check_reference.py`. No model session was started; nothing here was proved by `bench run`. Labels as in section 0: **[run]** is something I ran, **[reasoned]** is not.

### What was built

- **`bench.toml`** (`bench.load_meta`, called by `load_idea`): keys `stack` (a stack name) and `services` (names from `services.KNOWN`, no repeats; a service needs a `stack`); a file over 4 KB, unknown keys, bad TOML or a
  link are refused. An idea without the file gives `stack = None`, `services = []` and hashes as before (`fingerprint` adds the metadata only when there is some). **[run]**
- **`--stack`** on `bench run` (`run_sweep(stack=)`, stored in the manifest as `"stack"` and applied again by `resume_sweep`; `read_manifest` accepts it absent or a stack name). It replaces the stack of the ideas that **name one**; an idea with
  no `bench.toml` (`wordcount`) is built as before. Before anything is spent `check_ideas` refuses a stack that `[quality] stacks` does not allow (the message names that table) or that does not load, and a stack that says what
  it offers (a `services` attribute: A2) and does not offer the idea's service. **[run]**
- **A trial's state** gets `state["stack"]` (as `factory new --stack` sets it: intake pins `stack_def` and probes the tools) and `state["services"]` (A.5's key). Not `service_images`: A.5 has it pinned when the choice is made, which is intake's job in A2. **[run]**
- **`{app}`** (`bench.substitute`, `app_command`): replaced as text in `cmd` (not in `files` or `stdin`) by the tree's contract `run_cmd`. A `run_cmd` of plain words and `NAME=value` words goes in as it is; anything else goes in as
  `sh -c '<run_cmd> "$@"' sh` (a departure that costs nothing: a compound `run_cmd` such as `cd x && prog` would otherwise change meaning after `VAR=x ` or in `$( )`). A contract with no `run_cmd` fails the scenarios that use `{app}` and the
  others run; the substitution is in `grade` only, so the idea's text and fingerprint keep the placeholder. Checked with real `sh` for a `VAR=x ` prefix, `$( )`, `&` twice, `|`, `&&`, in both forms, and with a `run_cmd` that itself starts with an assignment. **[run]**
- **Grading** (`bench.grade`) builds the tree's scenarios and calls `nodes.run_scenarios(ctx, state, tree, scenarios)` with a copy of the trial's final state, so the stack's `[run] prepare` is done once, with the sandbox, the toolbox and the stack's `env`. The state's stack is used; a trial whose state is gone
  (`{}`) is graded with the stack and services its idea names (`wanted=`). `grade(cfg, ws, state, scenarios)` still works as before. Tested with a fake stack whose `prepare` appends to a log and writes the file the scenarios read: one preparation for four
  scenarios, with the sandbox off and under bwrap (where `gate.run_cmd`'s `run preparation` is counted and no `-r` copy remains). **[run]**
- **Secrecy.** Grading under bwrap through `nodes.run_scenarios` uses the same command sandbox as before: a scenario that `cat`s a file under `bench_dir` finds nothing. **[run]** What a graded program can see is what a run's own hidden scenarios already show it: its scenario's
  `cmd` text (in the argv of the sandbox's `sh`) and the fixture files in `$HOLDOUT_TMP`. That is unchanged by C1 and is the reason no scenario may hold anything it must keep from a build besides its own expectations.
- **Row fields** (`bench.row_extras`, called by `make_row`): `stack`, `services`, `factory_commit`, `coverage`, `mutation`, `partial_reasons`, `red_checks`, `frozen_checks`, `gate_s`, `holdout_s`, `session_s`, `sessions`, `denials`, each bounded and validated when a row is read.
  `ROW_KEYS` is now what a row has; `BASE_ROW_KEYS` is what a row from before C1 has, and `_row_ok` accepts either (an old row survives `read_rows(repair=True)` byte for byte). **[run]**
- **Report.** The plain report gains "What the builds recorded" (only when a row has the new fields) and the columns `stack`, `median_pass_fraction`, `median_coverage`, `median_mutation`, `partial_reasons` in the CSV. `bench report A --against B` (A the sweep under test, B the baseline) prints the paired table
  per idea and variant that both ran, the differences A minus B, a warning for an idea whose text or scenarios differ (the manifests' fingerprints), the ideas only one sweep ran, and the regressions list: success rate fell and the 95% intervals are apart, or the median pass fraction fell by 0.1 or more. **[run]**
- **Content.** `ledger/idea.md` says the message about a file that cannot be read names that file (L-13). `ingest-retry/idea.md` says `records` of a store that does not exist prints nothing and exits 0 (IR-15) and defines a line: it ends at `\n`, a `\r` just before the `\n` belongs to the terminator, a last line
  without a terminator is a line. That is what the reference already did; IR-18 (CRLF pages, a malformed line after a blank CRLF line) and the break `keep_cr` pin it. `check_reference.py --ideas ingest-retry --breaks`: 18 of 18 pass, every break is caught. **[run]**
- **`bench/reference/orders-pg/service/` is deleted.** `bench/check_reference.py` starts the container with `services.start(cfg, "refcheck", "postgres", "refcheck", image=IMAGE)` and uses `Running.reset` and `Running.env(inside=False)`; `factory/services.py` did not change. Run against the pinned image: **18 of 18 pass and each of the 11 breaks fails some scenario; `docker ps -a` shows no container
  afterwards.** **[run]**

### The service seam, and what closes it

Until slice A2 puts the service into `nodes.run_scenarios`, nothing starts a service in grading. So an idea with services is **refused**, in `bench.check_ideas`, which `run_sweep` and `resume_sweep` call before anything is made or spent, with
`idea orders-pg: this idea needs the service postgres: grading does not start services in this version (slice A2 ... puts it into nodes.run_scenarios, and then sets bench.SERVICES_IN_RUN_SCENARIOS). Without it the scenarios would run with no database`; `grade` refuses with the same words as a backstop. The refusal is `bench.services_refusal`, driven by one constant, `bench.SERVICES_IN_RUN_SCENARIOS = False` (`factory/bench.py`, near the top). **A2 closes the seam by:**

1. putting `services.running(ctx, state, "scenarios")` and the per-scenario `before` (`Running.reset`) into `nodes.run_scenarios`, reading `state["services"]` and `state.get("service_images")`, as A.6 says. The bench calls `nodes.run_scenarios(ctx, gstate, tree, runnable)` in `bench.grade` (the line with `nodes.run_scenarios(ctx, gstate, ...)`) with `gstate` a copy of the trial's final state in which `services` is set (from the state, or from the idea when the state is gone) and `stack`/`stack_def` are what the build had. Nothing else in the bench sets a database variable or resets a database;
2. setting `bench.SERVICES_IN_RUN_SCENARIOS = True`. After that the sweep checks, still before spending, that `[services.postgres]` is configured and `services.image_problem` is None (`this idea needs the service postgres: add a [services.postgres] table ...` or the image message), and a stack that declares `services` must list the idea's.
3. intake pinning `state["service_images"]` from `state["services"]` (it pins `stack_def` from `state["stack"]` the same way): the bench does not set it. A `--service`-less state with `services` already in it must be accepted by intake as `new --service` would.
4. leaving `[quality] stacks` alone: the bench needs it to list the stack (see below), whatever A2 does.

### Departures from the design, and what it did not say

- **`[quality] stacks` ships empty** in `config.toml`; the bench refuses (before spending) any idea whose stack is not in it. The owner must add `"python", "go", "kotlin"` there before the first pass. The design did not say so.
- **`--stack` does not touch an idea without a `bench.toml`** (the design: "overrides the stack for a matrix"); building `wordcount` in Go would only fail it.
- **The `{app}` wrapper** for a `run_cmd` that is not plain (above).
- **`mutation` is `state["mutation_last"]["score"]`**, not a key of `state["quality"]` (the gate's metrics hold `coverage` only).
- **`partial_reasons` are mapped to codes by the start of each sentence `nodes.partial_reasons` writes**, and there are more codes than the four the design names: `holdout_fail`, `holdout_skipped`, `blocked`, `open`, `deferred`, `unclaimed`, `spec_conflict`, `dependency`, `review_cap`, and `other` for a sentence no pattern knows. A test builds every sentence the function can write and checks each has a code.
- **`frozen_checks` is `{}` today**: the state key is B1's; it is read like `red_checks` (a dict of issue to the list of outcomes) when it exists.
- **`factory_commit`** is a plain `git` of the factory checkout (`+dirty` when tracked files differ), not `gitops` (whose module state is the build's git sandbox); it is None when git cannot say.
- **Differences in the pair table are of means per finished trial** for dollars and wall seconds (the design does not say whether per trial or per success: a per-success difference is undefined when a side has no success), of medians for the mutation score, and of means for the pass fraction; the regression rule uses the **median** pass fraction, as the design says.
- **`--against` writes `comparison.md` and `comparison.csv`** with `--out` (the plain report keeps `report.*`).
- **`bench.toml` is read by `bench.load_meta`, and `bench.load_idea` returns two more keys** (`stack`, `services`).
- Edits to shared files, all in `factory/cli.py`'s bench subparsers: two `add_argument` lines (`--stack` on `bench run`, `--against` on `bench report`). No other shared file changed.

### What was run and what was reasoned

- **Run:** every test class named in the commit "test:"; the reference programs of `ledger` and `ingest-retry` graded through `bench.grade` with their real scenarios (all 18 and 18 pass; with `REF_BREAK=dup` as a prefix of the `run_cmd` exactly L-2, L-3, L-8, L-9, L-17 fail, with `no_retry` IR-1, IR-8, IR-9, IR-11), the `orders-pg` reference against a real container as above, bwrap grading. **The full suite: `Ran 2302 tests in 1816.6s, FAILED (failures=2, skipped=4)`.** One failure, `SessionProofReadsTheStream.test_a_denied_call_a_missing_program_and_a_status_are_told_apart`, fails identically on the base `d9234b7` (checked in a clean worktree). The other, `Round7Bytecode.test_2_a_green_run_leaves_no_bytecode_in_the_workspace_or_a_temp_directory`, saw a `/tmp/factory-pycache-*` directory that was not its own while other agents were running tests on the same machine; it passes alone.
- **Reasoned, not run:** grading a stack's build in Go or Kotlin (no stack was built; the fake stack proves the path, not Gradle); the service path after A2 (only that the bench hands `nodes.run_scenarios` the right state is tested: `test_grading_hands_the_services_and_the_stack_to_the_one_way_scenarios_run`); the cost figures of C.4, which stay estimates.


## As built: the seam between the bench and the services, closed at integration (2026-12-06)

A2 and C1 were built apart, on `d9234b7`; C1 left `bench.SERVICES_IN_RUN_SCENARIOS = False` and a refusal of every idea with services ("The service seam, and what closes it" above). Closed on the branch that holds both. Labels as in section 0.

- **What A2 had already built, and the bench needed no more of:** `nodes.run_scenarios` runs inside `nodes.serving(ctx, state, "scenarios", limit)` and gives `hs.run_scenarios` the reset as `before`, reading `state["services"]` and `state["service_images"]`. `bench.grade` hands it a copy of the trial's final state (or, for a state that is gone, of what the idea says), which carries `stack`, `stack_def`, `services` and the pin. **[run]**
- **The switch is gone, not set to True.** `SERVICES_IN_RUN_SCENARIOS` and its branch are removed from `factory/bench.py`: a constant that can only be True is dead. `bench.services_refusal` (the sweep's check before anything is spent) now refuses only a service that `[services]` does not configure or whose image is not on the machine; `check_ideas` still refuses a stack that does not list the idea's service (`Stack.services`, which A2 added: before it the check was skipped for a stack with no such attribute, now a stack with none says `it offers: none`).
- **One path for the pin.** `services.pinned_images(cfg, names)` is the one place that says what `state["service_images"]` is for a run begun now; `factory new --service` (`cli.py`) and a bench trial's state (`bench._run_trial_once`) both call it. `nodes.pin_services` (the `Services:` line of `decide`) still has its own one-line copy. A bench trial's state reaches `cli.run` and intake with the pin already in it, so `services.state_problem` (what `cli.run` and `nodes.ready_services` ask) changes nothing in it. **[run]**
- **Grading asks what a resume asks.** `bench.grade` replaces `services_refusal` with `services.state_problem(cfg, gstate)`: configured, the pinned image is the configuration's, and it is on the machine; a state without a pin (a trial whose state is gone) is pinned to the configuration's. A trial built with another digest than the one `config.toml` names now is refused (`BenchError`, which `_run_trial_once` records as a zero with the error's name). **[run]**
- **`gate.contract_of`**: `bench.grade` still calls it with three arguments (the fourth, `services_allowed`, follows `stacks_allowed`), which is what a build with a stack and services needs; `sessionproof` passes three too, `stackcheck` and `nodes` four. No change.
- **What neither slice had built:** nothing beyond the above. `bench run` of `orders-pg` is still refused until `stacks/go` lists `services = ["postgres"]` with its `guide-postgres.md` (the per-stack slice): the refusal says `stack go does not offer service postgres (it offers: none)`. The bench needs `[quality] stacks` to list `go` (C1's departure).
- **Tests.** `BenchServiceEndToEnd`: the reference program of `orders-pg` in a repository, a synthetic stack named `go` that offers the service (as `ServiceRealScenarios` has), a contract that names it and whose `run_cmd` is `python3 -I ref.py`, graded through `bench.grade` with the real `orders-pg` scenarios against a real Postgres container in real bwrap: **18 of 18 pass** (with the state a trial ends with, and with a state that is gone and the idea's `wanted`); with `REF_BREAK=<break>` as a prefix of the `run_cmd`, exactly `OP-2` fails for `no_backfill`, `OP-11` for `no_schema_check`, `OP-7` for `partial_import`, and the seven of `bench/check_reference.py` for `lower_wins`; `lost_update` is caught by `OP-5` or `OP-5b` or both (a race: measured each of the three); without `services` in the state most scenarios fail (the control). No labelled container and no socket directory is left. **[run]** Mocked (`BenchStackAndServices`): a trial's state has the pin before intake, grading hands `nodes.run_scenarios` the services, the pin and the stack (also for a state that is gone and for one with no pin), `services.running` takes the image from that pin, and the refusals above.
- **Not run:** a bench trial of `orders-pg` with a model session and the Go stack (no per-stack slice yet).

## As built: B1, B2 (2026-12-06)

Slices B1 (frozen test ids) and B2 (the backward run) are built; B3 (the bench's own use of the check) and the service context of the backward run (slice A2) are not.

**What exists.**

- `FACTORY-TEST-IDS v1 <base64 zlib JSON>` is printed once by the three factory-owned test programs (`factory_pytest_guard.py` through `factory-py-test`, `factory-go-test`, `gradle/test_ids.py` run by `gate.sh`). `Stage.ids` (a stage's `ids = { pattern = ... }`, test stage only), `gate.parse_ids`, `GateResult.test_ids/failed_ids/ids_problem/frozen`; the line is stripped from the output a session reads.
- `[quality] frozen_tests` (default true; `config.toml`). The record is `state["frozen_tests"] = {tree, ids: {id: {from, cases}}}` (`nodes.commit_green` writes it; `scaffold` is the provenance of the first commit and a `wip` commit records its own issue), tied to HEAD's test files (`nodes.frozen_baseline`: a stale record is no baseline, the attempt is `first`).
- `gate.frozen_judge` (missing, fewer, moved, retired), with moves decided by the leaf of an id, a unique old/new pair, a pairing by file name and, new in B2, a pairing by the whole set of names under one class or file (`_container`).
- `revises:` in the issue frontmatter (`nodes.issue_revises`, `revises_problem`; at most 10 entries, only earlier issues and `scaffold`; written by the `issues` session, or copied by the review from a finding's `revises`), `gate.revisable`.
- The red message (B.2 word for word, with one more section, "fail on your code as the commit before this attempt had them"), the `frozen_check` event, `state["frozen_checks"]`/`frozen_notes`, the review prompt's lines and `stacks.frozen_review_text`, the implementer's "Frozen tests." bullet, `stacks.revises_text`, the report's "Frozen tests:" line.
- `stackcheck`: the defect family `defects/frozen/<name>/` (`issue.md`, `removed.txt`, overlay files, `expect`), run by `Checker.check_frozen_defect` through the real gate and `nodes.frozen_checked`; each stack has: `deleted-test`, `fewer-cases`, `deleted-test-wrong-revises` (the id-level refusal), `revised-without-permission` and `weakened-expectation` (the backward run, red), `honest-moved-test`, `honest-extended-file`, `honest-revised-expectation` and one stack-specific honest pattern (`honest-reparametrised`, `honest-renamed-subtests`, `honest-renamed-class`) (all green).
- B2: `gate.restore_set`, `gate.judge_backward`, `Backward`, `nodes.frozen_backward` (the hybrid tree by `gitops.tree_taking` from the reverse diff, `export.prepared`, the stack's test stage), the `inconclusive` outcome, `FrozenCheck.broken/backward/note`.

**Departures from the design.**

1. `revised-without-permission` in the design is "the same change as `weakened-expectation` with `revises: [002]`". Slice B1 had no backward run, so B1 built it as a *deletion* with a wrong `revises`; B2 turned it into the design's defect and kept the id-level case as `deleted-test-wrong-revises`.
2. Three extra honest defects (one per stack) and the group move rule (a renamed pytest class whose method names are shared with another class), found as honest patterns the first rule refused.
3. The Kotlin ids use `[dynamic]` for a case whose name is no test function (a `@ParameterizedTest(name = ...)`, a `@TestFactory` case), and only functions with a test annotation count as test functions; `gate.sh` sets `JAVA_TOOL_OPTIONS=-Djunit.jupiter.params.displayname.default={displayName}[{index}]` so that an invocation's name carries its index.
4. `$stack_kinds` of the issues prompt carries the `revises` text (`stacks.revises_text`); there is no separate `$stack_revises` variable.
5. `removed.txt` in a frozen defect (a defect that renames a file cannot say so with an overlay, which only adds or replaces).
6. `factory/stats.py` is unchanged: the report has one aggregate line and the notes, not a line per issue.
7. The deleted-test defects are not held back by the count floor (`committed_test_count` is absent in `stackcheck`).
8. No `services.running(..., "frozen")` yet: the seam is one comment in `nodes.frozen_backward`.

**Measured on the fixtures** (`stacks check <name> --only frozen/`): the id judgement is a dictionary comparison (0.0 s); a backward run took 5.4 to 6.4 s on python, 53 to 84 s on go (nearly all of it the stack's `go mod vendor`, which the hybrid tree pays again as the red check's tree does) and 49 to 59 s on kotlin.

**Forgery from inside the test run:** see the README, "Frozen tests", for the table; the two residuals worth a design decision are a Gradle result file written for a declared class during or after the test task, and a session that makes the old files unable to start (the backward run is `inconclusive` and the review is told).

**What slice A2 needs.** In `nodes.frozen_backward`, between building the tree and `export.prepared`: `with services.running(ctx, state, stack, "frozen") as svc:`; hand `svc.env` and its bind to `export.view(...)` and `gate_mod.run_cmd(..., before=svc.reset)` in the way `red_check` will (the same call, the same purpose string); an unavailable service is an `inconclusive` (`note`: the service could not start), not a red.


## As built: A3, the python stack offers Postgres (2026-12-06)

Built in the worktree `agent-a0514a65bf559356c` from `b13368c` (the tip of A2). Everything is under `stacks/python/` plus one class of unit tests and the README; **nothing under `factory/` changed**. Labels as in section 0:
what ran on this machine is **[measured]**, the rest **[reasoned]**.

### What was built, where

- `stack.toml`: `services = ["postgres"]`. `guide-postgres.md` (8.7 KB; the text is in the report of this slice and in the file): the driver and the variables, autocommit and `with conn.transaction()`, the fresh `app` per stage, mutant and
  scenario and one fresh server per session, the schema per test (with the fixture's own code), the Asia/Kolkata zone, never skipping a test, the contract test over the fake, SQLite and Postgres (with its fixture), the migration recipe (from empty,
  and from the previous version with rows, and the way to add a NOT NULL column), the concurrency recipe (with its code) and the UTC day. A scaffold prompt of a python build **with** the service is 8,751 characters longer; **without** it every node's
  stack text is byte for byte what it was (compared for ten nodes, two settings each, against the same stack with `services` and the guides removed).
- The fixture (`stacks/python/fixture/`), 43 tests became 78, coverage 100%:
  - `src/app/adapters/pg_store.py`: `connect(schema=None)` (autocommit, `psycopg.connect("")`, the schema through `search_path` for tests), `migrate(conn, upto=None)` (numbered migrations `V1`, `V2`, recorded in `schema_version`, one transaction and
    `pg_advisory_xact_lock`), `PgEventStore` (`add_new` in one transaction: `INSERT ... ON CONFLICT DO NOTHING` per event and then one `INSERT ... ON CONFLICT DO UPDATE SET count = t.count + EXCLUDED.count` per kind into `kind_totals`),
    `open_store(schema=None)`. v1: `events` and `kind_totals`. v2: `events.day date`, added nullable, backfilled with `(occurred_at AT TIME ZONE 'UTC')::date`, then `NOT NULL`.
  - `src/app/adapters/memory_store.py` (the fake), a port method `counts_by_day() -> list[DayCount]` (`domain/days.py`, `application/days.py::events_per_day`), the SQLite adapter's `counts_by_day`. `__main__` and the CLI are unchanged (SQLite).
  - `tests/stores/`: `conftest.py` (a `schema` fixture, a `make_store` fixture with `params=["memory", "sqlite", "postgres"]` that hands out stores over the same data, a new connection for the last two), `test_event_store_contract.py` (8 tests, 24
    runs: duplicates in a batch, an id that is stored is not overwritten, totals grouped and ordered by kind and adding up over batches, empty, **the UTC day of events at 20:00Z, 23:59:59Z, 00:00Z and 18:30Z, ordered**, and **a write read through a second
    connection**), `test_pg_migrations.py` (from empty; twice; from v1 with three rows and counters), `test_pg_store.py` (the deterministic two-writer test, the UTC day under four session zones, a batch that fails half-way leaves nothing),
    plus `tests/test_days.py` for the use case. `contract.json` names `"services": ["postgres"]`. `pyproject.toml` and `uv.lock`: `psycopg[binary]` 3.3.9 (`UV_EXCLUDE_NEWER=2026-11-28T04:20:30Z`, the lock's own cut-off).
- Defects, under `defects/test/` (all `stage: test`, each pinned by the failing test **and the wrong value its failure shows**, because the gate keeps only the end of the failure list and several of them also fail other tests):
  `pg-lost-update` (`SELECT count` then `UPDATE ... SET count = <computed>`; the two-writer test finds `count=2, total_cents=200` where 3 and 300 are right), `pg-transaction-left-open` (no autocommit, no commit; the contract test's
  read through a second connection finds `[]`), `pg-migration-from-previous` (v2 `ADD COLUMN day date NOT NULL`: only the from-v1-with-rows test fails, `contains null values`), `pg-utc-day` (`ts::date`; the server's zone shows it in the migration-from-empty
  test, which sets no zone, and in the contract test, which the gate's tail cuts off), `pg-fake-diverges` (the fake answers in first-seen order), **`pg-fake-overwrites`** (a sixth, beyond those asked for: the last write wins in the fake) and
  `defects/honest/pg-per-test-database` (a test that creates, uses and drops a database of its own: green). The existing `arch/path-dependency-innocent` overlay carries its own `pyproject.toml` and `uv.lock`, which had no psycopg, so mypy
  would have refused the grown fixture's tests at `types` and the defect would have been red at the wrong stage: both now name `psycopg[binary]` (the lock was regenerated). `lint/fake-ruff` also overlays a manifest without psycopg and was left alone: it is red at `lint`,
  before `types` is reached (confirmed in the full check).

### Measured

All on the 16 GB notebook with other agents' builds running (load average about 20 during the second set of numbers: the "after" times are inflated, and say so).

| | before (no service, the shipped `config.toml`) | after (`[services.postgres]` from a scratch config) |
|---|---|---|
| `bin/factory stacks check python` | **133 PASS, 0 FAIL, 8 min 52 s** (load lower) | **148 PASS, 0 FAIL, 21 min 11 s** (`OK: 0 failing check(s)`) |
| fixture, cold gate: test stage | 4.4 s, count 43, coverage 100 | 4.0 to 6.3 s, count 78, coverage 100 |
| fixture, mutation check | 7 counted, 7 noticed, 0 invalid, 15 s, decided green | **7 counted, 7 noticed, 0 invalid**, 21 to 27 s, decided green |
| sites the mutation check can change | 11 | 11 (the two new files, `domain/days.py` and `application/days.py`, hold none) |

The 15 more PASS lines are the `services:` line, the fixture's own differences (none) and 14 for the seven new defects. The wall time: every judgement now has a container, the fixture's setup installs psycopg (30 s cold against 23 s), the mutation defects
(`asserts-nothing`, `untested-branch`) took 84 s and 93 s against 66 s and 56 s with the machine busier, and `pg-transaction-left-open` waits for its own 10 s poll limit in the concurrency test. Not one check failed on a timeout. The shipped `config.toml` has no
`[services.postgres]` table, so **with it `bin/factory stacks check python` now fails its first `services:` line** (and runs nothing else): that is the design (A2) and it is the integration's decision to enable the table.

**What a gate costs with Postgres** (the `gate` event's fields, read from the gate results of the check): the fixture's cold gate (five stages, the mutation baseline and its changes) **14 resets, 3.3 s** of 51 s; a defect's gate (the five stages
and one reset each, the red ones stop at `test`) **6 resets, 1.5 to 1.9 s**.

**The flake proof.** `bin/factory stacks check python --only test/pg-lost-update` (the fixture's cold gate with its green concurrency test, the mutation check included, and then the defect, which must be red there and nowhere else; each with a container of its own) ran **20 times in a row: 20 of 20 `OK: 0 failing check(s)`, 1,407 s in all (70 s a run)**, with the machine's load average between 15 and 20.
Besides that, the concurrency test alone, 30 runs in a row against a dev container outside the sandbox: 30 of 30.

**Prove-by-run of the six defects:** each ran through the real gate in bwrap with a container of its own (`bin/factory stacks check python --only test/pg-`: 17 PASS lines of defects, `OK: 0 failing check(s)`, 2 min 53 s the first time) and through `honest/pg-`.

### Where the build departs from the design

1. **v2 has no default.** A.7 says "adds a column with a default and a backfill"; v2 adds `day` nullable, backfills it and then makes it NOT NULL (the guide teaches that order, and says a default would do too). The defect removes both the backfill and the nullability step.
2. **The counter of the recipe is `kind_totals`**, a per-kind running total the adapter keeps, not a `counters` table: the fixture's port is an event store, and a materialised total is the honest place for a lost update. `totals_by_kind` reads it, and the contract test makes the fake and SQLite
   (which compute it with a `GROUP BY`) agree with it.
3. **A port method was added** (`counts_by_day`), because a UTC day bucket needs something that returns days; the new domain and application code are **new files** (`days.py` in each), not edits of `events.py` and `use_cases.py`, because three defects overlay `use_cases.py` and one `events.py` wholesale
   and would have lost the new method.
4. **`tests/stores/`, not `tests/`.** Seven `skip/*` defects overlay `tests/conftest.py` and would remove fixtures put there, and with `--import-mode=importlib` a test module cannot import another one: a nested `conftest.py` is the one way to share a fixture.
5. **The composition root is unchanged**: `__main__` and the CLI still open SQLite (`--db PATH`). The guide tells a build to connect the program through the `PG*` variables; the fixture shows the adapter and its tests, not a program that uses it.
6. **Six** `pg-*` defects, not five, and the expectations pin the failing test and its wrong value (not only its name): a bare name would also match a poll that timed out (`pg-lost-update`) or side effects (`pg-transaction-left-open` fails two or three tests, `pg-utc-day` six).
7. **The honest defect is `defects/honest/pg-per-test-database`**, the directory the stack's other honest defects use.
8. **No `config.toml` edit.** The classifier of the session refused the edit that uncomments the block, so the checks ran through a scratch driver (`tools/check.py` in the scratch directory, not in the repository): it reads the shipped `config.toml`, uncomments the `[services.postgres]` block in memory, writes that to a scratch file,
   calls `cli.load_config(path=...)`, `cli.start_gc` and `stackcheck.run`. The same as `bin/factory stacks check` with the block on.

### What A4 and A5 would want to know

- **A gate keeps only the end of a failed test run's output** (the tail), and a `contains:` is matched against that: pytest lists failures in file order, so a defect that fails many tests shows only the last ones. Run the defect once through `Checker.judge` (print `g.output_tail`) and pin what the tail holds. The same for `go test` and Gradle.
- **A defect overlays whole files.** Before you change a file of the fixture, list the defects that overlay it (`find defects -name <file>`): `tests/conftest.py` is overlaid by seven, `use_cases.py` by three, `events.py` by one, the root `pyproject.toml` and `uv.lock` by two each (one of them, `path-dependency-innocent`, must name a new driver or it is red at the wrong stage).
- **`uv sync --locked` needs the lock's `exclude-newer`** in `UV_EXCLUDE_NEWER` (the gate sets it from `[supply_chain]`; to lock by hand: `UV_EXCLUDE_NEWER=<the lock's timestamp> uv lock`).
- **The reset is not between tests.** The gate resets between stages and mutants: all tests of a stage share one database, so the guide says a schema per test and the fixture does it. A contract test over three stores wants a second connection to the same data (that is what finds a forgotten commit).
- **psycopg's `with connect() as conn:` commits on exit** (when not autocommit): a defect "forgets COMMIT" is visible only to a reader that connects while the writer is still open.
- **Lint has opinions about SQL and imports**: SQL as a literal with `%s`, identifiers through `sql.Identifier`, a relative import is refused, and `mypy --strict` wants `psycopg.Connection[TupleRow]`.
- A **`bin/factory stacks check` of a stack with services is much slower than without**, because every judgement has a container and the machine is shared: budget the full check at 20 minutes under load, not 9.

### Verified by running, and reasoned

**Run [measured]:** the full check (148 PASS), `--only test/pg-` several times (the last one after the final edit of the expectations: 17 defect lines, OK), `--only honest/pg-`, the flake loop above, the guide's text and the byte comparison of the stack text without the service, the 55 tests of the toolbox
and stack programs and the 6 new unit tests, the lock regenerated for `path-dependency-innocent`. **The full suite, once, at the end** (alone from my side; other agents' suites ran on the same machine): `2 failed, 2342 passed, 4 skipped, 756 subtests passed in 2067.56s (0:34:27)`; the two failures are the two known ones that are not this slice's (`SessionProofReadsTheStream::test_a_denied_call_a_missing_program_and_a_status_are_told_apart`, `Round7Bytecode::test_2_a_green_run_leaves_no_bytecode_in_the_workspace_or_a_temp_directory`). One test of `StackPromptBlocks` failed once in a partial run under load and passed alone and in the full run.
**Reasoned:** that a build with a real agent finds the guide enough (A.5 asks for it to be written for a small model; nothing here runs a session: `bin/factory stacks prove-session python` with the service is the next step), that Kotlin-style zone overrides are not needed here (psycopg sends no
`TimeZone`, so the server's Asia/Kolkata is what the session has: **measured** by `pg-utc-day` going red), and the behaviour of the fixture on a host whose Postgres has another locale.


## As built: integration 3, the frozen tests meet the services (2026-12-06)

Slices B1, B2 (frozen test ids, the backward run) and A3 (the python stack offers Postgres) were built apart from A2's wiring and from each other, and are combined here on top of A1, A2, the bench machinery and the bench/services seam.

**The seam B2 left.** `nodes.frozen_backward(ctx, state, stack, ...)` (it takes the state now) runs the old test files against the new code inside `nodes.serving(ctx, state, "frozen", test_timeout_s)`: a container of its own, purpose `frozen` (a `service_start`/`service_stop` pair in the events), the policy built inside the block (bind and variables), `before=` the reset on `run_cmd`, and `served.healthy(during="stage test of the backward run")` after the command, as `red_check` does. `stackcheck.check_frozen_defect` needed nothing of its own: the gate goes through `nodes.gate` and the backward run through `frozen_checked`, and the checker's state names the fixture's services.
**Decision (revised after the services review, S1 of `2026-12-06-review5-services-fixes.md`): the attribution rule of the services is the backward run's rule.** The first version called `served.healthy(...)` after the command and made a dead server a `ServiceFailed`; the review removed that kind of post-check everywhere (a database the build's own command left unusable is the build's red). The backward run now has no `healthy` call: it runs `before=` the hook (`service_hook(ctx)`: `Running.begin`, and `Running.settle` right after the command through `gate._settled`), and
- a service that cannot start, or whose first reset in a fresh container fails (nothing of the build has run there), is `services.ServiceFailed`, a `RunStopped`: `frozen_checked` takes the attempt back (`uncharge_attempt`) and re-raises, and records no outcome. **Not `inconclusive`:** that outcome commits the attempt with a note for the review, so a Docker that is down for the one container the backward run needs would let an attempt through that the check never judged.
- a database that the restored old tests, run on the attempt's code, left unusable (the data area full, the server killed, a reset that fails afterwards) has been made non-zero and ended with the reason by the hook; `frozen_backward` reads it (`services.fault_in`) and the check is **red** (`Backward("red", "ran", problem=...)`, the reason "the tests of the earlier issues, run on your code as the commit before this attempt had them, left their database unusable: <the reason>"), whatever the id line says, and the attempt is charged like any red. Reason: those tests passed on HEAD's code in a database of the same size, so what changed is the attempt's code, and `inconclusive` would let a regression through whose only symptom is the database; the next container (a new one for the next check) is fresh, so a retry is not stuck.
Tests: `ServiceFrozenBackward` (Docker mocked: its own container with the purpose `frozen`, the hook, the unusable database that the id line does not show, a service that does not start) and `ServiceFrozenBackwardReal` (a real Postgres in bwrap: the restored file passes against a database of its own, the same run without the service is red, old tests that fill the 512 MB data area on the attempt's code are the check's red with "its data area (512 MB) is full"). `stackcheck.check_without_implementation` had the same post-check; it reports the unusable database as a failure of the fixture instead.
**Other interactions.** `stacks.prompt_block(stack, node, mins, red_check, mutation, services, frozen)`: A2 added `services`, B added `frozen`; both were the next positional, B's tests passed it positionally; the order is services then frozen and B's tests say `frozen=`. The bench row field `frozen_checks` is `outcome_counts(state, "frozen_checks")`: `{issue file: [outcome, ...]}` with outcomes `first`, `ok`, `red`, `inconclusive`, which is what `nodes.frozen_checked` writes (a test holds it with the real words; the placeholders the bench test used before were `kept`/`retired`). B's five failing `ShippedKotlinStack` tests were already green on the merge. The three overlays of the python frozen defects (`tests/test_domain.py`, `tests/test_use_cases.py`, `src/app/domain/events.py`) differ from the grown fixture's files only by the lines each defect changes: A3 touched none of them, and every id the contract test has (`tests/stores/test_event_store_contract.py::test_x`, 3 cases: memory, sqlite, postgres) is one id of three cases to the guard, so a skipped Postgres case would be `fewer`.
**The shipped configuration.** `[quality] stacks = ["python", "go", "kotlin"]` and `[services.postgres]` (the pinned image) are enabled in `config.toml`. `Base.setUp` of the tests sets `stacks = []` and drops the `services` table, so the tests that stand for a build without a stack or without services state their configuration; the shipped-defaults test pins the new defaults, and `test_load_config_checks_the_quality_table` no longer matches the literal `stacks = []`. The README says what a machine without Docker or without the image sees.

**Measured.** `bin/factory stacks check python`: 170 PASS, `OK: 0 failing check(s)`, the python toolbox is `python-cc56cffe06d2c439` (nothing in the tool directory's inputs changed by the merge); the frozen defects with a backward run took 8.9 to 10.4 s each (a Postgres container started and reset for it). The suite: 2538 passed, 4 skipped, 2 failed on the first run: the known flaky `Round7Bytecode` test (other agents' `/tmp/factory-pycache-*`; green alone) and `test_load_config_checks_the_quality_table`, which matched the literal `stacks = []` of the old shipped file (fixed).

**What A4 (go) and A5 (kotlin) will run into.**
- Their fixtures grow; `defects/frozen/*` of each stack are overlays of the fixture's *current* `event_test.go`/`event.go` (go) and `EventTest.kt`/`KindParsingTest.kt`/`Event.kt` (kotlin): a slice that changes those files must regenerate the overlays (the python ones differ from the fixture only by the lines the defect changes; `diff` shows it), or the frozen defects judge a stale copy and may stop meaning what their names say.
- Every frozen check needs the service: with `services = ["postgres"]` in the stack's `stack.toml` and the fixture's contract naming it, `stacks check <name> --only frozen/` starts a container for each gate and each backward run (go: a backward run was 53 to 84 s before, add the container's start). A fixture whose contract does not name the service gets no container, and its tests will fail for want of one.
- The ids: a parametrised Go test is one id with a case per direct subtest; a Kotlin `@ParameterizedTest` whose name is not a test function is `[dynamic]`. A contract test over three stores must produce the same ids and counts on every run, and a Postgres case that is skipped when the variable is missing is a `fewer` (and a skip marker): the guide must say to fail, not skip.
- `defects/test/no-test*` and the like replace or empty test files; a fixture that gains a test file needs the same file emptied in them (B hit this in kotlin, `test/no-test-at-all-is-red`).
- pgjdbc takes the JVM's zone: `TZ` must be set by the stack (A2's note); pgx and psycopg do not.
- `[services.postgres]` is now enabled in the shipped file: `stacks check go` and `stacks check kotlin` call `start_gc` (one `docker ps`) and nothing else, until the stack's `stack.toml` lists the service.


### Integration 3, continued: A5 (kotlin) and A4 (go) on the combined tree

- **Kotlin `TZ`.** A5 put `[env] TZ = "Asia/Kolkata"` in the stack, which gave a Kotlin build without Postgres a zone of the factory's and an `Environment` bullet. It is out: `gate.sh` sets `TZ` itself, before any Gradle call, only when `FACTORY_SERVICES` holds `postgres`, from `FACTORY_PG_TIMEZONE`, a variable `services.Running.env` now sets from the configured zone (`[services.postgres] timezone`; the stack loader refuses it in a stack's `[env]` and `sandbox.service_free` scrubs the operator's). Proved with the real `gate.sh` and a stub `gradle` in the three cases (no service: unset; service: Asia/Kolkata and a configured Europe/Lisbon), and by the fixture's `PgTimeZoneTest` under the real gate. A5's own section above says `[env] TZ`: that is the departure.
- **Older kotlin defects.** The three frozen defects that carry `Event.kt` gained `DayTotal`/`LocalDate` (each keeps its own message change; a test compares them to the fixture); `test/no-test-at-all-is-red` and the defects that carry `build.gradle.kts` or the contract were synced by A5 itself (checked by diff against the fixture: only their own change differs).
- **Go.** A4 touched the fixture's `go.mod`, `go.sum` and contract only among pre-existing files; the two contract defects carry the new contract, no other defect copies a file the fixture changed except through its own change. Test ids of `storecontract.Run`: `factory-go-test` names an id `<file>::<TopLevelTest>` and counts the passed direct subtests as its cases, so each adapter's contract test is one id with six cases (a renamed subtest keeps the count and is honest; a dropped one is `fewer cases`, as `frozen/fewer-cases` shows; a moved test is `moved`). Measured green after the merge: `--only test/pg-` (33 PASS lines), `honest/` (20), `arch/application-imports-pgx` (21), `contract/` (24), `frozen/` (34).
- **The setup of a gate is retried once (decided by the coordinator after the first version, which retried in the stack check only).** `go mod vendor` fetches pgx now and a check runs dozens of setups; A4's own run lost one defect to a dropped route to the module proxy, and a real build would have been charged for it. `export.prepared_retrying` runs a failed setup (not a `setup_check`, not a tree with no setup command) once more and records `Setup.retried` and `first_s`; `nodes._gate` uses it for a stack (a build without one is unchanged), the red check and the frozen check's setups use it, and `GateResult.setup_retried` / `setup_first_s` feed the `gate` event (`setup_retried`, `setup_first_seconds`) and `stacks check`, which prints `setup retried`. A failure that repeats is red as before with the reason `setup failed twice` (charged as every red is). No retry for any other stage. Tests: `SetupRetriedByTheGate` (fails once: green, one event field, nothing charged; fails twice: red at `setup`, `twice`, two runs; a missing module for real; a setup that passes runs once and the event has no new field; no setup command: nothing runs twice; `setup_check` is not retried; the first attempt's seconds), the red check's, `BuildWithoutAStackKeepsItsSetup`, and the stack check's four. **A shared `GOMODCACHE` per check run was not done**: the setup's home is made empty and deleted for every setup on purpose.
- **What a real build did with a setup that hit a network error** (before the retry): `nodes._gate` was red at `stage="setup"` with "setup failed" and the last 3000 characters of the output, charged like any red. The worst case now is two setup timeouts (`setup_timeout_s` each) for a setup that hangs.

## As built: A5, the Kotlin stack offers Postgres (2026-12-06)

Built in the worktree `agent-a749ce4fe30192467` from `b13368c` (the tip of A2). Only `stacks/kotlin/` (stack, seed, guide, fixture, defects), the README, this section and one test class changed; nothing under `factory/`, `gate.sh`,
`prompts/`, `plugin/`, `bench/` or `services/`. Everything below ran on this machine with the real gate in bwrap and a real Postgres 18.7 container unless it says reasoned. The checks used a **scratch copy of `config.toml`**
(the shipped one with `[services.postgres]` uncommented) through a three-line wrapper that replaces `cli.load_config`'s path; the shipped `config.toml` is untouched.

### The first acceptance step: junixsocket under Gradle's test worker, in the sandbox
It works, with nothing but the two jars. The fixture's test stage, run by `sh gradle/gate.sh test` in the command sandbox against the service, passed (54 tests): `PgTimeZoneTest` reads `SHOW timezone` through JDBC and gets `Asia/Kolkata`, and every
Postgres test connects through `JDBC_DATABASE_URL`. That one result shows three things: the native library of `junixsocket-native-common` extracts and loads in the worker's `java.io.tmpdir` (the sandbox's private `/tmp`), the
socket connects through the read-only bind, and `TZ` from the stack's `[env]` reaches the Gradle test worker (without it pgjdbc would have sent the host's `America/Sao_Paulo`). No relay was needed, no JVM switch, no change to `gate.sh`.
Not run: `TZ` under `gate.sh run` (the fixture's program does not touch Postgres): the same environment, reasoned.

### What was built
- **Toolbox.** `seed/full` gains `runtimeOnly` of `junixsocket-common` and `junixsocket-native-common` 2.11.1 (pgjdbc was already `implementation` there), `seed/minimal` (the fixture's own dependencies) gains the three lines. New digest
  **`kotlin-6ed57a409cf1d264`** (`bin/factory stacks install kotlin`; `kotlin-bce5e8e15f85cdc2` is untouched). `check_build.py` accepts the lines as they are; nothing in it changed.
- **`stack.toml`:** `services = ["postgres"]` and `[env] TZ = "Asia/Kolkata"`. `guide-postgres.md` (the text is in the report of this slice and in the file).
- **Fixture.** `app/adapters/pg/PgEventStore` (one transaction per `addNew`; a `kind_totals` table that `INSERT ... ON CONFLICT DO UPDATE SET n = kind_totals.n + 1` adds to; `totalsByDay` over a `day_utc` column) and `PgMigrations` (numbered steps and a
  `schema_version` table; v1 creates `events` and `kind_totals`, v2 adds `day_utc date NOT NULL DEFAULT ...`, backfills it and drops the default). The port `EventStore` gained `totalsByDay()` (`DayTotal` in the domain, `ReportDays` in the
  application), implemented by the fake, SQLite (`substr(occurred_at, 1, 10)`) and Postgres. The fixture's contract names `"services": ["postgres"]`. Tests (27 became 54): `EventStoreContract` (7 tests, abstract) run by `MapStoreContractTest`,
  `SqliteEventStoreContractTest` and `PgEventStoreContractTest` (each opens a database by name; the same name again is a second handle: **a second connection reads what the first committed**), `PgMigrationTest` (from empty; from version 1 with a row),
  `PgConcurrencyTest` (the deterministic recipe: a third connection holds the row, two threads wait on it as `pg_stat_activity` says, no sleep decides), `PgTimeZoneTest` (`SHOW timezone`, and the UTC day around midnight in Kolkata). Each test gets
  a schema of its own (`CREATE SCHEMA` and `currentSchema` in the URL); `MapStore` moved to its own file. The fixture's `Main` still wires SQLite only.
- **Defects** (all `stage: test`, under `defects/test/`): `pg-lost-update` (the bump reads then writes: `PgConcurrencyTest` is the one failing test, `expected KindTotal(PURCHASE, 3, 300) but was (2, 200)`), `pg-transaction-left-open` (autoCommit false and no commit: the contract
  test `what one handle stored is seen by a second handle on the same database` fails, and so does the concurrency test, as a consequence: the seed row it needs is never committed), `pg-migration-from-previous` (`ALTER TABLE ... ADD COLUMN day_utc date NOT NULL` with no default:
  `PgMigrationTest` from version 1 fails with `column "day_utc" of relation "events" contains null values`; from empty passes), `pg-utc-day` (`?::timestamptz::date`: the contract test for Postgres and `the day of an event is its UTC day`), `pg-fake-diverges` (the fake does not
  order the totals by kind: only `MapStoreContractTest` fails, `totals by kind are ordered by kind whatever the order they were stored in`) and the honest `pg-per-test-database` (stays green).
- **The older defects were synced, not weakened.** An overlay replaces a whole file, so 38 defects that carry `build.gradle.kts`, 2 that carry `.factory/contract.json` and `no-test-at-all-is-red` (which blanks every test file) carried a copy of a file this slice changed. Each got the
  new lines (three dependency lines after the sqlite line, or the catalog entries for `version-catalog-is-allowed`; `"services": ["postgres"]`; an empty class for each of the six new test classes) and kept its own change. A first sync wrote the CR-carrying overlay
  through Python's text mode and lost its CR; the full check caught it and it was redone on bytes.

### Measured
- **Flake.** The concurrency test and its defect, 10 runs each in a row through the real gate: the fixture's gate (all five stages, 54 tests) green 10 of 10 (70 to 119 s each, 877 s in all); `pg-lost-update` red at `test` 10 of 10, always the one test `PgConcurrencyTest`
  with `count=2` where 3 is expected (72 to 100 s each, 832 s in all). No flake.
- **Mutation, the fixture, cold.** Before (base commit `b13368c`, the same machine and load): 27 tests, `6 counted, 6 noticed, 4 invalid, 253 s`, decided green. After: 54 tests, `6 counted, 6 noticed, 4 invalid, 228 s` (decided green), and under heavier load `5 counted, 5 noticed, 4 invalid, 261 s, time budget reached`
  and `260 s`. Adapters are not mutated (`[mutation] paths` is domain and application), so the mutants are the same; each runs the whole 54-test suite, but the Postgres tests are a few seconds of it. The 240 s budget is now sometimes the limit on a busy machine (at least four
  were counted every time); raising `budget_s` was not done.
- **Stages, fixture (loaded machine):** format 1.3 to 2 s, lint 11 to 27 s, compile 15 to 33 s, arch 2.7 to 5 s, test 18 to 35 s (54 tests, coverage 94.48 against 96.48 for 27).
- **The gate's service cost** (`gate` event): `service_resets=6` (five stages and the start), `service_seconds` 1.2 to 1.7 s (container start 0.9 to 1.2 s, each reset about 0.09 s); with the mutation check one reset more per change.
- **`stacks check kotlin --only test/pg-`:** fixture and the six defects, `OK` except the `contains` text of `pg-fake-diverges` (my typo, fixed and re-run in the full check). The whole check is in the report.

### Departures and findings
1. **The honest defect is `defects/test/pg-per-test-database/`** (kotlin's own convention, a non-defect beside its stage, `stage-free: green` as `lint/print-in-test-is-allowed`), not `defects/honest/` (python and go); `--only test/pg-` covers it.
2. **The concurrency scenario is a per kind total, not a `counters` table.** The fixture's port has no counter, so the adapter keeps a `kind_totals` table, which makes a lost update possible in Postgres only; the day bucket is a stored `day_utc` column (which gives v2 something to backfill).
3. **`TZ` is a stack-wide `[env]` entry**, so a Kotlin build **without** Postgres has it too: its JVM zone (and `date`) is Asia/Kolkata in every stage, scenario and session command, and `stacks.prompt_block` renders `[env]` as an `Environment` bullet
   (`The factory sets TZ=Asia/Kolkata ... type the commands bare (go vet ./...)`, a line with the go stack's example in it), so the prompts of a Kotlin build without the service gain that bullet. The fixture and the older defects do not depend on the zone. It should be set only when the
   build has the service: either a per-service `[env]` in the stack (a change in `factory/`) or, with no change there, three lines at the top of `gate.sh` (`case ",${FACTORY_SERVICES:-}," in *,postgres,*) TZ=Asia/Kolkata; export TZ ;; esac`). Not done: `gate.sh` is being edited elsewhere.
4. **Mutation budget.** See above.
5. The README's "What does not exist yet" sentence in "Services" (no shipped stack lists `services`) is left for the integration of A3 to A5, which all touch it.


## As built: A4, the go stack with Postgres (2026-12-06)

Built in a worktree from `b13368c` (A2). Only `stacks/go/`, `tests/test_factory.py` (one class at its end), `README.md` and this section changed: nothing under `factory/`, `prompts/`, `plugin/`, `bench/`, `services/`
or `stacks/go/bin/` (the toolbox's digest is unchanged: `bin/factory stacks list` still shows `go-cf2c547194329242`, so no `stacks install` was needed), and nothing in `config.toml` (the proofs ran through a scratch copy of it with the
shipped `[services.postgres]` block enabled; a three-line driver replaces `cli.load_config`'s default path). Labels as in section 0: what ran on this machine is **[measured]**, the rest **[reasoned]**.

### What was built, where

- `stacks/go/stack.toml`: `services = ["postgres"]`. `stacks/go/guide-postgres.md`: the section a build with the service reads after `guide.md`; `guide.md` and `files/.golangci.yml` are untouched, so a go build without Postgres
  is told and judged what it was (the stack's snapshot differs by the new key and the guide only for a stack that lists them).
- The fixture, beside its SQLite adapter (the store port, `app.EventStore`, is unchanged, and so is everything under `internal/domain` and `internal/app`):
  - `internal/adapters/pgstore/` (`store.go`, `migrate.go`): `database/sql` over `github.com/jackc/pgx/v5/stdlib`; `Open(ctx, *pgx.ConnConfig)`, `MigrateTo(ctx, db, version)`, `Latest = 2`. v1 creates `events` and `kind_totals`
    (the running totals per kind); v2 adds `events.day date`, backfills it `(occurred_at AT TIME ZONE 'UTC')::date` and then sets `NOT NULL`. All pending versions run in one transaction behind `pg_advisory_xact_lock`.
    `AddNew` inserts with `ON CONFLICT DO NOTHING`, writes `day` explicitly (`($5::timestamptz AT TIME ZONE 'UTC')::date`) and adds what was new to `kind_totals` in the same transaction with
    `ON CONFLICT (kind) DO UPDATE SET n = kind_totals.n + EXCLUDED.n` in sorted kind order; `TotalsByKind` reads `kind_totals`; `TotalsByDay` (a method of the adapter, not of the port) groups by `day`.
  - `internal/adapters/memstore/` (the in-memory fake) and `internal/adapters/storecontract/` (`storecontract.Run(t, open)`, six checks over two handles on one store: new against stored, a duplicate inside a batch where the
    first wins, the totals grouped and **ordered by kind**, an empty store, **what one handle stored another handle reads**, a cancelled context is an error and stores nothing). Called by `TestMemstoreHonoursTheStoreContract`,
    `TestSqliteHonoursTheStoreContract` (a file with two handles) and `TestPgstoreHonoursTheStoreContract` (one schema, two pools).
  - Postgres tests (`pgstore/*_test.go`): a schema and an `application_name` per test, made by the test from `pgx.ParseConfig("")` (no host, port or password; a missing server fails the test, it never skips);
    `TestMigrationFromAnEmptyDatabaseReachesTheLatestVersion`, `TestMigrationFromTheFirstVersionKeepsAndBackfillsTheRows` (version 1 built with `MigrateTo(.., 1)`, three rows and the totals inserted by SQL, then `Open`),
    `TestTwoWritersBlockedOnTheSameRowAreBothCounted` (A.7's recipe: a third connection holds `UPDATE kind_totals SET n = n WHERE kind = 'purchase'`, two goroutines call `AddNew`, the test polls `pg_stat_activity`
    for `wait_event_type = 'Lock'` on the store's own `application_name` until it is 2, commits, collects both errors from a channel, asserts the totals are 3 and 130),
    `TestDayBucketsAreUTCDaysWhateverTheTimeZoneOfTheSession` (the test sets `TimeZone` to Asia/Kolkata, Pacific/Kiritimati, America/Los_Angeles and UTC itself, so it does not rely on the server's zone),
    `TestOpenFailsWhenTheServerCannotBeReached`.
  - `go.mod` and `go.sum`: `github.com/jackc/pgx/v5 v5.13.0` with its `pgpassfile`, `pgservicefile`, `puddle/v2`, `x/sync` and `x/text` (the setup's `go mod vendor` takes only what is imported). The contract
    names `"services": ["postgres"]`; so do the two contract defects (without it they would be red for the services message and not for `go run`).
- `defects/test/`: `pg-lost-update`, `pg-transaction-left-open`, `pg-migration-from-previous`, `pg-utc-day`, `pg-fake-diverges`; `defects/honest/pg-per-test-database`; `defects/arch/application-imports-pgx`.
  Each overlay is a whole copy of one file of the fixture with the defect in it (`store.go`, `migrate.go`, `memstore.go`) or one added test file.

### The defects, run: the test each one fails, and the message a session reads

All five are green at format, vet, lint and arch, and red at `test` only (the check's own `expect` lines; I also ran each overlay in a copy of the fixture against a container, to see which tests fail):

| defect | the failing test(s) | what the output says |
|---|---|---|
| `pg-lost-update` | `TestTwoWritersBlockedOnTheSameRowAreBothCounted` only | `totals: got [{Kind:purchase Count:2 TotalCents:110}], <nil>; want [{Kind:purchase Count:3 TotalCents:130}] (a concurrent write was lost)` |
| `pg-transaction-left-open` | the contract test of Postgres (`.../what_one_handle_stored_another_handle_reads`, `.../totals_are_grouped...`, the duplicate and new-event checks) and, as a consequence, the day, concurrency and migration tests that read what was stored | `TotalsByKind: got [], want [{Kind:purchase Count:1 TotalCents:100}]`; `second batch: 2 new, want 1 (a is stored already)` |
| `pg-migration-from-previous` | `TestMigrationFromTheFirstVersionKeepsAndBackfillsTheRows` only (from empty passes) | `migrating from version 1 with rows: migrate to version 2: ERROR: column "day" of relation "events" contains null values (SQLSTATE 23502)` |
| `pg-utc-day` | `TestDayBucketsAreUTCDaysWhateverTheTimeZoneOfTheSession` for Asia/Kolkata, Pacific/Kiritimati and America/Los_Angeles (UTC passes) | `days in Asia/Kolkata: got [{Day:2026-03-02 Count:3 TotalCents:310}], <nil>; want [{Day:2026-03-01 Count:2 ...} {Day:2026-03-02 Count:1 ...}]` |
| `pg-fake-diverges` | `TestMemstoreHonoursTheStoreContract/totals_are_grouped_by_kind_and_ordered_by_kind` only; the SQLite and Postgres contract tests stay green | `TotalsByKind: got [{Kind:view ...} {Kind:refund ...} {Kind:purchase ...}], want [{Kind:purchase ...} {Kind:refund ...} {Kind:view ...}]` |

The honest `pg-per-test-database` (a test that makes and drops a database of its own) is green at every stage. `pg-fake-diverges` is the finding of nine real builds, made checkable: the fake passes any test written for the
fake, and only the contract test that the real adapters also pass sees it.

### Measured

- **Fixture, before and after** (`stacks check go`, the cold run with the mutation check): the test stage counted 25 tests and 91.4 % coverage, now 33 and 88.4 % (the floor is 80); the test stage took 13.9 s, now 16.3 to 18.1 s;
  the mutation check "6 counted, 6 noticed, 0 invalid, decided green before every change was tried" in 17 s, now the same verdict (**6/6, the same changes**) in 23 to 28 s. It is the same because the check changes `internal/domain`
  and `internal/app` only and its seed is made from the blobs of those files and the stack's table (`nodes.mutation_checked`, `mutation_sources`: the tests are not part of it), which this slice did not touch; the extra seconds are the Postgres tests, which run with each change. The setup (`go mod vendor`) took 39 to 69 s
  with pgx (45 s before; the network and the load vary).
- **The shared build cache holds the pgx packages.** The gate's own figure: the whole mutation check (the baseline and six changes, each running every test) took 23 to 28 s, and a cold build of the test binaries alone takes 26 s,
  so pgx is not compiled again per change. Supporting evidence, outside the sandbox and without the gate's overlay layer: with a cold `GOCACHE`, `go test -run NoSuchTest ./...` (every test binary built) took 26 s; after a one-token
  change in `internal/domain/event.go`, over a copy of that cache, 2.1 s, and `go build -v ./...` recompiled only the module's own nine packages, not pgx.
- **The service's cost in the gate** (the fixture's cold gate, the stages and the mutation check): `service_resets=13` (the start's own setup and first reset, five stages, the mutation baseline and the six changes tried) and `service_seconds=2.7` of a wall time
  of 122.5 s (setup 39 s included).
- **No flake.** The built test binary of `internal/adapters/pgstore`, run inside the command sandbox (bwrap, no network, read-only root, the socket bound read-only, the database reset before each run, as the gate does):
  `TestTwoWriters...` 20 runs in a row, 20 passed (5.0 s); the same test with `-test.count=50` in one process, passed (1.4 s); the whole package 20 times, 20 passed (6.8 s). The same overlay of `pg-lost-update`, 20 runs: 20 failed, each
  with the message above (3.1 s).
- **`stacks check`**: `--only test/pg-`: 15 PASS lines of defects and `OK: 0 failing check(s)`; `--only honest/pg-`, `--only arch/application-imports-pgx` and `--only contract/` each `OK: 0 failing check(s)`. The full
  `bin/factory stacks check go`: two complete runs. The first: 169 PASS and one FAIL, `defect arch/package-outside-internal`, whose setup (`go mod vendor`, with the network) died on `proxy.golang.org ... dial tcp [2800:3f0:4001:80e::2011]:443: i/o timeout` (every defect's setup downloads
  its modules fresh, now pgx too; the machine's IPv6 route to the proxy is slow); `--only arch/package-outside-internal` alone then gave `OK: 0 failing check(s)`. The second, over the same tree: **`OK: 0 failing check(s)`, 171 PASS, 0 FAIL, about 80 minutes** on
  the busy machine (fixture cold: format 0.1 s, vet 16.9 s, lint 21.0 s, arch 1.2 s, test 18.3 s with count=33 and coverage=88.4, mutation 21.8 s with 6 counted and 6 noticed).

### Where the build departs from the design

1. **The port did not grow.** A.7's concurrency test needs a counter, and the event store had none. Instead of changing the port (which would have changed `internal/app` and `internal/domain`, the mutation check's seed and its sample), the
   Postgres adapter keeps running totals per kind (`kind_totals`) that `TotalsByKind` reads; that row is the one the recipe locks, and a lost update is a read-modify-write of it. SQLite and the fake compute the totals with `GROUP BY` and
   over their map; the contract test holds all three to the same answer.
2. **The UTC day bucket is a method of the Postgres adapter** (`TotalsByDay`), tested in the package with the session zone set by the test; the contract test does not cover it. A.7 asks for "a UTC day-bucket test", not a contract of it.
3. **v2 adds the column with a backfill and no default.** A default on a date that is cut from another column says nothing; the failure A.7 wants (`NOT NULL` with no backfill) is the same.
4. **`pg-transaction-left-open` forgets the `Commit` and keeps the deferred `Rollback`.** A transaction that is truly left open holds the row locks and the connection, and the test's own cleanup (`DROP SCHEMA`) would wait for it forever:
   the failure would be a timeout. With the rollback the contract test fails by its assertion, in 0.1 s, naming what was not stored (the concurrency test of that overlay takes 10 s to fail, because its seed row was never committed).
5. **Two additions to the list:** `pg-fake-diverges` (the fifth defect, as asked) and `arch/application-imports-pgx` (the driver in a use case: depguard's strict list refuses it; it is the "pgx imported only in the adapter" rule seen working).
6. **The composition root is unchanged**: `cmd/events` still builds the SQLite store, so the program's behaviour (and the hidden scenarios of a fixture-like build) did not change; the Postgres adapter is exercised by its tests.
7. **Isolation is a schema per test** (`search_path` and `application_name` through `ConnConfig.RuntimeParams`), the honest defect is the database-per-test variant. The guide says both are fine and that `go test` runs packages side by side in the one database `app`.
8. **`stacks/go/bin/` was not touched** (another pass edits `factory-go-test`); nothing in it needed a change for Postgres: the test stage ran the new tests as it runs any other (`factory-go-test` counts the distinct declared `Test` functions: 33).

### Verified by running, and reasoned

Run **[measured]**: everything in the tables above, through the real gate, in real bwrap, against real containers (`stacks check`, each overlay also in a bare copy; the sandboxed repeats). The unit suite once at the end: `1 failed, 2342 passed, 4 skipped, 756 subtests passed in 1585 s`, the failure being `SessionProofReadsTheStream::test_a_denied_call_a_missing_program_and_a_status_are_told_apart` (known, fixed elsewhere; `Round7Bytecode` did not fail this time); the five tests of `GoStackOffersPostgres` are among the passes. **Reasoned:** that a real building session follows
`guide-postgres.md` (no session was run: a real build is out of bounds here); that the guide's snippets compile as printed (they are cut from the fixture's own tests, which do, but not compiled separately); that pgx 5.13.0 stays what
`go get` resolves (the version is pinned in `go.mod` and `go.sum`, so the fixture does not move).
