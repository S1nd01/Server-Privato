#!/usr/bin/env bash
# Isolated real qBittorrent: no host ports, no external peers, no user files.
set -euo pipefail
[ "${GITHUB_ACTIONS:-}" = true ] || { echo "Test riservato alla CI" >&2; exit 1; }
cd "$(dirname "$0")/../.."
umask 077
dir="$(mktemp -d)"
suffix="$(basename "$dir" | tr -cd 'a-zA-Z0-9')"
net="hs-download-test-$suffix"
vol="hs-download-socket-$suffix"
qbt="hs-qbt-test-$suffix"
bridge="hs-bridge-test-$suffix"
cleanup() {
  docker rm -f "$bridge" "$qbt" >/dev/null 2>&1 || true
  docker network rm "$net" >/dev/null 2>&1 || true
  docker volume rm "$vol" >/dev/null 2>&1 || true
  rm -rf "$dir"
}
trap cleanup EXIT
mkdir -p "$dir/panel" "$dir/config" "$dir/media/downloads/hs-personal"
docker network create --internal "$net" >/dev/null
docker volume create "$vol" >/dev/null
docker run -d --name "$qbt" --network "$net" --network-alias qbittorrent \
  -e PUID="$(id -u)" -e PGID="$(id -g)" -e TZ=UTC -e WEBUI_PORT=8080 \
  -v "$dir/config:/config" -v "$dir/media:/media" \
  lscr.io/linuxserver/qbittorrent:latest >/dev/null
# Do not print logs: temporary WebUI credential is synthetic but still secret.
password=""
for i in $(seq 1 60); do
  password="$(docker logs "$qbt" 2>&1 | sed -n 's/.*temporary password is provided for this session: *//p' | tail -1 | tr -d '\r')"
  [ -n "$password" ] && break
  sleep 2
done
[ -n "$password" ] || { echo "Credenziale WebUI di test non generata" >&2; exit 1; }
python3 - "$dir/panel/download-credentials.json" "$password" <<'PY'
import json, sys
from pathlib import Path
p = Path(sys.argv[1])
p.write_text(json.dumps({"username":"admin","password":sys.argv[2]}))
p.chmod(0o600)
PY
unset password
docker run --rm --network "$net" -v "$dir/panel:/data/panel:ro" hs-download-backend-ci python -c '
import json, time, urllib.parse, urllib.request, http.cookiejar
creds=json.load(open("/data/panel/download-credentials.json"))
root="http://qbittorrent:8080"
opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
def post(path, data):
    return opener.open(urllib.request.Request(root + path, data=urllib.parse.urlencode(data).encode(), headers={"Origin":root,"Referer":root+"/"}), timeout=5).read()
for _ in range(20):
    try:
        result=post("/api/v2/auth/login",creds)
        assert result.strip() in (b"Ok.", b"")
        break
    except (OSError, AssertionError):
        time.sleep(2)
else: raise SystemExit("Login di test non riuscito")
post("/api/v2/torrents/createCategory", {"category":"hs-personal","savePath":"/media/downloads/hs-personal"})
print("Categoria di test creata")
'
docker run -d --name "$bridge" --network "$net" --read-only --cap-drop ALL \
  --security-opt no-new-privileges:true --memory 64m \
  -v "$PWD/src/download-bridge:/app:ro" -v "$vol:/run/download-bridge" \
  python:3.12-alpine python -I -u /app/bridge.py >/dev/null
# Backend test has no network at all: only the dedicated Unix socket can reach qBittorrent.
docker run --rm --network none \
  -v "$vol:/run/download-bridge:ro" -v "$dir/panel:/data/panel" \
  -v "$dir/media:/data/datadir/media:ro" -e CORE_RESERVE_DISK_GIB=1 \
  hs-download-backend-ci python -c '
from app.core import downloads as d
import time, hashlib
# Hash of a synthetic info dictionary; no file is downloaded.
digest=hashlib.sha1(b"homeserver-ci-synthetic-test").hexdigest()
for i in range(20):
    try:
        result=d.status()
        break
    except Exception as exc:
        # Non mascherare errori autentici con il cooldown successivo.
        if "Autenticazione" in str(exc) or i==19: raise
        time.sleep(1)
assert result["total"] == 0
print("Login via socket e categoria OK, motore", result["version"])
d.add(d.AddRequest(magnet="magnet:?xt=urn:btih:"+digest,authorized=True))
for i in range(30):
    rows=d.status()["jobs"]
    if rows: break
    time.sleep(1)
assert len(rows)==1 and rows[0]["hash"]==digest, rows
# No network outside the test bridge. Stop and remove the synthetic entry.
d.control(digest,"stop")
d.control(digest,"remove")
for i in range(20):
    if not d.status()["jobs"]: break
    time.sleep(1)
else: raise AssertionError("Torrent non rimosso")
print("Aggiunta, arresto e rimozione via socket verificati")
'
