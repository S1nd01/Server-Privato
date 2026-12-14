#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")/.."
export DNS_PILOT_PASSWORD="$(openssl rand -hex 24)"
export HOST_PILOT_PANEL_PORT=${HOST_PILOT_PANEL_PORT:-18088}
export HOST_PILOT_JELLYFIN_PORT=${HOST_PILOT_JELLYFIN_PORT:-18096}
export DNS_PILOT_PORT=${DNS_PILOT_PORT:-15353}
host=(docker compose -p "homeserver-host-smoke-$$" -f compose.host.yml)
dns=(docker compose -p "homeserver-paired-dns-$$" -f compose.dns.yml)
cleanup() {
    "${host[@]}" down -v
    "${dns[@]}" down -v
}
trap cleanup EXIT

"${dns[@]}" up -d --no-build --wait --wait-timeout 90
"${host[@]}" up -d --no-build --wait --wait-timeout 90
export HOST_TEST_PASSWORD="$(openssl rand -hex 24)"
"${host[@]}" exec -T -u panel -e HOST_TEST_PASSWORD host python -c '
import os
from app import accounts
password = os.environ["HOST_TEST_PASSWORD"]
accounts.save_user("test-admin", password, admin=True)
accounts.save_user("test-viewer", password, services=["jellyfin"])
'
python3 - <<'PY'
import http.client
import json
import os
import time

panel = int(os.environ["HOST_PILOT_PANEL_PORT"])
jellyfin = int(os.environ["HOST_PILOT_JELLYFIN_PORT"])
password = os.environ["HOST_TEST_PASSWORD"]

def request(port, path, *, method="GET", body=None, cookie=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=35)
    headers = {"Content-Type": "application/json", "X-HomeServer-Request": "1"}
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
wait_jellyfin()
assert request(jellyfin, entries[0]["path"] + "index.html")[0] == 200
status, _, data = request(panel, "/api/services/jellyfin/stop", method="POST", cookie=admin)
assert status == 200 and json.loads(data)["status"] == "stopped"
assert request(panel, "/api/health")[0] == 200
assert request(panel, "/api/services/jellyfin/start", method="POST", cookie=admin)[0] == 200
wait_jellyfin()
assert request(panel, "/api/services/jellyfin/restart", method="POST", cookie=admin)[0] == 200
wait_jellyfin()
print("Host OK: homepage, login, link di Jellyfin, autorizzazioni e controllo del processo")
PY
"${host[@]}" down
# First request for this domain on the isolated stack, now that host is down.
for proto in +notcp +tcp; do
    answer=$(dig @127.0.0.1 -p "$DNS_PILOT_PORT" example.net. A "$proto" \
        +time=10 +tries=2 +noall +comments +answer)
    grep -Eq 'status: NOERROR' <<<"$answer"
    grep -Eq '[[:space:]]A[[:space:]]+([0-9]{1,3}\.){3}[0-9]{1,3}$' <<<"$answer"
done
printf 'DNS OK senza host, via TCP e UDP\n'
