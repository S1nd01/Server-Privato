#!/bin/bash
set -euo pipefail

unbound_pid=
pihole_pid=
stop_children() {
    local status=$1 pid
    trap '' TERM INT
    for pid in "$pihole_pid" "$unbound_pid"; do
        [[ -z "$pid" ]] || kill -TERM "$pid" 2>/dev/null || true
    done
    for pid in "$pihole_pid" "$unbound_pid"; do
        [[ -z "$pid" ]] || wait "$pid" 2>/dev/null || true
    done
    exit "$status"
}
trap 'stop_children 0' TERM INT
trap 'stop_children 1' ERR

unbound -d -c /etc/unbound/homeserver.conf &
unbound_pid=$!
# A localhost control query confirms Unbound is listening without requiring Internet.
ready=0
for ((i = 0; i < 30; i++)); do
    kill -0 "$unbound_pid"
    if dig -p 5335 @127.0.0.1 localhost. A +short +time=1 +tries=1 | grep -Fxq 127.0.0.1; then
        ready=1
        break
    fi
    sleep 1
done
if [[ "$ready" != 1 ]]; then
    echo 'Unbound non disponibile su 127.0.0.1:5335' >&2
    stop_children 1
fi

start.sh &
pihole_pid=$!
# If either process exits, restart the whole DNS service instead of staying half up.
if wait -n "$pihole_pid" "$unbound_pid"; then
    status=1
else
    status=$?
fi
stop_children "$status"
