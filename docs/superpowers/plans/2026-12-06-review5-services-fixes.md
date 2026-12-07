# Fixes after the fifth review: the services

Date: 2026-12-06. An independent review of the services (the integration tip `9fdce32`; scratch scripts with the
reproductions: `~/.claude/jobs/1651df6f/tmp/review5a/`: `exp.py`, `hostenv.py`, `rocheck.py`,
`config.svc.toml`). A second review, of the last fix pass and the bench, has its own plan
(`2026-12-06-review5-gates-bench-fixes.md`). Each fix gets a test in `tests/test_factory.py` that fails before it; a
fix about the real engine gets a real test (skipped without Docker or the image).

## S1 (blocker). Code the build wrote can make the factory blame itself

`services.py:290-309` (`reset`, `healthy`), `services/postgres/reset.sql:3-4`, `nodes.py` `gate`, `red_checked`,
`uncharge_attempt`.

- Reproduced (`exp.py template`): as `app`, `CREATE DATABASE evil; ALTER DATABASE evil IS_TEMPLATE true` (the owner may);
  the next reset fails (`ERROR: cannot drop a template database`) while the server is healthy; the gate raises
  `ServiceFailed`, the attempt is given back, the run stops; the red is never recorded. Honest code can do this too (a
  test harness that marks its migrated template database `IS_TEMPLATE`).
- Reproduced (`exp.py fill_insert`): about 500 MB of committed inserts fill the 512 MB data tmpfs; the server cannot
  recover and exits; "the factory's failure". A runaway loop in a test or in a mutant does it; the mutants are drawn
  from a fixed seed, so every `resume --retry` draws the same one and stops again: that gate can never finish.
- What bounds it today: only the operator's patience and the budget. Attempts are given back each time.

