#!/usr/bin/env python3
"""Verifica offline degli artefatti già ripristinati, senza aprire dati live."""
import argparse
import gzip
import json
import re
import shutil
import sqlite3
import tempfile
from pathlib import Path


def sqlite_check(path):
    # Copia locale di DB e WAL: SQLite può ricreare SHM, mai sulla sorgente.
    with tempfile.TemporaryDirectory() as temp:
        dest = Path(temp) / "database.sqlite"
        shutil.copyfile(path, dest)
        wal = Path(str(path) + "-wal")
        if wal.is_file() and not wal.is_symlink():
            shutil.copyfile(wal, str(dest) + "-wal")
        with sqlite3.connect(dest) as db:
            rows = db.execute("PRAGMA integrity_check").fetchall()
            if rows != [("ok",)]:
                raise ValueError("integrity_check non riuscito")


def gzip_check(path):
    size = 0
    with gzip.open(path, "rb") as stream:
        while chunk := stream.read(1024 * 1024):
            size += len(chunk)
    if not size:
        raise ValueError("dump vuoto")


def regular_files(directory, pattern):
    return sorted(p for p in directory.glob(pattern)
                  if p.is_file() and not p.is_symlink())


def audit(root, required):
    results = []
    def check(name, candidates, validate):
        if not candidates:
            results.append({"component": name, "status": "missing"})
            return
        for path in candidates:
            try:
                # Non seguire link o directory ripristinate che puntano fuori dal target.
                if not path.resolve().is_relative_to(root):
                    raise ValueError("percorso esterno")
                validate(path)
                results.append({"component": name, "artifact": path.name, "status": "ok"})
            except (OSError, sqlite3.Error, ValueError, EOFError) as exc:
                results.append({"component": name, "artifact": path.name,
                                "status": "failed", "error": type(exc).__name__})
    # Restic del pannello monta DATA_DIR in /source: scegliere esplicitamente
    # la sottocartella che contiene panel, vaultwarden e immich/upload.
    check("panel", regular_files(root / "panel", "accounts.sqlite3"), sqlite_check)
    # Il dump coerente di Vaultwarden ha precedenza sui database live.
    vw = [p for p in regular_files(root / "vaultwarden", "db*.sqlite3") if p.name != "db.sqlite3"]
    check("vaultwarden", sorted(vw, key=lambda p: p.stat().st_mtime)[-1:] or regular_files(root / "vaultwarden", "db.sqlite3"), sqlite_check)
    dumps = regular_files(root / "immich/upload/backups", "*.sql.gz")
    check("immich", sorted(dumps, key=lambda p: p.stat().st_mtime)[-1:], gzip_check)
    failed = any(r["status"] == "failed" or
                 (r["component"] in required and r["status"] == "missing") for r in results)
    return {"scope": "offline-artifacts", "passed": not failed, "checks": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("restore_root", type=Path)
    parser.add_argument("--require", nargs="+", choices=["panel", "vaultwarden", "immich"],
                        default=["panel", "vaultwarden", "immich"])
    args = parser.parse_args()
    root = args.restore_root.resolve(strict=True)
    # Solo una cartella generata da verifica-ripristino.sh: nessun database live.
    if not root.is_dir() or not any(p.parent.name == "restore" and
                                  re.fullmatch(r"verifica\.[A-Za-z0-9]+", p.name)
                                  for p in (root, *root.parents)):
        parser.error("Indica la sottocartella dati di restore/verifica.*")
    result = audit(root, set(args.require))
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
