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


def validate_url(url: object) -> str | None:
    """Return None when `url` is a valid http:// or https:// URL, else an error string."""
    if not isinstance(url, str) or not url.strip():
        return "webhook URL must be a non-empty string"
    parts = urllib.parse.urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return f"webhook URL must use http:// or https:// with a host (got {url!r})"
    return None


def send_webhook(url: str, event: str, payload: dict, *, timeout: float = DEFAULT_TIMEOUT_S) -> WebhookResult:
    """POST a bounded JSON event payload to `url`. Never raises."""
    if err := validate_url(url):
        return WebhookResult(ok=False, error=err)
    body = json.dumps({"event": event, **payload}, ensure_ascii=False).encode("utf-8")
    if len(body) > MAX_PAYLOAD_BYTES:
        body = json.dumps({"event": event, "truncated": True, "slug": payload.get("slug", "")}).encode("utf-8")
    req = urllib.request.Request(
        url.strip(),
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "software-factory"},
        method="POST",
    )
    parts = urllib.parse.urlsplit(url.strip())
    opener = (urllib.request.build_opener(urllib.request.ProxyHandler({}))
              if parts.hostname in ("127.0.0.1", "localhost", "::1") else urllib.request.build_opener())
    try:
        with opener.open(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            return WebhookResult(ok=200 <= status < 300, status=status, error="" if 200 <= status < 300 else f"HTTP {status}")
    except urllib.error.HTTPError as e:
        return WebhookResult(ok=False, status=e.code, error=f"HTTP {e.code}")
    except Exception as e:
        return WebhookResult(ok=False, error=f"{type(e).__name__}: {e}")
