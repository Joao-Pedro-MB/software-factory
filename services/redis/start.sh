#!/bin/sh
# Ephemeral Redis Digital Twin entrypoint (no TCP port, Unix socket only, no persistence).
set -eu
SOCKDIR="${REDIS_SOCKDIR:-/run/redis}"
mkdir -p "$SOCKDIR"
exec redis-server \
  --port 0 \
  --unixsocket "$SOCKDIR/redis.sock" \
  --unixsocketperm 777 \
  --save "" \
  --appendonly no \
  --protected-mode no
