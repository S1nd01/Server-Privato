"""Backup con Restic.

Ogni operazione (init, backup, forget, check) e' un container one-shot dell'immagine restic lanciato dal
backend via socket Docker. L'archivio e' cifrato da restic (AES-256 in modalita'
counter + Poly1305-AES) con la passphrase del file RESTIC_PASSWORD_FILE.

Dall'API non arriva nessun percorso ne' argomento: `kind` e' un valore di un elenco fisso, tutto il resto
viene dal .env.

Il backup parte SOLO su richiesta di un admin (POST /api/backup/jobs): non c'e' nessuna pianificazione.

Disco esterno (BACKUP_DISK_DIR): l'archivio sta su un disco che si collega solo quando serve. Un disco non collegato non
deve MAI far scrivere l'archivio sul disco di sistema (Docker crea da solo i percorsi che non esistono): prima di ogni
operazione si controlla il file marcatore `.homeserver-backup`, che sta solo sul disco e lo crea backup-disco.sh.
Il backend vede i montaggi fatti dopo il suo avvio perche' BACKUP_MOUNT_PARENT e' montata con propagazione rslave.
"""

import fcntl
import json
import logging
import os
import re
import shutil
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Literal

from docker.errors import APIError, ContainerError, DockerException, NotFound
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .auth import require_admin
from .dockerutil import get_client

log = logging.getLogger("homeserver.backup")
router = APIRouter(prefix="/api/backup", tags=["backup"])

LABEL = "hs.restic"
JOB_NAME = "restic_job"
HOST_TAG = "homeserver"  # nome host fisso: l'hostname di un container cambia a ogni avvio e romperebbe forget
CACHE_VOLUME = "hs_restic_cache"

# Percorsi visti da dentro il backend (montati da compose.yaml)
LOCAL_DATA = Path("/data/datadir")
LOCAL_PARENT = Path("/data/backup-parent")   # BACKUP_MOUNT_PARENT dell'host, montata in sola lettura con propagazione rslave
LOCAL_PASS = Path("/data/restic-pass")
LOCAL_PHOTOS = Path("/data/photos")
STATE_FILE = Path("/data/panel/backup.json")   # ultima copia riuscita: a disco scollegato l'archivio non si puo' leggere
MARKER = ".homeserver-backup"                  # sta solo sul disco di backup (lo crea src/scripts/backup-disco.sh)

# Cosa si salva (relativo a DATA_DIR). Il database di Immich NON e' qui: la cartella di Postgres in uso non
# e' copiabile in modo coerente; Immich scrive da solo i dump del database in immich/upload/backups.
# Le cartelle che non esistono si saltano (_existing_sources). I database SQLite dei servizi si copiano "a caldo": solo per
# Vaultwarden c'e' la copia coerente (_vaultwarden_dump); per gli altri e' una copia di file in uso, di norma ripristinabile.
SOURCES = [
    "vaultwarden", "immich/upload", "pihole", "jellyfin/config",
    "navidrome/data",  # configurazioni, account, playlist; musica separata
    "seerr/config", "radarr/config", "sonarr/config", "prowlarr/config", "qbittorrent/config",
    "recyclarr/config", "maintainerr",
    "jdownloader/config/cfg", "jdownloader/config/webauth-htpasswd",  # exclude code/cache/output
    "bazarr/config",    # impostazioni e cronologia dei sottotitoli
    "kuma",             # Uptime Kuma: monitor e notifiche
    "ntfy",             # utenti e argomenti (user.db); la cache dei messaggi e' esclusa sotto
    "beszel/data",      # hub Beszel: utenti, sistemi, avvisi
    "unmanic/config",   # regole di compressione (la cartella cache temporanea NON si salva)
    "panel",            # stato del pannello (servizi spenti, ultima copia; in futuro gli utenti)
    "tailscale",        # identita' del server nella rete Tailscale: ripristinarla tiene lo stesso indirizzo .ts.net
    "syncthing",        # identita' e cartelle configurate di Syncthing (i file sincronizzati stanno anche sugli altri dispositivi)
    "romm/assets",      # salvataggi e stati di gioco di RomM (il database e le copertine si rigenerano con una scansione; le ROM NON si salvano qui)
    "romm/config",      # config.yml di RomM
    "copyparty/cfg",    # account e permessi dello scambio file (la cartella «scambio» NON si salva: e' di passaggio)
]
EXCLUDES = [
    "navidrome/data/cache",
    "ntfy/cache.db*",                # messaggi in coda: si rigenerano
    "seerr/config/logs",
    "radarr/config/logs",
    "radarr/config/MediaCover",      # locandine: si riscaricano
    "sonarr/config/logs",
    "sonarr/config/MediaCover",
    "prowlarr/config/logs",
    "qbittorrent/config/qBittorrent/logs",
    "immich/upload/thumbs",          # rigenerabili
    "immich/upload/encoded-video",   # rigenerabili
    "vaultwarden/icon_cache",
    "vaultwarden/tmp",
    "jellyfin/config/log",
    "maintainerr/logs",
    "syncthing/config/index-*",      # database dei file visti: Syncthing lo ricostruisce (se manca la cartella, l'esclusione non fa nulla)
]

