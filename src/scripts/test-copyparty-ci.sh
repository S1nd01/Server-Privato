#!/usr/bin/env bash
# CI only: no user files or production Copyparty configuration.
set -euo pipefail
[ "${GITHUB_ACTIONS:-}" = true ] || { echo "Test riservato alla CI"; exit 1; }
cd "$(dirname "$0")/../.."
work="$(mktemp -d)"
name="hs-copyparty-test-${work##*/}"
cleanup() {
  docker rm -f "$name" >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT
mkdir -p "$work/src/scripts" "$work/data"
cp src/scripts/copyparty-setup.sh "$work/src/scripts/"
printf 'DATA_DIR=%s\n' "$work/data" > "$work/.env"
bash "$work/src/scripts/copyparty-setup.sh" --utente ciuser >/dev/null
cfg="$work/data/copyparty/cfg/copyparty.conf"
before="$(sha256sum "$cfg")"
bash "$work/src/scripts/copyparty-setup.sh" --libreria >/dev/null
[ "$before" = "$(sha256sum "$cfg")" ]
[ -d "$work/data/scambio/Videogiochi" ] && [ -d "$work/data/scambio/Installer" ]
printf 'synthetic game fixture\n' > "$work/data/scambio/Videogiochi/demo.zip"
printf 'synthetic installer fixture\n' > "$work/data/scambio/Installer/demo.msi"
printf 'synthetic uploaded fixture\n' > "$work/upload.zip"
pw="$(sed -n 's/^ *ciuser: *//p' "$cfg")"
[ -n "$pw" ]
docker run -d --name "$name" --user "$(id -u):$(id -g)" --read-only --tmpfs /tmp \
  --cap-drop ALL --security-opt no-new-privileges:true --memory 512m \
  -v "$work/data/copyparty/cfg:/cfg:ro" -v "$work/data/copyparty/hist:/hist" \
  -v "$work/data/scambio:/w" -p 127.0.0.1::3923 copyparty/ac:latest >/dev/null
base="http://$(docker port "$name" 3923/tcp | head -n1)"
ready=0
for _ in $(seq 1 60); do
  if curl -fsS --max-time 3 -u "ciuser:$pw" "$base/Videogiochi/demo.zip" -o "$work/result"; then
    if cmp -s "$work/result" "$work/data/scambio/Videogiochi/demo.zip"; then ready=1; break; fi
  fi
  sleep 1
done
[ "$ready" = 1 ] || { echo "File autorizzato non leggibile"; exit 1; }
for item in Videogiochi/demo.zip Installer/demo.msi; do
  curl -fsS --max-time 10 -u "ciuser:$pw" "$base/$item" -o "$work/result"
  cmp "$work/result" "$work/data/scambio/$item"
  # A login page or an error is acceptable, but never the private file.
  rm -f "$work/anonymous"
  curl -sS --max-time 10 "$base/$item" -o "$work/anonymous" || true
  if cmp -s "$work/anonymous" "$work/data/scambio/$item"; then
    echo "Accesso anonimo inatteso"; exit 1
  fi
done
curl -fsS --max-time 15 -u "ciuser:$pw" -T "$work/upload.zip" "$base/Installer/upload.zip" >/dev/null
curl -fsS --max-time 10 -u "ciuser:$pw" "$base/Installer/upload.zip" -o "$work/result"
cmp "$work/result" "$work/upload.zip"
echo "Copyparty reale: cartelle, configurazione invariata, download autenticato, accesso anonimo negato e upload verificati."
