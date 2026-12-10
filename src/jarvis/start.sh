#!/usr/bin/env bash
# Il frontend compilato e il bridge devono rimanere attivi insieme.
set -euo pipefail
cd /opt/jarvis
node bridge/server.mjs &
bridge=$!
node node_modules/vite/bin/vite.js preview --host 0.0.0.0 --port 4173 --strictPort &
face=$!
cleanup() {
  kill "$bridge" "$face" 2>/dev/null || true
  wait "$bridge" "$face" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
# Se uno dei processi termina, arresta anche l'altro.
wait -n "$bridge" "$face"
exit 1