_lock = threading.Lock()


class Busy(HTTPException):
    def __init__(self):
        super().__init__(409, "C'è già un'operazione di backup in corso")


@contextmanager
def _archive_write_lock():
    # Stesso inode usato da backup-remoto.sh sul volume persistente del pannello.
    fd = os.open(STATE_FILE.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Busy() from exc
        yield
    finally:
        os.close(fd)


def require_idle(client, *, allow_pending=False):
    """Shared guard: no inspect by ID, including old named and unnamed jobs."""
    if not allow_pending and _load_state().get("retention_pending"):
        raise Busy()
    try:
        rows = client.api.containers(all=True)
    except DockerException as exc:
        raise HTTPException(503, "Impossibile verificare lo stato dei backup") from exc
    for row in rows:
        names = row.get("Names") or []
        labels = row.get("Labels") or {}
        if "/" + JOB_NAME in names or LABEL in labels or labels.get("hs.gate") == "1":
            if row.get("State") not in {"created", "exited"}:
                raise Busy()


def require_eco(client):
    from .core import orchestrator
    if orchestrator.enabled():
        rows = orchestrator.current_inventory() if client is None else orchestrator.inventory(client)
        if any(c.status not in orchestrator.INACTIVE for c in rows.values()):
            raise HTTPException(409, "Prima seleziona Eco e termina le attività applicative.")


def _int_env(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name, "")))
    except ValueError:
        return default


def _cfg() -> dict:
    return {
        "image": os.environ.get("RESTIC_IMAGE") or "restic/restic@sha256:c907f4b76cf63e41517573a37b0319ff78b83db524aac3401a1cf54521d8f2a4",
        "repo": os.environ.get("RESTIC_REPO_DIR", ""),
        "password": os.environ.get("RESTIC_PASSWORD_FILE", ""),
        "data": os.environ.get("HOST_DATA_DIR", ""),
        "photos": os.environ.get("HOST_PHOTOS_DIR", ""),
        "disk": os.environ.get("BACKUP_DISK_DIR", "").strip(),   # vuoto = archivio locale, senza disco da controllare
        "parent": os.environ.get("BACKUP_MOUNT_PARENT", "").strip() or (os.environ.get("HOST_DATA_DIR", "").rstrip("/") + "/backups"),
        "warn_days": _int_env("BACKUP_WARN_DAYS", 14),
        "reserve_gib": _int_env("BACKUP_RESERVE_GIB", 2),
        "include_music": os.environ.get("RESTIC_INCLUDE_MUSIC") == "1",
        "include_media": os.environ.get("RESTIC_INCLUDE_MEDIA") == "1",
        "include_files": os.environ.get("RESTIC_INCLUDE_FILES") == "1",
        "keep": {"last": max(1, _int_env("RESTIC_KEEP_LAST", 1))},
    }


def _host_path(value: str) -> PurePosixPath | None:
    """Percorso assoluto, senza '..' e senza '//' strani; None se non e' accettabile."""
    path = PurePosixPath(value)
    if not value.startswith("/") or ".." in path.parts or str(path) == "/":
        return None
    return path


