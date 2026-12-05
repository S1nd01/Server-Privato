"""Download Center v1: qBittorrent 5+, solo categoria personale e magnet v1.

Il motore mantiene la propria coda sul disco. Nessun download eseguito dal Core,
nessun URL HTTP arbitrario, nessuna eliminazione fisica o esecuzione dei file.
"""
import base64
import binascii
from contextlib import contextmanager
import getpass
import http.client
from http.cookies import SimpleCookie
import json
import logging
import os
from pathlib import Path
import re
import socket
import tempfile
import threading
import time
from typing import Literal
from urllib.parse import parse_qs, urlencode, urlsplit

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StrictBool

from ..auth import require_admin
from . import events, orchestrator, resources, vpn

SOCKET = "/run/download-bridge/api.sock"
CREDENTIALS = Path("/data/panel/download-credentials.json")
CATEGORY = "hs-personal"
SAVE_PATH = "/media/downloads/hs-personal"
HASH = re.compile(r"[0-9a-f]{40}")
MAX_REPLY = 4 * 1024 * 1024
MAX_JOBS = 100
LOG = logging.getLogger(__name__)
router = APIRouter(prefix="/api/downloads", tags=["downloads"], dependencies=[Depends(require_admin)])
LOCK = threading.Lock()
_session = None
_credential_version = None
_retry_after = 0.0


