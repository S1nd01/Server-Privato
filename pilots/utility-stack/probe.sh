#!/usr/bin/env bash
set -euo pipefail
service=${1:?Specify service}
envfile=${2:?Specify isolated pilot.env}
case "$service" in
 it-tools|excalidraw) route=:80/ ;;
 vikunja) route=:3456/api/v2/health ;;
 changedetection) route=:5000/ ;;
 n8n) route=:5678/healthz/readiness ;;
 *) echo 'Unknown service' >&2; exit 2;;
esac
cd "$(dirname "$0")"
compose=(docker compose --env-file "$envfile" -f compose.yaml)
"${compose[@]}" up -d --no-deps --pull never "$service"
cid=$("${compose[@]}" ps -q "$service")
trap '"${compose[@]}" stop "$service" >/dev/null' EXIT
# A distinct internal bridge per service, no published port, no production networks.
addr=$(docker inspect "$cid" --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}')
[[ "$addr" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]
for i in $(seq 1 60); do
 if response=$(curl --noproxy '*' -fsS --max-time 3 "http://${addr}${route}" 2>/dev/null); then
  case "$service" in
   it-tools) grep -qi 'IT Tools' <<< "$response" || continue;;
   excalidraw) grep -qi 'excalidraw' <<< "$response" || continue;;
   vikunja|n8n) python3 -c 'import json,sys; print(json.load(sys.stdin))' <<< "$response";;
   changedetection) grep -qi 'changedetection' <<< "$response" || continue;;
  esac
  printf '%s: HTTP OK\n' "$service"
  docker stats --no-stream --format '{{.Name}} {{.MemUsage}} {{.CPUPerc}}' "$cid"
  exit 0
 fi
 sleep 2
done
printf '%s failed readiness; see isolated logs\n' "$service" >&2
exit 1
