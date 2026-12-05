#!/usr/bin/env python3
"""Explicit verified copy of one completed personal download; never delete source."""
import argparse
import hashlib
import importlib.util
import json
import subprocess
import os
import pwd
from pathlib import Path
import stat
import sys
import uuid

SPEC = importlib.util.spec_from_file_location("core_admin", Path(__file__).with_name("core-admin.py"))
admin = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(admin)
PACKAGE_EXTENSIONS = {".exe", ".msi", ".msix", ".msixbundle", ".zip", ".7z", ".rar",
                      ".iso", ".img", ".bin", ".cue", ".deb", ".rpm", ".appimage",
                      ".dmg", ".pkg", ".tar", ".gz", ".xz", ".bz2"}
TARGETS = {"games": ("scambio/Videogiochi", PACKAGE_EXTENSIONS),
           "installers": ("scambio/Installer", PACKAGE_EXTENSIONS),
           "films": ("media/Film", {".mkv", ".mp4", ".avi", ".mov", ".webm", ".m4v"}),
           "series": ("media/Serie TV", {".mkv", ".mp4", ".avi", ".mov", ".webm", ".m4v"}),
           "music": ("music", {".flac", ".mp3", ".m4a", ".ogg", ".opus", ".wav", ".aac", ".alac"})}
SOURCE = "media/downloads/hs-personal"
SOURCES = {"torrent": SOURCE, "http": "media/downloads/jdownloader"}
CHUNK = 1024 * 1024


