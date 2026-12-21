#!/bin/sh
# Ephemeral local S3-compatible (MinIO) Digital Twin entrypoint.
set -eu
DATADIR="${S3_DATADIR:-/tmp/factory-s3-data}"
mkdir -p "$DATADIR"
export MINIO_ROOT_USER="${MINIO_ROOT_USER:-factory}"
export MINIO_ROOT_PASSWORD="${MINIO_ROOT_PASSWORD:-factorysecret}"
exec minio server "$DATADIR" --address "127.0.0.1:${S3_PORT:-9000}"
