"""Services: real engines for the gates, started and stopped by the orchestrator, never by anything it sandboxes.

A service (v1: `postgres`) is one container of an image the operator pulled with `bin/factory services pull <name>`. The orchestrator
runs `docker` itself with an argv (never a shell) outside every sandbox. No sandbox gets the Docker socket (`/run` is masked and the
`DOCKER_*` variables are dropped, `sandbox.scrub_env`) and a container has no network: the only way in is a socket directory that is
bound read-only into the one sandbox that needs it (`sandbox.Policy.binds`). A run never pulls (`docker run --pull never`).

One container serves one judging context (a gate run, a red check, a scenario run, a coding session). Freshness per use comes from
`Running.reset`, run before every sandboxed command: it leaves a role `app` and an empty database `app` and nothing else. The
container's entrypoint is `services/<name>/start.sh`, the factory's own file, bound read-only: one server start, no temporary init
server. Containers carry labels (`LABEL_*`) so that `gc` finds the ones whose owner is gone, whatever killed it.

This module is slices A1 and A2 of docs/superpowers/plans/2026-12-06-services-frozen-tests-bench.md: `nodes.serving` calls `running` for the gate, the
red check, the scenarios and the sessions, and `cli.Ctx` turns the running service into a bind, variables and a `before` hook.
"""
from __future__ import annotations

import contextlib
import dataclasses
import functools
import json
import os
import re
import secrets
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import sandbox
from .graph import MachineStopped

ROOT = Path(__file__).resolve().parent.parent
KNOWN = ("postgres",)
KEYS = ("image", "memory", "cpus", "data", "timezone")
IMAGE_RE = re.compile(r"^[a-z0-9./:_-]+@sha256:[0-9a-f]{64}$")
SIZE_RE = re.compile(r"^[1-9][0-9]{0,3}[mg]$")
TZ_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_+/-]{0,63}$")
LABEL = "org.software-factory"
LABELS = ("service", "run", "pid", "pidstart", "expires", "sock", "pidns")
INSIDE = "/run/factory-services"   # where a sandbox sees the socket directory of a service: `<INSIDE>/<name>`
SOCKET_NAME = ".s.PGSQL.5432"
CONTAINER_SOCKETS = "/var/run/postgresql"
EXPIRY_MARGIN_S = 600
READY_TIMEOUT_S = 30.0
READY_POLL_S = 0.05
DOCKER_TIMEOUT_S = 60
RECOVERY_WAIT_S = 15.0   # how long a reset waits for a server that is in crash recovery (it comes back, or it stops and the container says why)
RECOVERY_POLL_S = 0.3
RECOVERING = re.compile(r"not yet accepting connections|is starting up|is in recovery mode|is shutting down|the database system is|"
                        r"server closed the connection unexpectedly|terminated abnormally")   # the last two: the server crashed while the reset ran
SOCKDIR_GRACE_S = 300   # an unused socket directory younger than this may belong to a start that is still running
MAX_SOCKET_PATH = 107
EVENT_KINDS = frozenset({"service_start", "service_stop", "service_gc", "service_fault"})
RESTARTED = "factory-restarted"   # what reset.sql raises when the server has crashed and recovered since setup.sql (its mark is gone)
FULL = "factory-full"             # what reset.sql raises when the databases and the log fill the data area and the server is still up (the write that failed was an ERROR)
FAULT_MARK = "[factory] "   # starts the last line of a command's output when `Running.settle` found its database broken


class ServiceFailed(MachineStopped):
    """The service could not be started, or is gone: the factory's failure, not the build's. `factory resume <slug> --retry` continues.
    Only what happened before any command of the build ran in the container (a failed start, a failed first reset of a fresh container), or
    what no command of the build can do (the container removed, the daemon gone), is this: what the build's own commands did to the database is
    the build's (`Running.settle`)."""


@dataclasses.dataclass(frozen=True)
class Spec:
    name: str
    image: str
    memory: str = "1g"
    cpus: float = 2.0
    data: str = "512m"
    timezone: str = "Asia/Kolkata"


def check_config(table: object) -> str | None:
    """A problem with the `[services]` table of the configuration, or None. An absent (or empty) table is the feature off."""
    if table is None:
        return None
    if not isinstance(table, dict):
        return "[services] must be a table with one sub-table per service"
    for name, spec in table.items():
        where = f"[services.{name}]"
        if name not in KNOWN:
            return f"{where}: unknown service (this version knows: {', '.join(KNOWN)})"
        if not isinstance(spec, dict):
            return f"{where} must be a table"
        if unknown := sorted(set(spec) - set(KEYS)):
            return f"{where}: unknown key {unknown[0]!r} (keys: {', '.join(KEYS)})"
        image = spec.get("image")
        if not isinstance(image, str) or not IMAGE_RE.match(image):
            return f"{where}: image must be a reference pinned by digest, like docker.io/library/postgres:18.7-trixie@sha256:<64 hex digits>"
        for key in ("memory", "data"):
            if key in spec and (not isinstance(spec[key], str) or not SIZE_RE.match(spec[key])):
                return f"{where}: {key} must be a size such as \"512m\" or \"1g\""
        if "cpus" in spec:
            cpus = spec["cpus"]
            if isinstance(cpus, bool) or not isinstance(cpus, (int, float)) or not 0.1 <= cpus <= 16:
                return f"{where}: cpus must be a number from 0.1 to 16"
        if "timezone" in spec and (not isinstance(spec["timezone"], str) or not TZ_RE.match(spec["timezone"])):
            return f"{where}: timezone must be a zone name such as \"Asia/Kolkata\""
        if "timezone" in spec and (known := known_zones()) and spec["timezone"] not in known:
            return (f"{where}: timezone {spec['timezone']!r} is not a zone this machine knows (the names of Python's zoneinfo, which are the ones the "
                    "server and the JVM read): use a name such as \"Asia/Kolkata\"")
    return None


@functools.lru_cache(maxsize=1)
def known_zones() -> frozenset[str]:
    """The zone names `zoneinfo` knows here (empty when the machine has no time zone database: then nothing is refused for its name)."""
    import zoneinfo
    return frozenset(zoneinfo.available_timezones())


def configured(cfg: dict) -> dict[str, Spec]:
    """The services the configuration names (empty: the feature is off). `check_config` has accepted the table."""
    table = cfg.get("services") or {}
    return {name: Spec(name, **{k: (float(v) if k == "cpus" else v) for k, v in table[name].items()}) for name in table}


def spec_of(cfg: dict, name: str) -> Spec:
    specs = configured(cfg)
    if name not in specs:
        raise ServiceFailed(f"service {name} is not configured: add a [services.{name}] table to config.toml")
    return specs[name]


# ---- docker, always an argv, always outside every sandbox

def docker(args: list[str], *, timeout: float = DOCKER_TIMEOUT_S, input: str | None = None) -> subprocess.CompletedProcess:
    """`docker <args>`; never a shell. The hook the tests replace."""
    try:
        return subprocess.run(["docker", *args], capture_output=True, text=True, errors="replace", timeout=timeout, input=input)
    except FileNotFoundError:
        return subprocess.CompletedProcess(["docker", *args], 127, "", "docker is not on PATH")
    except OSError as e:   # not executable, no memory for a process: the daemon cannot be asked
        return subprocess.CompletedProcess(["docker", *args], 126, "", f"docker cannot be run: {e}")
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(["docker", *args], 124, "", f"docker {args[0]} timed out after {timeout}s")


def _tail(text: str, n: int = 400) -> str:
    return " ".join((text or "").split())[-n:]


def size_words(size: str) -> str:
    """"512m" as "512 MB", "1g" as "1 GB": what a session is told of a limit."""
    return f"{size[:-1]} {size[-1].upper()}B"


