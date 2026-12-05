#!/usr/bin/env bash
# CI-only smoke test: no actual download links, production files or tailnet.
set -euo pipefail
[ "${GITHUB_ACTIONS:-}" = true ] || { echo "Test riservato alla CI"; exit 1; }
cd "$(dirname "$0")/../.."
work="$(mktemp -d)"
name="hs-jd-test-${work##*/}"
cleanup() {
  docker rm -f "$name" >/dev/null 2>&1 || true
  sudo rm -rf -- "$work"
}
trap cleanup EXIT
mkdir -m 700 "$work/config" "$work/output"
# Ephemeral test password, never printed, no production secrets.
openssl rand -base64 24 | htpasswd -i -B -c "$work/config/webauth-htpasswd" ciuser >/dev/null
chmod 600 "$work/config/webauth-htpasswd"
image="$(sed -n 's/^JDOWNLOADER_IMAGE=//p' .env.example)"
[ -n "$image" ]
docker run -d --name "$name" --read-only --memory 1024m --cpus 1.0 \
  --security-opt no-new-privileges:true --cap-drop NET_RAW \
  --tmpfs /tmp:rw,nosuid,nodev,size=128m --tmpfs /run:rw,nosuid,nodev,size=32m \
  -e USER_ID="$(id -u)" -e GROUP_ID="$(id -g)" -e UMASK=0077 \
  -e JDOWNLOADER_MAX_MEM=384M -e APP_NICENESS=10 -e DISPLAY_WIDTH=1280 -e DISPLAY_HEIGHT=720 \
  -e WEB_AUTHENTICATION=1 -e WEB_AUTHENTICATION_TOKEN_VALIDITY_TIME=4 -e SECURE_CONNECTION=1 \
  -e VNC_LOCALHOST_ONLY=1 -e WEB_TERMINAL=0 -e WEB_FILE_MANAGER=0 \
  -e WEB_HOST_CLIPBOARD_SYNC=0 -e WEB_AUDIO=0 -e WEB_NOTIFICATION=0 \
  --mount "type=bind,source=$work/config,target=/config" \
  --mount "type=bind,source=$work/output,target=/output" \
  -p 127.0.0.1::5800 "$image" >/dev/null
base="https://$(docker port "$name" 5800/tcp | head -n1)"
ready=0
for _ in $(seq 1 120); do
  if [ "$(docker inspect -f '{{.State.Running}}' "$name")" != true ]; then break; fi
  if curl -ksS -L --max-time 4 "$base/" -o "$work/login" &&
      docker top "$name" -eo comm | grep -qx java &&
      grep -Eqi 'login|sign.?in|password|authenticat' "$work/login"; then
    ready=1
    break
  fi
  sleep 2
done
if [ "$ready" != 1 ]; then
  docker logs --tail 80 "$name" >&2
  echo "GUI autenticata o processo Java non confermati" >&2
  exit 1
fi
docker exec "$name" webauth-user list | grep -q ciuser
test -s "$work/config/webauth-htpasswd"
echo "JDownloader reale: processo Java, endpoint TLS e database autenticazione verificati; nessun download di prova."
