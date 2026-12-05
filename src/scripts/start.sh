#!/usr/bin/env bash
# Comando unico per costruire e avviare tutto: prepara il .env e le cartelle dati/, poi lancia docker compose.
# Argomenti extra vanno a docker compose:
#   ./src/scripts/start.sh            -> up -d --build --remove-orphans
#   ./src/scripts/start.sh frontend   -> solo quel servizio
set -euo pipefail
cd "$(dirname "$0")/../.."
./src/scripts/sync-env.sh
compose=(docker compose)
# Evita che il vecchio comando generale riaccenda moduli esclusivi.
exclusive="$("${compose[@]}" config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["services"]["backend"]["environment"].get("CORE_EXCLUSIVE_ENABLED", "0"))')"
if [ "$exclusive" = 1 ]; then
  echo "Core esclusivo: usa python3 src/scripts/core-admin.py start-core --apply o gli aggiornamenti mirati." >&2
  exit 1
fi
if [ "$#" -eq 0 ]; then
  data_dir="$(sed -n 's/^DATA_DIR=//p' .env)"
  if grep -qE '^TELEGRAM_CHAT_ID=-?[0-9]+$' .env &&
     [ -n "$data_dir" ] &&
     [ -s "$data_dir/telegram/telegram_bot_token" ] &&
     [ -s "$data_dir/telegram/ntfy_token" ]; then
    compose+=(--profile telegram)
  fi
fi
echo
"${compose[@]}" up -d --build --remove-orphans "$@"
# Dati che esistono solo dopo il primo avvio (chiavi di Radarr/Sonarr per Recyclarr, chiave del hub Beszel).
# Se qualcosa non e' ancora pronto lo dice senza fermarsi: si rilancia a mano con ./src/scripts/post-avvio.sh
./src/scripts/post-avvio.sh || echo "Il collegamento di Recyclarr e Beszel non e' riuscito: rilancia ./src/scripts/post-avvio.sh tra qualche minuto." >&2

if [ "$#" -eq 0 ]; then
  ./src/scripts/riapplica-stato.sh
fi
