"""A model provider that lives on this machine: the OpenAI chat-completions endpoint (streaming and plain) with scripted answers, for driving the
real coding-agent CLIs with no network, no key and no cost. It records every request (path, headers, body), so a test can say what a CLI sent."""
from __future__ import annotations

import json
import ssl
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

USAGE = {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100, "prompt_tokens_details": {"cached_tokens": 200}}


def say(text: str, **kw) -> dict:
    """An answer that ends the turn."""
    return {"text": text, **kw}


def call(name: str, text: str = "", **arguments) -> dict:
    """An answer that calls one tool."""
    return {"text": text, "tools": [(name, arguments)]}


def fail(status: int, message: str = "refused", **headers) -> dict:
    return {"status": status, "message": message, "headers": {k.replace("_", "-"): str(v) for k, v in headers.items()}}


DROP = {"drop": True}   # some of a stream, then the connection is gone


class FakeProvider:
    """`steps`: what the chat requests are answered with, in order, the last one again for every later request; a step may be a function of the request body.
    `cert`: a directory for a self-signed certificate of `host`, then it speaks TLS (`self.ca` is the certificate). `base`: the path before `/chat/completions`."""

    def __init__(self, *steps, host: str = "127.0.0.1", cert: Path | None = None, base: str = "/v1") -> None:
        self.steps, self.host, self.base = list(steps), host, base
        self.requests: list[dict] = []
        self.other: list[str] = []   # anything that is not a chat request (a models list, a balance)
        self.lock = threading.Lock()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a) -> None:
                pass

            def _json(self, status: int, doc: dict, headers: dict | None = None) -> None:
                data = json.dumps(doc).encode()
                self.send_response(status)
                for k, v in {"Content-Type": "application/json", "Content-Length": str(len(data)), **(headers or {})}.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                with fake.lock:
                    fake.other.append(f"GET {self.path}")
                self._json(404, {"error": {"message": "not here"}})

            def do_POST(self) -> None:
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if not self.path.endswith("/chat/completions"):
                    with fake.lock:
                        fake.other.append(f"POST {self.path}")
                    return self._json(404, {"error": {"message": "not here"}})
                body = json.loads(raw)
                with fake.lock:
                    fake.requests.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body, "at": time.monotonic()})
                    step = fake.steps.pop(0) if len(fake.steps) > 1 else fake.steps[0]
                if callable(step):
                    step = step(body)
                try:
                    fake._answer(self, body, step)
                except (BrokenPipeError, ConnectionResetError):
                    pass   # the CLI went away

        class Server(ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, *a) -> None:   # a CLI that hangs up is not worth a traceback
                pass

        self.server = Server((host, 0), Handler)
        self.port = self.server.server_address[1]
        self.ca = None
        if cert is not None:
            self.ca = cert / "fake-provider.pem"
            key = cert / "fake-provider.key"
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=fake-provider", "-addext", f"subjectAltName=IP:{host}",
                            "-keyout", str(key), "-out", str(self.ca)], check=True, capture_output=True)
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(self.ca, key)
            self.server.socket = tls.wrap_socket(self.server.socket, server_side=True)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    @property
    def url(self) -> str:
        return f"{'https' if self.ca else 'http'}://{self.host}:{self.port}{self.base}"

    def __enter__(self) -> "FakeProvider":
        self.thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.server.shutdown()
        self.server.server_close()

    def _answer(self, h, body: dict, step: dict) -> None:
        if step.get("wait"):
            time.sleep(step["wait"])
        if step.get("status"):
            return h._json(step["status"], {"error": {"message": step["message"], "type": "error", "code": str(step["status"])}}, step["headers"])
        base = {"id": "chatcmpl-1", "created": 1, "model": body.get("model", "")}
        calls = [{"index": i, "id": f"call_{len(self.requests)}_{i}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}}
                 for i, (n, a) in enumerate(step.get("tools", ()))]
        finish = step.get("finish") or ("tool_calls" if calls else "stop")
        usage = step.get("usage", USAGE)
        if not body.get("stream"):
            if step.get("drop"):
                h.connection.close()
                return None
            msg = {"role": "assistant", "content": step.get("text", ""), **({"tool_calls": calls} if calls else {})}
            return h._json(200, {**base, "object": "chat.completion", "choices": [{"index": 0, "message": msg, "finish_reason": finish}], "usage": usage})
        h.send_response(200)
        h.send_header("Content-Type", "text/event-stream")
        h.send_header("Connection", "close")
        h.end_headers()
        h.close_connection = True

        def chunk(delta: dict, end: str | None = None, **more) -> None:
            doc = {**base, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": delta, "finish_reason": end}], **more}
            h.wfile.write(f"data: {json.dumps(doc)}\n\n".encode())
            h.wfile.flush()

        chunk({"role": "assistant", "content": ""})
        if step.get("drop"):
            chunk({"content": "I am going to"})
            return None   # the connection closes with no finish reason and no [DONE]
        if step.get("reasoning"):
            chunk({"reasoning_content": step["reasoning"]})
        text = step.get("text", "")
        size = max(len(text) // 5, 1)
        for i in range(0, len(text), size):   # in pieces, as a model sends it
            chunk({"content": text[i:i + size]})
        if calls:
            chunk({"tool_calls": calls})
        chunk({}, finish)
        h.wfile.write(f"data: {json.dumps({**base, 'object': 'chat.completion.chunk', 'choices': [], 'usage': usage})}\n\ndata: [DONE]\n\n".encode())
        h.wfile.flush()
        return None