def _resolve(cfg: dict) -> dict:
    """Dove stanno, VISTI DAL BACKEND, l'archivio e (se c'e') il disco: error dice cosa non torna nel .env."""
    out = {"repo": None, "disk": None, "error": None}
    parent, repo, disk = _host_path(cfg["parent"]), _host_path(cfg["repo"]), (_host_path(cfg["disk"]) if cfg["disk"] else None)
    if parent is None:
        out["error"] = "BACKUP_MOUNT_PARENT non è un percorso assoluto valido"
        return out
    if repo is None:
        out["error"] = "RESTIC_REPO_DIR non è un percorso assoluto valido"
        return out
    if cfg["disk"] and disk is None:
        out["error"] = "BACKUP_DISK_DIR non è un percorso assoluto valido"
        return out
    try:
        out["repo"] = LOCAL_PARENT / repo.relative_to(parent)
        if repo == parent:
            raise ValueError
        if disk is not None:
            out["disk"] = LOCAL_PARENT / disk.relative_to(parent)
            if disk == parent:
                raise ValueError
            if repo == disk:
                raise ValueError
            repo.relative_to(disk)
    except ValueError:
        out["repo"] = out["disk"] = None
        out["error"] = ("RESTIC_REPO_DIR deve stare dentro BACKUP_DISK_DIR, e questo dentro BACKUP_MOUNT_PARENT: rilancia ./src/scripts/backup-disco.sh"
                        if disk is not None else "RESTIC_REPO_DIR deve stare dentro BACKUP_MOUNT_PARENT")
    for path in (out["repo"], out["disk"]):
        if path is None:
            continue
        current = LOCAL_PARENT
        for part in path.relative_to(LOCAL_PARENT).parts:
            current = current / part
            if current.is_symlink():
                return {"repo": None, "disk": None, "error": "Percorso archivio/disco con link simbolici non ammesso"}
    return out


def _disk_present(res: dict) -> bool:
    """Con un disco configurato: c'e' il file marcatore? (Una cartella vuota creata da Docker NON lo ha.)"""
    disk = res["disk"]
    if disk is None:
        return False
    try:
        marker = disk / MARKER
        dev = disk.stat().st_dev
        repo = res["repo"]
        return (not disk.is_symlink() and disk.is_mount()
                and dev != LOCAL_DATA.stat().st_dev
                and marker.is_file() and not marker.is_symlink()
                and marker.stat().st_dev == dev
                and (repo is None or not repo.exists() or repo.stat().st_dev == dev))
    except OSError:
        return False


def _problems(cfg: dict) -> list[str]:
    """Cosa manca per poter usare il backup, in parole che dicono come rimediare."""
    p = []
    if not cfg["repo"]:
        p.append("RESTIC_REPO_DIR non è impostato nel .env")
    else:
        res = _resolve(cfg)
        if res["error"]:
            p.append(res["error"])
        elif res["disk"] is None or _disk_present(res):   # a disco scollegato la cartella e' assente per forza: non e' un errore di configurazione
            if not res["repo"].is_dir():
                p.append("La cartella dell'archivio non esiste" + (" sul disco: rilancia ./src/scripts/backup-disco.sh" if res["disk"] else ": creala e riavvia il backend"))
    if not cfg["password"]:
        p.append("RESTIC_PASSWORD_FILE non è impostato nel .env")
    elif not (LOCAL_PASS.is_file() and LOCAL_PASS.stat().st_size > 0):
        p.append("Il file della passphrase non esiste o è vuoto")
    if not cfg["data"]:
        p.append("HOST_DATA_DIR manca: controlla compose.yaml")
    return p


def _disk_info(cfg: dict) -> dict | None:
    """None = archivio locale. Altrimenti: dove deve stare il disco e se in questo momento c'e'."""
    if not cfg["disk"]:
        return None
    return {"path": cfg["disk"], "present": _disk_present(_resolve(cfg))}


def _require_disk(cfg: dict) -> None:
    info = _disk_info(cfg)
    if info is not None and not info["present"]:
        raise HTTPException(409, f"Il disco di backup non è collegato (lo cerco in {info['path']}): collegalo e riprova")


def _initialized(cfg: dict) -> bool:
    repo = _resolve(cfg)["repo"]
    return repo is not None and (repo / "config").is_file()


def selected_sources(cfg):
    return SOURCES + (["music"] if cfg["include_music"] else []) + (
        ["media/Film", "media/Serie TV"] if cfg["include_media"] else []) + (
        ["scambio", "sync"] if cfg["include_files"] else [])


def _existing_sources(cfg) -> list[str]:
    return [s for s in selected_sources(cfg) if (LOCAL_DATA / s).exists()]


