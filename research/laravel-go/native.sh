#!/bin/sh
# Temporary local cluster with a private Unix socket and no TCP listener.
set -eu
umask 077
cd "$(dirname "$0")"
for tool in go initdb pg_ctl postgres; do
  command -v "$tool" >/dev/null || { echo "Missing $tool on PATH" >&2; exit 1; }
done
work=$(mktemp -d /tmp/lumio-pg.XXXXXXXX)
cleanup() {
  if [ -f "$work/data/postmaster.pid" ]; then
    pg_ctl -D "$work/data" -m fast -w stop || return 1
  fi
  rm -rf "$work"
}
trap cleanup EXIT
trap 'exit 1' INT TERM HUP
unset LUMIO_PGLITE PROBE_MODE PGHOST PGPORT PGSERVICE PGOPTIONS
postgres --version
initdb -D "$work/data" -U probe --locale=C -E UTF8 --auth-local=trust --auth-host=reject
pg_ctl -D "$work/data" -l "$work/server.log" \
  -o "-c listen_addresses='' -c unix_socket_directories=$work" -w start
export LUMIO_POC_DSN="postgres://probe@/postgres?host=$work&sslmode=disable"
go test -count=10 -v -timeout=90s ./...
