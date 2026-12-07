#!/usr/bin/env python3
"""Migrazione conservativa, offline, da homeserver-data/ a data/ (Linux)."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import json

ROOT = Path(__file__).resolve().parents[2]
# Solo queste directory contengono file utente unibili; tutto il resto è
# uno stato applicativo o sconosciuto, e non va fuso fra due installazioni.
MERGEABLE = {"media", "photos", "scambio", "sync"}


class MigrationError(Exception):
    pass


def fail(message):
    raise MigrationError(message)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def inventory(root):
    """Non seguire link, non leggere dispositivi, FIFO o socket."""
    out = {}
    if not root.is_dir():
        return out
    def visit(directory):
        for path in sorted(directory.iterdir()):
            rel = path.relative_to(root)
            s = path.lstat()
            if stat.S_ISDIR(s.st_mode):
                out[rel] = ("dir",)
                visit(path)
            elif stat.S_ISREG(s.st_mode):
                out[rel] = ("file", s.st_size, stat.S_IMODE(s.st_mode), s.st_uid, s.st_gid)
            elif stat.S_ISLNK(s.st_mode):
                out[rel] = ("link", os.readlink(path), s.st_uid, s.st_gid)
            else:
                fail(f"File speciale da gestire manualmente: {path!s}")
    visit(root)
    return out


def same_file(src, dst, rel, a, b):
    if a != b:
        return False
    return a[0] != "file" or digest(src / rel) == digest(dst / rel)


def plan(src, dst):
    left, right = inventory(src), inventory(dst)
    conflicts = []
    overlap = left.keys() & right.keys()
    for rel in sorted(overlap):
        if not same_file(src, dst, rel, left[rel], right[rel]):
            conflicts.append(f"{rel}: tipo, contenuto o proprieta' differente")
    # Due stati applicativi popolati possono essere incoerenti anche se non
    # condividono nessun nome (ad es. SQLite WAL, Postgres, identita' Tailscale).
    def by_group(items):
        groups = {}
        for rel, item in items.items():
            if item[0] != "dir":
                groups.setdefault(rel.parts[0], set()).add(rel)
        return groups
    a, b = by_group(left), by_group(right)
    for name in sorted(a.keys() & b.keys() - MERGEABLE):
        if a[name] != b[name]:
            conflicts.append(f"{name}/: entrambi gli stati sono popolati e non identici")
    missing = sorted(left.keys() - right.keys(), key=lambda p: (len(p.parts), str(p)))
    return missing, conflicts


def within(path, root):
    return path == root or root in path.parents


def check_roots(src, dst):
    for p in (src, dst):
        if p.is_symlink() or p.resolve() != p or not p.is_dir():
            fail(f"Directory reale richiesta, senza link: {p}")
    if src == dst or within(src, dst) or within(dst, src):
        fail("Origine e destinazione si sovrappongono")
    if os.path.samefile(src, dst):
        fail("Origine e destinazione sono la stessa directory")
    # Rifiuta mount separati sotto le due directory (inclusi bind mount).
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        raw = line.split()[4]
        mount = Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), raw))
        if any(mount != p and within(mount, p) for p in (src, dst)):
            fail(f"Mount annidato: {mount}. Gestirlo separatamente.")


def check_env(root, src, dst):
    env = root / ".env"
    if not env.is_file():
        fail(".env mancante: non posso identificare la directory attiva")
    data = []
    for line in env.read_text().splitlines():
        if line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep:
            continue
        value = value.strip().strip("\"'")
        if key.strip() == "DATA_DIR":
            data.append(value)
        # Non stampare mai i valori o eventuali segreti del .env.
        if src.name in value and key.strip() != "DATA_DIR":
            fail(f"Percorso legacy in {key.strip()}: risolverlo manualmente prima della migrazione")
    if data != [str(dst)]:
        fail("DATA_DIR deve indicare esattamente data/ (percorso assoluto); verificare .env manualmente")


def check_docker_stopped(src, dst):
    # Non usare un daemon remoto scelto da DOCKER_HOST/context.
    docker = ["docker", "--host", "unix:///var/run/docker.sock"]
    ids = subprocess.check_output(docker + ["ps", "-q"], text=True).split()
    if not ids:
        return
    rows = json.loads(subprocess.check_output(docker + ["inspect"] + ids, text=True))
    for row in rows:
        for mount in row.get("Mounts", []):
            value = mount.get("Source")
            if not value:
                continue
            p = Path(value).resolve()
            if any(within(p, root) or within(root, p) for root in (src, dst)):
                fail(f"Container in esecuzione con dati interessati: {row.get('Name', '?')}")


def copy_missing(src, dst, missing):
    if not missing:
        return
    # --files-from con -a non implica ricorsione: elenchiamo ogni elemento.
    # Le directory implicite preesistenti non vengono aggiornate.
    names = b"".join(os.fsencode(str(p)) + b"\0" for p in missing)
    subprocess.run(
        ["rsync", "-aHAX", "--numeric-ids", "--from0", "--files-from=-",
         "--no-implied-dirs", "--ignore-existing", "--", str(src) + "/", str(dst) + "/"],
        input=names, check=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="copia solo i dati mancanti; default: simulazione")
    parser.add_argument("--source", type=Path, default=ROOT / "homeserver-data", help="percorso della directory legacy")
    parser.add_argument("--destination", type=Path, default=ROOT / "data", help="directory data/ attiva nel .env")
    args = parser.parse_args()
    src, dst = args.source.absolute(), args.destination.absolute()
    try:
        if os.geteuid() != 0:
            fail("Eseguire con sudo per leggere e conservare proprieta', ACL e attributi dei dati")
        if src.name != "homeserver-data" or dst.name != "data":
            fail("I nomi delle directory devono essere homeserver-data e data")
        check_roots(src, dst)
        check_env(ROOT, src, dst)
        check_docker_stopped(src, dst)
        missing, conflicts = plan(src, dst)
        if conflicts:
            for conflict in conflicts[:100]:
                print("CONFLITTO:", conflict, file=sys.stderr)
            if len(conflicts) > 100:
                print(f"Altri conflitti: {len(conflicts) - 100}", file=sys.stderr)
            fail(f"{len(conflicts)} conflitti: nessuna copia effettuata")
        print(f"Elementi mancanti in data/: {len(missing)}")
        for path in missing[:30]:
            print("  +", path)
        if len(missing) > 30:
            print(f"  ... altri {len(missing) - 30}")
        if not args.apply:
            print("Simulazione: nessun dato modificato. Usare --apply dopo un backup.")
            return 0
        check_docker_stopped(src, dst)
        copy_missing(src, dst, missing)
        remaining, conflicts = plan(src, dst)
        if remaining or conflicts:
            fail("Verifica post-copia fallita: non avviare i servizi prima di controllare. Origine conservata.")
        print("Verifica contenuti e metadati base riuscita. homeserver-data/ conservata integralmente.")
        print("Non cancellarla finche' tutti i servizi e i backup non sono stati verificati.")
        return 0
    except (MigrationError, OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"ERRORE: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
