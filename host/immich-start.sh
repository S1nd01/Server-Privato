#!/bin/bash
set -euo pipefail
export IMMICH_MEDIA_LOCATION=/var/lib/host-photos IMMICH_ENV=production
export IMMICH_CONFIG_FILE=/etc/host-immich.json CPU_CORES=2
export DB_HOSTNAME=127.0.0.1 DB_PORT=5432 DB_USERNAME=postgres DB_DATABASE_NAME=immich
export DB_PASSWORD_FILE=/var/lib/host-pg/.pilot-db-password DB_VECTOR_EXTENSION=vectorchord
export REDIS_SOCKET=/run/host-valkey/redis.sock
cd /usr/src/app
for ((i=0;i<60;i++)); do
    if [[ -r "$DB_PASSWORD_FILE" && -S "$REDIS_SOCKET" ]] &&
       (LD_LIBRARY_PATH=/opt/pg14-compat /usr/lib/postgresql/14/bin/pg_isready -q -h 127.0.0.1 -p 5432 -d immich -U postgres); then
        exec /usr/src/app/server/bin/start.sh
    fi
    sleep 1
done
echo "Pilot Immich: database or cache not available" >&2
exit 1
