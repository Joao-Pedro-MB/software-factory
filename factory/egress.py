"""An opt-in allow-list of destination hosts for sandboxed sessions (`[sandbox] egress`).

A session needs the network to reach the model API, so it normally runs on the host's network namespace. With an allow-list it runs in a
namespace of its own (`--unshare-net`: nothing inside can open a connection out) and reaches the outside only through two small pieces:

* a **proxy**, a child process of the orchestrator for the duration of one session, listening on a Unix socket in a directory that is bound
  read-only into the sandbox. It answers HTTP `CONNECT host:port` only, for a name and port the list allows (the requested NAME is compared,
  never an address; an IP literal is refused unless the list names it), resolves on the host, tunnels the bytes, and records every refusal
  (host, port, count) in a file the orchestrator reads when the session ends;
* a **relay**, started inside the sandbox by a launcher that runs in front of the session's command (`python3 -c <this file> launch ...`): it
  listens on 127.0.0.1 (a free port) in the session's namespace and forwards each connection to the proxy's Unix socket. The launcher sets
  `HTTPS_PROXY`, `HTTP_PROXY`, `ALL_PROXY` (and the lowercase names) to it, sets `NO_PROXY` to the loopback names, and then `exec`s the session's command.

This file is the whole of it and is standard library only. It has no relative import at the top level, because the launcher runs from the file's
text inside the sandbox (the factory's directory may be hidden there); what the orchestrator side needs from the package it imports inside the
function that needs it. Nothing about the list is ever written into a prompt.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
import selectors
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import urllib.parse
from pathlib import Path
from typing import Callable, Sequence

DEFAULT_PORT = 443
INSIDE = "/run/factory-egress"        # where the socket directory is bound inside the sandbox
SOCKET = "proxy.sock"
READY = "ready"
RELAY_FAILED = "[factory-egress] relay failed"   # on the launcher's stderr, with exit status RELAY_EXIT, when the relay could not be set up
RELAY_EXIT = 125
MAX_REFUSALS = 100            # distinct (host, port) pairs kept; the rest are counted in `other`
MAX_CONNECTIONS = 256
HEAD_LIMIT = 16 * 1024
HEAD_TIMEOUT_S = 15.0
CONNECT_TIMEOUT_S = 15.0
START_TIMEOUT_S = 15.0
PROXY_VARIABLES = ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY")
MALFORMED = "(malformed request)"
LOOPBACK = "localhost,127.0.0.1,::1"

_LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")


# ---------------------------------------------------------------- the list

def _ip(host: str):
    try:
        return ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return None


def _is_name(host: str) -> bool:
    return 0 < len(host) <= 253 and all(_LABEL.match(l) for l in host.split("."))


def _split_port(text: str, default: int | None = DEFAULT_PORT) -> tuple[str, int]:
    """`host`, `host:port`, `[v6]` or `[v6]:port` as (host, port); ValueError when the port is not 1-65535 or (with no `default`) is missing."""
    if text.startswith("["):
        host, sep, rest = text.partition("]")
        if not sep or (rest and not rest.startswith(":")):
            raise ValueError("bad address")
        host, port_text = host + "]", rest[1:]
        missing = not rest
    elif text.count(":") == 1:
        host, _, port_text = text.partition(":")
        missing = False
    elif ":" in text:
        raise ValueError("an IPv6 address goes in brackets")
    else:
        host, port_text, missing = text, "", True
    if missing:
        if default is None:
            raise ValueError("no port")
        return host, default
    if not port_text.isascii() or not port_text.isdigit() or not 1 <= int(port_text) <= 65535:
        raise ValueError("the port must be a number from 1 to 65535")
    return host, int(port_text)


def parse_entry(entry: object) -> str:
    """One list entry as its canonical text `host:port` (lowercase; `*.` kept; an IPv6 literal in brackets), or ValueError saying why it is not a host
    name pattern: a host name, `*.` and a domain of at least two labels, or an IP literal, with an optional `:port` (443 when there is none)."""
    if not isinstance(entry, str) or not entry or entry != entry.strip() or not entry.isascii() or not entry.isprintable() or " " in entry:
        raise ValueError(f"{entry!r} is not a host name pattern")
    try:
        host, port = _split_port(entry.lower())
    except ValueError as e:
        raise ValueError(f"{entry!r}: {e}") from None
    if ip := _ip(host):
        if host.startswith("[") != (ip.version == 6):
            raise ValueError(f"{entry!r}: write an IPv6 address in brackets")
        return f"[{ip}]:{port}" if ip.version == 6 else f"{ip}:{port}"
    wild = host.startswith("*.")
    name = host[2:] if wild else host
    if not _is_name(name) or (wild and (name.count(".") < 1 or name.rsplit(".", 1)[1].isdigit())):
        raise ValueError(f"{entry!r} is not a host name pattern (a name such as api.example.com, or *.example.com for its subdomains)")
    return f"{'*.' if wild else ''}{name}:{port}"


def parse_config(sb: dict) -> tuple[str, ...]:
    """The canonical entries of `[sandbox] egress`, de-duplicated, in order; () when absent or empty. ValueError for a list that is not one, or an entry
    that is not a host name pattern."""
    raw = sb.get("egress", [])
    if not isinstance(raw, list):
        raise ValueError("egress must be a list of hosts (api.example.com, host:port, *.example.com)")
    return tuple(dict.fromkeys(parse_entry(e) for e in raw))


def check_config(sb: dict, mode: str) -> tuple[str, ...]:
    """`parse_config`, and a list that cannot be enforced (the sandbox is off) is refused."""
    hosts = parse_config(sb)
    if hosts and mode != "bwrap":
        raise ValueError('egress needs mode = "bwrap": with the sandbox off nothing could enforce it')
    return hosts


class Allow:
    """Which (name, port) pairs a list lets through."""

    def __init__(self, entries: Sequence[str]) -> None:
        self.exact: set[tuple[str, int]] = set()
        self.suffix: list[tuple[str, int]] = []
        for e in entries:
            host, port = _split_port(parse_entry(e))
            if host.startswith("*."):
                self.suffix.append(("." + host[2:], port))
            else:
                self.exact.add((host.strip("[]") if _ip(host) else host, port))

    def match(self, host: str, port: int) -> str:
        """"exact" or "wildcard" for a name the list allows at that port, else "". The NAME asked for is compared: an IP literal only ever matches an entry
        that is that literal."""
        if (ip := _ip(host)) is not None:
            host = str(ip)
        else:
            host = host.lower().rstrip(".")
        if (host, port) in self.exact:
            return "exact"
        if _ip(host) is None and any(p == port and host.endswith(s) and len(host) > len(s) for s, p in self.suffix):
            return "wildcard"
        return ""


# ---------------------------------------------------------------- tunnelling (the proxy and the relay share it)

async def _pump(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
    try:
        while data := await src.read(65536):
            dst.write(data)
            await dst.drain()
        if dst.can_write_eof():
            dst.write_eof()
    except (OSError, asyncio.IncompleteReadError, RuntimeError):
        _close(dst)   # the other direction ends as well


def _close(w: asyncio.StreamWriter) -> None:
    try:
        w.close()
    except (OSError, RuntimeError):
        pass


async def tunnel(ar: asyncio.StreamReader, aw: asyncio.StreamWriter, br: asyncio.StreamReader, bw: asyncio.StreamWriter) -> None:
    try:
        await asyncio.gather(_pump(ar, bw), _pump(br, aw))
    finally:
        for w in (aw, bw):
            _close(w)


# ---------------------------------------------------------------- the proxy

class Proxy:
    """The CONNECT proxy. `refused` maps (host, port) to the number of requests refused; `tunnels` counts the tunnels opened."""

    def __init__(self, allow: Sequence[str], sock_path: str | Path, log_path: str | Path | None = None, *, resolve: Callable | None = None,
                 parent: int | None = None) -> None:
        self.allow = Allow(allow)
        self.sock_path = str(sock_path)
        self.log_path = str(log_path) if log_path else None
        self.resolve = resolve
        self.parent = parent
        self.refused: dict[tuple[str, int], int] = {}
        self.other = 0
        self.tunnels = 0
        self.active = 0
        self.tasks: set = set()   # the clients being served: ended with the proxy
        self.stop = asyncio.Event()

    # -- the record
    def summary(self) -> dict:
        return {"refused": [{"host": h, "port": p, "count": n} for (h, p), n in self.refused.items()], "other": self.other, "tunnels": self.tunnels}

    def _write_log(self) -> None:
        if not self.log_path:
            return
        tmp = self.log_path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.summary(), f)
            os.replace(tmp, self.log_path)
        except OSError:
            pass

    def refuse(self, host: str, port: int) -> None:
        key = (host, port)
        if key in self.refused or len(self.refused) < MAX_REFUSALS:
            self.refused[key] = self.refused.get(key, 0) + 1
        else:
            self.other += 1
        self._write_log()

    # -- one client
    async def _answer(self, w: asyncio.StreamWriter, status: str, why: str = "") -> None:
        body = f"factory egress: {why}\n".encode() if why else b""
        try:
            w.write(f"HTTP/1.1 {status}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body)
            await w.drain()
        except OSError:
            pass

    async def _addresses(self, host: str, port: int, kind: str) -> list[str]:
        if _ip(host):
            return [host.strip("[]")]
        if self.resolve is not None:
            found = self.resolve(host, port)
            found = await found if asyncio.iscoroutine(found) else found
        else:
            found = [i[4][0] for i in await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)]
        found = list(dict.fromkeys(found))
        if kind == "wildcard":   # a name under a wildcard is anyone's to register: it may not point at this machine or its network
            found = [a for a in found if (ip := _ip(a)) is not None and ip.is_global]
        return found

    async def client(self, r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        if self.active >= MAX_CONNECTIONS:
            await self._answer(w, "503 Service Unavailable", "too many connections")
            _close(w)
            return
        self.active += 1
        self.tasks.add(task := asyncio.current_task())
        try:
            await self._serve(r, w)
        except (OSError, asyncio.IncompleteReadError, asyncio.TimeoutError):
            pass   # a client that went away
        finally:
            self.active -= 1
            self.tasks.discard(task)
            _close(w)

    async def _serve(self, r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        try:
            head = await asyncio.wait_for(r.readuntil(b"\r\n\r\n"), HEAD_TIMEOUT_S)
        except asyncio.IncompleteReadError:
            return   # it disconnected before it asked for anything
        except asyncio.LimitOverrunError:
            self.refuse(MALFORMED, 0)
            await self._answer(w, "431 Request Header Fields Too Large", "request too large")
            return
        parts = head.split(b"\r\n", 1)[0].decode("latin-1").split(" ")
        if len(parts) != 3 or not parts[2].startswith("HTTP/"):
            self.refuse(MALFORMED, 0)
            await self._answer(w, "400 Bad Request", "malformed request")
            return
        method, target = parts[0], parts[1]
        if method != "CONNECT":   # plain HTTP through a proxy: not carried (the name is recorded, so that a refusal says what was asked for)
            u = urllib.parse.urlsplit(target)
            try:
                host, port = (u.hostname or "").lower(), u.port or 80
            except ValueError:
                host, port = "", 80
            self.refuse(host if _is_name(host) or _ip(host) else "(plain HTTP)", port)
            await self._answer(w, "405 Method Not Allowed", "only CONNECT is carried (use https)")
            return
        try:
            host, port = _split_port(target.lower(), None)
            if _ip(host) is None and not _is_name(host.rstrip(".")):
                raise ValueError("bad host")
        except ValueError:
            self.refuse(MALFORMED, 0)
            await self._answer(w, "400 Bad Request", "malformed CONNECT target")
            return
        host = host.rstrip(".") if _ip(host) is None else host.strip("[]")
        kind = self.allow.match(host, port)
        if not kind:
            self.refuse(host, port)
            await self._answer(w, "403 Forbidden", f"{host}:{port} is not in the allow-list")
            return
        try:
            addrs = await asyncio.wait_for(self._addresses(host, port, kind), CONNECT_TIMEOUT_S)
        except (OSError, asyncio.TimeoutError):
            await self._answer(w, "502 Bad Gateway", "the name did not resolve")
            return
        if not addrs:
            if kind == "wildcard":
                self.refuse(host, port)
                await self._answer(w, "403 Forbidden", f"{host} does not resolve to a public address, which a wildcard entry requires")
            else:
                await self._answer(w, "502 Bad Gateway", "the name did not resolve")
            return
        up = None
        for a in addrs:
            try:
                up = await asyncio.wait_for(asyncio.open_connection(a, port), CONNECT_TIMEOUT_S)
                break
            except (OSError, asyncio.TimeoutError):
                continue
        if up is None:
            await self._answer(w, "502 Bad Gateway", "could not connect")
            return
        try:
            self.tunnels += 1
            self._write_log()
            w.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            await w.drain()
            await tunnel(r, w, *up)
        finally:
            _close(up[1])

    # -- the server
    async def serve(self, ready: Callable | None = None) -> None:
        """Listen on the Unix socket until `stop` is set (or the parent process is gone); `ready` is called once it listens."""
        try:
            os.unlink(self.sock_path)
        except FileNotFoundError:
            pass
        old = os.umask(0o077)
        try:
            server = await asyncio.start_unix_server(self.client, path=self.sock_path, limit=HEAD_LIMIT)
        finally:
            os.umask(old)
        self._write_log()
        if ready:
            ready()
        try:
            while not self.stop.is_set():
                try:
                    await asyncio.wait_for(self.stop.wait(), 1.0)
                except asyncio.TimeoutError:
                    if self.parent is not None and os.getppid() != self.parent:
                        break
        finally:
            server.close()
            for t in list(self.tasks):   # a tunnel does not outlive the proxy
                t.cancel()
            await asyncio.gather(*self.tasks, return_exceptions=True)
            self._write_log()
            try:
                os.unlink(self.sock_path)
            except OSError:
                pass


# ---------------------------------------------------------------- the relay and the launcher (they run inside the sandbox)

async def _relay(srv: socket.socket, sock_path: str) -> None:
    async def handle(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        try:
            ur, uw = await asyncio.open_unix_connection(sock_path)
        except OSError:
            _close(w)
            return
        await tunnel(r, w, ur, uw)
    server = await asyncio.start_server(handle, sock=srv)
    await server.serve_forever()


def _relay_child(srv: socket.socket, sock_path: str) -> None:
    """The relay's own process: no stdin, stdout or stderr of the session's (a process that holds the session's output could forge its result), no
    other descriptor, and it ends with the sandbox's process namespace."""
    null = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(null, fd)
    keep = {0, 1, 2, srv.fileno()}
    for name in os.listdir("/proc/self/fd"):
        if name.isdigit() and int(name) not in keep:
            try:
                os.close(int(name))
            except OSError:
                pass
    asyncio.run(_relay(srv, sock_path))


def proxy_environment(env: dict, port: int) -> dict:
    """`env` with the proxy variables pointing at the relay and NO_PROXY replaced by the loopback names only: the namespace has no route out, so
    bypassing the proxy for them reaches the session's own loopback (a server it started), never the host's."""
    out = {k: v for k, v in env.items() if k.upper() != "NO_PROXY" and k.upper() not in PROXY_VARIABLES}
    out["NO_PROXY"] = out["no_proxy"] = LOOPBACK
    url = f"http://127.0.0.1:{port}"
    for k in PROXY_VARIABLES:
        out[k] = out[k.lower()] = url
    out["NODE_USE_ENV_PROXY"] = "1"   # Node's own fetch and http honour the variables only with this (Node 24)
    return out


def launch(sock_path: str, cmd: list[str]) -> None:
    """Inside the sandbox: start the relay, then become `cmd` with the proxy variables set. Exit status RELAY_EXIT, with RELAY_FAILED on stderr, when the
    relay cannot be set up (the proxy's socket is not reachable, or no loopback port can be bound)."""
    try:
        probe = socket.socket(socket.AF_UNIX)
        probe.settimeout(5)
        probe.connect(sock_path)
        probe.close()
        srv = socket.socket(socket.AF_INET)
        srv.bind(("127.0.0.1", 0))
        srv.listen(128)
    except OSError as e:
        sys.stderr.write(f"{RELAY_FAILED}: {e.strerror or type(e).__name__}\n")
        sys.exit(RELAY_EXIT)
    port = srv.getsockname()[1]
    pid = os.fork()
    if pid == 0:
        try:
            _relay_child(srv, sock_path)
        finally:
            os._exit(0)
    srv.close()
    env = proxy_environment(dict(os.environ), port)
    try:
        os.execvpe(cmd[0], cmd, env)
    except OSError as e:
        os.kill(pid, signal.SIGKILL)
        sys.stderr.write(f"cannot run {cmd[0]}: {e.strerror or type(e).__name__}\n")
        sys.exit(127)


def source() -> str:
    """This file's text: the launcher runs from it (`python3 -c`), so it needs no path inside the sandbox."""
    return Path(__file__).read_text(encoding="utf-8")


def launcher(cmd: list[str]) -> list[str]:
    return ["python3", "-I", "-c", source(), "launch", f"{INSIDE}/{SOCKET}", "--", *cmd]


def relay_failed(stderr: str, status: int) -> bool:
    """True when a session ended because the launcher could not set the relay up (the machine's failure, not the build's)."""
    return status == RELAY_EXIT and RELAY_FAILED in stderr


# ---------------------------------------------------------------- the orchestrator's side

class Report:
    """What the proxy saw during one session."""

    def __init__(self, data: dict | None = None) -> None:
        data = data if isinstance(data, dict) else {}
        rows = data.get("refused") if isinstance(data.get("refused"), list) else []
        self.refused: tuple[tuple[str, int, int], ...] = tuple(
            (str(r["host"])[:253], int(r["port"]), int(r["count"])) for r in rows
            if isinstance(r, dict) and isinstance(r.get("host"), str) and isinstance(r.get("port"), int) and isinstance(r.get("count"), int)
            and not isinstance(r.get("port"), bool) and not isinstance(r.get("count"), bool))
        self.other = int(data["other"]) if isinstance(data.get("other"), int) and not isinstance(data.get("other"), bool) else 0
        self.tunnels = int(data["tunnels"]) if isinstance(data.get("tunnels"), int) and not isinstance(data.get("tunnels"), bool) else 0

    @property
    def count(self) -> int:
        return sum(n for _, _, n in self.refused) + self.other

    def hosts(self) -> list[str]:
        return [f"{h}:{p}" if p else h for h, p, _ in self.refused]


class Session:
    """The proxy of one session: its process, the directory with its socket (bound into the sandbox) and its log."""

    def __init__(self, proc: subprocess.Popen, sockdir: Path, logdir: Path) -> None:
        self.proc, self.sockdir, self.logdir = proc, sockdir, logdir

    @classmethod
    def start(cls, entries: Sequence[str]) -> "Session":
        from .sandbox import EnvironmentFailed   # (the package imports this module: not at the top)
        tmp = tempfile.gettempdir()
        if len(os.path.join(tmp, "fe-xxxxxxxx", SOCKET)) > 100:   # sun_path is 108 bytes
            tmp = "/tmp"
        sockdir = Path(tempfile.mkdtemp(prefix="fe-", dir=tmp)).resolve()
        logdir = Path(tempfile.mkdtemp(prefix="fel-", dir=tmp)).resolve()
        argv = [sys.executable, "-I", str(Path(__file__).resolve()), "proxy", "--sock", str(sockdir / SOCKET), "--log", str(logdir / "log.json"),
                "--parent", str(os.getpid())]
        for e in entries:
            argv += ["--allow", e]
        proc = None
        try:
            proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True,
                                    env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")})
            with selectors.DefaultSelector() as sel:
                sel.register(proc.stdout, selectors.EVENT_READ)
                ready = bool(sel.select(START_TIMEOUT_S))
            ok = ready and proc.stdout.readline().strip() == READY.encode()
        except (OSError, ValueError):
            ok = False
        if not ok:
            s = cls(proc, sockdir, logdir) if proc else None
            if s:
                s.stop()
            else:
                for d in (sockdir, logdir):
                    shutil.rmtree(d, ignore_errors=True)
            raise EnvironmentFailed("the egress proxy could not be started (it is the machine's failure, not the build's)")
        return cls(proc, sockdir, logdir)

    def report(self) -> Report:
        try:
            return Report(json.loads((self.logdir / "log.json").read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return Report()

    def stop(self) -> Report:
        """End the proxy and remove what it used, whatever state it is in; what it refused. Safe to call twice."""
        p = self.proc
        if p is not None and p.poll() is None:
            try:
                p.terminate()
                p.wait(5)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    p.kill()
                    p.wait(5)
                except (OSError, subprocess.TimeoutExpired):
                    pass
        if p is not None and p.stdout:
            p.stdout.close()
        rep = self.report()
        for d in (self.sockdir, self.logdir):
            shutil.rmtree(d, ignore_errors=True)
        return rep


def begin(policy, cmd: list[str]):
    """(session, policy, cmd) for a session that has an allow-list: the proxy is running, the policy has no network and the socket directory bound, and
    the command is run by the launcher. The caller calls `stop()` when the session ends, however it ends. `EnvironmentFailed` when the proxy cannot start."""
    import dataclasses
    s = Session.start(policy.egress)
    try:
        pol = dataclasses.replace(policy, network=False, binds=(*policy.binds, (s.sockdir, INSIDE)))
        return s, pol, launcher(cmd)
    except BaseException:
        s.stop()
        raise


def _key(host: str, port: int) -> str:
    return f"{host}:{port}" if port else host


def note(ctx, state: dict, node: str, res) -> None:
    """After a session: what the proxy refused goes into the state (`egress_refused`: host:port to count, for the report), one event and a line of the
    run's log. Nothing when the session had no allow-list or nothing was refused."""
    rep = getattr(res, "egress", None)
    if not isinstance(rep, Report) or not rep.count:
        return
    totals = state.setdefault("egress_refused", {})
    for host, port, n in rep.refused:
        if _key(host, port) in totals or len(totals) < MAX_REFUSALS:
            totals[_key(host, port)] = totals.get(_key(host, port), 0) + n
    if (hook := getattr(ctx, "event", None)) is not None:
        hook("egress_refused", node=node, hosts=[_key(h, p) for h, p, _ in rep.refused], count=rep.count, tunnels=rep.tunnels, session_ok=bool(getattr(res, "ok", False)))
    if (log := getattr(ctx, "log", None)) is not None:
        log(f"  ⚠ {node}: the egress allow-list refused {rep.count} connection{'s' if rep.count != 1 else ''}: "
            + ", ".join(f"{_key(h, p)} x{n}" for h, p, n in rep.refused[:8]) + (", ..." if len(rep.refused) > 8 else "")
            + ("" if getattr(res, "ok", False) else " (the session failed: a host it needed may be missing from [sandbox] egress)"))


def read_refusals(path) -> str:
    """The words for a `<log stem>-egress.json` file (what `llm.claude_runner` keeps of a session's refusals); empty when there is none or it refused nothing."""
    try:
        rep = Report(json.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return ""
    return ", ".join(f"{_key(h, p)} x{n}" for h, p, n in rep.refused[:8]) if rep.count else ""


def report_lines(state: dict) -> list[str]:
    """The report's line about what the allow-list refused, for the whole run; nothing when it refused nothing."""
    seen = state.get("egress_refused")
    rows = [(k[:260], n) for k, n in seen.items() if isinstance(k, str) and isinstance(n, int) and not isinstance(n, bool)] if isinstance(seen, dict) else []
    if not rows:
        return []
    return ["", f"Egress allow-list: {sum(n for _, n in rows)} connection{'s' if sum(n for _, n in rows) != 1 else ''} refused to "
            + ", ".join(f"{k} x{n}" for k, n in rows[:10]) + (f"; {len(rows) - 10} more hosts" if len(rows) > 10 else "")
            + " (a host a session needs belongs in `[sandbox] egress`)"]


# ---------------------------------------------------------------- command line (the proxy's own process, and the launcher inside the sandbox)

def _run_proxy(args) -> int:
    proxy = Proxy(args.allow, args.sock, args.log, parent=args.parent)

    async def main() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, proxy.stop.set)
        await proxy.serve(lambda: (sys.stdout.write(READY + "\n"), sys.stdout.flush()))
    try:
        asyncio.run(main())
    except OSError as e:
        sys.stderr.write(f"egress proxy: {e.strerror or type(e).__name__}\n")
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["launch"]:
        if len(argv) < 4 or argv[2] != "--":
            sys.stderr.write("usage: launch SOCKET -- COMMAND...\n")
            return 2
        launch(argv[1], argv[3:])
        return 0
    import argparse
    ap = argparse.ArgumentParser(prog="egress")
    sub = ap.add_subparsers(dest="what", required=True)
    p = sub.add_parser("proxy")
    p.add_argument("--sock", required=True)
    p.add_argument("--log", default=None)
    p.add_argument("--parent", type=int, default=None)
    p.add_argument("--allow", action="append", default=[])
    args = ap.parse_args(argv)
    return _run_proxy(args)


if __name__ == "__main__":
    sys.exit(main())
