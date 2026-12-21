"""Stdlib-only local HTTP/webhook/OAuth Digital Twin for unattended integration testing without external network access.

Binds to `127.0.0.1` on an ephemeral port and exposes deterministic control endpoints:
- `POST /__stub`   -> register a canned response `{"method": "GET", "path": "/api/v1/x", "status": 200, "body": ..., "headers": {...}}`
- `POST /__reset`  -> clear all recorded requests and stubs (called between gate/scenario runs)
- `GET  /__requests` -> return JSON list of all recorded non-control requests
Any other request matches the last registered stub for `(method, path)` (or returns 404)."""
from __future__ import annotations

import http.server
import json
import threading
from dataclasses import dataclass, field


@dataclass
class _TwinState:
    lock: threading.Lock = field(default_factory=threading.Lock)
    stubs: dict[tuple[str, str], dict] = field(default_factory=dict)
    requests: list[dict] = field(default_factory=list)

    def reset(self) -> None:
        with self.lock:
            self.stubs.clear()
            self.requests.clear()


class LocalHttpTwin:
    """Ephemeral local HTTP/webhook/OAuth Digital Twin server (context manager)."""

    def __init__(self, host: str = "127.0.0.1", port: int = 0) -> None:
        self.state = _TwinState()
        state = self.state

        class _Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format: str, *args) -> None:  # noqa: A002
                pass

            def _read_body(self) -> bytes:
                length = int(self.headers.get("Content-Length") or "0")
                return self.rfile.read(length) if length > 0 else b""

            def _send_json(self, status: int, payload: object, extra_headers: dict | None = None) -> None:
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                for k, v in (extra_headers or {}).items():
                    self.send_header(str(k), str(v))
                self.end_headers()
                self.wfile.write(raw)

            def _handle(self, method: str) -> None:
                body = self._read_body()
                if self.path == "/__reset" and method == "POST":
                    state.reset()
                    self._send_json(200, {"ok": True})
                    return
                if self.path == "/__requests" and method == "GET":
                    with state.lock:
                        snap = list(state.requests)
                    self._send_json(200, {"requests": snap})
                    return
                if self.path == "/__stub" and method == "POST":
                    try:
                        spec = json.loads(body.decode("utf-8"))
                        key = (str(spec.get("method", "GET")).upper(), str(spec["path"]))
                    except (ValueError, KeyError, TypeError):
                        self._send_json(400, {"error": "invalid stub payload"})
                        return
                    with state.lock:
                        state.stubs[key] = spec
                    self._send_json(200, {"ok": True, "key": list(key)})
                    return

                with state.lock:
                    state.requests.append({
                        "method": method,
                        "path": self.path,
                        "headers": {k.lower(): v for k, v in self.headers.items()},
                        "body": body.decode("utf-8", errors="replace"),
                    })
                    stub = state.stubs.get((method, self.path)) or state.stubs.get(("*", self.path))
                if stub is None:
                    self._send_json(404, {"error": "no stub registered", "method": method, "path": self.path})
                    return
                status = int(stub.get("status", 200))
                headers = stub.get("headers") if isinstance(stub.get("headers"), dict) else {}
                resp_body = stub.get("body", "")
                if isinstance(resp_body, (dict, list)):
                    self._send_json(status, resp_body, headers)
                else:
                    raw = str(resp_body).encode("utf-8")
                    self.send_response(status)
                    self.send_header("Content-Length", str(len(raw)))
                    for k, v in headers.items():
                        self.send_header(str(k), str(v))
                    self.end_headers()
                    self.wfile.write(raw)

            def do_GET(self) -> None:
                self._handle("GET")

            def do_POST(self) -> None:
                self._handle("POST")

            def do_PUT(self) -> None:
                self._handle("PUT")

            def do_DELETE(self) -> None:
                self._handle("DELETE")

        self._server = http.server.ThreadingHTTPServer((host, port), _Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    def start(self) -> "LocalHttpTwin":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)

    def __enter__(self) -> "LocalHttpTwin":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()


def main(argv: list[str] | None = None) -> int:
    import argparse
    import signal
    ap = argparse.ArgumentParser(description="Local HTTP/webhook/OAuth Digital Twin")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=0)
    args = ap.parse_args(argv)
    twin = LocalHttpTwin(host=args.host, port=args.port).start()
    print(twin.url, flush=True)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    try:
        while not stop.is_set():
            stop.wait(0.5)
    finally:
        twin.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
