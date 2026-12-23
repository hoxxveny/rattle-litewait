#!/bin/bash
# Starts PostgreSQL and Redis for local development and tests, if they aren't running.
set -euo pipefail
DATA=${STUDIO_DEV_DATA:-$HOME/.rattle-studio-dev}
PGBIN=$(ls -d /usr/lib/postgresql/*/bin | head -1)
mkdir -p "$DATA"

if ! "$PGBIN/pg_isready" -h 127.0.0.1 -p 5432 -q; then
  id pgrun >/dev/null 2>&1 || useradd -m -s /bin/bash pgrun
  chown pgrun:pgrun "$DATA"
  [ -d "$DATA/pgdata" ] || su pgrun -c "$PGBIN/initdb -D $DATA/pgdata -U postgres --auth=trust -E UTF8 >/dev/null"
  rm -f "$DATA/pgdata/postmaster.pid"
  su pgrun -c "$PGBIN/pg_ctl -D $DATA/pgdata -l $DATA/pg.log -o '-p 5432 -k /tmp' start >/dev/null"
  for _ in $(seq 1 20); do "$PGBIN/pg_isready" -h 127.0.0.1 -p 5432 -q && break; sleep 0.5; done
  for db in studio studio_test; do
    exists=$(psql -h 127.0.0.1 -U postgres -tAc "SELECT 1 FROM pg_database WHERE datname='$db'")
    [ "$exists" = 1 ] || psql -h 127.0.0.1 -U postgres -qc "CREATE DATABASE $db"
  done
fi

if ! redis-cli ping >/dev/null 2>&1; then
  redis-server --daemonize yes --port 6379 --save '' --appendonly no --dir "$DATA" >/dev/null
  sleep 0.5
fi
echo "postgres: $("$PGBIN/pg_isready" -h 127.0.0.1 -p 5432)"
echo "redis: $(redis-cli ping)"