def capacity(cfg):
    repo = _resolve(cfg)["repo"]
    if repo is None or (_disk_info(cfg) is not None and not _disk_present(_resolve(cfg))):
        return None
    try:
        usage = shutil.disk_usage(repo)
        same = repo.stat().st_dev == LOCAL_DATA.stat().st_dev
        reserve = max(cfg["reserve_gib"], _int_env("CORE_RESERVE_DISK_GIB", 20) if same else 0) * 1024**3
        return {"total": usage.total, "available": usage.free, "reserve": reserve,
                "same_filesystem": same, "allowed": usage.free >= reserve}
    except OSError:
        return None


def require_capacity(cfg):
    cap = capacity(cfg)
    if not cap or not cap["allowed"]:
        raise HTTPException(409, "Spazio archivio non verificabile o sotto la riserva minima.")


def _parse_ts(value) -> datetime | None:
    """Data/ora di Docker ('2026-11-07T17:03:12.123456789Z') o ISO: sempre con fuso, frazione di secondo troncata."""
    if not value or not isinstance(value, str):
        return None
    v = value.strip().replace("Z", "+00:00")
    m = re.match(r"^(.*?\.\d{1,6})\d*(.*)$", v)
    if m:
        v = m.group(1) + m.group(2)
    try:
        dt = datetime.fromisoformat(v)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _repo_last_backup(cfg: dict) -> datetime | None:
    """Data dell'ultimo snapshot, dalla data dei file in <archivio>/snapshots (senza avviare restic)."""
    repo = _resolve(cfg)["repo"]
    if repo is None:
        return None
    try:
        newest = max((p.stat().st_mtime for p in (repo / "snapshots").rglob("*") if p.is_file()), default=None)
    except OSError:
        return None
    return datetime.fromtimestamp(newest, tz=timezone.utc) if newest else None


def _remember_last(job: dict | None) -> None:
    """Annota l'ultimo backup riuscito: dopo un'operazione di pulizia il lavoro precedente sparisce, e a disco
    scollegato non c'e' l'archivio da cui leggere la data."""
    if not job or job.get("legacy") or job.get("kind") != "backup" or job.get("result") not in ("ok", "warning"):
        return
    finished = _parse_ts(job.get("finished_at"))
    if finished is None or finished.year < 2000:   # Docker mette 0001-01-01 se non e' ancora finito
        return
    state = _load_state()
    partial = job["result"] == "warning" or bool(state.get("last_job_warnings"))
    key = "last_partial_backup_at" if partial else "last_complete_backup_at"
    known = _parse_ts(state.get(key))
    if known is None or finished > known:
        state[key] = finished.isoformat()
        _save_state(state)


def _last_backup_at(cfg: dict) -> datetime | None:
    state = _load_state()
    cands = [_parse_ts(state.get(key)) for key in (
        "last_backup_at", "last_complete_backup_at", "last_partial_backup_at",
    )]
    info = _disk_info(cfg)
    if info is None or info["present"]:
        cands.append(_repo_last_backup(cfg))
    cands = [c for c in cands if c]
    return max(cands) if cands else None


# ---------- comandi restic ----------

def build_backup_cmd(paths: list[str], photos: bool) -> list[str]:
    # --read-concurrency 2: legge meno file in parallelo (il valore predefinito carica di piu' disco e CPU)
    cmd = ["-r", "/repo", "backup", "--host", HOST_TAG, "--tag", HOST_TAG, "--exclude-caches", "--read-concurrency", "2"]
    for e in EXCLUDES:
        cmd += ["--exclude", f"/source/{e}"]
    cmd += [f"/source/{p}" for p in paths]
    if photos:
        cmd.append("/photos")
    return cmd


def build_forget_cmd(keep: dict) -> list[str]:
    return [
        "-r", "/repo", "forget", "--prune",
        "--host", HOST_TAG, "--tag", HOST_TAG, "--group-by", "host",
        "--keep-last", str(keep["last"]),
    ]


def _env() -> dict:
    # GOMAXPROCS: restic usa al massimo 2 core, il resto resta ai servizi
    return {"RESTIC_PASSWORD_FILE": "/run/restic-pass", "RESTIC_CACHE_DIR": "/cache", "TZ": os.environ.get("TZ") or "UTC", "GOMAXPROCS": "2"}


def _base_volumes(cfg: dict) -> dict:
    return {
        cfg["repo"]: {"bind": "/repo", "mode": "rw"},
        cfg["password"]: {"bind": "/run/restic-pass", "mode": "ro"},
        CACHE_VOLUME: {"bind": "/cache", "mode": "rw"},
    }


