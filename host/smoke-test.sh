#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")/.."
export DNS_PILOT_PASSWORD="$(openssl rand -hex 24)"
export HOST_PILOT_TAILSCALE_MODE=offline
export HOST_PILOT_SYNC_PASSWORD="$(openssl rand -hex 24)"
export HOST_PILOT_PANEL_PORT=${HOST_PILOT_PANEL_PORT:-18088}
export HOST_PILOT_IMMICH_PORT=${HOST_PILOT_IMMICH_PORT:-12283}
export HOST_PILOT_JELLYFIN_PORT=${HOST_PILOT_JELLYFIN_PORT:-18096}
export HOST_PILOT_NTFY_PORT=${HOST_PILOT_NTFY_PORT:-12586}
export HOST_PILOT_SYNC_PORT=${HOST_PILOT_SYNC_PORT:-18384}
export DNS_PILOT_PORT=${DNS_PILOT_PORT:-15353}
host=(docker compose -p "homeserver-host-smoke-$$" -f compose.host.yml)
dns=(docker compose -p "homeserver-paired-dns-$$" -f compose.dns.yml)
test_tmp=$(mktemp -d)
cleanup() {
    local code=$?
    if [[ "$code" != 0 ]]; then "${host[@]}" logs --tail 85 host >&2 || true; fi
    rm -f -- "$test_tmp/asset"
    rmdir "$test_tmp"
    "${host[@]}" down -v
    "${dns[@]}" down -v
}
trap cleanup EXIT

