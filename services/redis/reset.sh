#!/bin/sh
# Deterministic reset between gate/scenario runs for the Redis Digital Twin.
set -eu
SOCKDIR="${REDIS_SOCKDIR:-/run/redis}"
exec redis-cli -s "$SOCKDIR/redis.sock" FLUSHALL