# ---------- lavori ----------

def _result(kind: str | None, status: str, code: int | None) -> str:
    if status == "running":
        return "running"
    if status == "exited":
        if code == 0:
            return "ok"
        if code == 3 and kind == "backup":
            return "warning"  # snapshot creato, ma alcuni file non erano leggibili
        return "failed"
    return "failed"


def _job_info(c, cfg=None) -> dict:
    # containers.get() already inspected by name; never reload an old job by ID.
    cfg = _cfg() if cfg is None else cfg
    state = c.attrs["State"]
    kind = c.labels.get("hs.kind")
    conf = c.attrs.get("Config") or {}
    trusted = (c.labels.get("hs.gate") == "1" and conf.get("Image") == cfg["image"]
               and any(m.get("Destination") == "/repo" and m.get("Source") == cfg["repo"]
                       for m in c.attrs.get("Mounts", [])))
    return {
        "legacy": not trusted,
        "kind": kind,
        "status": c.status,
        "result": _result(kind, c.status, state.get("ExitCode")),
        "exit_code": state.get("ExitCode"),
        "started_at": state.get("StartedAt"),
        "finished_at": state.get("FinishedAt"),
    }


def _current_job(client) -> dict | None:
    try:
        return _job_info(client.containers.get(JOB_NAME))
    except NotFound:
        return None


def _vaultwarden_dump(client) -> list[str]:
    """Copia coerente del database di Vaultwarden prima del backup. Se non riesce, il backup parte lo stesso."""
    try:
        c = client.containers.get("vaultwarden")
        if c.status != "running":
            return ["Vaultwarden è fermo: salvo i file così come sono"]
        code = c.exec_run(["/vaultwarden", "backup"]).exit_code
        if code != 0:
            return ["Copia coerente di Vaultwarden non riuscita: salvo i file così come sono"]
    except Exception:  # noqa: BLE001 - e' un passaggio facoltativo
        return ["Vaultwarden non raggiungibile: salvo i file così come sono"]
    return []


def _immich_dump_warnings() -> list[str]:
    uploads = LOCAL_DATA / "immich/upload"
    if not uploads.is_dir():
        return []
    try:
        newest = max((p.stat().st_mtime for p in (uploads / "backups").glob("*.sql.gz") if p.is_file()), default=0)
        if newest and 0 <= datetime.now(timezone.utc).timestamp() - newest <= 48 * 3600:
            return []
    except OSError:
        pass
    return ["Immich: dump del database assente o più vecchio di 48 ore. Verifica i backup automatici."]


