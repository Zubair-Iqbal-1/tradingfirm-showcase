#!/usr/bin/env bash
# TradingFirm — runs INSIDE pocket's pg-check container (the 95 standards' T2 for pocket; market-regime's
# tests/pg/pgcheck_inner.sh, its shape). scripts/pgcheck-pocket.sh starts it with --network none, a memory cap, the
# source and the migrations read-only. Steps:
#   1. a throwaway Postgres 16 in the container's own /tmp (gone with the container);
#   2. two databases — pocket_pg_check (grants to pocket_app) and pocket_pg_check_dev (a `_dev` name: grants to
#      pocket_dev) — each with migration 038 applied twice (re-runnable, CLAUDE.md);
#   3. pytest on tests/pg (extra arguments passed through).
# The server listens on 127.0.0.2 only: loopback inside a container with no network, and not one of the shared hosts
# tests/pg/conftest.py refuses.
set -euo pipefail
export PGDATA=/tmp/pgdata PGHOST=/tmp PGUSER=postgres PGOPTIONS="-c client_min_messages=warning"
start=$(date +%s)
initdb --username=postgres --auth=trust --no-sync -D "$PGDATA" >/tmp/initdb.log
pg_ctl -D "$PGDATA" -l /tmp/postgres.log -w -o "-c listen_addresses=127.0.0.2 -c unix_socket_directories=/tmp \
  -c fsync=off -c full_page_writes=off -c synchronous_commit=off" start >/dev/null
trap 'pg_ctl -D "$PGDATA" -m fast stop >/dev/null 2>&1 || true' EXIT
for db in pocket_pg_check pocket_pg_check_dev; do
  createdb "$db"
  for pass in 1 2; do
    psql -q -v ON_ERROR_STOP=1 -d "$db" -f /migrations/038_pocket.sql >/dev/null \
      || { echo "migration 038 failed on $db, pass $pass, on a fresh Postgres 16"; exit 1; }
  done
done
echo "migration 038 applied twice to pocket_pg_check and pocket_pg_check_dev"
cd /app
rc=0
POCKET_PG_TEST_URL="postgresql://postgres@127.0.0.2:5432/pocket_pg_check" \
POCKET_PG_TEST_DEV_URL="postgresql://postgres@127.0.0.2:5432/pocket_pg_check_dev" COVERAGE_FILE=/tmp/.coverage \
  pytest tests/pg -v -rs -p no:cacheprovider "$@" || rc=$?
echo "pgcheck wall-clock: $(( $(date +%s) - start ))s"
exit "$rc"
