"""Structured JSON webhook notifications alongside `notify_cmd` (stdlib-only, non-fatal)."""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

MAX_PAYLOAD_BYTES = 32 * 1024
DEFAULT_TIMEOUT_S = 10.0


@dataclass(frozen=True)
class WebhookResult:
    ok: bool
    status: int = 0
    error: str = ""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, f"redirect refused ({code})", headers, fp)


def validate_url(url: object) -> str | None:
    """Return None when `url` is a valid http:// or https:// URL, else an error string."""
    if not isinstance(url, str) or not url.strip():
        return "webhook URL must be a non-empty string"
    cleaned = url.strip()
    if any(ord(c) < 32 or ord(c) == 127 or c.isspace() for c in cleaned):
        return "webhook URL must not contain whitespace or control characters"
    try:
        parts = urllib.parse.urlsplit(cleaned)
        _ = parts.port
    except ValueError as e:
        return f"invalid webhook URL: {e}"
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return f"webhook URL must use http:// or https:// with a host (got {url!r})"
    return None


def send_webhook(url: str, event: str, payload: dict, *, timeout: float = DEFAULT_TIMEOUT_S) -> WebhookResult:
    """POST a bounded JSON event payload to `url`. Never raises."""
    if err := validate_url(url):
        return WebhookResult(ok=False, error=err)
    try:
        data_dict = dict(payload) if isinstance(payload, dict) else {"value": str(payload)}
        data_dict["event"] = str(event)
        body = json.dumps(data_dict, ensure_ascii=False, default=str).encode("utf-8")
        if len(body) > MAX_PAYLOAD_BYTES:
            body = json.dumps(
                {"event": str(event)[:200], "truncated": True, "slug": str(data_dict.get("slug", ""))[:200]},
                ensure_ascii=False,
            ).encode("utf-8")
        cleaned = url.strip()
        req = urllib.request.Request(
            cleaned,
            data=body,
            headers={"Content-Type": "application/json", "User-Agent": "software-factory"},
            method="POST",
        )
        parts = urllib.parse.urlsplit(cleaned)
        handlers: list[urllib.request.BaseHandler] = [_NoRedirect()]
        if parts.hostname in ("127.0.0.1", "localhost", "::1"):
            handlers.append(urllib.request.ProxyHandler({}))
        opener = urllib.request.build_opener(*handlers)
        with opener.open(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            return WebhookResult(ok=200 <= status < 300, status=status, error="" if 200 <= status < 300 else f"HTTP {status}")
    except urllib.error.HTTPError as e:
        code = e.code
        try:
            e.close()
        except Exception:
            pass
        return WebhookResult(ok=False, status=code, error=f"HTTP {code}")
    except Exception as e:
        return WebhookResult(ok=False, error=f"{type(e).__name__}: {e}")