def start_job(client, kind: str) -> dict:
    cfg = _cfg()
    with _lock, _archive_write_lock():
        problems = _problems(cfg)
        if problems:
            raise HTTPException(409, "Backup non configurato: " + "; ".join(problems))
        _require_disk(cfg)   # PRIMA di qualunque cosa: senza disco Docker creerebbe il percorso dell'archivio sul disco di sistema
        initialized = _initialized(cfg)
        if kind == "init" and initialized:
            raise HTTPException(409, "L'archivio esiste già")
        if kind != "init" and not initialized:
            raise HTTPException(409, "Prepara prima l'archivio")
        require_idle(client)
        if kind == "backup":
            require_eco(client)
        if kind == "forget":
            raise HTTPException(409, "La pulizia è automatica dopo un backup completo e verificato")
        if kind in {"init", "backup"}:
            require_capacity(cfg)

        warnings: list[str] = []
        with_data = photos = False
        if kind == "init":
            cmd = ["-r", "/repo", "init"]
        elif kind == "backup":
            paths = _existing_sources(cfg)
            photos = bool(cfg["photos"]) and LOCAL_PHOTOS.is_dir()
            if not paths and not photos:
                raise HTTPException(409, "Non c'è ancora nulla da salvare: avvia prima almeno un servizio")
            with_data = bool(paths)
            warnings = (_vaultwarden_dump(client) if "vaultwarden" in paths else []) + _immich_dump_warnings()
            if cfg["photos"] and not photos:
                warnings.append("Foto esterne non disponibili: pulizia automatica saltata")
            cmd = build_backup_cmd(paths, photos)
        else:
            cmd = ["-r", "/repo", "check"] + (["--read-data"] if kind == "check-data" else [])

        vols = _base_volumes(cfg)
        if with_data:
            vols[cfg["data"]] = {"bind": "/source", "mode": "ro"}
        if photos:
            vols[cfg["photos"]] = {"bind": "/photos", "mode": "ro"}

        try:
            previous = client.containers.get(JOB_NAME)
            info = _job_info(previous, cfg)
            if info["status"] not in {"created", "exited"}:
                raise Busy()
            if info["legacy"]:
                raise HTTPException(409, "Vecchio restic_job non autorizzato o di altro archivio: usa retire-restic-job dal terminale.")
            _remember_last(info)
            previous.remove(force=False)
        except NotFound:
            pass
        if kind == "backup":
            state = _load_state()
            state["last_job_warnings"] = warnings
            state.pop("retention_pending", None)
            state.pop("retention_error", None)
            _save_state(state)
        _require_disk(cfg)
        if kind in {"init", "backup", "forget"}:
            require_capacity(cfg)
        try:
            c = client.containers.run(
                cfg["image"], cmd, name=JOB_NAME, detach=True,
                labels={LABEL: "1", "hs.kind": kind}, environment=_env(), volumes=vols,
                use_config_proxy=False,
                network_mode="none",
                cpu_shares=256,  # priorita' bassa: se il server e' occupato i servizi passano avanti (default 1024)
            )
        except APIError as exc:
            raise HTTPException(502, f"Docker: {exc.explanation or exc}")
        # Ispeziona per nome, come richiesto dal Gate. Non fidarti di job legacy.
        job = _current_job(client) if kind == "backup" else _job_info(c)
        if job is None:
            job = _job_info(c)
        if kind == "backup":
            state = _load_state()
            if not warnings and not job["legacy"] and job["started_at"]:
                state["retention_pending"] = {
                    "kind": "backup", "started_at": job["started_at"],
                    "paths": [f"/source/{p}" for p in paths] + (["/photos"] if photos else []),
                }
            else:
                state["retention_error"] = "Pulizia saltata: avvisi sulle origini o job non verificabile"
            _save_state(state)
        return {**job, "warnings": warnings}


def _retention_failure(state: dict, message: str) -> None:
    state.pop("retention_pending", None)
    state["retention_error"] = message
    _save_state(state)


def _safe_to_prune(raw, pending: dict) -> bool:
    """Il nuovo snapshot deve essere l'ultimo e coprire tutte le origini precedenti."""
    data = json.loads(raw)
    if not isinstance(data, list) or not data:
        return False
    times = [_parse_ts(s.get("time")) for s in data]
    if any(t is None for t in times):
        return False
    newest = max(times)
    if times.count(newest) != 1:
        return False
    latest = data[times.index(newest)]
    sid = pending.get("snapshot", "")
    if not re.fullmatch(r"[0-9a-f]{8,64}", sid) or not str(latest.get("id", "")).startswith(sid):
        return False
    if sum(str(s.get("id", "")).startswith(sid) for s in data) != 1:
        return False
    paths = latest.get("paths")
    if not isinstance(paths, list) or not paths or set(paths) != set(pending.get("paths", [])):
        return False
    return all(isinstance(s.get("paths"), list) and set(s["paths"]) <= set(paths) for s in data)


