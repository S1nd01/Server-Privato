#!/usr/bin/env bash
# SOLO CI: progetto e nomi sintetici, nessun accesso ai dati reali.
set -euo pipefail
[ "${GITHUB_ACTIONS:-}" = true ] || { echo "Test riservato al runner GitHub Actions" >&2; exit 1; }
cd "$(dirname "$0")/../.."
# Non toccare eventuali container già presenti sul runner.
for name in copyparty jellyfin; do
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
