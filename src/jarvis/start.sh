#!/usr/bin/env bash
# Il frontend compilato e il bridge devono rimanere attivi insieme.
set -euo pipefail
cd /opt/jarvis
node bridge/server.mjs &
bridge=$!
# Il dist e' gia' compilato: non caricare/bundlare vite.config.ts a runtime.
# Il filesystem applicativo resta read-only; eventuale cache in tmpfs.
node --input-type=module -e '
  import { preview } from "vite";
  const server = await preview({
    configFile: false,
    cacheDir: "/tmp/jarvis-vite-cache",
    preview: { host: "0.0.0.0", port: 4173, strictPort: true }
  });
  server.printUrls();
' &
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
