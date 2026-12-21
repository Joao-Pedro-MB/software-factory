#!/bin/sh
# Stdlib-only local HTTP/webhook/OAuth Digital Twin entrypoint (`factory/http_twin.py`).
set -eu
exec python3 -m factory.http_twin --host "${HTTP_TWIN_HOST:-127.0.0.1}" --port "${HTTP_TWIN_PORT:-0}"
