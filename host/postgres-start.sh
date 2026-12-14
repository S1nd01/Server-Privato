#!/bin/bash
set -euo pipefail
umask 077
export LD_LIBRARY_PATH=/opt/pg14-compat
export PATH="/usr/lib/postgresql/14/bin:$PATH"
base=/var/lib/host-pg
secret="$base/.pilot-db-password"
data="$base/pgdata"
socket=/run/host-postgres
if [[ ! -s "$secret" ]]; then
    [[ ! -e "$data" ]] || { echo "Pilot database exists but its credentials are missing" >&2; exit 1; }
    temp=$(mktemp "$base/.password.XXXXXX")
    openssl rand -hex 32 > "$temp"
    chmod 0640 "$temp"
    mv -T "$temp" "$secret"
fi
if [[ ! -s "$data/PG_VERSION" ]]; then
    [[ ! -e "$data" ]] || { echo "Incomplete pilot database, refusing to initialize over it" >&2; exit 1; }
    temp=$(mktemp -d "$base/.initializing.XXXXXX")
    initdb -D "$temp" --username=postgres --encoding=UTF8 --locale=C.UTF-8 \
        --auth-local=peer --auth-host=scram-sha-256 --pwfile="$secret" --data-checksums
    pg_ctl -D "$temp" -o "-c listen_addresses='' -k $socket -c shared_preload_libraries=vchord -c jit=off" -w start
    trap 'pg_ctl -D "$temp" -m fast -w stop || true' EXIT
    createdb -h "$socket" -U postgres immich
    psql -h "$socket" -U postgres -d immich -v ON_ERROR_STOP=1 \
        -c 'CREATE EXTENSION IF NOT EXISTS vchord CASCADE;'
    pg_ctl -D "$temp" -m fast -w stop
    trap - EXIT
    mv -T "$temp" "$data"
fi
[[ "$(< "$data/PG_VERSION")" == 14 ]] || { echo "Unexpected PostgreSQL major" >&2; exit 1; }
exec postgres -D "$data" -k "$socket" -c listen_addresses=127.0.0.1 \
    -c shared_preload_libraries=vchord -c shared_buffers=128MB -c jit=off
