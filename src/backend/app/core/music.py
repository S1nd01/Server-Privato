"""Music API: metadata from Navidrome, playback via its own authenticated UI."""
import getpass
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import socket
import tempfile
import threading
import time
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException

from ..auth import require_admin
from . import orchestrator

router = APIRouter(prefix="/api/music", tags=["music"], dependencies=[Depends(require_admin)])
SOCKET = "/run/music-bridge/api.sock"
CREDENTIALS = Path("/data/panel/music-credentials.json")
KEY = re.compile(r"nds_[A-Za-z0-9]{22}")
LOCK = threading.Lock()
CACHE = {"version": None, "until": 0.0, "data": None}
FAILED = {"version": None, "until": 0.0}


class UnixConnection(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(SOCKET)


def credentials():
    try:
        fd = os.open(CREDENTIALS, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "r") as stream:
            stat = os.fstat(stream.fileno())
            if stat.st_mode & 0o077:
                raise ValueError()
            data = json.loads(stream.read(4097))
        if set(data) == {"apiKey"} and KEY.fullmatch(data["apiKey"]):
            pass
        elif (set(data) == {"username", "password"} and
              all(isinstance(v, str) and 0 < len(v) <= 128 for v in data.values())):
            pass
        else:
            raise ValueError()
        return data, (stat.st_ino, stat.st_mtime_ns)
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError, TypeError):
        raise HTTPException(503, "Configurazione Music API non valida: riconfigura le credenziali.") from None


def auth(data):
    if "apiKey" in data:
        return {"apiKey": data["apiKey"]}
    salt = secrets.token_hex(16)
    return {"u": data["username"], "s": salt,
            "t": hashlib.md5((data["password"] + salt).encode(), usedforsecurity=False).hexdigest()}


def call(endpoint, data):
    if endpoint not in {"ping", "albums"}:
        raise ValueError("Endpoint non autorizzato")
    c = UnixConnection("localhost", timeout=12)
    try:
        c.request("POST", "/" + endpoint, body=urlencode(auth(data)),
                  headers={"Content-Type": "application/x-www-form-urlencoded"})
        res = c.getresponse()
        payload = res.read(1024 * 1024 + 1)
        if res.status != 200 or len(payload) > 1024 * 1024:
            raise HTTPException(503, "Music Bridge o Navidrome non raggiungibile")
        response = json.loads(payload)["subsonic-response"]
        if not isinstance(response, dict):
            raise ValueError()
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
        raise HTTPException(503, "Risposta Music API non disponibile") from None
    finally:
        c.close()
    if response.get("status") != "ok":
        error = response.get("error") or {}
        if isinstance(error, dict) and error.get("code") in (40, 44):
            raise HTTPException(409, "Credenziali Navidrome rifiutate: verifica la configurazione.")
        raise HTTPException(502, "Navidrome ha rifiutato la richiesta")
    return response


def recent(data):
    response = call("albums", data)
    listing = response.get("albumList2") or {}
    albums = listing.get("album", []) if isinstance(listing, dict) else []
    if not isinstance(albums, list):
        raise HTTPException(502, "Libreria musicale non valida")
    # Proiezione esplicita: niente path, URL, credenziali o metadati arbitrari.
    fields = ("id", "name", "artist", "year", "songCount", "duration")
    return {"version": str(response.get("serverVersion") or "")[:100],
            "albums": [{k: row[k] for k in fields if k in row and isinstance(row[k], (str, int))}
                       for row in albums[:30] if isinstance(row, dict)]}


def state():
    inventory = orchestrator.current_inventory()
    return next(m for m in orchestrator.describe(inventory) if m["id"] == "music")


@router.get("")
def status():
    module = state()
    data, version = credentials()
    result = {"installed": module["installed"], "running": module["running"],
              "configured": data is not None, "albums": [], "version": None,
              "reachable": False, "port": 4533}
    if not module["running"] or data is None:
        return result
    with LOCK:
        now = time.monotonic()
        if FAILED["version"] == version and now < FAILED["until"]:
            raise HTTPException(409, "Credenziali Navidrome rifiutate: verifica la configurazione.")
        if CACHE["version"] == version and now < CACHE["until"]:
            return {**result, **CACHE["data"], "reachable": True}
        try:
            library = recent(data)
        except HTTPException as exc:
            if exc.status_code == 409:
                FAILED.update(version=version, until=now + 60)
            raise
        CACHE.update(version=version, until=now + 15, data=library)
        return {**result, **library, "reachable": True}


def configure():
    print("Crea prima un account Navidrome; è preferibile un account non amministratore.")
    value = getpass.getpass("API key Navidrome (Invio per usare username/password): ").strip()
    if value:
        if not KEY.fullmatch(value):
            raise SystemExit("Chiave API non valida")
        data = {"apiKey": value}
    else:
        username = input("Username Navidrome: ").strip()
        password = getpass.getpass("Password Navidrome: ")
        if not username or not password or max(len(username), len(password)) > 128:
            raise SystemExit("Credenziali non valide")
        data = {"username": username, "password": password}
    # Verifica prima di sostituire le credenziali esistenti.
    try:
        call("ping", data)
    except HTTPException as exc:
        raise SystemExit(str(exc.detail)) from None
    fd, path = tempfile.mkstemp(prefix=".music-", dir=CREDENTIALS.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(data, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(path, CREDENTIALS)
    finally:
        if os.path.exists(path):
            os.unlink(path)
    print("Music API configurata (file 0600).")


if __name__ == "__main__":
    configure()
