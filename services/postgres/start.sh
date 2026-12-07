# Entrypoint of the postgres service container (run as `/bin/sh /factory/start.sh`, uid 999, read-only root, no network).
# The factory's own and bind-mounted read-only: nothing here comes from the image's entrypoint or from a build.
# The data directory is a tmpfs of `data` bytes (512 MB), so the write-ahead log must not be allowed to outgrow what is live: the defaults
# (max_wal_size 1 GB, recycled segments, a log of everything for replicas) let a command that writes and drops 100 MB five times fill the
# area. wal_level=minimal needs max_wal_senders=0 (nothing here replicates or archives); 32 MB is the least max_wal_size and min_wal_size
# allow for 16 MB segments; a recycled segment is a segment kept, so recycling is off and a new one is not zero-filled.
set -eu
export PGDATA=/var/lib/postgresql/data
initdb -D "$PGDATA" -U postgres --auth-local=peer --auth-host=reject -E UTF8 --locale=en_US.utf8 --no-instructions >/dev/null
printf 'local all postgres peer\nlocal all app trust\n' > "$PGDATA/pg_hba.conf"
exec postgres -D "$PGDATA" -c listen_addresses= -c unix_socket_directories=/var/run/postgresql \
  -c unix_socket_permissions=0777 -c fsync=off -c synchronous_commit=off -c full_page_writes=off \
  -c shared_buffers=64MB -c max_connections=40 -c "timezone=${FACTORY_PG_TIMEZONE:-Asia/Kolkata}" -c log_min_messages=warning \
  -c wal_level=minimal -c max_wal_senders=0 -c max_wal_size=32MB -c min_wal_size=32MB -c wal_recycle=off -c wal_init_zero=off
