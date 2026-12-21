"""The opt-in allow-list of destination hosts for sandboxed sessions (`[sandbox] egress`, `factory/egress.py`).

Three layers: the setting and its guardrails; the CONNECT proxy against local TCP servers; and the whole path (launcher, relay, proxy) inside a real
`bwrap --unshare-net` sandbox using only servers on 127.0.0.1 (skipped where bubblewrap is not usable). No session is paid for: the session's own
use of the proxy variables cannot be tested here."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import socketserver
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from factory import egress, llm, sandbox
from factory.sandbox import Policy


def short_dir() -> Path:
    return Path(tempfile.mkdtemp(prefix="eg-", dir="/tmp"))


class Echo(socketserver.ThreadingTCPServer):
    """Echoes what it gets; `closed` is set when a client has closed its end."""
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self) -> None:
        self.closed = threading.Event()
        outer = self

        class H(socketserver.BaseRequestHandler):
            def handle(self) -> None:
                while data := self.request.recv(4096):
                    self.request.sendall(data)
                outer.closed.set()
        super().__init__(("127.0.0.1", 0), H)
        self.port = self.server_address[1]
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.shutdown()
        self.server_close()


class Running:
    """A `Proxy` serving in a thread of this process."""

    def __init__(self, allow, resolve=None) -> None:
        self.dir = short_dir()
        self.sock = self.dir / "p.sock"
        self.log = self.dir / "log.json"
        self.proxy = egress.Proxy(allow, self.sock, self.log, resolve=resolve)
        self.up = threading.Event()
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=lambda: self.loop.run_until_complete(self.proxy.serve(self.up.set)), daemon=True)

    def __enter__(self) -> "Running":
        self.thread.start()
        assert self.up.wait(10)
        return self

    def __exit__(self, *exc) -> None:
        self.shutdown()
        shutil.rmtree(self.dir, ignore_errors=True)

    def shutdown(self) -> None:
        if self.thread.is_alive():
            self.loop.call_soon_threadsafe(self.proxy.stop.set)
            self.thread.join(10)
        if not self.loop.is_closed() and not self.loop.is_running():
            self.loop.close()

    def connect(self) -> socket.socket:
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(10)
        try:
            s.connect(str(self.sock))
        except OSError:
            s.close()
            raise
        return s

    def ask(self, data: bytes) -> bytes:
        """Send `data`, read until the proxy closes."""
        s = self.connect()
        try:
            s.sendall(data)
            out = b""
            while chunk := s.recv(4096):
                out += chunk
            return out
        finally:
            s.close()

    def refused(self) -> dict:
        return {(r["host"], r["port"]): r["count"] for r in json.loads(self.log.read_text())["refused"]}


def connect_request(host: str, port: int) -> bytes:
    return f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode()


class TheSetting(unittest.TestCase):
    def test_entries_are_canonical_host_patterns(self):
        for raw, want in (("api.anthropic.com", "api.anthropic.com:443"), ("API.Anthropic.com:8443", "api.anthropic.com:8443"),
                          ("*.example.com", "*.example.com:443"), ("localhost:8080", "localhost:8080"), ("127.0.0.1:9", "127.0.0.1:9"),
                          ("[::1]:80", "[::1]:80")):
            self.assertEqual(egress.parse_entry(raw), want)

    def test_an_entry_that_is_not_a_host_name_pattern_is_refused(self):
        for bad in ("", " a.com", "a b", "http://a.com", "a.com/x", "*.com", "*", "a.*.com", "a..com", "-a.com", "a.com:0", "a.com:70000", "a.com:",
                    "::1", "[::1", "a.com:80:81", "ä.com", "*.127.0.0.1", 5, None, ["a.com"]):
            with self.assertRaises(ValueError, msg=repr(bad)):
                egress.parse_entry(bad)

    def test_absent_or_empty_list_is_todays_behaviour(self):
        cfg = {"sandbox": {"mode": "bwrap", "state_dir": "/tmp/eg-state"}}
        for sb in ({}, {"egress": []}):
            session, command = sandbox.policies({"sandbox": {**cfg["sandbox"], **sb}}, Path("/tmp/eg-ws"))
            self.assertEqual((session.egress, command.egress), ((), ()))
            self.assertTrue(session.network)

    def test_a_list_is_on_the_session_policy_only(self):
        session, command = sandbox.policies({"sandbox": {"mode": "bwrap", "state_dir": "/tmp/eg-state", "egress": ["API.anthropic.com", "api.anthropic.com:443", "*.x.org"]}},
                                            Path("/tmp/eg-ws"))
        self.assertEqual(session.egress, ("api.anthropic.com:443", "*.x.org:443"))   # lower-cased, de-duplicated
        self.assertEqual(command.egress, ())

    def test_it_is_refused_when_the_sandbox_is_off_or_the_list_is_bad(self):
        for sb in ({"mode": "off", "egress": ["a.com"]}, {"egress": ["a.com"]}):
            with self.assertRaisesRegex(ValueError, "needs mode"):
                sandbox.policies({"sandbox": sb}, Path("/tmp/eg-ws"))
        for sb in ({"mode": "bwrap", "egress": "a.com"}, {"mode": "bwrap", "egress": ["a.com", "*"]}, {"mode": "off", "egress": [""]}):
            with self.assertRaises(ValueError):
                sandbox.policies({"sandbox": sb}, Path("/tmp/eg-ws"))
        sandbox.policies({"sandbox": {"mode": "off", "egress": []}}, Path("/tmp/eg-ws"))   # an empty list is nothing to enforce

    def test_load_config_refuses_it_with_a_message(self):
        from factory import cli
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        text = (Path(__file__).resolve().parent.parent / "config.toml").read_text().replace('mode = "bwrap"', 'mode = "off"\negress = ["a.com"]', 1)
        (d / "config.toml").write_text(text)
        with self.assertRaises(SystemExit) as e:
            cli.load_config(path=d / "config.toml")
        self.assertIn("[sandbox] egress needs", str(e.exception))

    def test_matching_compares_the_name_and_the_port(self):
        a = egress.Allow(["api.example.com", "api.example.com:8443", "*.cdn.example.org", "10.0.0.5:80"])
        self.assertEqual(a.match("api.example.com", 443), "exact")
        self.assertEqual(a.match("API.Example.com.", 8443), "exact")   # case and a final dot do not matter
        self.assertEqual(a.match("api.example.com", 80), "")
        self.assertEqual(a.match("x.api.example.com", 443), "")
        self.assertEqual(a.match("a.b.cdn.example.org", 443), "wildcard")
        self.assertEqual(a.match("cdn.example.org", 443), "")   # `*.` is the subdomains
        self.assertEqual(a.match("evilcdn.example.org", 443), "")
        self.assertEqual(a.match("10.0.0.5", 80), "exact")   # an IP literal only when it is listed
        self.assertEqual(a.match("10.0.0.6", 80), "")
        self.assertEqual(a.match("127.0.0.1", 443), "")
        self.assertEqual(a.match("[::1]", 443), "")


class TheProxy(unittest.TestCase):
    def setUp(self):
        self.echo = Echo()
        self.addCleanup(self.echo.close)
        self.local = f"localhost:{self.echo.port}"

    def test_an_allowed_host_is_tunnelled_both_ways(self):
        with Running([self.local]) as p:
            s = p.connect()
            s.sendall(connect_request("localhost", self.echo.port))
            self.assertTrue(s.recv(4096).startswith(b"HTTP/1.1 200"))
            s.sendall(b"hello")
            self.assertEqual(s.recv(4096), b"hello")
            s.sendall(b"again")
            self.assertEqual(s.recv(4096), b"again")
            s.close()
            self.assertTrue(self.echo.closed.wait(5), "the upstream connection is closed when the client closes")
            self.assertEqual(p.refused(), {})

    def test_bytes_sent_with_the_request_reach_the_server(self):
        with Running([self.local]) as p:
            s = p.connect()
            s.sendall(connect_request("localhost", self.echo.port) + b"early")
            buf = b""
            while b"early" not in buf:
                buf += s.recv(4096)
            s.close()

    def test_a_host_not_on_the_list_gets_403_and_is_counted(self):
        with Running([self.local]) as p:
            for _ in range(3):
                out = p.ask(connect_request("evil.example.com", 443))
                self.assertTrue(out.startswith(b"HTTP/1.1 403"), out)
                self.assertIn(b"evil.example.com:443", out)
            self.assertTrue(p.ask(connect_request("localhost", self.echo.port + 1)).startswith(b"HTTP/1.1 403"))   # the port matters
            self.assertEqual(p.refused(), {("evil.example.com", 443): 3, ("localhost", self.echo.port + 1): 1})

    def test_an_ip_literal_is_refused_unless_it_is_listed(self):
        with Running([self.local]) as p:   # `localhost` is listed; the address it resolves to is not
            self.assertTrue(p.ask(connect_request("127.0.0.1", self.echo.port)).startswith(b"HTTP/1.1 403"))
            self.assertTrue(p.ask(connect_request("[::1]", self.echo.port)).startswith(b"HTTP/1.1 403"))
            self.assertEqual(set(p.refused()), {("127.0.0.1", self.echo.port), ("::1", self.echo.port)})
        with Running([f"127.0.0.1:{self.echo.port}"]) as p:
            s = p.connect()
            s.sendall(connect_request("127.0.0.1", self.echo.port))
            self.assertTrue(s.recv(4096).startswith(b"HTTP/1.1 200"))
            s.close()

    def test_a_wildcard_name_that_resolves_to_this_machine_is_refused(self):
        with Running([f"*.example.org:{self.echo.port}"], resolve=lambda host, port: ["127.0.0.1"]) as p:
            out = p.ask(connect_request("a.example.org", self.echo.port))
            self.assertTrue(out.startswith(b"HTTP/1.1 403"), out)
            self.assertEqual(p.refused(), {("a.example.org", self.echo.port): 1})
        for found, kept in ((["10.0.0.1", "93.184.216.34"], ["93.184.216.34"]), (["169.254.169.254"], []), (["::1"], []), (["2606:2800:220:1::1"], ["2606:2800:220:1::1"])):
            px = egress.Proxy(["*.example.org"], "/nonexistent", resolve=lambda h, p, found=found: found)
            self.assertEqual(asyncio.run(px._addresses("a.example.org", 443, "wildcard")), kept)
            self.assertEqual(asyncio.run(px._addresses("a.example.org", 443, "exact")), found)   # a listed name is trusted to resolve where it does

    def test_malformed_requests_are_answered_and_counted(self):
        with Running([self.local]) as p:
            for raw in (b"garbage\r\n\r\n", b"CONNECT\r\n\r\n", b"CONNECT localhost HTTP/1.1\r\n\r\n", b"CONNECT a.com:99999 HTTP/1.1\r\n\r\n",
                        b"CONNECT bad_host!:443 HTTP/1.1\r\n\r\n", b"CONNECT a b c HTTP/1.1\r\n\r\n", b"\xff\xfe\r\n\r\n"):
                out = p.ask(raw)
                self.assertTrue(out.startswith(b"HTTP/1.1 400"), (raw, out))
            self.assertEqual(p.refused(), {(egress.MALFORMED, 0): 7})
            self.assertTrue(p.ask(b"CONNECT a.com:443 HTTP/1.1\r\nX: " + b"a" * 40000 + b"\r\n\r\n").startswith(b"HTTP/1.1 431"))

    def test_plain_http_is_refused_with_the_name_asked_for(self):
        with Running([self.local]) as p:
            out = p.ask(b"GET http://files.example.com/x HTTP/1.1\r\nHost: files.example.com\r\n\r\n")
            self.assertTrue(out.startswith(b"HTTP/1.1 405"), out)
            self.assertEqual(p.refused(), {("files.example.com", 80): 1})

    def test_a_client_that_disconnects_is_not_a_refusal_and_does_not_stop_the_proxy(self):
        with Running([self.local]) as p:
            for partial in (b"", b"CONNECT local", b"CONNECT localhost:1 HTTP/1.1\r\n"):
                s = p.connect()
                s.sendall(partial)
                s.close()
            s = p.connect()
            s.sendall(connect_request("localhost", self.echo.port))
            s.recv(4096)
            s.close()   # gone in the middle of a tunnel
            self.assertTrue(self.echo.closed.wait(5))
            self.assertEqual(p.refused(), {})
            self.assertTrue(p.ask(connect_request("nope.example.com", 443)).startswith(b"HTTP/1.1 403"))   # still serving

    def test_an_unresolvable_or_unreachable_allowed_host_is_502_and_no_refusal(self):
        def gone(host, port):
            raise OSError("no such name")
        with Running(["a.example.com:1"], resolve=gone) as p:
            self.assertTrue(p.ask(connect_request("a.example.com", 1)).startswith(b"HTTP/1.1 502"))
            self.assertEqual(p.refused(), {})
        free = socket.socket()
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
        free.close()
        with Running([f"localhost:{port}"]) as p:
            self.assertTrue(p.ask(connect_request("localhost", port)).startswith(b"HTTP/1.1 502"))

    def test_shutdown_removes_the_socket_and_keeps_the_record(self):
        p = Running([self.local])
        with p:
            p.ask(connect_request("evil.example.com", 443))
            self.assertTrue(p.sock.exists())
            p.shutdown()
            self.assertFalse(p.sock.exists())
            self.assertEqual(p.refused(), {("evil.example.com", 443): 1})
            with self.assertRaises(OSError):
                p.connect()

    def test_the_record_is_bounded(self):
        with Running([self.local]) as p:
            for i in range(egress.MAX_REFUSALS + 5):
                p.proxy.refuse(f"h{i}.example.com", 443)
            data = json.loads(p.log.read_text())
            self.assertEqual(len(data["refused"]), egress.MAX_REFUSALS)
            self.assertEqual(data["other"], 5)

    def test_the_proxy_process_starts_serves_and_is_cleaned_up(self):
        s = egress.Session.start([self.local])
        try:
            self.assertTrue((s.sockdir / egress.SOCKET).exists())
            c = socket.socket(socket.AF_UNIX)
            c.settimeout(10)
            c.connect(str(s.sockdir / egress.SOCKET))
            c.sendall(connect_request("evil.example.com", 443))
            self.assertTrue(c.recv(4096).startswith(b"HTTP/1.1 403"))
            c.close()
        finally:
            rep = s.stop()
        self.assertEqual(rep.refused, (("evil.example.com", 443, 1),))
        self.assertEqual(rep.count, 1)
        self.assertIsNotNone(s.proc.poll())
        self.assertFalse(s.sockdir.exists() or s.logdir.exists())
        s.stop()   # twice is nothing

    def test_a_proxy_that_cannot_start_is_the_environments_failure(self):
        with mock.patch.object(egress.subprocess, "Popen", side_effect=OSError("no python")):
            with self.assertRaises(sandbox.EnvironmentFailed):
                egress.Session.start([self.local])
        with mock.patch.object(egress, "START_TIMEOUT_S", 0.0), mock.patch.object(egress.sys, "executable", "/bin/sleep"):
            with self.assertRaises(sandbox.EnvironmentFailed):   # a process that never says it is ready
                egress.Session.start([self.local])


class WhereItIsUsed(unittest.TestCase):
    policy = Policy(None, (), (), (), True, egress=("api.anthropic.com:443",))

    def test_begin_gives_the_session_a_namespace_of_its_own_and_the_launcher(self):
        s, pol, cmd = egress.begin(self.policy, ["claude", "-p"])
        try:
            self.assertFalse(pol.network)
            self.assertEqual(pol.binds, ((s.sockdir, egress.INSIDE),))
            self.assertEqual(cmd[:3], ["python3", "-I", "-c"])
            self.assertEqual(cmd[4:], ["launch", f"{egress.INSIDE}/{egress.SOCKET}", "--", "claude", "-p"])
            self.assertNotIn("api.anthropic.com", " ".join(cmd[3:4] + cmd[4:]))   # the list is not in what the session is told or run with
            argv = sandbox.wrap(cmd, cwd=Path("/tmp"), policy=pol)
            self.assertIn("--unshare-net", argv)
            self.assertIn(str(s.sockdir), argv)
        finally:
            s.stop()
        self.assertIn("--unshare-net", sandbox.wrap(["true"], cwd=Path("/tmp"), policy=Policy(None, (), (), (), False)))
        self.assertNotIn("--unshare-net", sandbox.wrap(["true"], cwd=Path("/tmp"), policy=self.policy))   # `begin` is what takes the network away

    def run_session(self, run, **kw):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        with mock.patch.object(sandbox, "prepare_session_home", return_value=d / "cfg"), mock.patch.object(sandbox, "clear_session_home"), \
                mock.patch.object(llm, "_run", side_effect=run):
            return llm.claude_runner("hi", model="m", schema=None, tools=[], allowed=[], cwd=d, timeout=5, budget=1.0, log_path=d / "001-x.json",
                                     sandbox=Policy(d / "home", (), (), (), True, **kw)), d

    def test_the_proxy_runs_for_the_session_and_ends_with_it(self):
        seen = {}

        def run(cmd, prompt, *, sandbox, **kw):
            seen["cmd"], seen["network"] = cmd, sandbox.network
            seen["sock"] = Path(sandbox.binds[0][0]) / egress.SOCKET
            seen["up"] = seen["sock"].exists()
            c = socket.socket(socket.AF_UNIX)
            c.connect(str(seen["sock"]))
            c.sendall(connect_request("blocked.example.com", 443))
            c.recv(100)
            c.close()
            return llm.LLMResult(ok=True, cost_usd=0.1)
        res, d = self.run_session(run, egress=("api.anthropic.com:443",))
        self.assertTrue(seen["up"])
        self.assertFalse(seen["network"])
        self.assertFalse(seen["sock"].parent.exists(), "the proxy's directory is removed when the session ends")
        self.assertEqual(res.egress.refused, (("blocked.example.com", 443, 1),))
        self.assertEqual(json.loads((d / "001-x-egress.json").read_text())["refused"], [{"host": "blocked.example.com", "port": 443, "count": 1}])   # the shape `Report` reads back

    def test_it_ends_when_the_session_raises_and_no_session_without_a_list_has_a_proxy(self):
        made = []
        real = egress.Session.start

        def start(entries):
            made.append(real(entries))
            return made[-1]

        def boom(*a, **kw):
            raise RuntimeError("stopped")
        with mock.patch.object(egress.Session, "start", side_effect=start):
            with self.assertRaises(RuntimeError):
                self.run_session(boom, egress=("a.com:443",))
            self.assertIsNotNone(made[0].proc.poll())
            self.assertFalse(made[0].sockdir.exists())
            res, _ = self.run_session(lambda *a, **kw: llm.LLMResult(ok=True, cost_usd=0.1))   # no list: as it always was
            self.assertEqual(len(made), 1)
            self.assertIsNone(res.egress)

    def test_a_proxy_that_cannot_start_stops_before_the_session_runs(self):
        ran = []
        with mock.patch.object(egress.Session, "start", side_effect=sandbox.EnvironmentFailed("x")):
            with self.assertRaises(sandbox.EnvironmentFailed):
                self.run_session(lambda *a, **kw: ran.append(1), egress=("a.com:443",))
        self.assertEqual(ran, [])

    def test_a_relay_that_cannot_start_is_the_environments_failure(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        pol = Policy(None, (), (), (), False, egress=("a.com:443",))
        script = f"echo '{egress.RELAY_FAILED}: x' >&2; exit {egress.RELAY_EXIT}"
        with mock.patch.object(llm, "session_argv", side_effect=lambda *a: ["sh", "-c", script]), mock.patch.object(sandbox, "preexec", return_value=None):
            with self.assertRaises(sandbox.EnvironmentFailed):
                llm._run(["claude"], "p", cwd=d, timeout=10, log_path=d / "l.json", sandbox=pol, env=dict(os.environ), budget=1.0)
            script = "echo boom >&2; exit 125"   # the same status without the launcher's words is the session's own
            res = llm._run(["claude"], "p", cwd=d, timeout=10, log_path=d / "l.json", sandbox=pol, env=dict(os.environ), budget=1.0)
        self.assertFalse(res.ok)
        self.assertTrue(egress.relay_failed(f"{egress.RELAY_FAILED}: x", 125))
        self.assertFalse(egress.relay_failed(f"{egress.RELAY_FAILED}: x", 1))

    def test_what_was_refused_is_recorded_in_the_state_an_event_the_log_and_the_report(self):
        class Ctx:
            events, lines = [], []

            def event(self, kind, **f):
                self.events.append((kind, f))

            def log(self, text):
                self.lines.append(text)
        ctx, state = Ctx(), {}
        rep = egress.Report({"refused": [{"host": "a.example.com", "port": 443, "count": 2}, {"host": "b.example.com", "port": 8080, "count": 1}], "tunnels": 4})
        egress.note(ctx, state, "implement", llm.LLMResult(ok=False, error="x", egress=rep))
        egress.note(ctx, state, "review", llm.LLMResult(ok=True, egress=egress.Report({"refused": [{"host": "a.example.com", "port": 443, "count": 1}]})))
        egress.note(ctx, state, "plan", llm.LLMResult(ok=True, egress=egress.Report()))   # nothing refused: nothing recorded
        egress.note(ctx, state, "plan", llm.LLMResult(ok=True))
        self.assertEqual(state["egress_refused"], {"a.example.com:443": 3, "b.example.com:8080": 1})
        self.assertEqual([k for k, _ in ctx.events], ["egress_refused", "egress_refused"])
        self.assertEqual(ctx.events[0][1]["hosts"], ["a.example.com:443", "b.example.com:8080"])
        self.assertIn("may be missing", ctx.lines[0])
        self.assertNotIn("may be missing", ctx.lines[1])
        text = "\n".join(egress.report_lines(state))
        self.assertIn("4 connections refused", text)
        self.assertIn("a.example.com:443 x3", text)
        self.assertEqual(egress.report_lines({}), [])
        self.assertEqual(egress.report_lines({"egress_refused": "x"}), [])
        from factory import cli, nodes
        self.assertIn("egress_refused", cli.EVENT_KINDS)
        self.assertIn("Egress allow-list", "\n".join(nodes.run_metrics_lines({"sessions": [{"node": "n", "ok": True}], **state})))

    def test_a_damaged_record_is_nothing(self):
        for bad in (None, "x", {"refused": "x"}, {"refused": [{"host": 1, "port": 2, "count": 3}, {"host": "a", "port": True, "count": 1}, 5]}, {"other": "x"}):
            self.assertEqual(egress.Report(bad).refused, ())
        self.assertEqual(egress.Report({"refused": [{"host": "a.com", "port": 1, "count": 2}], "other": 3}).count, 5)


def sandbox_available() -> bool:
    return sandbox.available() is None and shutil.which("curl") is not None and shutil.which("python3") is not None


@unittest.skipUnless(sandbox_available(), "bubblewrap (with --unshare-net), curl and python3 are needed")
class InsideARealSandbox(unittest.TestCase):
    """The launcher, the relay and the proxy, in a `bwrap --unshare-net` sandbox, with servers on the host's 127.0.0.1 only."""

    def setUp(self):
        self.work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)
        self.servers = []
        self.addCleanup(lambda: [s.close() for s in self.servers])

    def web(self, body: bytes) -> int:
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.servers.append(type("S", (), {"close": lambda _: (srv.shutdown(), srv.server_close())})())
        return srv.server_address[1]

    def session(self, allow: list[str], script: str, base_env: dict | None = None, stdin: bytes | None = None, timeout: float = 60):
        pol = Policy(None, (), (), (), True, egress=tuple(allow))
        s, pol, cmd = egress.begin(pol, ["sh", "-c", script])
        try:
            env = sandbox.env(pol, {**os.environ, **(base_env or {})})
            r = subprocess.run(sandbox.wrap(cmd, cwd=self.work, policy=pol), cwd=self.work, env=env, input=stdin, capture_output=True, timeout=timeout,
                               preexec_fn=sandbox.preexec())
        finally:
            rep = s.stop()
        return r, rep, s

    TUNNEL = 'curl -sS --max-time 20 --noproxy "" --proxytunnel -x "$HTTPS_PROXY" http://localhost:{port}/'

    def test_an_allowed_destination_works_through_the_proxy(self):
        port = self.web(b"from-the-host")
        r, rep, s = self.session([f"localhost:{port}"], self.TUNNEL.format(port=port))
        self.assertEqual((r.returncode, r.stdout), (0, b"from-the-host"), r.stderr)
        self.assertEqual((rep.refused, rep.tunnels), ((), 1))
        self.assertFalse(s.sockdir.exists())

    def test_a_direct_connection_out_fails(self):
        port = self.web(b"from-the-host")
        script = (f"curl -sS --max-time 10 --noproxy '*' http://127.0.0.1:{port}/; echo direct-ip=$?; "
                  f"curl -sS --max-time 10 --noproxy '*' http://localhost:{port}/; echo direct-name=$?; "
                  "python3 -c \"import socket; socket.create_connection(('93.184.216.34', 80), 5)\"; echo direct-remote=$?; ip=$(cat /proc/net/route | wc -l); echo routes=$ip")
        r, rep, _ = self.session([f"localhost:{port}"], script)
        out = r.stdout.decode()
        for line in ("direct-ip", "direct-name", "direct-remote"):
            self.assertRegex(out, rf"{line}=[1-9]", out + r.stderr.decode())
        self.assertNotIn("from-the-host", out)
        self.assertEqual(rep.tunnels, 0)
        self.assertIn("routes=1", out)   # the header line only: no route to the host's network

    def test_a_refused_destination_fails_with_the_proxys_refusal_and_is_counted(self):
        port = self.web(b"from-the-host")
        other = self.web(b"other")
        r, rep, _ = self.session([f"localhost:{port}"], self.TUNNEL.format(port=other) + "; echo status=$?")
        out = (r.stdout + r.stderr).decode()
        self.assertIn("403", out)
        self.assertNotIn("other", r.stdout.decode().replace("status", ""))
        self.assertRegex(out, r"status=[1-9]")
        self.assertEqual(rep.refused, (("localhost", other, 1),))
        r, rep, _ = self.session([f"localhost:{port}"], f'curl -sS --max-time 20 --noproxy "" --proxytunnel -x "$HTTPS_PROXY" http://127.0.0.1:{port}/; echo status=$?')
        self.assertIn("403", (r.stdout + r.stderr).decode())
        self.assertEqual(rep.refused, (("127.0.0.1", port, 1),))   # the IP literal of an allowed name is not allowed

    def test_a_server_on_the_sessions_own_loopback_is_reached_without_noproxy(self):
        # the session starts a server of its own on its loopback: curl must not send it to the host proxy
        script = ("python3 -m http.server 8099 --bind 127.0.0.1 >/dev/null 2>&1 & p=$!; sleep 1.5; "
                  "curl -sS --max-time 10 http://127.0.0.1:8099/ | head -c 40; echo status=$?; kill $p")
        r, rep, _ = self.session(["a.example.com"], script, base_env={"NO_PROXY": "*"})
        out = (r.stdout + r.stderr).decode()
        self.assertIn("<!DOCTYPE", out)
        self.assertNotIn("factory egress", out)
        self.assertEqual(rep.refused, ())

    def test_the_environment_points_at_the_relay_and_exempts_only_the_loopback(self):
        r, _, _ = self.session(["a.example.com"], "env | grep -i proxy | sort",
                               base_env={"NO_PROXY": "*", "no_proxy": "*", "https_proxy": "http://elsewhere:1", "ALL_PROXY": "socks5://x:1"})
        lines = dict(l.split("=", 1) for l in r.stdout.decode().splitlines())
        urls = {lines[k] for k in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy", "all_proxy")}
        self.assertEqual(len(urls), 1, lines)
        self.assertRegex(urls.pop(), r"^http://127\.0\.0\.1:\d+$")
        self.assertEqual({lines["NO_PROXY"], lines["no_proxy"]}, {"localhost,127.0.0.1,::1"})   # the operator's "*" is replaced

    def test_the_command_keeps_its_stdin_and_its_output_ends_with_it(self):
        # the relay is a process of the session's namespace: it must not hold the session's output open once the command has ended
        r, _, _ = self.session(["a.example.com"], "cat; echo done", stdin=b"prompt text\n", timeout=30)
        self.assertEqual((r.returncode, r.stdout), (0, b"prompt text\ndone\n"), r.stderr)
        a, b = socket.socketpair()
        pol = Policy(None, (), (), (), True, egress=("a.example.com:443",))
        s, pol, cmd = egress.begin(pol, ["sh", "-c", "echo out"])
        try:
            p = subprocess.Popen(sandbox.wrap(cmd, cwd=self.work, policy=pol), cwd=self.work, env=sandbox.env(pol, dict(os.environ)), stdin=subprocess.DEVNULL,
                                 stdout=b.fileno(), stderr=subprocess.DEVNULL, preexec_fn=sandbox.preexec())
            b.close()
            a.settimeout(30)
            got = b""
            while chunk := a.recv(100):
                got += chunk   # EOF arrives: nothing the launcher left behind holds the socket
            p.wait(30)
        finally:
            s.stop()
            a.close()
        self.assertEqual(got, b"out\n")

    def test_the_exit_status_of_the_command_is_kept(self):
        r, _, _ = self.session(["a.example.com"], "exit 7")
        self.assertEqual(r.returncode, 7)

    def test_the_proxy_is_gone_when_the_session_has_ended_however_it_ended(self):
        pol = Policy(None, (), (), (), True, egress=("a.example.com:443",))
        s, pol, cmd = egress.begin(pol, ["sleep", "60"])
        p = subprocess.Popen(sandbox.wrap(cmd, cwd=self.work, policy=pol), cwd=self.work, env=sandbox.env(pol, dict(os.environ)), start_new_session=True,
                             preexec_fn=sandbox.preexec())
        try:
            self.assertIsNone(p.wait(1) if False else p.poll())
        finally:
            os.killpg(p.pid, 9)   # as a timeout does
            p.wait(20)
            s.stop()
        self.assertIsNotNone(s.proc.poll())
        self.assertFalse(s.sockdir.exists())

    def test_the_launcher_without_a_proxy_says_so_and_exits_125(self):
        r = subprocess.run(["python3", "-I", "-c", egress.source(), "launch", str(self.work / "none.sock"), "--", "true"], capture_output=True, timeout=30)
        self.assertEqual(r.returncode, egress.RELAY_EXIT)
        self.assertIn(egress.RELAY_FAILED, r.stderr.decode())
        self.assertTrue(egress.relay_failed(r.stderr.decode(), r.returncode))


class WhatTheOperatorIsTold(unittest.TestCase):
    def report(self, **kw):
        from types import SimpleNamespace
        rep = egress.Report({"refused": [{"host": "api.anthropic.com", "port": 443, "count": 2}]})
        return SimpleNamespace(error="session failed", infra=False, fault="", ran=False, idle=True, egress=rep, **kw)

    def test_an_idle_session_starved_by_the_list_is_the_lists_fault_not_the_builds(self):
        from types import SimpleNamespace
        from factory import nodes
        probe = SimpleNamespace(api_unreachable=lambda: "")   # the host can reach the API: only the allow-list stands in the way
        error, transient, fault = nodes.failure_by_probe(probe, self.report())
        self.assertEqual((transient, fault), (True, "outage"))
        self.assertIn("api.anthropic.com:443", error)
        self.assertIn("[sandbox] egress", error)

    def test_a_session_that_did_work_keeps_its_own_failure(self):
        from types import SimpleNamespace
        from factory import nodes
        res = self.report()
        res.ran = True
        self.assertEqual(nodes.failure_by_probe(SimpleNamespace(api_unreachable=lambda: ""), res), ("session failed", False, ""))

    def test_the_session_check_says_which_hosts_were_refused(self):
        from factory import cli
        cfg = cli.load_config()
        cfg["sandbox"] = {"mode": "off", "egress": ["example.invalid"]}

        def runner(prompt, **kw):
            kw["log_path"].with_name("session-egress.json").write_text(json.dumps({"refused": [{"host": "api.anthropic.com", "port": 443, "count": 3}], "other": 0, "tunnels": 0}))
            return kw["parse"]("", 1, 0.0, stderr="")
        results, notes = cli.session_check(cfg, runner)
        self.assertTrue(any("api.anthropic.com:443 x3" in n for n in notes), notes)

    def test_a_refused_host_does_not_fail_the_session_check_when_the_session_ran(self):
        import test_factory as tf
        from factory import cli
        cfg = cli.load_config()
        cfg["sandbox"] = {"mode": "off", "egress": ["api.anthropic.com"]}

        def runner(prompt, **kw):   # the CLI's own telemetry host is refused in every real session, and the session runs without it
            kw["log_path"].with_name("session-egress.json").write_text(json.dumps({"refused": [{"host": "logs.example.invalid", "port": 443, "count": 1}], "other": 0, "tunnels": 1}))
            return kw["parse"](tf.stream(tf.RECORDED_INIT, tf.RECORDED_RESULT), 0, kw["budget"], stderr="")
        results, notes = cli.session_check(cfg, runner)
        self.assertEqual(results[-1], ("session: it ran with the egress allow-list in force", True))
        self.assertTrue(any("logs.example.invalid:443 x1 (the session ran without it" in n for n in notes), notes)
        results, notes = cli.session_check(cfg, lambda prompt, **kw: kw["parse"]("", 1, 0.0, stderr=""))   # a session that printed nothing fails as before
        self.assertFalse(all(ok for _, ok in results))
        runner2 = lambda prompt, **kw: kw["parse"]("", 1, 0.0, stderr="")
        results, notes = cli.session_check(cfg, runner2)
        self.assertFalse(any("refused:" in n for n in notes), notes)


if __name__ == "__main__":
    unittest.main()