def _advance_retention(client) -> None:
    """Avanza di una fase sotto i lock dei job manuali, senza dipendere dal browser."""
    cfg = _cfg()
    with _lock, _archive_write_lock():
        state = _load_state()
        pending = state.get("retention_pending")
        if not isinstance(pending, dict):
            return
        job = _current_job(client)
        if (not job or job["legacy"] or job["kind"] != pending.get("kind")
                or job["started_at"] != pending.get("started_at")):
            _retention_failure(state, "Pulizia interrotta: job o archivio cambiato. Esegui un nuovo backup.")
            return
        if job["status"] in {"running", "created", "restarting", "paused"}:
            return
        _remember_last(job)
        state = _load_state()
        phase = pending["kind"]
        if job["result"] != "ok" or (phase == "backup" and state.get("last_job_warnings")):
            _retention_failure(state, "Backup, verifica o pulizia non riusciti completamente. Controlla i log; non viene avviata una nuova eliminazione.")
            return
        if phase == "retention-forget":
            state.pop("retention_pending", None)
            state.pop("retention_error", None)
            _save_state(state)
            return
        if phase not in {"backup", "retention-check"}:
            _retention_failure(state, "Fase di pulizia sconosciuta")
            return
        disk = _disk_info(cfg)
        if (disk is not None and not disk["present"]) or _problems(cfg) or not _initialized(cfg):
            return
        require_idle(client, allow_pending=True)
        require_eco(client)
        try:
            previous = client.containers.get(JOB_NAME)
            if phase == "backup":
                # L'ID viene dal log del backup appena completato, non da uno snapshot qualsiasi.
                matches = re.findall(r"(?m)^snapshot ([0-9a-f]{8,64}) saved\s*$", _text(previous.logs(tail=80)))
                if len(matches) != 1:
                    _retention_failure(state, "Pulizia saltata: impossibile identificare il nuovo snapshot")
                    return
                pending["snapshot"] = matches[0]
                kind, cmd = "retention-check", ["-r", "/repo", "check", "--read-data"]
            else:
                # Lettura sotto lock, con la stessa rete isolata e i mount ammessi dal Gate.
                out = client.containers.run(
                    cfg["image"], ["-r", "/repo", "snapshots", "--json", "--host", HOST_TAG, "--tag", HOST_TAG],
                    detach=False, remove=True, stdout=True, stderr=False,
                    environment=_env(), volumes=_base_volumes(cfg), use_config_proxy=False,
                    network_mode="none", labels={LABEL: "1", "hs.kind": "snapshots"},
                )
                if not _safe_to_prune(out, pending):
                    _retention_failure(state, "Pulizia saltata: lo snapshot più recente non copre tutte le origini precedenti o non è identificabile")
                    return
                require_capacity(cfg)
                kind, cmd = "retention-forget", build_forget_cmd(cfg["keep"])
            _require_disk(cfg)
            previous.remove(force=False)
            c = client.containers.run(
                cfg["image"], cmd, name=JOB_NAME, detach=True,
                labels={LABEL: "1", "hs.kind": kind}, environment=_env(), volumes=_base_volumes(cfg),
                use_config_proxy=False, network_mode="none", cpu_shares=256,
            )
            next_job = _current_job(client) or _job_info(c)
            if next_job["legacy"] or next_job["kind"] != kind or not next_job["started_at"]:
                _retention_failure(state, "Pulizia interrotta: fase successiva non verificabile")
                return
            state["retention_pending"] = {**pending, "kind": kind, "started_at": next_job["started_at"]}
            _save_state(state)
        except Exception:
            log.exception("Impossibile completare la fase di retention Restic")
            _retention_failure(state, "Pulizia automatica interrotta: controlla i log ed esegui un nuovo backup")


def start_retention_worker() -> threading.Event:
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            try:
                if _load_state().get("retention_pending"):
                    _advance_retention(get_client())
            except Busy:
                pass
            except Exception:
                log.exception("Controllo retention Restic non riuscito")
            stop.wait(2)

    threading.Thread(target=loop, name="backup-retention", daemon=True).start()
    return stop


class JobRequest(BaseModel):
    kind: Literal["init", "backup", "forget", "check", "check-data"]


@router.post("/jobs", status_code=202, dependencies=[Depends(require_admin)])   # solo l'admin: init, backup, pulizia, controllo
def create_job(req: JobRequest):
    return start_job(get_client(), req.kind)


@router.get("/jobs/current/logs")
def job_logs(tail: int = 60):
    try:
        c = get_client().containers.get(JOB_NAME)
    except NotFound:
        raise HTTPException(404, "Nessuna operazione di backup finora")
    if _job_info(c)["legacy"]:
        return {"logs": "Job precedente non autorizzato: consulta il log localmente e usa retire-restic-job."}
    text = c.logs(tail=max(1, min(tail, 500))).decode(errors="replace")
    return {"logs": text.replace("\r", "\n")}