class UnixConnection(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(SOCKET)


def exchange(method, endpoint, data=None, cookie=None):
    connection = UnixConnection("localhost", timeout=15)
    headers = {"Content-Type": "application/x-www-form-urlencoded"} if data is not None else {}
    if cookie:
        headers["Cookie"] = cookie
    try:
        connection.request(method, "/api/v2/" + endpoint,
                           body=urlencode(data) if data is not None else None, headers=headers)
        reply = connection.getresponse()
        payload = reply.read(MAX_REPLY + 1)
        if len(payload) > MAX_REPLY:
            raise HTTPException(502, "Risposta del downloader troppo grande")
        return reply.status, payload, reply.getheader("Set-Cookie", "")
    except (OSError, http.client.HTTPException):
        raise HTTPException(503, "Downloader non raggiungibile: predisponi e attiva il modulo Download automatici.") from None
    finally:
        connection.close()


def credentials():
    try:
        fd = os.open(CREDENTIALS, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "r") as stream:
            stat = os.fstat(stream.fileno())
            if stat.st_mode & 0o077:
                raise ValueError()
            value = json.loads(stream.read(8193))
        if not all(isinstance(value[k], str) and 0 < len(value[k]) <= 512 for k in ("username", "password")):
            raise ValueError()
        return value, (stat.st_ino, stat.st_mtime_ns)
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(503, "Configura le credenziali qBittorrent dal terminale del server.") from None


def login():
    global _session, _credential_version, _retry_after
    value, version = credentials()
    if version != _credential_version:
        _session, _retry_after, _credential_version = None, 0.0, version
    if _session:
        return _session
    if time.monotonic() < _retry_after:
        raise HTTPException(503, "Autenticazione downloader sospesa temporaneamente: verifica le credenziali.")
    status, payload, header = exchange("POST", "auth/login", value)
    parsed = SimpleCookie()
    try:
        parsed.load(header)
    except Exception:
        parsed = {}
    if status in (502, 503, 504):
        raise HTTPException(503, "Bridge attivo, ma qBittorrent non ancora raggiungibile.")
    # 5.2 usa QBT_SID_<porta>; 5.0/5.1 usano SID. Conservare il nome restituito.
    names = [name for name in parsed if re.fullmatch(r"SID|QBT_SID_[0-9]{1,5}", name)]
    if status not in (200, 204) or len(names) != 1:
        _retry_after = time.monotonic() + 60
        LOG.warning("Login download rifiutato: HTTP %s, cookie sessione valido=%s", status, len(names) == 1)
        raise HTTPException(503, f"Autenticazione qBittorrent non riuscita (HTTP {status}). Verifica credenziali e WebUI host.")
    name = names[0]
    sid = parsed[name].value
    if not re.fullmatch(r"[A-Za-z0-9_+/=-]{1,256}", sid):
        raise HTTPException(502, "Sessione qBittorrent non valida")
    _session = name + "=" + sid
    return _session


def call(method, endpoint, data=None, *, decode=True):
    global _session
    cookie = login()
    status, payload, _ = exchange(method, endpoint, data, cookie)
    if status in (401, 403):
        _session = None
        # Ritentare solo le letture: non ripetere una mutazione ambigua.
        if method == "GET":
            status, payload, _ = exchange(method, endpoint, data, login())
        if status in (401, 403):
            _session = None
    allowed = (200,) if method == "GET" else (200, 202, 204) if endpoint == "torrents/add" else (200, 204)
    if status not in allowed:
        raise HTTPException(502, "qBittorrent ha rifiutato la richiesta")
    if decode:
        try:
            return json.loads(payload)
        except (ValueError, UnicodeError):
            raise HTTPException(502, "Risposta qBittorrent non valida") from None
    return payload


def check_version():
    version = call("GET", "app/version", decode=False).decode("ascii", "replace").strip()
    if not re.match(r"^v?5\.", version):
        raise HTTPException(409, "Il Download Center richiede qBittorrent 5.x.")
    return version


def check_category():
    cats = call("GET", "torrents/categories")
    cat = cats.get(CATEGORY, {}) if isinstance(cats, dict) else {}
    if not isinstance(cat, dict) or str(cat.get("savePath", "")).rstrip("/") != SAVE_PATH:
        raise HTTPException(409, f"Crea la categoria {CATEGORY} in qBittorrent con percorso {SAVE_PATH}.")


def canonical_magnet(value):
    """Estrarre soltanto il BTIH v1: tracker, webseed e URL non vengono inoltrati."""
    try:
        parsed = urlsplit(value.strip())
        if parsed.scheme != "magnet" or parsed.netloc or parsed.path or parsed.fragment:
            raise ValueError()
        xt = parse_qs(parsed.query, max_num_fields=64).get("xt", [])
        if len(xt) != 1 or not xt[0].lower().startswith("urn:btih:"):
            raise ValueError()
        digest = xt[0][9:]
        if re.fullmatch(r"[A-Za-z2-7]{32}", digest):
            digest = base64.b32decode(digest.upper()).hex()
        digest = digest.lower()
        if not HASH.fullmatch(digest):
            raise ValueError()
        return digest
    except (ValueError, binascii.Error):
        raise HTTPException(422, "Inserisci un magnet BitTorrent v1 valido (BTIH).") from None


def personal(row):
    return (isinstance(row, dict) and row.get("category") == CATEGORY
            and str(row.get("save_path", "")).rstrip("/") == SAVE_PATH
            and HASH.fullmatch(str(row.get("hash", ""))) is not None)


def torrent_rows(**query):
    suffix = "?" + urlencode(query) if query else ""
    rows = call("GET", "torrents/info" + suffix)
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise HTTPException(502, "Elenco torrent non valido")
    return rows


def completed(row):
    return (row.get("progress") == 1 and row.get("amount_left") == 0
            and isinstance(row.get("size"), int) and row["size"] > 0
            and row.get("state") in {"uploading", "stalledUP", "queuedUP", "stoppedUP", "forcedUP", "pausedUP"})


def view(row):
    return {**{k: row.get(k) for k in ("hash", "name", "state", "progress", "size", "dlspeed", "upspeed", "eta", "amount_left")},
            "completed": completed(row)}


def one(digest):
    if not HASH.fullmatch(digest):
        raise HTTPException(404, "Torrent personale non trovato")
    rows = torrent_rows(hashes=digest)
    if len(rows) != 1 or rows[0].get("hash") != digest or not personal(rows[0]):
        raise HTTPException(404, "Torrent personale non trovato")
    return rows[0]


@contextmanager
def mutation():
    # Coordinare i comandi applicativi con la commutazione dei container.
    if not orchestrator.LOCK.acquire(blocking=False):
        raise HTTPException(409, "Commutazione del Core in corso")
    try:
        with LOCK:
            check_version()
            check_category()
            if orchestrator.enabled():
                inventory = orchestrator.current_inventory()
                rows = orchestrator.describe(inventory)
                retired = any(n in inventory and inventory[n].status not in orchestrator.INACTIVE
                              for n in orchestrator.RETIRED_NAMES)
                if retired or [m["id"] for m in rows if m["active"]] != ["download"]:
                    raise HTTPException(409, "Attiva esclusivamente il modulo Download automatici")
            yield
    finally:
        orchestrator.LOCK.release()


def check_vpn():
    # Legacy isolated API tests do not have Docker. With the exclusive Core
    # or mandatory policy, refresh topology immediately before network actions.
    if orchestrator.enabled() or vpn.required():
        vpn.require_ready(orchestrator.current_inventory(), traffic=True)


def check_disk(remaining=0):
    settings = resources.policy()
    # La directory media può trovarsi su un mount diverso da DATA_DIR.
    from shutil import disk_usage
    try:
        free = disk_usage("/data/datadir/media").free
    except OSError:
        free = None
    if free is None or free < settings["reserve_disk_gib"] * resources.GIB + remaining:
        raise HTTPException(409, "Spazio insufficiente per il download e la riserva disco")


@router.get("/http")
def http_status():
    """Only orchestration state; file progress lives in JDownloader's native GUI."""
    from ..dockerutil import get_client
    from docker.errors import DockerException, NotFound
    try:
        try:
            c = get_client().containers.get("jdownloader")
        except NotFound:
            c = None
        if c and c.labels.get("com.docker.compose.project") != os.environ.get("CORE_COMPOSE_PROJECT", "homeserver"):
            raise HTTPException(409, "Container JDownloader estraneo al progetto.")
    except DockerException:
        raise HTTPException(503, "Stato JDownloader non disponibile.") from None
    return {"state": c.status if c else "not_created", "running": bool(c and c.status == "running"),
            "vpn_required": vpn.required(), "internet_vpn": False,
            "save_path": "media/downloads/jdownloader", "port": 5800}


@router.get("")
def status():
    with LOCK:
        version = check_version()
        check_category()
        rows = [r for r in torrent_rows(category=CATEGORY) if personal(r)]
        return {"version": version, "category": CATEGORY, "save_path": SAVE_PATH,
                "jobs": [view(r) for r in rows[:MAX_JOBS]], "total": len(rows),
                "download_speed": sum(max(0, r.get("dlspeed") or 0) for r in rows),
                "upload_speed": sum(max(0, r.get("upspeed") or 0) for r in rows)}


def accepted_add(payload):
    if payload.strip() == b"Ok.":
        return True
    # WebAPI >= 2.14: esito strutturato, anche per richiesta in attesa.
    try:
        result = json.loads(payload)
        return (isinstance(result, dict) and result.get("failure_count") == 0
                and (result.get("success_count", 0) > 0 or result.get("pending_count", 0) > 0))
    except (ValueError, TypeError):
        return False


class AddRequest(BaseModel):
    magnet: str = Field(min_length=12, max_length=4096)
    authorized: StrictBool = False


@router.post("", status_code=202)
def add(body: AddRequest):
    if not body.authorized:
        raise HTTPException(409, "Conferma di essere autorizzato a scaricare e condividere il contenuto.")
    digest = canonical_magnet(body.magnet)
    with mutation():
        if torrent_rows(hashes=digest):
            raise HTTPException(409, "Torrent già presente; nessuna modifica alle categorie esistenti")
        if len(torrent_rows(category=CATEGORY)) >= MAX_JOBS:
            raise HTTPException(409, "Limite dei torrent personali raggiunto")
        check_disk()
        check_vpn()
        payload = call("POST", "torrents/add", {
            "urls": "magnet:?xt=urn:btih:" + digest,
            "category": CATEGORY, "savepath": SAVE_PATH, "autoTMM": "false",
            "stopped": "true", "paused": "true", "useDownloadPath": "false",
        }, decode=False)
        if not accepted_add(payload):
            raise HTTPException(502, "Aggiunta non confermata da qBittorrent")
    return {"hash": digest, "submitted": True}


@router.post("/{digest}/{action}")
def control(digest: str, action: Literal["start", "stop", "remove", "record"]):
    with mutation():
        row = one(digest)
        if action == "record":
            if not completed(row):
                raise HTTPException(409, "Download non completato secondo qBittorrent")
            return events.record_download(digest)
        if action == "start":
            remaining = row.get("amount_left")
            check_disk(max(0, remaining) if isinstance(remaining, int) else 0)
            check_vpn()
        endpoint = "delete" if action == "remove" else action
        data = {"hashes": digest}
        if action == "remove":
            data["deleteFiles"] = "false"
        call("POST", "torrents/" + endpoint, data, decode=False)
        return {"hash": digest, "action": action, "submitted": True}


def configure():
    """CLI interattiva dentro hs_backend: nessun segreto in argomenti o .env."""
    username = input("Username WebUI qBittorrent: ").strip()
    password = getpass.getpass("Password WebUI qBittorrent: ")
    if not username or not password or max(len(username), len(password)) > 512:
        raise SystemExit("Credenziali non valide")
    if password != getpass.getpass("Ripeti password: "):
        raise SystemExit("Password diverse")
    fd, path = tempfile.mkstemp(prefix=".download-", dir=CREDENTIALS.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump({"username": username, "password": password}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(path, CREDENTIALS)
    finally:
        if os.path.exists(path):
            os.unlink(path)
    print("Credenziali salvate (0600). Non vengono mostrate dal pannello.")


if __name__ == "__main__":
    configure()