"${dns[@]}" up -d --no-build --wait --wait-timeout 90
"${host[@]}" up -d --no-build --wait --wait-timeout 90
ready=0
for ((i = 0; i < 30; i++)); do
    if local_status=$("${host[@]}" exec -T -u tailsvc host curl -fsS --max-time 2 \
        --unix-socket /run/host-tailscale/tailscaled.sock \
        http://local-tailscaled.sock/localapi/v0/status 2>/dev/null); then
        python3 -c 'import json,sys; s=json.load(sys.stdin); assert s["BackendState"] in {"NeedsLogin","NoState","Stopped"} and not s.get("TailscaleIPs")' <<<"$local_status"
        ready=1
        break
    fi
    sleep 1
done
test "$ready" -eq 1
if "${host[@]}" exec -T -u tailsvc host host-tailscale-serve >/dev/null 2>&1; then
    echo "Il pilota offline non deve pubblicare servizi" >&2
    exit 1
fi
printf 'Tailscale OK offline: socket locale, nessuna identita e nessuna pubblicazione\n'

export HOST_TEST_PASSWORD="$(openssl rand -hex 24)"
"${host[@]}" exec -T -u panel -e HOST_TEST_PASSWORD host python -c '
import os
from app import accounts
password = os.environ["HOST_TEST_PASSWORD"]
accounts.save_user("test-admin", password, admin=True)
accounts.save_user("test-viewer", password, services=["jellyfin"])
'
# Retrieve only the disposable pilot API key inside the test process.
for ((i = 0; i < 30; i++)); do
    if key=$("${host[@]}" exec -T -u syncsvc host python -c '
import xml.etree.ElementTree as ET
gui = ET.parse("/var/lib/host-sync/config.xml").getroot().find("gui")
assert gui.findtext("user") == "pilot" and (gui.findtext("password") or "").startswith("$2")
key = gui.findtext("apikey")
assert key
print(key)
' 2>/dev/null); then
        export HOST_TEST_SYNC_API_KEY="$key"
        unset key
        break
    fi
    sleep 1
done
: "${HOST_TEST_SYNC_API_KEY:?Syncthing did not initialize its protected API}"
python3 - <<'PY'
import http.client
import json
import os
import time

panel = int(os.environ["HOST_PILOT_PANEL_PORT"])
jellyfin = int(os.environ["HOST_PILOT_JELLYFIN_PORT"])
password = os.environ["HOST_TEST_PASSWORD"]
ntfy = int(os.environ["HOST_PILOT_NTFY_PORT"])
sync = int(os.environ["HOST_PILOT_SYNC_PORT"])
sync_key = os.environ["HOST_TEST_SYNC_API_KEY"]

def request(port, path, *, method="GET", body=None, cookie=None, api_key=None, host=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=35)
    headers = {"Content-Type": "application/json", "X-HomeServer-Request": "1"}
    if host:
        headers["Host"] = host
    if api_key:
        headers["X-API-Key"] = api_key
    if cookie:
        headers["Cookie"] = cookie
    try:
        connection.request(method, path, json.dumps(body) if body is not None else None, headers)
        response = connection.getresponse()
        return response.status, response.getheader("Set-Cookie"), response.read()
    finally:
        connection.close()

def login(username):
    status, cookie, _ = request(panel, "/api/session/login", method="POST",
                                body={"username": username, "password": password})
    assert status == 200 and cookie and "Secure" in cookie and "HttpOnly" in cookie
    return cookie.split(";", 1)[0]

def wait_jellyfin():
    for _ in range(40):
        try:
            status, _, data = request(jellyfin, "/web/index.html")
            if status == 200 and b"Jellyfin" in data:
                return
        except OSError:
            pass
        time.sleep(1)
    raise AssertionError("Jellyfin did not serve its web UI")

assert request(panel, "/")[0] == 200
assert request(panel, "/api/services")[0] == 401
admin = login("test-admin")
viewer = login("test-viewer")
status, _, data = request(panel, "/api/services", cookie=viewer)
entries = json.loads(data)
assert status == 200 and len(entries) == 1
assert entries[0]["id"] == "jellyfin" and entries[0]["url_port"] == jellyfin
assert request(panel, "/api/services/jellyfin/stop", method="POST", cookie=viewer)[0] == 403
status, _, data = request(panel, "/api/services", cookie=admin)
assert status == 200 and {x["id"] for x in json.loads(data)} == {"jellyfin", "ntfy", "syncthing", "immich"}
status, _, data = request(panel, "/api/services", cookie=admin, host="homeserver-pilot.example.ts.net")
assert status == 200 and {x["id"]: x["url_port"] for x in json.loads(data)} == {
    "jellyfin": 8096, "ntfy": 2586, "syncthing": 8384, "immich": 2283,
}
assert request(panel, "/api/services/panel/stop", method="POST", cookie=admin)[0] == 404
for _ in range(40):
    try:
        if request(ntfy, "/v1/health")[0] == 200 and request(sync, "/rest/system/status", api_key=sync_key)[0] == 200:
            break
    except OSError:
        pass
    time.sleep(1)
else:
    raise AssertionError("ntfy and Syncthing did not become ready")
assert request(ntfy, "/test-do-not-publish", method="POST", body={"message": "smoke"})[0] in (401, 403)
status, _, data = request(sync, "/rest/system/status")
assert status in (401, 403) or (status == 200 and not data.lstrip().startswith(b"{"))
status, _, data = request(sync, "/rest/system/status", api_key=sync_key)
assert status == 200 and json.loads(data).get("myID")
wait_jellyfin()
assert request(jellyfin, entries[0]["path"] + "index.html")[0] == 200
status, _, data = request(panel, "/api/services/jellyfin/stop", method="POST", cookie=admin)
assert status == 200 and json.loads(data)["status"] == "stopped"
assert request(panel, "/api/health")[0] == 200
assert request(panel, "/api/services/jellyfin/start", method="POST", cookie=admin)[0] == 200
wait_jellyfin()
assert request(panel, "/api/services/jellyfin/restart", method="POST", cookie=admin)[0] == 200
wait_jellyfin()
print("Host OK: homepage, Jellyfin, ntfy privato, Syncthing con login e permessi del pannello")
PY
export IMMICH_TEST_PASSWORD="$(openssl rand -hex 24)"
python3 host/immich-smoke.py seed "$test_tmp/asset"
"${host[@]}" down
"${host[@]}" up -d --no-build --wait --wait-timeout 90
python3 host/immich-smoke.py verify "$test_tmp/asset"
"${host[@]}" down
# First request for this domain on the isolated stack, now that host is down.
for proto in +notcp +tcp; do
    answer=$(dig @127.0.0.1 -p "$DNS_PILOT_PORT" example.net. A "$proto" \
        +time=10 +tries=2 +noall +comments +answer)
    grep -Eq 'status: NOERROR' <<<"$answer"
    grep -Eq '[[:space:]]A[[:space:]]+([0-9]{1,3}\.){3}[0-9]{1,3}$' <<<"$answer"
done
printf 'DNS OK senza host, via TCP e UDP\n'