def open_dir(root, parts):
    fd = os.dup(root)
    try:
        for part in parts:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def copy_file(data_dir, destination, relative, reserve, apply=False, source="torrent"):
    if source not in SOURCES:
        raise ValueError("Origine non valida.")
    if destination not in TARGETS:
        raise ValueError("Destinazione non valida.")
    parts = relative.split("/")
    if not parts or any(p in {"", ".", ".."} or "\x00" in p for p in parts):
        raise ValueError("Percorso relativo non valido.")
    target, extensions = TARGETS[destination]
    name = parts[-1]
    if name.startswith(".") or Path(name).suffix.lower() not in extensions:
        raise ValueError("Estensione non ammessa per la libreria.")
    root = os.open(data_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    src = dst = inp = out = None
    temporary = None
    try:
        src = open_dir(root, SOURCES[source].split("/") + parts[:-1])
        dst = open_dir(root, target.split("/"))
        inp = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=src)
        before = os.fstat(inp)
        if not stat.S_ISREG(before.st_mode) or before.st_size <= 0:
            raise ValueError("La sorgente deve essere un file regolare non vuoto.")
        try:
            os.stat(name, dir_fd=dst, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError("Destinazione già esistente; nessuna sovrascrittura.")
        space = os.fstatvfs(dst)
        if space.f_bavail * space.f_frsize < before.st_size + reserve:
            raise RuntimeError("Spazio insufficiente per copia e riserva.")
        if not apply:
            return {"bytes": before.st_size, "destination": target + "/" + name}
        temporary = ".hs-import-" + uuid.uuid4().hex
        out = os.open(temporary, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o640, dir_fd=dst)
        digest = hashlib.sha256()
        count = 0
        while chunk := os.read(inp, CHUNK):
            digest.update(chunk)
            count += len(chunk)
            if count > before.st_size:
                raise RuntimeError("File sorgente modificato durante la copia.")
            view = memoryview(chunk)
            while view:
                written = os.write(out, view)
                if written <= 0:
                    raise OSError("Scrittura incompleta.")
                view = view[written:]
        after = os.fstat(inp)
        if count != before.st_size or (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise RuntimeError("File sorgente modificato durante la copia.")
        os.fsync(out)
        os.lseek(out, 0, os.SEEK_SET)
        check = hashlib.sha256()
        while chunk := os.read(out, CHUNK):
            check.update(chunk)
        if check.digest() != digest.digest():
            raise RuntimeError("SHA-256 della copia non corrispondente.")
        # Atomic publication without replacing an existing file.
        os.link(temporary, name, src_dir_fd=dst, dst_dir_fd=dst, follow_symlinks=False)
        os.unlink(temporary, dir_fd=dst)
        temporary = None
        os.fsync(dst)
        return {"bytes": count, "destination": target + "/" + name, "sha256": digest.hexdigest()}
    finally:
        if temporary is not None and dst is not None:
            try: os.unlink(temporary, dir_fd=dst)
            except FileNotFoundError: pass
        for fd in (out, inp, dst, src, root):
            if fd is not None:
                os.close(fd)


def copy_identity(cfg):
    """The privileged process can acquire the panel lock, but file IO must
    run as the configured, non-root Copyparty owner. Never copy as root.
    """
    uid, gid = (int(value) for value in str(cfg["services"]["copyparty"]["user"]).split(":"))
    if uid <= 0 or gid <= 0:
        raise RuntimeError("PUID/PGID non validi: serve un utente non root.")
    if os.getuid() == 0:
        if (os.environ.get("SUDO_UID"), os.environ.get("SUDO_GID")) != (str(uid), str(gid)):
            raise RuntimeError("Esegui tramite sudo dal tuo utente PUID:PGID, non da una shell root.")
        return uid, gid, pwd.getpwuid(uid).pw_name
    if (os.getuid(), os.getgid()) != (uid, gid):
        raise RuntimeError("Esegui come utente PUID:PGID configurato.")
    return None


def drop_copy_privileges(identity):
    if identity is not None:
        uid, gid, name = identity
        os.initgroups(name, gid)
        os.setgid(gid)
        os.setuid(uid)
        if os.getuid() != uid or os.geteuid() != uid or os.getgid() != gid:
            raise RuntimeError("Impossibile abbandonare i privilegi root.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", choices=sorted(TARGETS))
    parser.add_argument("relative", help="Percorso relativo alla cartella di download selezionata")
    parser.add_argument("--source", choices=sorted(SOURCES), default="torrent", help="torrent: hs-personal; http: JDownloader")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--confirm-completed", action="store_true", help="conferma che il torrent è completo e fermo")
    parser.add_argument("--authorized", action="store_true", help="conferma il diritto di copiare e trasferire il pacchetto")
    args = parser.parse_args()
    if args.apply and not args.confirm_completed:
        parser.error("--apply richiede --confirm-completed: verifica il download completo e fermo prima di Eco")
    if args.apply and (args.destination in {"games", "installers"} or args.source == "http") and not args.authorized:
        parser.error("Per importare pacchetti serve --authorized: copia solo software che hai diritto di trasferire.")
    try:
        cfg = admin.config()
        identity = copy_identity(cfg)
        env = cfg["services"]["backend"]["environment"]
        if str(env.get("CORE_EXCLUSIVE_ENABLED")) != "1":
            raise RuntimeError("Serve Core esclusivo: seleziona Eco.")
        data_dir = env["HOST_DATA_DIR"]
        reserve = int(env.get("CORE_RESERVE_DISK_GIB", "20"))
        if not 1 <= reserve <= 1024:
            raise ValueError("Riserva disco non valida.")
        try:
            fd = admin.local_archive_lock(cfg)
        except PermissionError as exc:
            raise RuntimeError("Lock panel protetto: rilancia lo stesso comando con sudo; la copia avviene come PUID:PGID.") from exc
        try:
            admin.require_local_backup_idle()
            admin.require_inactive(admin.inspect_known(cfg, admin.MANAGED_NAMES | set(admin.RETIRED_NAMES)))
            drop_copy_privileges(identity)
            result = copy_file(data_dir, args.destination, args.relative, reserve * 1024**3, args.apply, args.source)
            print("Importazione verificata:" if args.apply else "Anteprima (nessuna modifica):", result)
            print("L'originale resta nei download.")
            if args.apply:
                receipt = {"destination": args.destination, "name": args.relative.split("/")[-1],
                           "sha256": result["sha256"], "bytes": result["bytes"]}
                # Docker admin is trusted; no HTTP mutation or additional mount.
                try:
                    call = subprocess.run(["docker", "exec", "-i", "hs_backend", "python", "-m",
                                           "app.core.storage", "--record-import"],
                                          input=json.dumps(receipt), text=True, capture_output=True, timeout=15)
                    if call.returncode:
                        raise RuntimeError("audit")
                    print("Evento storage.import.completed registrato.")
                except (OSError, RuntimeError, subprocess.SubprocessError):
                    print("AVVISO: copia riuscita, evento non confermato. Non ripetere la copia.", file=sys.stderr)
        finally:
            os.close(fd)
        return 0
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        print("ERRORE:", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
