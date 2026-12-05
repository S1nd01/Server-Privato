"""Opt-in MyJDownloader connection. Admin only; never fetch submitted URLs in Core."""
from contextlib import contextmanager
from datetime import datetime, timezone
import getpass
import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import threading
import time
from urllib.parse import urlsplit
import warnings

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StrictBool, StrictStr
from ..auth import require_admin
from ..dockerutil import get_client
from . import downloads, orchestrator, vpn

router = APIRouter(prefix="/api/jd", tags=["jd"], dependencies=[Depends(require_admin)])
CREDENTIALS = Path("/data/panel/jd-live-credentials.json")
LOCK = threading.Lock()
_retry_after = 0.0
_submit_after = 0.0
_cache = None
_cache_at = 0.0
_cache_version = None
HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?")

LIMIT = 50
MAX_NUMBER = 2**53 - 1
AVAILABILITY = {"ONLINE", "OFFLINE", "UNKNOWN", "TEMP_UNKNOWN"}


def text(value, limit=200):
    if not isinstance(value, str):
        return ""
    return "".join(c for c in value if c.isprintable())[:limit]


def filename(value):
    # Display only a name, never a path or a raw URL.
    if not isinstance(value, str) or "://" in value:
        return ""
    return text(value.replace(chr(92), "/").rsplit("/", 1)[-1])


def host(value):
    if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9.-]{1,253}", value):
        return value.lower()
    return ""


def number(value):
    return value if type(value) is int and 0 <= value <= MAX_NUMBER else None


def availability(value):
    return value if isinstance(value, str) and value in AVAILABILITY else "UNKNOWN"


def download_state(row):
    if row.get("finished") is True:
        return "finished"
    if row.get("running") is True:
        return "running"
    if row.get("skipped") is True:
        return "skipped"
    if row.get("enabled") is False:
        return "disabled"
    return "waiting" if row.get("running") is False else "unknown"


def read_rows(result):
    if not isinstance(result, list) or not all(isinstance(row, dict) for row in result[:LIMIT+1]):
        raise ValueError("Invalid response")
    return result[:LIMIT], len(result) > LIMIT


def collect(device):
    # No generic endpoint, user URL, plugin configuration, queue mutation or passwords.
    crawled, more_crawled = read_rows(device.linkgrabber.query_links([{
        "maxResults": LIMIT+1, "startAt": 0, "availability": True,
        "host": True, "bytesTotal": True, "url": False, "password": False,
    }]))
    downloads, more_downloads = read_rows(device.downloads.query_links([{
        "maxResults": LIMIT+1, "startAt": 0, "bytesLoaded": True,
        "bytesTotal": True, "speed": True, "running": True, "finished": True,
        "enabled": True, "skipped": True, "host": True, "url": False, "password": False,
    }]))
    return {
        "schema": "hs-jd-report-v1",
        "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "linkgrabber_truncated": more_crawled,
        "downloads_truncated": more_downloads,
        "linkgrabber": [{"name": filename(r.get("name")), "host": host(r.get("host")),
                         "availability": availability(r.get("availability")),
                         "total": number(r.get("bytesTotal"))} for r in crawled],
        "downloads": [{"name": filename(r.get("name")), "host": host(r.get("host")),
                       "state": download_state(r), "total": number(r.get("bytesTotal")),
                       "loaded": number(r.get("bytesLoaded")), "speed": number(r.get("speed"))}
                      for r in downloads],
    }



def domain(value):
    if not isinstance(value, str):
        raise ValueError("Invalid domain")
    value = value.strip().lower()
    if len(value) > 253 or not HOST.fullmatch(value) or value.endswith((".localhost", ".local", ".internal", ".lan", ".home", ".test", ".invalid", ".onion", ".ts.net")):
        raise ValueError("Invalid public domain")
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return value
    raise ValueError("IP not permitted")


def validated_links(values, allowed):
    if not 1 <= len(values) <= 10 or sum(len(s) for s in values) > 16384:
        raise HTTPException(422, "Massimo 10 URL HTTPS e 16 KiB per richiesta.")
    result = []
    for value in values:
        try:
            if len(value) > 4096 or not value.startswith("https://") or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value) or chr(92) in value:
                raise ValueError()
            u = urlsplit(value)
            if u.username is not None or u.password is not None or u.port not in (None, 443) or domain(u.hostname) not in allowed:
                raise ValueError()
        except (ValueError, UnicodeError):
            raise HTTPException(422, "URL HTTPS non valido o dominio non autorizzato nella configurazione locale.") from None
        if value not in result:
            result.append(value)
    return result


def credentials():
    try:
        fd = os.open(CREDENTIALS, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "r") as f:
            info = os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
                raise ValueError()
            cfg = json.loads(f.read(8193))
        if not all(isinstance(cfg[k], str) and 0 < len(cfg[k]) <= 512 for k in ("email", "password", "device_id")):
            raise ValueError()
        if not isinstance(cfg["domains"], list) or not 1 <= len(cfg["domains"]) <= 20:
            raise ValueError()
        cfg["domains"] = sorted(set(domain(x) for x in cfg["domains"]))
        return cfg, (info.st_ino, info.st_mtime_ns)
    except (OSError, ValueError, TypeError, KeyError):
        raise HTTPException(503, "Collegamento MyJDownloader non configurato: usa il terminale del server.") from None


