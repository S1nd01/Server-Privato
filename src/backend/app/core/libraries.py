"""Read-only library summaries. No upload, deletion, streaming or generic proxy."""
import argparse
import getpass
import http.client
import json
import os
from pathlib import Path
import re
import socket
import stat
import tempfile
import threading
import time

from fastapi import APIRouter, Depends, HTTPException

from ..auth import require_admin
from . import orchestrator

router = APIRouter(prefix="/api", tags=["libraries"], dependencies=[Depends(require_admin)])
MODES = {"photos": "Immich", "media": "Jellyfin"}
PANEL = Path("/data/panel")
KEY = re.compile(r"[A-Za-z0-9_+./=-]{16,256}")
MAX_REPLY = 4 * 1024 * 1024
LOCKS = {mode: threading.Lock() for mode in MODES}
CACHE = {mode: {} for mode in MODES}


class UnixConnection(http.client.HTTPConnection):
    def __init__(self, mode):
        super().__init__("localhost", timeout=12)
        self.path = "/run/" + mode + "-bridge/api.sock"

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def credential_path(mode):
    if mode not in MODES:
        raise ValueError("Modulo sconosciuto")
    return PANEL / (mode + "-credentials.json")


def credentials(mode):
    path = credential_path(mode)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "r") as stream:
            st = os.fstat(stream.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_mode & 0o077:
                raise ValueError()
            data = json.loads(stream.read(4097))
        if not isinstance(data, dict) or set(data) != {"api_key"} or not KEY.fullmatch(data["api_key"]):
            raise ValueError()
        return data["api_key"], (st.st_ino, st.st_mtime_ns)
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError, TypeError):
        raise HTTPException(503, "Chiave API non valida o permessi errati: riconfigura dal terminale.") from None


def call(mode, endpoint, key):
    if mode not in MODES or endpoint not in {"counts", "recent"} or not KEY.fullmatch(key):
        raise ValueError("Richiesta interna non valida")
    conn = UnixConnection(mode)
    try:
        conn.request("GET", "/" + endpoint, headers={"X-Library-Key": key})
        response = conn.getresponse()
        data = response.read(MAX_REPLY + 1)
        if response.status in {401, 403}:
            raise HTTPException(409, f"Chiave {MODES[mode]} rifiutata o permessi insufficienti.")
        if response.status == 404:
            raise HTTPException(502, f"Endpoint {MODES[mode]} non disponibile nella versione installata.")
        if response.status != 200 or len(data) > MAX_REPLY:
            raise HTTPException(503, f"{MODES[mode]} o bridge non disponibile.")
        return json.loads(data)
    except (OSError, ValueError, http.client.HTTPException):
        raise HTTPException(503, f"Risposta {MODES[mode]} non disponibile.") from None
    finally:
        conn.close()


def integer(value):
    return value if type(value) is int and value >= 0 else None


def text(value):
    return value[:250] if isinstance(value, str) else None


def summary(mode, key):
    counts = call(mode, "counts", key)
    if not isinstance(counts, dict):
        raise HTTPException(502, "Statistiche libreria non valide.")
    if mode == "photos":
        metrics = {k: integer(counts.get(k)) for k in ("images", "videos", "total")}
    else:
        metrics = {k: integer(counts.get(k)) for k in ("MovieCount", "SeriesCount", "EpisodeCount")}
    if not any(v is not None for v in metrics.values()):
        raise HTTPException(502, "Formato statistiche non riconosciuto.")
    # A failure in the optional listing does not erase the working counts.
    try:
        raw = call(mode, "recent", key)
        if mode == "photos":
            if not isinstance(raw, list):
                raise HTTPException(502, "Formato album non riconosciuto.")
            rows = [{"id": text(r.get("id")), "name": text(r.get("albumName")),
                     "asset_count": integer(r.get("assetCount")), "updated_at": text(r.get("updatedAt"))}
                    for r in raw if isinstance(r, dict)]
            rows.sort(key=lambda r: r["updated_at"] or "", reverse=True)
        else:
            if not isinstance(raw, dict) or not isinstance(raw.get("Items"), list):
                raise HTTPException(502, "Formato catalogo non riconosciuto.")
            rows = [{"id": text(r.get("Id")), "name": text(r.get("Name")),
                     "type": r["Type"], "year": integer(r.get("ProductionYear"))}
                    for r in raw["Items"] if isinstance(r, dict) and r.get("Type") in {"Movie", "Series"}]
        return {"counts": metrics, "items": [r for r in rows if r["id"] and r["name"]][:20], "listing_error": None}
    except HTTPException as exc:
        return {"counts": metrics, "items": [], "listing_error": str(exc.detail)}


def state(mode):
    return next(m for m in orchestrator.describe(orchestrator.current_inventory()) if m["id"] == mode)


def status(mode):
    module = state(mode)
    result = {"installed": module["installed"], "running": module["running"],
              "containers": module["containers"], "configured": False,
              "reachable": False, "counts": {}, "items": [], "listing_error": None, "error": None}
    with LOCKS[mode]:
        cache = CACHE[mode]
        try:
            key, version = credentials(mode)
            result["configured"] = key is not None
            if not module["running"] or key is None:
                cache.clear()
                return result
            now = time.monotonic()
            if cache.get("version") == version and now < cache.get("until", 0):
                return {**result, **cache["result"]}
            try:
                payload = {**summary(mode, key), "reachable": True}
                ttl = 30
            except HTTPException as exc:
                payload = {"error": str(exc.detail)}
                ttl = 60 if exc.status_code == 409 else 15
            cache.clear()
            cache.update(version=version, until=now + ttl, result=payload)
            return {**result, **payload}
        except HTTPException as exc:
            cache.clear()
            return {**result, "error": str(exc.detail)}


@router.get("/photos")
def photos():
    return status("photos")


@router.get("/media")
def media():
    return status("media")


def configure(mode):
    key = getpass.getpass(f"Chiave API {MODES[mode]}: ").strip()
    if not KEY.fullmatch(key):
        raise SystemExit("Formato chiave non valido")
    try:
        # Validate both endpoints before replacing a stored key.
        result = summary(mode, key)
        if result["listing_error"]:
            raise HTTPException(409, result["listing_error"])
    except HTTPException as exc:
        raise SystemExit(str(exc.detail)) from None
    path = credential_path(mode)
    fd, temp = tempfile.mkstemp(prefix="." + mode + "-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump({"api_key": key}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    print("Chiave verificata e salvata (0600).")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("module", choices=MODES)
    configure(parser.parse_args().module)
