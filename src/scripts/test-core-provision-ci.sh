#!/usr/bin/env bash
# SOLO CI: progetto e nomi sintetici, nessun accesso ai dati reali.
set -euo pipefail
[ "${GITHUB_ACTIONS:-}" = true ] || { echo "Test riservato al runner GitHub Actions" >&2; exit 1; }
cd "$(dirname "$0")/../.."
# Non toccare eventuali container già presenti sul runner.
for name in copyparty jellyfin gluetun qbittorrent; do
  if docker container inspect "$name" >/dev/null 2>&1; then
    echo "Container già presente: $name" >&2; exit 1
  fi
done
if [ -n "$(docker ps -aq --filter label=com.docker.compose.project=homeserver)" ]; then
  echo "Progetto homeserver già presente" >&2; exit 1
fi
dir="$(mktemp -d)"
export COMPOSE_FILE="$dir/compose.yaml"
export COMPOSE_PROJECT_NAME=homeserver
export COMPOSE_PROFILES=
cleanup() { docker compose down >/dev/null 2>&1 || true; rm -rf "$dir"; }
trap cleanup EXIT
cat > "$COMPOSE_FILE" <<'YAML'
name: homeserver
services:
  copyparty:
    container_name: copyparty
    image: python:3.12-slim
    command: ["sleep", "300"]
    restart: unless-stopped
  jellyfin:
    container_name: jellyfin
    image: python:3.12-slim
    command: ["sleep", "300"]
    restart: unless-stopped
YAML
python3 src/scripts/core-admin.py prepare files
! docker container inspect copyparty >/dev/null 2>&1
python3 src/scripts/core-admin.py prepare files --apply
[ "$(docker inspect -f '{{.State.Status}}' copyparty)" = created ]
[ "$(docker inspect -f '{{.HostConfig.RestartPolicy.Name}}' copyparty)" = no ]
! docker container inspect jellyfin >/dev/null 2>&1
id="$(docker inspect -f '{{.Id}}' copyparty)"
python3 src/scripts/core-admin.py prepare files --apply
[ "$(docker inspect -f '{{.Id}}' copyparty)" = "$id" ]
docker start copyparty >/dev/null
if python3 src/scripts/core-admin.py prepare files --apply; then
  echo "Il provisioning non deve modificare un modulo attivo" >&2; exit 1
fi
if python3 src/scripts/core-admin.py boot-policy --apply; then
  echo "La policy boot deve rifiutare i moduli attivi" >&2; exit 1
fi
docker stop copyparty >/dev/null
docker compose create jellyfin
python3 src/scripts/core-admin.py boot-policy --apply
[ "$(docker inspect -f '{{.State.Status}}' jellyfin)" = created ]
[ "$(docker inspect -f '{{.HostConfig.RestartPolicy.Name}}' jellyfin)" = no ]
echo "Provisioning reale: creazione isolata, idempotenza, rifiuto dei moduli attivi e policy boot verificati."


# Migrazione VPN reale a livello Docker, motori sintetici e nessun tunnel/provider.
# Il container finto non scarica niente e non possiede NET_ADMIN.
mkdir "$dir/qbt-config"
printf 'config-preservata\n' > "$dir/qbt-config/prova"
cat >> "$COMPOSE_FILE" <<YAML
  backend:
    image: python:3.12-slim
    environment:
      CORE_EXCLUSIVE_ENABLED: "1"
      CORE_REQUIRE_DOWNLOAD_VPN: "1"
  qbittorrent:
    container_name: qbittorrent
    image: python:3.12-slim
    command: ["sleep", "300"]
    volumes: ["$dir/qbt-config:/config"]
    restart: unless-stopped
YAML
docker compose create qbittorrent
old_id="$(docker inspect -f '{{.Id}}' qbittorrent)"
sed -i '/^  qbittorrent:/,$ s/restart: unless-stopped/restart: "no"/' "$COMPOSE_FILE"
cat >> "$COMPOSE_FILE" <<'YAML'
    network_mode: "service:gluetun"
    depends_on:
      gluetun:
        condition: service_healthy
  gluetun:
    container_name: gluetun
    image: python:3.12-slim
    command: ["sleep", "300"]
    environment:
      FIREWALL: "on"
      VPN_TYPE: wireguard
      FIREWALL_OUTBOUND_SUBNETS: 10.89.14.0/27
    healthcheck:
      test: ["CMD", "true"]
      interval: 1s
      timeout: 1s
      retries: 5
    restart: "no"
YAML
python3 src/scripts/core-admin.py prepare-vpn
[ "$(docker inspect -f '{{.Id}}' qbittorrent)" = "$old_id" ]
python3 src/scripts/core-admin.py prepare-vpn --apply
[ "$(docker inspect -f '{{.Id}}' qbittorrent)" != "$old_id" ]
for name in qbittorrent gluetun; do
  [ "$(docker inspect -f '{{.State.Status}}' "$name")" = created ]
  [ "$(docker inspect -f '{{.HostConfig.RestartPolicy.Name}}' "$name")" = no ]
done
[ "$(docker inspect -f '{{.HostConfig.NetworkMode}}' qbittorrent)" = "container:$(docker inspect -f '{{.Id}}' gluetun)" ]
[ "$(cat "$dir/qbt-config/prova")" = config-preservata ]
# Valuta gli stessi oggetti SDK usati in produzione, senza segreti né chiamate Internet.
PYTHONPATH="$PWD/src/backend" CORE_REQUIRE_DOWNLOAD_VPN=1 python3 - <<'PY'
import docker
from app.core import vpn
client = docker.from_env()
containers = {n: client.containers.get(n) for n in ("gluetun", "qbittorrent")}
state = vpn.evaluate(containers)
assert state["attached"] and state["preflight_ok"]
assert state["state"] == "stopped" and not state["start_allowed"]
print("Migrazione VPN sintetica: rete condivisa, nessun avvio, configurazione persistente.")
PY
