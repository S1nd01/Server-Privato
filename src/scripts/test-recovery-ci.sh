#!/usr/bin/env bash
# Solo per runner CI: progetto temporaneo con dati sintetici e repository isolato.
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
dir="$(mktemp -d)"
trap 'rm -rf -- "$dir"' EXIT
mkdir -p "$dir/src/scripts" "$dir/data/panel" "$dir/data/vaultwarden" "$dir/data/immich/upload/backups" "$dir/repo"
cp "$root/src/scripts/verifica-ripristino.sh" "$dir/src/scripts/"
cd "$dir"
printf 'test-only\n' > pass
printf 'DATA_DIR=%s/data\nRESTIC_REPO_DIR=%s/repo\nBACKUP_DISK_DIR=\n' "$dir" "$dir" > .env
cat > compose.yaml <<YAML
name: hs-recovery-ci
services:
  restic:
    image: restic/restic@sha256:c907f4b76cf63e41517573a37b0319ff78b83db524aac3401a1cf54521d8f2a4
    profiles: [tools]
    user: "$(id -u):$(id -g)"
    network_mode: none
    environment:
      RESTIC_PASSWORD_FILE: /pass
      RESTIC_CACHE_DIR: /tmp/cache
    volumes:
      - "$dir/pass:/pass:ro"
      - "$dir/repo:/repo"
      - "$dir/data:/source:ro"
      - "$dir/data/restore:/restore"
YAML
mkdir -p "$dir/data/restore"
python3 - <<'PY'
import gzip, sqlite3
for path in ("data/panel/accounts.sqlite3", "data/vaultwarden/db.sqlite3"):
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE example (name TEXT)")
        db.execute("INSERT INTO example VALUES ('recovered')")
with gzip.open("data/immich/upload/backups/test.sql.gz", "wb") as stream:
    stream.write(b"CREATE TABLE example (id INTEGER);")
PY
restic() { docker compose --profile tools run --rm -T restic -r /repo "$@"; }
restic init
restic backup /source/panel /source/vaultwarden /source/immich
bash src/scripts/verifica-ripristino.sh latest
target="$(python3 -c 'import json; print(json.load(open("data/panel/restore-verified.json"))["target"])')"
python3 "$root/src/scripts/audit-ripristino.py" "data/restore/$target/source"
python3 - <<'PY'
import json
from pathlib import Path
state = json.loads(Path("data/panel/restore-verified.json").read_text())
assert state["scope"] == "files" and state["duration_seconds"] >= 0
assert len(state["snapshot"]) == 64
PY
# Marker residuo in una normale directory non deve far passare il controllo.
mkdir "$dir/not-mounted"
touch "$dir/not-mounted/.homeserver-backup"
sed -i "s|^BACKUP_DISK_DIR=.*|BACKUP_DISK_DIR=$dir/not-mounted|" .env
if bash src/scripts/verifica-ripristino.sh latest; then
  echo "ERRORE: disco non montato accettato" >&2
  exit 1
fi
echo "OK: restore verificato, artefatti leggibili e disco non montato rifiutato"