OVERHEAD_MB = 212   # what the data area holds besides a build's live data: the empty cluster (about 42 MB), the write-ahead log (kept under about 50 MB by start.sh) and a margin for indexes and temporary files


def live_mb(size: str) -> int:
    """The live data a build can count on in a data area of `size` ("512m": 300 MB). Measured with the settings of `services/postgres/start.sh`: 420 MB went in
    before the area was full, a table of 300 MB with its log fit with room to spare."""
    mb = int(size[:-1]) * (1024 if size[-1] == "g" else 1)
    return max(mb - OVERHEAD_MB, 0)


DATABASE_MB = 8   # what one `CREATE DATABASE` takes (a copy of template1, about 7.5 MB)


def full_cause(log: str, size: str) -> str:
    """What to tell a build whose command filled the data area: the line of the server's log that says "No space left on device" shows whether the
    write that failed was the data (a table, a database being made, a temporary file of a sort) or the write-ahead log. Words a session can act on."""
    at = log.find("No space left on device")   # the first one: the line that began it, in a log that `Running.logs` has made one line
    line = log[max(at - 160, 0):at] if at >= 0 else ""
    fit = f"about {live_mb(size)} MB of live data fit"
    if "pg_wal" in line or "log file" in line:
        return f"no room was left for the write-ahead log beside the data ({fit}; keep what a test writes in one go small)"
    if "pgsql_tmp" in line:
        return f"a query spilled more to temporary files than the area has room for ({fit}; sort and index less in one statement)"
    if "base/" in line or "global/" in line or "extend file" in line:
        return f"the live data and the databases it made came to more than it holds ({fit}; each CREATE DATABASE takes about {DATABASE_MB} MB)"
    return f"a test or a loop wrote more than it holds ({fit}; each CREATE DATABASE takes about {DATABASE_MB} MB; keep what a test writes small)"


def fault_in(out: str, unit: str = "command") -> str:
    """The text of what `Running.settle` found, when it is the last line of `out` (the output of a command of the build), else "". `unit` is
    what the command is called where it is told ("stage", "scenario"). The line is the factory's, written after the command ended; a build that
    prints one like it only changes the words of the reason a red result already has: it is never what makes a result red."""
    last = (out or "").rstrip().rsplit("\n", 1)[-1]
    text = last[len(FAULT_MARK):] if last.startswith(FAULT_MARK + "the database") else ""
    return text.replace("this command", f"this {unit}") if unit != "command" else text


class Hook:
    """What `cli.Ctx.before` is for a running service: called before a command of the build (`Running.begin`), with `after` for the command's
    result (gate, mutation check, red check, run preparation) and `settle` for a runner of its own (the scenarios). A runner that knows only the
    call still works: the next call finds what a command left and replaces the container."""

    def __init__(self, run: "Running"):
        self.run = run

    def __call__(self) -> None:
        self.run.begin()

    def settle(self) -> str:
        return self.run.settle()

    def after(self, code: int, out: str) -> tuple[int, str]:
        """(code, out) of a command that has ended: unchanged when its database is clean, otherwise a red result (a status that is not 0) whose
        output ends with a line that says what happened to the database."""
        fault = self.run.settle()
        if not fault:
            return code, out
        return code or 1, f"{out.rstrip()}\n{FAULT_MARK}{fault}\n"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Hook) and other.run is self.run

    def __hash__(self) -> int:
        return id(self.run)


NOT_INSTALLED = "docker is not installed (there is no `docker` on PATH)"


def docker_installed() -> bool:
    """Whether there is a `docker` on PATH (the one thing that is asked without running it: a machine that has none has nothing to collect)."""
    return shutil.which("docker") is not None


def daemon_problem() -> str | None:
    r = docker(["version", "--format", "{{.Server.Version}}"], timeout=20)
    if r.returncode == 0:
        return None
    if r.returncode == 127:   # `docker()` says so when the program is not there at all: no daemon to start
        return NOT_INSTALLED
    return f"the docker daemon does not answer (docker version exited {r.returncode}: {_tail(r.stderr)})"


