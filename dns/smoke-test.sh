#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")/.."
export DNS_PILOT_PASSWORD="$(openssl rand -hex 24)"
export DNS_PILOT_PORT=${DNS_PILOT_PORT:-15353}
project="homeserver-dns-smoke-$$"
compose=(docker compose -p "$project" -f compose.dns.yml)
# Only this temporary project's container, network and synthetic volume.
trap '"${compose[@]}" down -v' EXIT
"${compose[@]}" up --no-build -d --wait --wait-timeout 90
cid=$("${compose[@]}" ps -q dns)
fail() { printf '%s\n' "$*" >&2; exit 1; }
test -n "$cid" || fail "Container DNS mancante"
upstreams=$("${compose[@]}" exec -T dns pihole-FTL --config dns.upstreams)
[[ "$upstreams" == *'127.0.0.1#5335'* ]] || fail "Upstream Pi-hole inatteso"
test "$(docker inspect --format '{{len .NetworkSettings.Networks}}' "$cid")" -eq 1 ||
    fail "Docker ha collegato il pilota a piu di una rete"
ports=$(docker inspect --format '{{json .NetworkSettings.Ports}}' "$cid")
python3 - "$ports" "$DNS_PILOT_PORT" <<'PYPORTS'
import json
import sys
published = {name: binds for name, binds in json.loads(sys.argv[1]).items() if binds}
expected = {f"53/{proto}": [{"HostIp": "127.0.0.1", "HostPort": sys.argv[2]}]
            for proto in ("udp", "tcp")}
if published != expected:
    raise SystemExit(f"Porte inattese: {published}")
PYPORTS
# A freshly created volume/container gives both processes a cold cache.
for transport in +notcp +tcp; do
    answer=$(dig @127.0.0.1 -p "$DNS_PILOT_PORT" example.com. A "$transport" \
        +time=10 +tries=2 +noall +comments +answer)
    if ! grep -Eq 'status: NOERROR' <<<"$answer" ||
       ! grep -Eq '[[:space:]]A[[:space:]]+([0-9]{1,3}\.){3}[0-9]{1,3}$' <<<"$answer"; then
        printf '%s\n' "$answer" >&2
        fail "Nessuna risposta DNS valida: $transport"
    fi
    printf 'DNS OK (%s)\n' "$transport"
done
