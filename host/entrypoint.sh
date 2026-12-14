#!/bin/sh
set -eu
umask 077
if [ ! -f /var/lib/host-sync/config.xml ]; then
    install -d -o syncsvc -g syncsvc -m 0700 /run/host-sync
    printf '%s\n' "$HOST_PILOT_SYNC_PASSWORD" > /run/host-sync/password
    chown syncsvc:syncsvc /run/host-sync/password
fi
unset HOST_PILOT_SYNC_PASSWORD
exec /usr/bin/supervisord -c /etc/homeserver-supervisor.conf
