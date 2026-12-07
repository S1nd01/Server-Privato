#!/usr/bin/env bash
# Audit locale non distruttivo. Non stampa env, segreti, log o docker inspect completo.
set -euo pipefail
cd "$(dirname "$0")/../.."
umask 077
scan=0
case "${1:-}" in
  "") ;;
  --images) scan=1 ;;
  *) echo "Uso: $0 [--images]" >&2; exit 2 ;;
esac
section() { printf '\n=== %s ===\n' "$*"; }
section "Sistema e versione Docker"
cat /etc/os-release
uname -r
docker version --format '{{.Server.Version}}'
docker compose version
docker info --format '{{json .SecurityOptions}}'
section "Permessi .env (non il contenuto)"
stat -c '%a %U %G %n' .env
if [[ "$(stat -c %a .env)" != 600 ]]; then echo "ATTENZIONE: .env dovrebbe avere permessi 600"; fi
section "Container in esecuzione e porte pubblicate"
docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Ports}}'
section "Privilegi e montaggio socket diretto"
while IFS= read -r id; do
  [[ -n "$id" ]] || continue
  docker inspect --format '{{.Name}} privileged={{.HostConfig.Privileged}} user={{.Config.User}} network={{.HostConfig.NetworkMode}} security={{json .HostConfig.SecurityOpt}} caps={{json .HostConfig.CapAdd}} {{range .Mounts}}{{if eq .Source "/var/run/docker.sock"}}DOCKER_SOCKET_DIRETTO{{end}}{{end}}' "$id"
done < <(docker ps -q)
section "Porte di ascolto"
ss -tuln
section "Firewall (richiede privilegi per un risultato completo)"
if command -v ufw >/dev/null; then ufw status verbose || echo "Ripetere ufw status con sudo"; fi
if command -v nft >/dev/null && [[ "$(id -u)" == 0 ]]; then
  nft list ruleset || true
fi
if command -v iptables >/dev/null && [[ "$(id -u)" == 0 ]]; then
  iptables -S DOCKER-USER 2>/dev/null || true
  iptables -S FORWARD 2>/dev/null || true
fi
section "Accesso gruppo docker"
getent group docker || true
section "Tailscale Serve e Funnel"
if docker ps --format '{{.Names}}' | grep -qx tailscale; then
  docker exec tailscale tailscale serve status || true
  docker exec tailscale tailscale funnel status || true
fi
if (( scan )); then
  section "Scansione CVE delle immagini locali effettivamente in uso"
  command -v trivy >/dev/null || { echo "Installare Trivy da una release ufficiale verificata, poi riprovare." >&2; exit 2; }
  rc=0
  while IFS= read -r image; do
    [[ -n "$image" ]] || continue
    trivy image --image-src docker --scanners vuln --severity HIGH,CRITICAL --exit-code 1 "$image" || rc=1
  done < <(docker ps -q | xargs -r docker inspect --format '{{.Image}}' | sort -u)
  exit "$rc"
fi
