"""Read-only inventory of fixed storage roots and Linux block devices.

No recursive scan, shell, raw device access, arbitrary paths or writes.
"""
import os
import hashlib
import json
import re
import sys
from pathlib import Path
import shutil
import stat

from fastapi import APIRouter, Depends, HTTPException, Query

from .. import backup, host_status
from ..auth import require_admin
from . import resources

router = APIRouter(prefix="/api/storage", tags=["storage"], dependencies=[Depends(require_admin)])
DATA = Path("/data/datadir")
BLOCK = Path("/sys/class/block")
ROOTS = {
    "data": ("Dati", ""),
    "downloads": ("Download personali", "media/downloads/hs-personal"),
    "http_downloads": ("Download HTTP", "media/downloads/jdownloader"),
    "films": ("Film", "media/Film"),
    "series": ("Serie TV", "media/Serie TV"),
    "music": ("Musica", "music"),
    "photos": ("Foto Immich", "immich/upload"),
    "files": ("Scambio", "scambio"),
    "games": ("Videogiochi", "scambio/Videogiochi"),
    "installers": ("Installer", "scambio/Installer"),
    "sync": ("Sincronizzazione", "sync"),
    "restore": ("Ripristini", "restore"),
}


def safe_dir(path):
    # The configured root is a fixed read-only bind. No symlink traversal below it.
    try:
        rel = path.relative_to(DATA)
        current = DATA
        for part in rel.parts:
            current = current / part
            if current.is_symlink():
                return False
        return current.is_dir() and not DATA.is_symlink()
    except (OSError, ValueError):
        return False


def measure(path):
    try:
        dev = path.stat().st_dev
        usage = shutil.disk_usage(path)
        return {"device": f"{os.major(dev)}:{os.minor(dev)}", "total": usage.total,
                "used": usage.used, "available": usage.free}
    except OSError:
        return None


def block_devices(root=None):
    root = BLOCK if root is None else root
    result = []
    for path in host_status.entries(root)[:256]:
        if path.name.startswith(("loop", "ram", "zram")) or (path / "partition").exists():
            continue
        sectors = host_status.number(path / "size")
        if sectors is None or sectors <= 0:
            continue
        rotation = host_status.number(path / "queue/rotational")
        removable = host_status.number(path / "removable")
        result.append({"name": path.name, "device": host_status.read(path / "dev"),
                       "model": host_status.read(path / "device/model"),
                       "bytes": sectors * 512, "rotational": bool(rotation) if rotation in (0, 1) else None,
                       "removable": bool(removable) if removable in (0, 1) else None})
    return result


@router.get("")
def status():
    reserve = resources.policy()["reserve_disk_gib"] * resources.GIB
    volumes, roots = {}, []
    for key, (label, relative) in ROOTS.items():
        path = DATA / relative
        info = measure(path) if safe_dir(path) else None
        roots.append({"id": key, "label": label, "relative": relative,
                      "available": info is not None, "device": info["device"] if info else None})
        if info:
            row = volumes.setdefault(info["device"], {**info, "roots": [], "reserve": reserve,
                                                      "low_space": info["available"] < reserve})
            row["roots"].append(label)
    cfg = backup._cfg()
    cap = backup.capacity(cfg)
    # Separate from volume totals: a local repository may share the same device.
    archive = {"configured": bool(cfg["repo"]), "disk": backup._disk_info(cfg), "capacity": cap}
    report = host_status.read_report(DATA / "pc-monitor/smart.json", 172800)
    smart = []
    if isinstance(report, dict) and isinstance(report.get("devices"), list):
        for row in report["devices"][:128]:
            if isinstance(row, dict):
                smart.append({k: row.get(k) for k in ("device", "model", "passed", "temperature", "percentage_used", "error")})
    return {"roots": roots, "volumes": list(volumes.values()), "devices": block_devices(),
            "smart": smart, "smart_timestamp": report.get("timestamp") if report else None,
            "temperatures": [r for r in host_status.temperatures() if r["kind"] == "storage"],
            "backup": archive}


@router.get("/entries/{root}")
def entries(root: str, limit: int = Query(50, ge=1, le=100)):
    # No generic DATA root browsing (credentials, internal config).
    if root not in {"downloads", "http_downloads", "films", "series", "music", "files", "games", "installers"}:
        raise HTTPException(404, "Libreria non disponibile")
    path = DATA / ROOTS[root][1]
    if not safe_dir(path):
        raise HTTPException(404, "Cartella non disponibile")
    # Open components by fd; even replacement with a symlink after the initial
    # check cannot redirect the listing to other application data.
    fd = None
    try:
        fd = os.open(DATA, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        for part in path.relative_to(DATA).parts:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        rows, scanned = [], 0
        with os.scandir(fd) as listing:
            for entry in listing:
                scanned += 1
                if scanned > 1000 or len(rows) >= limit:
                    return {"entries": rows, "truncated": True}
                try:
                    info = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                if stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode):
                    rows.append({"name": entry.name, "directory": stat.S_ISDIR(info.st_mode),
                                 "bytes": info.st_size if stat.S_ISREG(info.st_mode) else None})
        return {"entries": rows, "truncated": False}
    except OSError as exc:
        raise HTTPException(503, "Cartella non leggibile") from exc
    finally:
        if fd is not None:
            os.close(fd)


def record_import_receipt(value):
    """Local docker-exec entrypoint; no web write endpoint and no file writes."""
    from . import events
    destination = value.get("destination")
    digest = value.get("sha256")
    size = value.get("bytes")
    name = value.get("name")
    if (destination not in {"films", "series", "music", "games", "installers"}
            or not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)
            or type(size) is not int or size <= 0
            or not isinstance(name, str) or name in {"", ".", ".."} or "/" in name or "\x00" in name):
        raise ValueError("Ricevuta importazione non valida")
    # Opaque deterministic identifier; no filename/path sent to the event bus.
    artifact = hashlib.sha256(json.dumps([destination, name, digest], ensure_ascii=True).encode()).hexdigest()
    return events.record_import(artifact, destination, digest, size)


if __name__ == "__main__":
    if sys.argv[1:] != ["--record-import"]:
        raise SystemExit("Uso locale: --record-import")
    try:
        record_import_receipt(json.loads(sys.stdin.read(8193)))
    except (ValueError, TypeError, AttributeError, HTTPException):
        raise SystemExit("Ricevuta Event Bus non registrata")