def _verified_restore(cfg: dict) -> dict | None:
    try:
        value = json.loads((STATE_FILE.parent / "restore-verified.json").read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(value, dict) or value.get("repo") != cfg["repo"]:
        return None
    if not _parse_ts(value.get("at")) or not re.fullmatch(r"[0-9a-f]{8,64}", str(value.get("snapshot", ""))):
        return None
    return {"at": value["at"], "snapshot": value["snapshot"]}


@router.get("/status")
def status():
    cfg = _cfg()
    problems = _problems(cfg)
    job = None
    with _lock:
        try:
            job = _current_job(get_client())
        except Exception:  # noqa: BLE001 - lo stato si mostra anche se Docker non risponde
            pass
        _remember_last(job)
        state = _load_state()
        warnings = state.get("last_job_warnings", [])
        pending = bool(state.get("retention_pending"))
        if pending and job and job["status"] == "exited":
            job = {**job, "result": "running"}
    disk = _disk_info(cfg)
    usable = not problems and (disk is None or disk["present"])
    sources = [{"path": s, "exists": (LOCAL_DATA / s).exists()} for s in selected_sources(cfg)]
    if cfg["photos"]:
        sources.append({"path": "Foto esterne", "exists": LOCAL_PHOTOS.is_dir()})
    last = None if problems else _last_backup_at(cfg)
    complete = None if problems else _parse_ts(state.get("last_complete_backup_at"))
    age = (datetime.now(timezone.utc) - complete).days if complete else None
    initialized = _initialized(cfg) if usable else None   # a disco scollegato non si sa
    return {
        "configured": not problems,
        "problems": problems,
        "initialized": initialized,
        "repo": cfg["repo"] or None,
        "disk": disk,
        "manual_only": True,
        "capacity": capacity(cfg),
        "eco_required": os.environ.get("CORE_EXCLUSIVE_ENABLED") == "1",
        "optional_sources": {"music": cfg["include_music"], "media": cfg["include_media"], "files": cfg["include_files"]},
        "keep": cfg["keep"],
        "retention_pending": pending,
        "retention_error": state.get("retention_error"),
        "last_backup_at": last.isoformat() if last else None,
        "last_complete_backup_at": complete.isoformat() if complete else None,
        "last_partial_backup_at": state.get("last_partial_backup_at") if not problems else None,
        "last_verified_restore": _verified_restore(cfg) if not problems else None,
        "age_days": age,
        "stale": bool(cfg["warn_days"] and not problems and initialized is not False and (age is None or age >= cfg["warn_days"])),
        "warn_days": cfg["warn_days"],
        "job": job,
        "last_job_warnings": warnings,
        "sources": sources,
    }


def _text(value) -> str:
    if isinstance(value, bytes):
        value = value.decode(errors="replace")
    return (value or "").strip()


def parse_snapshots(raw) -> list[dict]:
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        raise HTTPException(502, "Risposta di restic non valida")
    if not isinstance(data, list):
        data = []
    snaps = []
    for s in data:
        summary = s.get("summary") or {}
        snaps.append({
            "id": s.get("short_id") or (s.get("id") or "")[:8],
            "time": s.get("time"),
            "paths": s.get("paths") or [],
            "tags": s.get("tags") or [],
            "added_bytes": summary.get("data_added"),
            "total_bytes": summary.get("total_bytes_processed"),
        })
    snaps.sort(key=lambda x: x["time"] or "", reverse=True)
    return snaps[:20]


@router.get("/snapshots")
def snapshots():
    cfg = _cfg()
    problems = _problems(cfg)
    if problems:
        raise HTTPException(409, "Backup non configurato: " + "; ".join(problems))
    _require_disk(cfg)
    if not _initialized(cfg):
        raise HTTPException(409, "Prepara prima l'archivio")
    client = get_client()
    with _lock, _archive_write_lock():
        _require_disk(cfg)
        require_idle(client)
        try:
            out = client.containers.run(
                cfg["image"], ["-r", "/repo", "snapshots", "--json", "--host", HOST_TAG],
                detach=False, remove=True, stdout=True, stderr=False,
                environment=_env(), volumes=_base_volumes(cfg), use_config_proxy=False,
                network_mode="none", labels={LABEL: "1", "hs.kind": "snapshots"},
            )
        except ContainerError as exc:
            raise HTTPException(502, "Restic non riesce a leggere gli snapshot; verifica archivio e passphrase.") from exc
        except APIError as exc:
            raise HTTPException(502, "Docker Gate ha rifiutato la consultazione Restic.") from exc
    return parse_snapshots(out)


# ---------- stato (ultima copia riuscita) ----------

def _load_state() -> dict:
    try:
        data = json.loads(STATE_FILE.read_text())
        return data if isinstance(data, dict) and data.get("repo") == _cfg()["repo"] else {}
    except (OSError, ValueError):
        return {}


def _save_state(state: dict) -> None:
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({**state, "repo": _cfg()["repo"]}))
        tmp.replace(STATE_FILE)
    except OSError:
        log.warning("Non riesco a salvare lo stato del backup in %s", STATE_FILE)