def require_module():
    if not orchestrator.enabled() or vpn.required():
        raise HTTPException(409, "Serve Core esclusivo senza policy VPN di uscita obbligatoria per JDownloader.")
    inv = orchestrator.current_inventory()
    active = [r for r in orchestrator.describe(inv) if r["active"]]
    if len(active) != 1 or active[0]["id"] != "download_http" or not active[0]["running"] or any(n in inv and inv[n].status not in orchestrator.INACTIVE for n in orchestrator.RETIRED_NAMES):
        raise HTTPException(409, "Attiva esclusivamente Download HTTP dalla pagina Moduli.")


@contextmanager
def locked():
    if not orchestrator.LOCK.acquire(blocking=False):
        raise HTTPException(409, "Core occupato: riprova dopo la transizione.")
    try:
        with LOCK:
            require_module()
            yield
    finally:
        orchestrator.LOCK.release()


def make_client():
    # A pinned third-party client; direct/legacy API is never used.
    from myjdapi import Myjdapi
    client = Myjdapi()
    client.set_app_key("https://github.com/S1nd01/Server-Privato")
    return client


def close(client):
    try:
        if client.is_connected():
            client.disconnect()
    except Exception:
        pass  # do not leak credentials or retry a mutation


@contextmanager
def device_session(cfg):
    global _retry_after
    if time.monotonic() < _retry_after:
        raise HTTPException(503, "MyJDownloader temporaneamente sospeso: verifica connessione e credenziali.")
    client = make_client()
    try:
        client.connect(cfg["email"], cfg["password"])
        matches = [r for r in client.list_devices() if r.get("id") == cfg["device_id"] and r.get("type") == "jd"]
        if len(matches) != 1:
            raise ValueError("Configured device missing")
        device = client.get_device(device_id=cfg["device_id"])
        device.disable_direct_connection()
        yield device
    except Exception:
        _retry_after = time.monotonic() + 60
        raise HTTPException(502, "Risposta MyJDownloader non confermata. Verifica nella GUI; non reinviare alla cieca.") from None
    finally:
        close(client)


def add_to_grabber(device, links):
    answer = device.linkgrabber.add_links([{
        "links": "\n".join(links), "autostart": False, "autoExtract": False,
        "deepDecrypt": False, "assignJobID": True, "destinationFolder": "/output",
        "overwritePackagizerRules": True,
    }])
    job = answer.get("id") if isinstance(answer, dict) else None
    if type(job) is not int or job <= 0:
        raise ValueError("Unconfirmed submission")
    return str(job)


class AddRequest(BaseModel):
    links: list[StrictStr] = Field(min_length=1, max_length=10)
    authorized: StrictBool = False


@router.get("/status")
def status():
    global _cache, _cache_at, _cache_version
    with locked():
        cfg, version = credentials()
        if _cache is None or _cache_version != version or time.monotonic() - _cache_at >= 20:
            with device_session(cfg) as device:
                _cache = collect(device)
            _cache_at, _cache_version = time.monotonic(), version
        return _cache


@router.get("/configuration")
def configuration():
    try:
        cfg, _ = credentials()
    except HTTPException:
        return {"configured": False, "domains": []}
    return {"configured": True, "domains": cfg["domains"]}


@router.post("/links", status_code=202)
def add(body: AddRequest):
    global _submit_after, _cache
    if not body.authorized:
        raise HTTPException(409, "Conferma i diritti sui contenuti prima dell'invio.")
    with locked():
        cfg, _ = credentials()
        links = validated_links(body.links, cfg["domains"])
        if time.monotonic() < _submit_after:
            raise HTTPException(429, "Attendi 20 secondi prima di un nuovo invio.")
        orchestrator.require_backup_idle(get_client())
        downloads.check_disk()
        _submit_after = time.monotonic() + 20
        _cache = None
        with device_session(cfg) as device:
            job = add_to_grabber(device, links)
        return {"submitted": True, "job_id": job, "count": len(links)}


def configure():
    # Explicit, interactive opt-in. No secrets in command arguments or browser.
    print("MyJDownloader esterno: usare un account dedicato al solo container HomeServer.")
    if input("Confermi il servizio esterno? Scrivi SI: ").strip() != "SI":
        raise SystemExit("Nessuna modifica.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            email = getpass.getpass("Email MyJDownloader: ").strip()
            password = getpass.getpass("Password MyJDownloader: ")
        name = input("Nome esatto del dispositivo: ").strip()
        domains = sorted(set(domain(x) for x in input("Domini HTTPS autorizzati (separati da spazio, es. releases.ubuntu.com): ").split()))
        if not (email and password and name and max(len(email), len(password), len(name)) <= 512 and 1 <= len(domains) <= 20):
            raise ValueError()
        client = make_client()
        try:
            client.connect(email, password)
            matches = [r for r in client.list_devices() if r.get("name") == name and r.get("type") == "jd"]
            if len(matches) != 1 or not isinstance(matches[0].get("id"), str) or not 0 < len(matches[0]["id"]) <= 512:
                raise ValueError()
            cfg = {"email": email, "password": password, "device_id": matches[0]["id"], "domains": domains}
        finally:
            close(client)
        fd, path = tempfile.mkstemp(prefix=".jd-live-", dir=CREDENTIALS.parent)
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(cfg, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(path, CREDENTIALS)
        finally:
            if os.path.exists(path):
                os.unlink(path)
    except (Exception, KeyboardInterrupt):
        raise SystemExit("Configurazione non riuscita: verifica account, dispositivo e domini. Nessun dettaglio remoto mostrato.") from None
    print("Configurazione salvata (0600). Non condividere il file; non viene restituito dal pannello.")


if __name__ == "__main__":
    configure()
