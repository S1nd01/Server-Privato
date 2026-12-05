#!/usr/bin/env bash
# Real Navidrome on synthetic audio, internal Docker network only.
set -euo pipefail
[ "${GITHUB_ACTIONS:-}" = true ] || { echo "Test riservato alla CI" >&2; exit 1; }
cd "$(dirname "$0")/../.."
umask 077
dir="$(mktemp -d)"
suffix="$(basename "$dir" | tr -cd 'a-zA-Z0-9')"
net="hs-music-test-$suffix"
vol="hs-music-socket-$suffix"
nd="hs-navidrome-test-$suffix"
bridge="hs-music-bridge-test-$suffix"
cleanup() {
  docker rm -f "$bridge" "$nd" >/dev/null 2>&1 || true
  docker network rm "$net" >/dev/null 2>&1 || true
  docker volume rm "$vol" >/dev/null 2>&1 || true
  rm -rf "$dir"
}
trap cleanup EXIT
mkdir -p "$dir/panel" "$dir/data" "$dir/music"
# Synthetic tone, no copyrighted material.
# Reuse FFmpeg from the pinned music service image instead of assuming host tools.
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$dir/music:/out" --entrypoint ffmpeg navidrome/navidrome:0.65.0 \
  -nostdin -loglevel error -f lavfi -i sine=frequency=440:duration=2 \
  -metadata title="Core Tone" -metadata album="Core Test Album" \
  -metadata artist="HomeServer CI" -c:a flac /out/tone.flac
export ND_DEVAUTOCREATEADMINPASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
python3 - "$dir/panel/music-credentials.json" <<'PY'
import os, json, sys
from pathlib import Path
p=Path(sys.argv[1])
p.write_text(json.dumps({"username":"admin","password":os.environ["ND_DEVAUTOCREATEADMINPASSWORD"]}))
p.chmod(0o600)
PY
docker network create --internal "$net" >/dev/null
docker volume create "$vol" >/dev/null
docker run -d --name "$nd" --network "$net" --network-alias navidrome \
  --user "$(id -u):$(id -g)" --read-only --cap-drop ALL --memory 512m --cpus 1.5 \
  --security-opt no-new-privileges:true --tmpfs /tmp:rw,noexec,nosuid,nodev,size=64m \
  -e ND_DEVAUTOCREATEADMINPASSWORD -e ND_DATAFOLDER=/data -e ND_MUSICFOLDER=/music \
  -e ND_ENFORCENONROOTUSER=true -e ND_ENABLEEXTERNALSERVICES=false \
  -e ND_ENABLESHARING=false -e ND_PLUGINS_ENABLED=false -e ND_SCANNER_FOLLOWSYMLINKS=false \
  -v "$dir/data:/data" -v "$dir/music:/music:ro" navidrome/navidrome:0.65.0 >/dev/null
unset ND_DEVAUTOCREATEADMINPASSWORD
docker run -d --name "$bridge" --network "$net" --read-only --cap-drop ALL \
  --security-opt no-new-privileges:true --memory 64m \
  -v "$PWD/src/music-bridge:/app:ro" -v "$vol:/run/music-bridge" \
  python:3.12-alpine python -I -u /app/bridge.py >/dev/null
docker run --rm --network none \
  -v "$vol:/run/music-bridge:ro" -v "$dir/panel:/data/panel:ro" \
  hs-music-backend-ci python -c '
from app.core import music
import time
data, _ = music.credentials()
for i in range(40):
    try:
        version = music.call("ping",data)
        result = music.recent(data)
        if any(a.get("name") == "Core Test Album" and a.get("songCount") == 1 for a in result["albums"]):
            break
    except Exception:
        if i==39: raise
    time.sleep(2)
else: raise AssertionError("Album sintetico non indicizzato")
assert version["status"]=="ok"
print("Navidrome",result["version"],": ping e album sintetico via socket verificati")
'
# Verify state survives stopping and restarting the same module.
docker stop "$bridge" "$nd" >/dev/null
docker start "$nd" "$bridge" >/dev/null
docker run --rm --network none -v "$vol:/run/music-bridge:ro" -v "$dir/panel:/data/panel:ro" \
  hs-music-backend-ci python -c '
from app.core import music
import time
data,_=music.credentials()
for i in range(30):
    try:
        result=music.recent(data)
        if any(a.get("name") == "Core Test Album" for a in result["albums"]): break
    except Exception:
        if i==29: raise
    time.sleep(2)
else: raise AssertionError("Album non persistito")
print("Persistenza dopo arresto e riavvio verificata")
'