def endpoint() -> str:
    """The endpoint the `docker` of this process talks to: what `docker context inspect` says about the current context (`DOCKER_HOST` and
    `DOCKER_CONTEXT` are already in it), `DOCKER_HOST` when the context cannot be read, "" for the default (`unix:///var/run/docker.sock`)."""
    r = docker(["context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], timeout=20)
    host = r.stdout.strip() if r.returncode == 0 else ""
    return host if host and host != "<no value>" else os.environ.get("DOCKER_HOST", "")


def endpoint_problem(host: str | None = None) -> str | None:
    """Why the Docker endpoint cannot be offered to a build, or None. A sandbox masks `/run` and drops `DOCKER_*`, and shares the host's network
    when the configuration says so: an endpoint that is a TCP (or ssh) address is reachable from a session, and a socket that is not under
    `/run` (its real path, `/var/run` is a link to it) is visible in the sandbox's view of the file system."""
    host = endpoint() if host is None else host
    if not host:
        host = "unix:///var/run/docker.sock"
    if not host.startswith("unix://"):
        return (f"the Docker endpoint is {host}, which is not a local socket: a sandbox that has the network (a session) could reach it, and "
                "with it every container and the host; services need a daemon on a Unix socket under /run")
    path = host[len("unix://"):]
    real = os.path.realpath(path)
    if not (real == "/run" or real.startswith("/run/")):
        return (f"the Docker endpoint is the socket {path}" + (f" ({real})" if real != path else "") + ", which a sandbox can see: only /run is "
                "masked in every sandbox, so a socket elsewhere (a rootless daemon's under your home, say) would be one a build could use")
    return None


def sandbox_problem(cfg: dict, *, wiring_test_without_sandbox: bool = False) -> str | None:
    """Why a service is refused under this configuration, or None: with `[sandbox] mode = "off"` the build's commands and sessions run with the
    operator's own rights, which include the Docker socket. `wiring_test_without_sandbox` is for the tests of the wiring, which run a mocked Docker
    without the sandbox: it is an argument of the functions that ask (never a key of the configuration), and nothing but a test passes it."""
    if wiring_test_without_sandbox or (cfg.get("sandbox") or {}).get("mode", "off") == "bwrap":
        return None
    return ('services need [sandbox] mode = "bwrap" in config.toml: with the sandbox off a build\'s commands run with your own rights, the Docker '
            "socket among them, and the database could not be told from the host's. Turn the sandbox on, or build without a service")


def image_present(image: str) -> bool:
    return docker(["image", "inspect", "--format", "{{.Id}}", image], timeout=30).returncode == 0


def image_problem(cfg: dict, name: str, image: str | None = None, resume: bool = True) -> str | None:
    """None when the daemon answers and the pinned image of `name` is on this machine, otherwise the one-line message of a stopped run. `resume`:
    the run exists and `factory resume <slug> --retry` goes on once the cause is gone (a command that has no run yet, `new` and the bench, says
    what to run and no more). A machine with no `docker` is told to install it, not to start a daemon, and that the table can go."""
    spec = spec_of(cfg, name)
    ref = image or spec.image
    then = ", then factory resume <slug> --retry" if resume else ""
    if problem := daemon_problem():
        if problem == NOT_INSTALLED:
            return (f"service {name}: {problem}: install Docker and run bin/factory services pull {name}{then}, "
                    f"or build without a service (remove the [services.{name}] table of config.toml)")
        if len(problem) > 150:   # the daemon's own words can run to a paragraph: the cause and the command are what the operator reads
            problem = problem[:147].rstrip(" ;:,") + "...)"
        return f"service {name}: {problem}: start the Docker daemon{then}"
    if problem := endpoint_problem():
        return f"service {name}: {problem}"
    if not image_present(ref):
        return (f"service {name} needs its image {ref}; it is not on this machine: run bin/factory services pull {name}{then} "
                "(a run never pulls an image)")
    return None


def left_out(cfg: dict, name: str, *, wiring_test_without_sandbox: bool = False) -> str | None:
    """Why the service `name` cannot be offered to a build on this machine now, None when it can: the cause and what to run, in one line (what the
    operator reads at the start of a run that goes on without it). The sandbox must be on, `docker` must be there, its daemon must answer on a
    local socket and the pinned image must be here; nothing is pulled or started."""
    if problem := sandbox_problem(cfg, wiring_test_without_sandbox=wiring_test_without_sandbox):
        return problem
    if problem := daemon_problem():
        if problem == NOT_INSTALLED:
            return f"{problem}. To have it: install Docker, then run `bin/factory services pull {name}`"
        if len(problem) > 150:   # the daemon's own words can run to a paragraph: the operator needs the cause, and the command
            problem = problem[:147].rstrip(" ;:,") + "...)"
        return f"{problem}. To have it: start the Docker daemon"
    if problem := endpoint_problem():
        return problem
    if not image_present(spec_of(cfg, name).image):
        return f"its image is not on this machine. To have it: run `bin/factory services pull {name}`"
    return None


def pinned_images(cfg: dict, names: list[str]) -> dict[str, str]:
    """`state["service_images"]` for a run that has `names` as its services: the image `config.toml` names for each now (`factory new --service`
    and `factory bench` set it when a run is started; `state_problem` stops a resume that finds another)."""
    specs = configured(cfg)
    return {n: specs[n].image for n in names}


SPEC_KEYS = ("memory", "cpus", "data", "timezone")


def spec_pin(spec: Spec) -> dict:
    """What a run pins of a service besides its image: the limits and the time zone of the engine (`state["service_specs"]`)."""
    return {k: getattr(spec, k) for k in SPEC_KEYS}


def pinned_specs(cfg: dict, names: list[str]) -> dict[str, dict]:
    """`state["service_specs"]` for a run that has `names` as its services: the limits and the time zone `config.toml` names for each now."""
    specs = configured(cfg)
    return {n: spec_pin(specs[n]) for n in names}


def pinned_spec(state: dict, name: str, image: str, cfg: dict) -> Spec | None:
    """The `Spec` a run pinned for `name` (with `image`), None when its state has none (a run from before the pin: the configuration's is used)."""
    pin = (state.get("service_specs") or {}).get(name)
    if not isinstance(pin, dict):
        return None
    if problem := check_config({name: {"image": image, **pin}}):
        raise ServiceFailed(f"the service {name} this run pinned is not one this version can start ({problem}): start a new run")
    return Spec(name, image, **{k: (float(v) if k == "cpus" else v) for k, v in pin.items()})


def state_problem(cfg: dict, state: dict, *, wiring_test_without_sandbox: bool = False) -> str:
    """Why the services of `state` cannot be used by a run that starts or resumes now, "" when they can. A run keeps the image it began with
    (`state["service_images"]`, pinned when the service was chosen): a state that has none yet is pinned to the configuration's now, one whose
    pin is not what `config.toml` says stops (the engine would be another build's), and the pinned image must be on this machine (a run never
    pulls). The limits and the time zone are pinned beside the image (`state["service_specs"]`) and are held to the same rule: an edit of
    `config.toml` in the middle of a run does not change the engine. With the sandbox off a service is refused (`sandbox_problem`). A run with
    no service makes no `docker` call."""
    names = state.get("services") or []
    if not names:
        return ""
    if problem := sandbox_problem(cfg, wiring_test_without_sandbox=wiring_test_without_sandbox):
        return problem
    specs = configured(cfg)
    pins = state.setdefault("service_images", {})
    spec_pins = state.setdefault("service_specs", {})
    for name in names:
        if name not in specs:
            return (f"this run has the service {name}, but config.toml has no [services.{name}] table: put it back (a run is judged by the "
                    "engine it began with), or start a new run")
        pinned = pins.setdefault(name, specs[name].image)
        if pinned != specs[name].image:
            return (f"this run began with service {name} as {pinned}, and config.toml now says {specs[name].image}: put the first back in "
                    f"[services.{name}] to resume (a run is judged by the engine it began with), or start a new run")
        now = spec_pin(specs[name])
        if (spec_pinned := spec_pins.setdefault(name, now)) != now:
            return (f"this run began with service {name} as {spec_pinned}, and config.toml now says {now}: put the first back in "
                    f"[services.{name}] to resume (a run is judged by the engine it began with), or start a new run")
        if problem := image_problem(cfg, name, pinned):
            return problem
    return ""


# ---- the socket directory

def sockroot(cfg: dict) -> Path:
    """Where the socket directories live: `$XDG_RUNTIME_DIR/sf-svc` (a 0700 tmpfs of the operator's, cleared at reboot, and short: a
    Unix socket path is at most 107 bytes), without it `.svc` inside the sandbox's `state_dir` (which every sandbox masks: nothing in it is seen)."""
    xdg = os.environ.get("XDG_RUNTIME_DIR")
    if xdg and os.path.isabs(xdg) and os.path.isdir(xdg):
        return Path(xdg) / "sf-svc"
    state = Path((cfg.get("sandbox") or {}).get("state_dir", sandbox.DEFAULT_STATE_DIR)).expanduser()
    return state / ".svc"


def _private_root(root: Path) -> None:
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    st = os.lstat(root)
    if not os.path.isdir(root) or root.is_symlink() or st.st_uid != os.getuid():
        raise ServiceFailed("the services' socket root is not a directory of this user")
    if st.st_mode & 0o077:
        root.chmod(0o700)


def make_sockdir(cfg: dict) -> Path:
    """A new socket directory: 0777 itself (the server's uid creates the socket in it), inside a 0700 directory of the operator's."""
    root = sockroot(cfg)
    _private_root(root)
    d = root / secrets.token_hex(6)
    d.mkdir(mode=0o777)
    d.chmod(0o777)
    if len(os.fsencode(d / SOCKET_NAME)) > MAX_SOCKET_PATH:
        shutil.rmtree(d, ignore_errors=True)
        raise ServiceFailed(f"the socket path would be longer than {MAX_SOCKET_PATH} bytes (set XDG_RUNTIME_DIR to a short directory)")
    return d


# ---- the container

UNREADABLE = "?"   # `proc_start`: this process cannot tell (a /proc it may not read, or none): not the same as "there is no such process"


def proc_start(pid: int) -> str | None:
    """Field 22 of /proc/<pid>/stat (the start time in ticks): with the pid it names one process for good. None when there is none, UNREADABLE
    when /proc cannot say (permission, or no /proc here)."""
    try:
        text = Path(f"/proc/{pid}/stat").read_text()
    except FileNotFoundError:
        return None if os.path.isdir("/proc/self") else UNREADABLE
    except ProcessLookupError:
        return None
    except (OSError, ValueError):
        return UNREADABLE
    fields = text[text.rfind(")") + 2:].split()
    return fields[19] if len(fields) > 19 else None


def container_name(slug: str, purpose: str) -> str:
    clean = lambda s, n: re.sub(r"[^a-z0-9]+", "", s.lower())[:n] or "x"
    return f"sf-pg-{clean(slug, 8)}-{clean(purpose, 10)}-{secrets.token_hex(3)}"


def run_argv(spec: Spec, *, name: str, image: str, sockdir: Path, labels: dict[str, str], factory_dir: Path | None = None) -> list[str]:
    """The `docker run` of a service container (A.3 of the design): no network, no capabilities, a read-only root, tmpfs for the data
    and `/tmp`, hard limits, the factory's own scripts bound read-only, and `--pull never` before the image."""
    scripts = (factory_dir or ROOT / "services") / spec.name
    for p in (sockdir, scripts):
        if "," in str(p):
            raise ServiceFailed("a comma in the path of the factory or of the socket directory breaks `docker run --mount`")
    argv = ["run", "--detach", "--pull", "never", "--name", name]
    for key, value in labels.items():
        argv += ["--label", f"{LABEL}.{key}={value}"]
    argv += ["--network", "none", "--user", "999:999", "--read-only",
             "--tmpfs", f"/var/lib/postgresql:rw,nosuid,nodev,size={spec.data},uid=999,gid=999,mode=0700",
             "--tmpfs", "/tmp:rw,nosuid,nodev,size=64m",
             "--mount", f"type=bind,src={sockdir},dst={CONTAINER_SOCKETS}",
             "--mount", f"type=bind,src={scripts},dst=/factory,readonly",
             "--cap-drop", "ALL", "--security-opt", "no-new-privileges=true",
             "--pids-limit", "200", "--memory", spec.memory, "--memory-swap", spec.memory, "--cpus", f"{spec.cpus:g}",
             "--shm-size", "128m", "--ulimit", "nofile=4096:4096",
             "--log-opt", "max-size=1m", "--stop-timeout", "2",
             "--env", f"FACTORY_PG_TIMEZONE={spec.timezone}",
             "--entrypoint", "/bin/sh", image, "/factory/start.sh"]
    return argv


PSQL = ["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-h", CONTAINER_SOCKETS, "-d", "postgres", "-o", "/dev/null"]


@dataclasses.dataclass
class Running:
    spec: Spec
    name: str
    host_dir: Path
    image: str
    purpose: str = ""
    started_at: float = dataclasses.field(default_factory=time.monotonic)
    ready_s: float = 0.0       # `docker run` to a server that answers
    init_s: float = 0.0        # the first setup and reset after that
    resets: int = 0
    reset_seconds: float = 0.0   # what the resets took in all (`nodes.gate`'s event says it: `service_seconds`)
    stopped: bool = False
    labels: dict = dataclasses.field(default_factory=dict)   # the labels of the container, kept (with `expires`) for a replacement
    commands: int = 0          # commands that have started in this container since it was started or replaced (`begin`)
    clean: bool = False        # the database was reset after the last command (or is as `start` left it): the next `begin` need not reset
    broken: bool = False       # a command left the database unusable and the container is to be replaced before the next command
    faults: int = 0            # what the build's commands did to the database in this context (`settle`, `begin`): each replaced the container
    on_fault: object = None    # called with the fault's text (`running` sets it: the `service_fault` event)

    @property
    def bind(self) -> tuple[Path, str]:
        """(the host directory, where a sandbox sees it): what `sandbox.Policy.binds` takes."""
        return self.host_dir, f"{INSIDE}/{self.spec.name}"

    def env(self, inside: bool) -> dict[str, str]:
        """The variables the orchestrator sets for a command (A.4): the sockets directory as the sandbox sees it, or as the host does."""
        d = self.bind[1] if inside else str(self.host_dir)
        return {"PGHOST": d, "PGPORT": "5432", "PGUSER": "app", "PGDATABASE": "app", "PGSSLMODE": "disable", "PGCONNECT_TIMEOUT": "5",
                "DATABASE_URL": f"postgresql://app@/app?host={d}",
                "JDBC_DATABASE_URL": ("jdbc:postgresql://localhost/app?user=app&sslmode=disable&socketFactory="
                                      f"org.newsclub.net.unix.AFUNIXSocketFactory$FactoryArg&socketFactoryArg={d}/{SOCKET_NAME}"),
                "FACTORY_SERVICES": self.spec.name, "FACTORY_PG_TIMEZONE": self.spec.timezone}

    def _psql(self, *files: str, timeout: float = DOCKER_TIMEOUT_S) -> subprocess.CompletedProcess:
        args = [a for f in files for a in ("-f", f"/factory/{f}")]
        size = self.spec.data
        area = int(size[:-1]) * (1024 if size[-1] == "g" else 1)
        return docker(["exec", "-u", "postgres", self.name, *PSQL, "-v", f"area_mb={area}", *args], timeout=timeout)

    def reset(self) -> None:
        """Leave a role `app` and an empty database `app`, and nothing else, as the superuser (reset.sql). A failure here is the factory's
        (`ServiceFailed`): this is for what no command of the build has used (`start`, `check`); a command's own use goes through `begin` and
        `settle`, which tell the build's failures from the factory's."""
        t = time.monotonic()
        r = self._psql("reset.sql")
        if r.returncode:
            self.healthy()
            raise ServiceFailed(f"service {self.spec.name}: the reset failed ({_tail(r.stderr)})")
        self.resets += 1
        self.reset_seconds += time.monotonic() - t

    def healthy(self, during: str = "") -> bool:
        """True while the container runs, or while a fault that a command of the build caused waits for its replacement (`broken`); `ServiceFailed`
        when the server is gone and no command explains it (the red is the factory's, not the build's)."""
        if self.broken:
            return True
        r = docker(["inspect", "-f", "{{.State.Running}} {{.State.OOMKilled}} {{.State.ExitCode}}", self.name], timeout=20)
        parts = r.stdout.split()
        if r.returncode == 0 and parts[:1] == ["true"]:
            return True
        why = "it is gone" if r.returncode else ("OOM-killed at the memory limit" if parts[1:2] == ["true"] else f"exit code {' '.join(parts[2:3])}")
        raise ServiceFailed(f"{self.spec.name} stopped{f' during {during}' if during else ''} ({why}): this is the factory's failure, "
                            "not the build's; the attempt is not counted. See the output of `docker logs` in errors.log; "
                            "factory resume <slug> --retry")

    # ---- what a build's command does to its database: attributed to the build

    def _reset_fault(self) -> str:
        """Reset the database (a reset is the one reliable probe: a server in crash recovery still shows as running). "" when it worked, else
        what happened to the database, in words a coding session can act on. `ServiceFailed` when what is wrong cannot be a command's: the
        container is gone (a build cannot remove it) or the daemon does not answer."""
        t = time.monotonic()
        r = self._psql("reset.sql")
        deadline = t + RECOVERY_WAIT_S
        while r.returncode and RECOVERING.search(r.stderr) and time.monotonic() < deadline:   # a server that crashed restarts or gives up: wait for which
            time.sleep(RECOVERY_POLL_S)
            r = self._psql("reset.sql")
        if r.returncode == 0:
            self.resets += 1
            self.reset_seconds += time.monotonic() - t
            return ""
        return self._explain(r)

    def _explain(self, failed: subprocess.CompletedProcess) -> str:
        state = docker(["inspect", "-f", "{{.State.Running}} {{.State.OOMKilled}} {{.State.ExitCode}}", self.name], timeout=20)
        if state.returncode:
            raise ServiceFailed(f"service {self.spec.name}: the container {self.name} cannot be inspected ({_tail(state.stderr)}): this is the "
                                "factory's failure, not the build's (a build cannot remove its container); the attempt is not counted. "
                                "factory resume <slug> --retry")
        running, oom, code = (state.stdout.split() + ["", "", ""])[:3]
        log = self.logs(200, 20000)   # a crash dumps a good deal after the line that says why
        full = "No space left on device" in log
        here = f"({size_words(self.spec.data)})"
        if oom == "true":
            return f"the database server was killed during this command at its memory limit ({size_words(self.spec.memory)})"
        if FULL in failed.stderr and running == "true":   # the server is up: a write was refused with an ERROR and the command went on, or ended
            return f"the database's data area {here} is full after this command: {full_cause(log, self.spec.data)}"
        if full:
            return f"the database server stopped during this command: its data area {here} is full: {full_cause(log, self.spec.data)}"
        if RESTARTED in failed.stderr:   # the server came back by itself: what it lost is what the command did to it
            return f"the database server crashed during this command and restarted: {_tail(log[-600:], 300)}"
        if running != "true":
            return f"the database server stopped during this command (exit code {code}): {_tail(self.logs(3), 200)}"
        return f"the database could not be reset after this command: {_tail(failed.stderr, 300) or 'docker exec exited ' + str(failed.returncode)}"

    def _note(self, fault: str) -> None:
        self.faults += 1
        if callable(self.on_fault):
            self.on_fault(fault)

    def begin(self) -> None:
        """Called just before a command of the build starts (`cli.Ctx.before`): the database is empty. After `settle` it already is; otherwise it
        is reset here. A reset that fails in a container no command has run in is the factory's (`ServiceFailed`); in one a command has used it
        is that command's: the container is replaced and the command that is about to start gets a fresh one. A replacement that fails is the
        factory's."""
        if self.broken:
            self._replace()
        if not self.clean:
            fault = self._reset_fault()
            if fault:
                if not self.commands:
                    raise ServiceFailed(f"service {self.spec.name}: the reset failed in a container no command has used ({fault})")
                self._note(fault)
                self._replace()
        self.clean = False
        self.commands += 1

    def settle(self) -> str:
        """Called when a command of the build has ended: reset the database now, so that what the command left is judged as its own. "" when
        the database is clean again. Otherwise the text of what happened (the server stopped: its data area is full, it was killed at its memory
        limit, or the reset failed with the server's message), and the container is to be replaced before the next command: this is the build's
        red, never the factory's. The check cannot be abused for a green: a command that left its database broken is red whatever it exited."""
        if self.broken or not self.commands:
            return ""
        fault = self._reset_fault()
        if fault:
            self.broken = True
            self._note(fault)
            return fault
        self.clean = True
        return ""

    def _replace(self) -> None:
        """A new container in place of this one: the same object and the same socket directory (the sandboxes of the context were built with its
        bind), and the labels the first had, `expires` too. A failure here is the factory's."""
        with contextlib.suppress(OSError):
            os.utime(self.host_dir, None)   # refresh mtime so a concurrent services.gc() does not delete host_dir mid-replacement
        docker(["rm", "-f", "-v", self.name], timeout=30)
        self.name = container_name(self.labels.get("run", "x"), self.purpose)
        self.broken = False
        self.commands = 0
        for leftover in self.host_dir.iterdir():   # the dead server's socket and lock: the directory is ours and not sticky
            with contextlib.suppress(OSError):
                leftover.unlink()
        try:
            self._boot()
        except BaseException:
            docker(["rm", "-f", "-v", self.name], timeout=30)
            raise
        self.clean = True

    def _boot(self) -> None:
        """`docker run`, wait for the server, setup.sql and the first reset: what `start` and `_replace` both do."""
        t0 = time.monotonic()
        r = docker(run_argv(self.spec, name=self.name, image=self.image, sockdir=self.host_dir, labels=self.labels))
        if r.returncode:
            if r.returncode == 124:   # `docker run` timed out: the daemon may still have made the container
                docker(["rm", "-f", "-v", self.name], timeout=30)
            raise ServiceFailed(f"service {self.spec.name}: docker run exited {r.returncode}: {_tail(r.stderr)}")
        self.wait_ready()
        ready = time.monotonic() - t0
        r = self._psql("setup.sql", "reset.sql")
        if r.returncode:
            raise ServiceFailed(f"service {self.spec.name}: setup failed ({_tail(r.stderr)}) {self.logs()}")
        self.resets += 1
        self.ready_s += ready   # a replacement adds to what the first start took
        self.init_s += time.monotonic() - t0 - ready

    def logs(self, n: int = 20, chars: int = 600) -> str:
        return _tail(docker(["logs", "--tail", str(n), self.name], timeout=20).stderr, chars)

    def wait_ready(self, timeout_s: float = READY_TIMEOUT_S) -> None:
        deadline = time.monotonic() + timeout_s
        while True:
            r = docker(["exec", "-u", "postgres", self.name, "pg_isready", "-q", "-h", CONTAINER_SOCKETS], timeout=20)
            if r.returncode == 0:
                return
            if "is not running" in r.stderr or "No such container" in r.stderr or time.monotonic() > deadline:
                raise ServiceFailed(f"service {self.spec.name} did not become ready: {_tail(r.stderr, 200)} {self.logs()}")
            time.sleep(READY_POLL_S)

    def stop(self) -> float:
        """`docker rm -f -v` and the socket directory; idempotent. Returns the seconds the removal took."""
        if self.stopped:
            return 0.0
        t = time.monotonic()
        r = docker(["rm", "-f", "-v", self.name], timeout=30)
        if r.returncode and "No such container" not in r.stderr:   # it may still be running: its socket directory is its own, and gc removes both
            print(f"warning: docker rm of {self.name} failed ({_tail(r.stderr, 200)}): it is left, with its socket directory, for `factory services gc`",
                  file=sys.stderr)
            return time.monotonic() - t
        shutil.rmtree(self.host_dir, ignore_errors=True)
        self.stopped = True
        return time.monotonic() - t


def current_pidns() -> str:
    """This process's PID namespace (`pid:[<inode>]`), "" when it cannot be read: a label says where its owner's pid means anything."""
    try:
        return os.readlink("/proc/self/ns/pid")
    except OSError:
        return ""


def start(cfg: dict, slug: str, name: str, purpose: str, *, limit_s: float = 3600, image: str | None = None,
          now=time.time, spec: Spec | None = None) -> Running:
    """Start one container of the service `name` for `slug`, wait until it answers and run setup.sql and reset.sql. The container is
    removed again when anything here fails or is interrupted. `limit_s` is how long the context may take: the container's label says
    when gc may remove it whatever its owner is doing. `spec`: the limits and the time zone the run pinned (default: the configuration's now). Anything
    that cannot be made here (the socket directory) is a `ServiceFailed` too: no attempt is charged for it. Never pulls."""
    spec = spec or spec_of(cfg, name)
    ref = image or spec.image
    if problem := image_problem(cfg, name, ref):
        raise ServiceFailed(problem)
    try:
        sockdir = make_sockdir(cfg)
    except OSError as e:
        raise ServiceFailed(f"service {name}: the socket directory cannot be made ({type(e).__name__}: {e.strerror or e}): "
                            f"{sockroot(cfg)} must be a directory this user may write") from None
    cname = container_name(slug, purpose)
    pid = os.getpid()
    labels = {"service": name, "run": slug, "pid": str(pid), "pidstart": proc_start(pid) or "", "sock": sockdir.name,
              "expires": str(int(now() + limit_s + EXPIRY_MARGIN_S)), "pidns": current_pidns()}
    t0 = time.monotonic()
    run = Running(spec, cname, sockdir, ref, purpose, t0, labels=labels)
    try:
        run._boot()
        run.clean = True   # setup.sql and reset.sql have just run: the first command needs no reset of its own
    except BaseException:
        run.stop()
        raise
    return run


def limit_s(cfg: dict, purpose: str) -> float:
    """How long a context of this purpose may take at most (what its container's `expires` label is made of)."""
    if purpose == "session":
        return float(max([v for v in (cfg.get("timeouts_s") or {}).values() if isinstance(v, (int, float))] or [1800]))
    if purpose == "scenarios":
        return float(max(cfg.get("max_holdout_total", 0), cfg.get("max_holdout_scenarios", 40))) * float(cfg.get("holdout_scenario_timeout_s", 30))
    return float(cfg.get("test_timeout_s", 600)) * 30   # a gate: every stage, the mutants and the baseline, a red check, a frozen run


@contextlib.contextmanager
def running(ctx, state: dict, purpose: str, *, image: str | None = None, limit: float | None = None):
    """The service(s) of a judging context. Yields None, and makes no `docker` call at all, when the state has no services. Otherwise
    yields the `Running` of the one service (v1 knows one), removes its container whatever happens, and writes `service_start` and
    `service_stop` events when `ctx` has `event`. `limit`: how many seconds the context may take at most (default `limit_s(cfg, purpose)`)."""
    names = list(state.get("services") or [])
    if not names:
        yield None
        return
    if len(names) > 1:
        raise ServiceFailed(f"this version runs one service per build (the state names {', '.join(names)})")
    name = names[0]
    emit = getattr(ctx, "event", None) or (lambda *a, **k: None)
    pinned = image or (state.get("service_images") or {}).get(name)
    t = time.monotonic()
    try:
        run = start(ctx.cfg, ctx.ws.name, name, purpose, limit_s=limit_s(ctx.cfg, purpose) if limit is None else limit, image=pinned,
                    spec=pinned_spec(state, name, pinned or spec_of(ctx.cfg, name).image, ctx.cfg))
    except BaseException:
        emit("service_start", purpose=purpose, service=name, seconds=round(time.monotonic() - t, 2), ok=False)
        raise
    emit("service_start", purpose=purpose, service=name, seconds=round(time.monotonic() - t, 2), ok=True)
    run.on_fault = lambda fault: emit("service_fault", purpose=purpose, service=name, what=fault[:300], replaced=True)
    try:
        yield run
    finally:
        seconds = run.stop()
        emit("service_stop", purpose=purpose, service=name, resets=run.resets, seconds=round(seconds, 2))


# ---- garbage collection

def labelled() -> list[dict]:
    """Every container (running or not) that carries a service label: id, name and the labels."""
    fmt = "\t".join(["{{.ID}}", "{{.Names}}", *(f'{{{{.Label "{LABEL}.{k}"}}}}' for k in LABELS)])
    r = docker(["ps", "-a", "--filter", f"label={LABEL}.service", "--format", fmt], timeout=30)
    if r.returncode:
        raise ServiceFailed(f"docker ps exited {r.returncode}: {_tail(r.stderr)}")
    rows = []
    for text in r.stdout.splitlines():
        cols = text.split("\t")
        if len(cols) == 2 + len(LABELS):
            rows.append({"id": cols[0], "name": cols[1], **dict(zip(LABELS, cols[2:], strict=True))})
    return rows


def gc_reason(row: dict, now: float, alive=None) -> str | None:
    """Why the container may go (it has expired, its owner is dead, its owner's pid was reused), or None. None is also what a container gets
    when this process cannot tell (`gc_doubt` says why): a label that cannot be read, an owner in another PID namespace or whose /proc entry
    is not readable here is not removed on that ground alone."""
    alive = alive or proc_start
    try:
        pid, expires = int(row["pid"]), float(row["expires"])
    except ValueError:
        return None
    if expires < now:
        return "it expired"
    if gc_doubt(row, alive=alive):
        return None
    start = alive(pid)
    if start is None:
        return f"its owner (pid {pid}) is gone"
    if start != row["pidstart"]:
        return f"its owner's pid {pid} was reused"
    return None


def gc_doubt(row: dict, alive=None, pidns=None) -> str | None:
    """Why this process cannot say whether the owner of the container is alive (the container is then left, `gc --all` removes it), or None."""
    alive = alive or proc_start
    try:
        pid = int(row["pid"])
        float(row["expires"])
    except ValueError:
        return "its labels cannot be read"
    here = current_pidns() if pidns is None else pidns
    if row.get("pidns") and here and row["pidns"] != here:
        return f"its owner (pid {pid}) runs in another PID namespace ({row['pidns']}, this process is in {here})"
    if not row.get("pidstart") or row["pidstart"] == UNREADABLE:
        return f"its owner (pid {pid}) start time was not recorded"
    if alive(pid) == UNREADABLE:
        return f"/proc/{pid} cannot be read here"
    return None


def gc(cfg: dict, *, everything: bool = False, now: float | None = None, alive=None, confirm=None, note=None) -> list[dict]:
    """Remove the labelled containers that have no live owner (or all of them, `everything`, after `confirm(doomed)` says yes: it is given the
    `(row, why)` of each), and the socket directories that no remaining container uses. Returns what was removed: `{id, name, why}` per
    container. A container whose owner cannot be told apart from a dead one here (`gc_doubt`) is left and `note(text)` says so."""
    now = time.time() if now is None else now
    rows = labelled()
    doomed = []
    for row in rows:
        if everything:
            doomed.append((row, "asked for with --all"))
        elif why := gc_reason(row, now, alive):
            doomed.append((row, why))
        elif (doubt := gc_doubt(row, alive)) and note is not None:
            note(f"{row['name']} (run {row['run']}) is left: {doubt}; `factory services gc --all` removes it")
    if everything and doomed and confirm is not None and not confirm(doomed):
        return []
    removed = []
    for row, why in doomed:
        if docker(["rm", "-f", "-v", row["id"]], timeout=30).returncode == 0:
            removed.append({"id": row["id"], "name": row["name"], "why": why})
    gone = {r["id"] for r in removed}
    used = {row["sock"] for row in rows if row["id"] not in gone}
    root = sockroot(cfg)
    for row in rows:   # the directory of a container that was just removed goes with it
        if row["id"] in gone and re.fullmatch(r"[0-9a-f]{12}", row["sock"]) and (root / row["sock"]).is_dir():
            shutil.rmtree(root / row["sock"], ignore_errors=True)
    if root.is_dir() and not root.is_symlink():
        for d in root.iterdir():
            try:
                old = now - d.lstat().st_mtime > SOCKDIR_GRACE_S
            except OSError:
                continue
            if d.name not in used and old and d.is_dir() and not d.is_symlink():
                shutil.rmtree(d, ignore_errors=True)
    return removed


# ---- the probe: a client that needs nothing but the standard library, run inside the command sandbox

PROBE = r'''
import json, os, socket, struct, sys

def rd(s, n):
    b = b""
    while len(b) < n:
        c = s.recv(n - len(b))
        if not c:
            raise EOFError("closed")
        b += c
    return b

def msg(s):
    t = rd(s, 1)
    (n,) = struct.unpack("!i", rd(s, 4))
    return t, rd(s, n - 4)

def text(body):
    for f in body.split(b"\0"):
        if f[:1] == b"M":
            return f[1:].decode("utf-8", "replace")
    return "?"

def connect(path, user):
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(10)
    s.connect(path)
    s.sendall(struct.pack("!ii", 8, 80877103))
    answer = rd(s, 1)
    if answer != b"N":
        return None, "SSLRequest answered %r" % answer
    body = struct.pack("!i", 196608) + b"user\0" + user.encode() + b"\0database\0" + user.encode() + b"\0\0"
    s.sendall(struct.pack("!i", len(body) + 4) + body)
    while True:
        t, b = msg(s)
        if t == b"E":
            return None, text(b)
        if t == b"R" and struct.unpack("!i", b[:4])[0] != 0:
            return None, "authentication asked for"
        if t == b"Z":
            return s, None

def query(s, sql):
    q = sql.encode() + b"\0"
    s.sendall(b"Q" + struct.pack("!i", len(q) + 4) + q)
    rows, error = [], None
    while True:
        t, b = msg(s)
        if t == b"D":
            (n,), pos, row = struct.unpack("!h", b[:2]), 2, []
            for _ in range(n):
                (ln,) = struct.unpack("!i", b[pos:pos + 4])
                pos += 4
                row.append(None if ln < 0 else b[pos:pos + ln].decode("utf-8", "replace"))
                pos += max(ln, 0)
            rows.append(row)
        elif t == b"E":
            error = text(b)
        elif t == b"Z":
            return {"rows": rows, "error": error}

mode, directory = sys.argv[1], sys.argv[2]
if mode == "sql":
    user = sys.argv[3]
    s, err = connect(directory + "/.s.PGSQL.5432", user)
    out = {"user": user, "connected": err is None, "error": err, "results": []}
    if s is not None:
        for sql in sys.argv[4:]:
            out["results"].append(query(s, sql))
    print(json.dumps(out))
else:
    docker = [p for p in (*sys.argv[3:], "/run/docker.sock", "/var/run/docker.sock", "/run/containerd/containerd.sock") if os.path.exists(p)]
    try:
        socket.create_connection(("1.1.1.1", 443), timeout=3).close()
        tcp = None
    except OSError as e:
        tcp = e.errno
    print(json.dumps({"docker_sockets": docker, "tcp_errno": tcp, "run": sorted(os.listdir("/run")), "env_docker": sorted(k for k in os.environ if k.startswith("DOCKER_"))}))
'''


def probe_policy(cfg: dict, run: Running, ws: Path) -> sandbox.Policy:
    """The command policy of the configuration with no network and the service's directory bound and its variables set, as `cli.Ctx` builds the
    one the gate runs under. There is none with the sandbox off (a service is refused then: `sandbox_problem`)."""
    base = sandbox.policies(cfg, ws)[1]
    if base is None:
        raise ServiceFailed(sandbox_problem(cfg) or "there is no command sandbox")
    env = {**dict(base.extra_env), **run.env(True)}
    return dataclasses.replace(base, network=False, binds=(*base.binds, run.bind), extra_env=tuple(sorted(env.items())))


def probe(cfg: dict, run: Running, mode: str, *args: str, timeout: float = 60) -> dict:
    """Run the probe inside the command sandbox (the policy the gate uses, no network) and return its JSON answer."""
    with tempfile.TemporaryDirectory(prefix="sf-probe-") as tmp:
        ws = Path(tmp)
        policy = probe_policy(cfg, run, ws)
        argv = sandbox.wrap(["python3", "-I", "-c", PROBE, mode, run.bind[1], *args], cwd=ws, policy=policy)
        env = sandbox.env(policy, dict(os.environ))   # the operator's own environment through the same function the gate uses: what it plants, it must drop
        r = subprocess.run(argv, cwd=ws, env=env, capture_output=True, text=True, timeout=timeout, preexec_fn=sandbox.preexec())
    if r.returncode:
        raise RuntimeError(f"the probe exited {r.returncode}: {_tail(r.stderr)}")
    return json.loads(r.stdout)


# ---- the commands

def pull(cfg: dict, name: str) -> int:
    spec = spec_of(cfg, name)
    if problem := daemon_problem():
        print(f"FAIL {problem}")
        return 1
    r = docker(["pull", spec.image], timeout=1800)
    if r.returncode:
        print(f"FAIL docker pull {spec.image} exited {r.returncode}: {_tail(r.stderr)}")
        return 1
    digest = spec.image.split("@", 1)[1]
    got = docker(["image", "inspect", "--format", "{{json .RepoDigests}}", spec.image], timeout=30)
    digests = json.loads(got.stdout) if got.returncode == 0 and got.stdout.strip() else []
    if not any(d.endswith("@" + digest) for d in digests):
        print(f"FAIL the pulled image has RepoDigests {digests}, not {digest}")
        return 1
    print(f"PASS pulled {spec.image}\n     RepoDigests: {', '.join(digests)}")
    return check(cfg, name)


def _count(argv: list[str]) -> int:
    return len(docker(argv, timeout=30).stdout.split())


def own(rows: list[dict] | None = None) -> list[dict]:
    """The labelled containers this process started (its pid and the start time of it are in the label): what a machine's other jobs run is not among
    them. `rows`: the result of `labelled()` (asked now when not given)."""
    pid = os.getpid()
    mine = proc_start(pid) or ""
    return [r for r in (labelled() if rows is None else rows) if r.get("pid") == str(pid) and r.get("pidstart") == mine]


def volumes_of(names: list[str]) -> set[str]:
    """The named volumes the containers `names` mount (anonymous volumes of the image are named too): `docker rm -v` takes them with the container."""
    if not names:
        return set()
    r = docker(["inspect", "--format", '{{range .Mounts}}{{if eq .Type "volume"}}{{.Name}} {{end}}{{end}}', *names], timeout=30)
    return set(r.stdout.split())   # a container that is gone meanwhile is an error of `inspect` for it alone: the others are still listed


def _stats(values: list[float]) -> str:
    return f"median {statistics.median(values):.2f}s, max {max(values):.2f}s"


def check(cfg: dict, name: str, runs: int = 5, out=print) -> int:
    """The self-test of a service (`bin/factory services check`): PASS and FAIL lines, and over `runs` runs the median and the maximum of
    `docker run` to ready, one reset and `docker rm -f -v`. Everything it starts is removed, and it says whether Docker's volumes and
    labelled containers are as they were."""
    failed = []

    def report(ok: bool, text: str) -> None:
        out(f"{'PASS' if ok else 'FAIL'} {text}")
        if not ok:
            failed.append(text)

    spec = spec_of(cfg, name)
    if problem := sandbox_problem(cfg):
        report(False, f"{problem} (nothing here would isolate the build from the host: the isolation lines of this check are not run)")
        return 1
    if problem := image_problem(cfg, name):
        report(False, problem)
        return 1
    report(True, f"image {spec.image} is on this machine; the Docker endpoint is {endpoint() or 'the default socket'}, which no sandbox can see")
    # what this check started is what it counts afterwards (its containers are the ones with its own pid in the label, and the volumes are theirs): a
    # build or a check of another job that runs on this machine at the same time starts and removes containers and volumes of its own
    seen: set[str] = set()      # names of the containers this check started (a replacement has a name of its own)
    volumes: set[str] = set()   # the named volumes they mounted
    ready, init, reset, remove = [], [], [], []

    def note() -> None:
        mine = own()
        seen.update(r["name"] for r in mine)
        volumes.update(volumes_of([r["name"] for r in mine]))
    for i in range(runs):
        run = start(cfg, "check", name, "check", limit_s=300)
        try:
            note()
            ready.append(run.ready_s)
            init.append(run.init_s)
            if i == 0:
                functional(cfg, run, report)
                note()
            t = time.monotonic()
            run.reset()
            reset.append(time.monotonic() - t)
        finally:
            remove.append(run.stop())
    report(True, f"over {runs} runs: docker run to ready {_stats(ready)}; setup and first reset {_stats(init)}; "
                 f"one reset {_stats(reset)}; docker rm -f -v {_stats(remove)}")
    leftovers(report, seen, volumes)
    return 1 if failed else 0


def leftovers(report, seen: set[str], volumes: set[str]) -> None:
    """The last lines of `check`: of the containers it started (`seen`, and any labelled with this process) and the volumes they mounted, none is left.
    The containers and volumes of other jobs on this machine are not counted: they are there, and change, while a check runs."""
    rows = labelled()
    left = [r["name"] for r in rows if r["name"] in seen or r in own(rows)]
    report(not left, f"containers this check started: {len(seen)} started, {len(left)} left after"
                     + (f" ({len(rows) - len(left)} of other jobs left alone)" if len(rows) > len(left) else "") + (f": {', '.join(left)}" if left else ""))
    kept = sorted(volumes & set(docker(["volume", "ls", "-q"], timeout=30).stdout.split()))
    report(not kept, f"docker volumes of this check's containers: {len(volumes)} mounted, {len(kept)} left after" + (f": {', '.join(kept)}" if kept else ""))


FILL_SQL = ("CREATE TABLE big (s text)",
            "DO $$ BEGIN FOR i IN 1..100000 LOOP INSERT INTO big SELECT repeat(md5(g::text), 40) FROM generate_series(1, 500) g; COMMIT; END LOOP; END $$")


def _fill(cfg: dict, run: Running) -> None:
    """Write until the data area is full (the client dies with the server, which is the point; a data area too big to fill in two minutes is told)."""
    try:
        probe(cfg, run, "sql", "app", *FILL_SQL, timeout=120)
    except (RuntimeError, subprocess.TimeoutExpired):
        pass


def functional(cfg: dict, run: Running, report) -> None:
    """The checks of one running service: the socket through the read-only bind, who may connect, what a sandbox can see, and the leak test."""
    sql = lambda *a: probe(cfg, run, "sql", *a)
    try:
        app = sql("app", "SELECT current_user", "SHOW timezone", "SELECT rolsuper FROM pg_roles WHERE rolname = current_user",
                  "COPY (SELECT 1) TO PROGRAM 'true'")
        r = app["results"]
        report(app["connected"] and r[0]["rows"] == [["app"]],
               f"inside the command sandbox (no network), a stdlib client connects to {INSIDE}/{run.spec.name}/{SOCKET_NAME} through the read-only bind as app"
               f" ({app['error'] or 'AuthenticationOk'})")
        report(r[1]["rows"] == [[run.spec.timezone]], f"the server's TimeZone is {run.spec.timezone}: {r[1]['rows']}")
        report(r[2]["rows"] == [["f"]] and r[3]["error"] is not None, f"app is no superuser and COPY ... TO PROGRAM is refused ({r[3]['error']})")
        superuser = sql("postgres", "SELECT 1")
        report(not superuser["connected"], f"connecting as postgres is refused ({superuser['error']})")
        host = endpoint() or "unix:///var/run/docker.sock"
        sock = host[len("unix://"):] if host.startswith("unix://") else ""
        iso = probe(cfg, run, "isolation", *([sock] if sock else []))   # the endpoint's own socket is looked for in there, beside the usual ones
        report(not iso["docker_sockets"] and not iso["env_docker"],
               f"the daemon's own socket ({sock or host}) is not there, no other docker socket, and no DOCKER_* variable of this process's environment "
               f"({', '.join(sorted(k for k in os.environ if k.startswith('DOCKER_'))) or 'none is set'}) reaches the sandbox (/run holds {iso['run']})"
               + (f"; it sees {iso['docker_sockets']} and {iso['env_docker']}" if iso["docker_sockets"] or iso["env_docker"] else ""))
        report(iso["tcp_errno"] is not None, f"an outward TCP connect fails (errno {iso['tcp_errno']})")
        used = sql("app", "CREATE TABLE leak (x int)", "CREATE DATABASE leakdb", "ALTER ROLE app SET work_mem = '64MB'",
                   "CREATE DATABASE tpl", "ALTER DATABASE tpl IS_TEMPLATE true")
        again = sql("app", "SHOW work_mem")
        made = all(x["error"] is None for x in used["results"]) and again["results"][0]["rows"] == [["64MB"]]
        report(made, "a first use creates a table, a second database and ALTER ROLE app SET work_mem")
        run.reset()
        left = sql("app", "SELECT count(*) FROM pg_tables WHERE tablename = 'leak'")
        gone = docker(["exec", "-u", "postgres", run.name, "psql", "-X", "-q", "-t", "-A", "-h", CONTAINER_SOCKETS, "-d", "postgres", "-c",
                       "SELECT (SELECT count(*) FROM pg_database WHERE datname = 'leakdb'), "
                       "(SELECT count(*) FROM pg_db_role_setting s JOIN pg_roles r ON r.oid = s.setrole WHERE r.rolname = 'app')"])
        report(left["results"][0]["rows"] == [["0"]] and gone.stdout.strip() == "0|0",
               f"after a reset the table, the database and the role setting are gone (table {left['results'][0]['rows']}, database|setting {gone.stdout.strip()})")
        templates = docker(["exec", "-u", "postgres", run.name, "psql", "-X", "-q", "-t", "-A", "-h", CONTAINER_SOCKETS, "-d", "postgres", "-c",
                            "SELECT count(*) FROM pg_database WHERE datname = 'tpl'"])
        report(templates.stdout.strip() == "0", f"a database made a template (IS_TEMPLATE) is dropped by the reset too (left: {templates.stdout.strip()})")
        hook = Hook(run)
        hook()
        _fill(cfg, run)   # the data area is full when this ends, or the server has gone: the check below tells which
        told = hook.settle()
        report("data area" in told and "is full" in told, f"a command that fills the data area is told so, as its own failure: {told or 'nothing was found'}")
        hook()   # the next command gets a container of its own
        again = sql("app", "SELECT 1")
        report(again["connected"] and run.faults == 1, f"and the next command has a fresh server (connected {again['connected']}, faults {run.faults})")
    except Exception as e:   # a probe that cannot run is a failed check, not a crash
        report(False, f"the functional checks could not run: {type(e).__name__}: {_tail(str(e))}")


def list_services(cfg: dict, out=print) -> int:
    specs = configured(cfg)
    if not specs:
        out("no service is configured: add a [services.postgres] table to config.toml (see docs/services.md)")
    for spec in specs.values():
        out(f"{spec.name}: {spec.image}  memory {spec.memory}, cpus {spec.cpus:g}, data {spec.data}, timezone {spec.timezone}")
        out(f"  image on this machine: {'yes' if image_present(spec.image) else 'no: run bin/factory services pull ' + spec.name}")
    for row in labelled():
        why, doubt = gc_reason(row, time.time()), gc_doubt(row)
        out(f"container {row['name']} ({row['service']}, run {row['run']}, owner pid {row['pid']}): "
            + (f"removable by gc: {why}" if why else f"left by gc, which cannot tell if its owner is alive: {doubt}" if doubt else "live"))
    return 0


def main(cfg: dict, a) -> int:
    """`bin/factory services <pull|check|list|gc>`. A service that cannot be reached is a line and an exit status of 1, not a traceback."""
    try:
        return _command(cfg, a)
    except ServiceFailed as e:
        print(f"FAIL {e}")
        return 1


def _command(cfg: dict, a) -> int:
    if a.services_cmd == "list":
        return list_services(cfg)
    if a.services_cmd == "gc":
        def confirm(doomed: list) -> bool:
            print("`--all` would remove:")
            for row, _ in doomed:
                live = gc_reason(row, time.time()) is None
                print(f"  {row['name']} (service {row['service']}, run {row['run']}, owner pid {row['pid']}, {'owner alive or unknown' if live else 'owner gone'})")
            if a.yes:
                return True
            if not sys.stdin.isatty():
                print("--all removes the containers of live runs too: run it in a terminal, or add --yes")
                return False
            return input(f"remove {len(doomed)} container(s), including those of live runs? [y/N] ").strip().lower() == "y"
        removed = gc(cfg, everything=a.all, confirm=confirm, note=print)
        for r in removed:
            print(f"removed {r['name']} ({r['why']})")
        print(f"{len(removed)} container(s) removed")
        return 0
    if a.name not in configured(cfg):
        print(f"no [services.{a.name}] table in config.toml")
        return 1
    return pull(cfg, a.name) if a.services_cmd == "pull" else check(cfg, a.name)