Fix:
1. `reset.sql` clears `IS_TEMPLATE` on every database it is about to drop.
2. Attribution: once a build's command has run in a container, a failed reset or a dead server is the build's red, not
   the factory's. The command's outcome is recorded (a red stage with a reason that says what happened to the
   database: "the database server stopped during this stage: out of space on its 512 MB data area" or "the reset after
   this command failed: ..."; a mutant that kills the server counts as noticed; a scenario fails), the container is
   replaced, and the gate goes on. Only a failed start, or a failed first reset of a fresh container, is
   `ServiceFailed`. The session is told the limits (data size, memory, connection limit) in the guide.
3. Real tests for both reproductions through `nodes.gate`: the red is recorded, the attempt is charged, the next
   command gets a fresh server.

## S2 (major). The operator's `PG*` variables reach every sandboxed command and session

`sandbox.py:293-298` (`scrub_env`), `services.py:277-284` (`Running.env`). Reproduced (`hostenv.py`, the real gate
path): with `PGTZ=UTC PGOPTIONS='-c search_path=x'` in the operator's shell the server's Asia/Kolkata trap is defeated
(an unearned green); with `PGSERVICE=mine` every database test is red. The same with the sandbox off
(`gate._run_cmd`, `holdout._host_env` copy `os.environ`).

Fix: when a policy carries a service (its binds are not empty), every `PG*` name, `DATABASE_URL` and
`JDBC_DATABASE_URL` is dropped from the base environment before the service's own are set; the same in the host
environment paths. A build without a service is unchanged.

## S3 (major). `hint_failing` runs the hidden scenarios with no database

`nodes.py:2304-2306` calls `hs.run_scenarios` directly: no `serving`, no `before`. With `per_issue_holdout` on, every
database-backed scenario fails, the implementer is told hidden checks fail, the green work is committed as wip and an
extra attempt runs exempt from the red check. Fix: go through `nodes.run_scenarios`; a test with the service mocked
and one real.

## S4 (minor)

1. The Docker endpoint: `services check` looks at three fixed socket paths. Read the daemon's endpoint (`docker context
   inspect`, `DOCKER_HOST`) and refuse to offer services when it is a TCP endpoint or a socket a sandbox can see
   (outside `/run`, which every sandbox masks); probe that endpoint in the check.
2. The isolation lines of `services check` cannot fail: `probe()` builds its environment from `PATH` and `HOME` only,
   and always wraps in bwrap. Make the check use the real policy and environment path (the gate's), with a `DOCKER_*`
   variable planted, and say plainly under `mode = "off"` that there is no isolation.
3. A service with `[sandbox] mode = "off"` is refused (`cli.new_services_problem`, `nodes.decided_services`,
   `services.state_problem`), not advised against.
4. The whole service spec is pinned in the state with the image (time zone, memory, cpus, data size), so an edit of
   `config.toml` during a run does not change the engine.
5. The fallback socket root (`state_dir.parent/"svc"`, used when `XDG_RUNTIME_DIR` is unset) is not masked by the
   sandbox: put it under `state_dir`, or mask it.
6. gc: a container whose label's pid cannot be read in this process's `/proc` view is not removed on that ground alone
   (another PID namespace, `hidepid`); `gc --all` says whose containers it would remove; a label with an unparseable
   pid is reported, not removed, unless `--all`.
7. `nodes.gate_limit` counts `max + 1` mutant runs while `run_mutation` may run up to `DRAW_FACTOR × max`: the
   `expires` label can pass during a live gate and a concurrent gc removes the container. Use the real bound.
8. Cleanup: `Running.stop` does not mark the service stopped or delete the socket directory when `docker rm` failed
   (it says so and leaves it to gc); SIGHUP is handled like SIGTERM; a `docker run` that timed out is followed by a
   removal by name.
9. A failure to start that is not a `ServiceFailed` (`OSError` from the socket directory, `PermissionError`) is turned
   into one, so no attempt is charged for it.
10. `CONNECTION LIMIT 30` is in the README and in each stack's `guide-postgres.md`.
11. README: `DOCKER_*` is dropped from every sandbox environment, for builds without a service too.

Weak tests named by the review, to fix:
- `ServiceRealScenarios` scenario S-5: commands chained with `;`, so only the last decides; chain with `&&`.
- `services.functional`'s "no DOCKER_*" line and the three fixed socket paths (S4.1, S4.2); the leak test gains the
  template database and the disk fill.
- `ServiceScenarioWiring.test_a_reset_that_fails...` only pairs a failing reset with "No such container"; add the case
  of S1 (a reset that fails while the server is up). `test_the_nodes_that_get_a_service_are_the_ones...` asserts a
  constant equals itself: make it assert behaviour.

Found sound by the review (not to be rechecked): the bind and variables only on session and command policies; the
read-only bind; the `app` role's rights (no `dblink`, fdw, untrusted languages, `pg_read_file`, `COPY` from a file,
`ALTER SYSTEM`, tablespaces, replication, C functions, prepared transactions); freshness after a reset for advisory
locks, large objects, role and database settings, a renamed database; the reset before every stage, baseline, mutant,
preparation, scenario and red-check command; separate containers for sessions and gates; the bench's `{app}` quoting
and the denial of `bench_dir`; no docker call, argv or prompt change for a build without a service.

## As built (2026-12-06)

Branch `worktree-agent-ac2f3e54e90eda46f`, on `9fdce32`. Commits: S1, S2, S3, S4 (with the weak tests) and the README. Every
reproduction below was run on this machine (Docker 29, the pinned image, bwrap) before anything was changed, and again after.

### S1. Attribution of a failure of the service

**The rule, where it lives.** `services.Running` counts the commands of the build served in its container (`commands`, since the
start or the last replacement). `Running.begin` (the before-hook, called by `cli.Ctx.before` through `services.Hook`) resets the database
unless the last command's `settle` already did; a reset that fails when `commands == 0` is `ServiceFailed` (the factory's: a failed first reset
of a fresh container), and when a command has run it is that command's: `_note` records it (event `service_fault`), `_replace` makes a new
container in the same object (same socket directory, labels and `expires`, the dead server's socket and lock removed) and the command that
is about to start gets it. `Running.settle` (the after-hook, `services.Hook.after`, called from `gate._run_cmd` through `gate._settled` and from
`holdout._run_one`) resets the database right after the command: the one reliable probe, since a server in crash recovery still shows as
running (it waits up to `RECOVERY_WAIT_S` while psql says the server is recovering or crashed under the reset). A failure there sets
`broken`, and `Hook.after` forces a non-zero status and appends `[factory] <reason>` to the command's output (`services.FAULT_MARK`; only the
last such line of the tail counts: `fault_in`). `_explain` words the reason from `docker inspect` and the server's log: "the database server
stopped during this stage: its data area (512 MB) is full (...)", "... was killed during this stage at its memory limit (1 GB)", "the
database could not be reset after this stage: <the server's message>", or the exit code. A container that cannot be inspected (a build cannot
remove its container) and a daemon that does not answer stay the factory's `ServiceFailed`, as does a replacement that fails.
`Running.healthy` is kept for what it can still tell (a container that is gone with no command to blame) and returns True while a fault
waits for its replacement. The four `served.healthy(...)` post-checks of `nodes._gate`, `mutation_checked`, `red_check` and `run_scenarios` are
removed: they were the path that turned a red into the factory's failure.

**Each context.** Gate: `run_stack_gate` appends the reason to `stage <name> failed (exit N)` (one line, `gate.py`); the attempt is charged as
for any red (no `uncharge_attempt`, since no `ServiceFailed`). Mutation: no line of `gate.run_mutation` or `_run_mutant` changed. A mutant
whose run leaves the database broken comes back from `_run_cmd` with a non-zero status, which is what `run_mutation` already counts as
noticed, and the next mutant's `before` replaces the container. `nodes.mutation_checked` lost only the `healthy` post-check. Scenarios:
`holdout._run_one` calls the hook's `settle` after the command and fails the scenario with the reason. Red check: see the decision below.
The frozen backward run uses the same `before` hook of `gate.run_cmd`, so it gets this path with no code of its own.

**The red check, decision.** A tests-only run whose database was broken by the tests is red, which is what the check wants, and nothing
is given back. It can fake a red only for a build whose tests break the database, and such a build is red anyway: a test that kills the
server is a failing test; one that does so whatever the code does is red in the gate that judges the finished work as well (the same
container logic, the same reason), so no green is bought and no real red is hidden. Giving the attempt back for it, as before, was the
bug: it let the build's code stop the run for free.

**Reproductions.** `exp.py template`: before, the next reset failed with `cannot drop a template database`, the gate raised `ServiceFailed`, the
attempt was given back and the run stopped; after `reset.sql` clears `IS_TEMPLATE` (as two columns of one `\gexec` row: `ALTER DATABASE ... IS_TEMPLATE false` and
`DROP DATABASE ... WITH (FORCE)`), the reset succeeds and `ReviewS1Real.test_a_template_database_made_by_a_stage_no_longer_stops_the_reset` passes (it is red against the old
`reset.sql`: tried). `exp.py fill_insert` (and my `fill3.py` to `fill5.py`, which catch the client's EOF): before, the server exited with no space left and `healthy` said "the factory's failure";
after, `ReviewS1Real.test_a_stage_that_fills_the_data_area_is_red_with_the_reason_and_the_attempt_is_charged` goes through `nodes.gate`: the stage is red with the data-area reason,
`issue_attempts` is charged, the gate returns, and the next command gets a fresh server (`faults == 1`). `test_the_next_scenario_after_one_that_fills_the_data_area_has_a_fresh_server` and
`test_a_mutant_that_kills_the_server_is_noticed_and_the_check_goes_on` (counted == the sites drawn, the verdict kept) are the scenario and mutation cases. A find
of the first runs of `services check`: the reset of a server that crashes while the reset itself runs said "server closed the connection unexpectedly", and the reason was lost because the log tail
that `_explain` searched was the last 600 characters; it now reads the last 200 lines whole, and a reset that dies in the middle is waited through like a recovery.

### S2. The operator's `PG*` variables

`sandbox.service_free(env, extra)` drops every `PG*`, `DATABASE_URL`, `JDBC_DATABASE_URL` and `FACTORY_SERVICES` from a base environment when `extra` carries `FACTORY_SERVICES` (only the factory's own
service environment does: a stack's `env` cannot). `sandbox.env` applies it when the policy has binds; `gate._run_cmd`, `holdout._host_env` and `llm.claude_runner` apply it on their sandbox-off
paths. A build without a service has the environment it had (`ReviewS2OperatorEnvironment` shows that a policy without binds, and a stack's own `env` without the service's marker, keep every variable the operator has).
Reproduction (`hostenv.py`): before, `PGTZ`, `PGOPTIONS` and `PGSERVICE` of the operator's shell reached the stage; after, none does. `ReviewS2Real` plants the three in the orchestrator's environment and
runs the real gate in bwrap with a stage that fails if any `*operator*` value is seen, and one that needs the server's own time zone.

### S3. `hint_failing`

Reproduced with the service mocked: before, a database-backed hidden scenario run by `hint_failing` failed (no database), so the implementer was told it failed. Now `hint_failing` calls `nodes.run_scenarios`, so the
scenarios have the service, its reset and the stack's `[run] prepare`. A `ServiceFailed` in it is swallowed by the function's existing `except Exception` into `skip("run_error")`: the hint is an optional
experiment, and a run that passes without it passes with it. `ReviewS3HintWithService` (mocked) and `ReviewS3Real` (real) hold it.

### S4

1. `services.endpoint()` (`docker context inspect`, `DOCKER_HOST` as the fallback) and `endpoint_problem()`: a non-Unix endpoint, or a socket whose real path is not under `/run`, is refused by `image_problem` (so by
   `check`, `start`, `state_problem` and every resume). The check names the endpoint on its first line.
2. `probe()` runs the real command policy (`probe_policy`: `ServiceFailed` when there is none) and the environment `sandbox.env` builds from the operator's own; the isolation probe also looks for the
   endpoint's own socket. Tests: a `DOCKER_BUILDKIT` planted with `sandbox.scrub_env` made the identity function makes the line FAIL; a socket in `/var/tmp` (visible in the sandbox; `/tmp`, home and `/run` are not) planted as `DOCKER_HOST`
   makes `bin/factory services check postgres` FAIL (ran it by hand too: PASS plain, `FAIL ... the Docker endpoint is the socket /var/tmp/.../docker.sock, which a sandbox can see` with the plant, exit 1).
3. `services.sandbox_problem(cfg, *, wiring_test_without_sandbox=False)`; used by `state_problem`, `cli.new_services_problem`, `nodes.ready_services`/`decided_services` (through `ctx.wiring_test_without_sandbox`, a `Ctx` field no configuration sets),
   `cli.run(..., wiring_test_without_sandbox=)` and `services.check`. The tests of the wiring pass the argument; the classes that reach `bench.grade` and `stackcheck` (which have no such argument, and whose files others are changing) patch
   `services.sandbox_problem` through the helper `wiring_without_sandbox()`; a key `wiring_test_without_sandbox` in `[sandbox]` does nothing (tested). The real tests stay under bwrap.
4. `state["service_specs"]`, set where `service_images` is (`pin_services`, `cli.new`, `bench`), compared by `state_problem`, and used by `services.running` (`pinned_spec`).
5. The fallback socket root is `state_dir/.svc`, which every sandbox masks (tested in bwrap).
6. `gc_doubt`: an owner in another PID namespace (new label `pidns`), a `/proc` this process may not read (`UNREADABLE`) or a label that cannot be parsed is said (`note`) and left; `gc --all` lists `(name, service, run, pid)` of what it would remove before asking
   (`confirm(doomed)` now takes the list); `list` says what gc cannot tell.
7. `nodes.gate_limit` uses `DRAW_FACTOR * max + 1`.
8. `Running.stop` does not mark itself stopped when `docker rm` fails (a warning, and the directory is left to gc); SIGHUP is handled like SIGTERM (`cli.main`); a timed-out `docker run` is followed by `rm -f -v <name>`.
9. A socket directory that cannot be made, and a `docker` that cannot be executed (`OSError`: returncode 126), are `ServiceFailed`.
10. README (CONNECTION LIMIT 30, the limits). 11. README (`DOCKER_*`).

Weak tests: S-5 chained with `&&`; `test_the_nodes_that_get_a_service...` runs `nodes.call` for ten node names and counts containers; the leak test of `functional` has the template database and the disk fill; the reset-failure
wiring test keeps its "No such container" case (still the factory's) and `ReviewS1Wiring` has the reset that fails while the server is up.

### Departures

- The guides: `stacks/*/guide-postgres.md` are not touched (other agents are writing them); the README has "Limits a build can meet" and the report gives the text.
- `Hook` is a callable object rather than a bare function, so that every call site that already takes `before=` is unchanged; `gate._settled` and `holdout._run_one` use `after`/`settle` through `getattr`.
- S4.3's parameter: not on `bench.grade` or `stackcheck` (see S4.3 above).
- `gate.run_stack_gate` gains one line (the reason of a failed stage). `gate.run_mutation` is untouched.
- `hint_failing` now also runs the stack's `[run] prepare` (a consequence of going through `run_scenarios`).
- `ServiceFailed` in `hint_failing` is swallowed (skip, not stop): a departure from "services failures stop the run", on purpose.

### Verified by running and reasoned

**Run.** The full suite once, in the background, after the S4 and README commits: `Ran 2473 tests in 2094s, OK (skipped=4)` (the base: 2,406 passing). It passed with `Round7Bytecode` in it. Targeted runs:
`ReviewS1Real` (fill, scenario, mutant), `ReviewS4Real` (check pass) and `ServicesReal` (check) five times each, one container at a time: 25 runs, 24 passed. The one failure, `ServicesReal.test_services_check_postgres_passes_and_leaves_nothing_behind`,
was its own cleanup assertion, `(volumes, labelled containers)` `(9, 1)` against `(9, 0)`: the test counts every labelled container on the machine, and other agents' `sf-pg-project-gate-*` containers come and go (two were up when
I looked); its output was not kept, so this is an inference from the figures and not a proof. It had failed once before in a group run, before the fill race below was fixed; since then 5 of 6 runs of it passed (the loop, and the full suite) and the 6th is the one above.
`bin/factory services check postgres` (the shipped `[services.postgres]` block uncommented for the run, `config.toml` restored): PASS on all 15 lines, three times; with `DOCKER_HOST` at a proxy socket in `/var/tmp` it
fails (`FAIL service postgres: the Docker endpoint is the socket ..., which a sandbox can see`, exit 1). The SIGHUP handler first replaced an ignored SIGHUP (`nohup`): fixed, so it is installed only for a signal that was not ignored, with a test of each case.

**Reasoned, not run.** (a) The frozen backward run (another agent's slice) passes the same `before=` hook to `gate.run_cmd`, so it gets the attribution through `_settled`; it has no test of it here. (b) A replacement keeps the `expires` of the first
container: many mutants that each kill the server do not extend it, and `gate_limit` (stages + `DRAW_FACTOR * max` + 1 runs, each at the test timeout) is the bound; a gate that the timeouts make longer than that is the one gc could still take. (c) `Hook.after`
forces a non-zero status, so a command that ended with a broken database is red whatever it exited; a build cannot print the `[factory]` line to make a pass red (`fault_in` takes only the last line of the tail and `after` is what appends it, tested), and a
red it could force it could force by exiting 1. (d) `docker rm` of a container a command of the build killed the server of is not possible from a sandbox: the factory's own container is out of its reach.

**More departures.** `factory/bench.py` has one added line (`state["service_specs"] = services.pinned_specs(...)` beside `service_images`), in a file another agent changes: a cherry-pick may need a hand there. The `RECOVERING` additions and the 200-line log read
(S1 behaviour) landed in the S4 commit, since they were found by the check that commit made able to fail. `gate.run_mutation` and `_run_mutant`: no line changed.
