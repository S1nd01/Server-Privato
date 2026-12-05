#!/usr/bin/env bash
# Ripristina lo snapshot scelto in una nuova cartella sotto DATA_DIR/restore.
set -euo pipefail
cd "$(dirname "$0")/../.."

die() { printf 'ERRORE: %s\n' "$*" >&2; exit 1; }
snapshot="${1:-latest}"
[[ "$snapshot" == latest || "$snapshot" =~ ^[0-9a-f]{8,64}$ ]] || die "Indica latest o un ID snapshot."
[ "$#" -le 1 ] || die "Uso: $0 [latest|ID]"
[ -f .env ] || die "Manca .env."
get() { { grep -E "^$1=" .env || true; } | head -n1 | cut -d= -f2-; }
data_dir="$(get DATA_DIR)"
repo="$(get RESTIC_REPO_DIR)"
disk="$(get BACKUP_DISK_DIR)"
[ -n "$data_dir" ] && [ -n "$repo" ] || die "Configura Restic prima di verificare il ripristino."
[ -z "$disk" ] || { mountpoint -q "$disk" && [ -f "$disk/.homeserver-backup" ] && [ ! -L "$disk/.homeserver-backup" ]; } || die "Il disco di backup non è collegato."

umask 077
mkdir -p "$data_dir/panel" "$data_dir/restore"
exec 9< "$data_dir/panel"
flock -n 9 || die "C'è già un'operazione sull'archivio Restic."
rows="$(docker ps -a --format '{{json .}}')" || die "Inventario Docker non disponibile."
if ! printf '%s\n' "$rows" | python3 -c '
import json,sys
for line in sys.stdin:
    if not line.strip(): continue
    r=json.loads(line)
    labels=set(x.split("=",1)[0] for x in r.get("Labels","").split(","))
    if (r.get("Names") == "restic_job" or {"hs.restic","hs.gate"} & labels) and r.get("State") not in {"created","exited"}:
        sys.exit(1)
'; then die "Job Restic non inattivo: termina il lavoro prima di continuare."; fi


restic() { docker compose --profile tools run --rm -T restic -r /repo "$@"; }
snapshot="$(restic snapshots --json "$snapshot" | python3 -c '
import json, re, sys
items = json.load(sys.stdin)
if len(items) != 1 or not re.fullmatch(r"[0-9a-f]{64}", items[0]["id"]):
    sys.exit("Serve uno snapshot identificabile in modo univoco.")
print(items[0]["id"])
')"
reserve="$(get CORE_RESERVE_DISK_GIB)"; reserve="${reserve:-20}"
[[ "$reserve" =~ ^[0-9]+$ ]] && [ "$reserve" -ge 1 ] && [ "$reserve" -le 1024 ] || die "Riserva disco non valida."
bytes="$(restic stats --mode restore-size --json "$snapshot" | python3 -c 'import json,sys; v=json.load(sys.stdin)["total_size"]; assert isinstance(v,int) and v>=0; print(v)')"
available="$(df -B1 --output=avail "$data_dir/restore" | tail -n1 | tr -d ' ')"
[ "$available" -ge "$((bytes + reserve * 1024 * 1024 * 1024))" ] || die "Spazio insufficiente per ripristino e riserva del Core."
target="$(mktemp -d "$data_dir/restore/verifica.XXXXXX")"
restic restore "$snapshot" --verify --target "/restore/${target##*/}" || die "Ripristino non riuscito; la cartella di prova resta isolata in $target."
python3 - "$data_dir/panel" "$repo" "$snapshot" <<'PYTHON'
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

panel, repo, snapshot = sys.argv[1:]
with tempfile.NamedTemporaryFile(mode="w", dir=panel, delete=False) as state:
    json.dump({"at": datetime.now(timezone.utc).isoformat(), "snapshot": snapshot, "repo": repo}, state)
os.replace(state.name, Path(panel) / "restore-verified.json")
PYTHON
printf 'Ripristino Restic verificato in %s\n' "$target"
