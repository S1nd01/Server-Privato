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
[ -d "$data_dir" ] || die "DATA_DIR non disponibile: non creo cartelle sul disco di sistema."
[ -d "$repo" ] || die "Archivio non disponibile."
if [ -n "$disk" ]; then
    mountpoint -q -- "$disk" && [ -f "$disk/.homeserver-backup" ] || die "Il disco di backup non è collegato."
fi

umask 077
mkdir -p "$data_dir/panel" "$data_dir/restore"
exec 9< "$data_dir/panel"
flock -n 9 || die "C'è già un'operazione sull'archivio Restic."
running="$(docker ps -q --filter label=hs.restic --filter status=running)" || die "Non riesco a controllare i job Docker."
[ -z "$running" ] || die "C'è già un job Restic in corso."

restic() { docker compose --profile tools run --rm -T restic -r /repo "$@"; }
snapshot="$(restic snapshots --json "$snapshot" | python3 -c '
import json, re, sys
items = json.load(sys.stdin)
if len(items) != 1 or not re.fullmatch(r"[0-9a-f]{64}", items[0]["id"]):
    sys.exit("Serve uno snapshot identificabile in modo univoco.")
print(items[0]["id"])
')"
target="$(mktemp -d "$data_dir/restore/verifica.XXXXXX")"
started="$(date +%s)"
restic restore "$snapshot" --verify --target "/restore/${target##*/}"
elapsed="$(( $(date +%s) - started ))"
python3 - "$data_dir/panel" "$repo" "$snapshot" "$elapsed" "${target##*/}" <<'PYTHON'
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

panel, repo, snapshot, elapsed, target = sys.argv[1:]
with tempfile.NamedTemporaryFile(mode="w", dir=panel, delete=False) as state:
    json.dump({"at": datetime.now(timezone.utc).isoformat(), "snapshot": snapshot, "repo": repo,
               "duration_seconds": int(elapsed), "target": target, "scope": "files"}, state)
os.replace(state.name, Path(panel) / "restore-verified.json")
PYTHON
printf 'Ripristino Restic verificato in %s\n' "$target"
