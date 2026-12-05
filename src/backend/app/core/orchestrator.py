"""Pilota esclusivo: una transizione esplicita, senza creazione o rimozione di container."""
import hashlib
import json
import logging
import os
from pathlib import Path
import tempfile
import threading
import time
import uuid

from docker.errors import DockerException, NotFound
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field, StrictBool

from .. import backup, desired
from ..auth import require_admin
from ..dockerutil import get_client
from . import events, resources, vpn
from .registry import MANAGED_GROUPS, MANAGED_NAMES, MODULES, RETIRED_GROUPS, RETIRED_NAMES, UNMANAGED_GROUPS

router = APIRouter(prefix="/api/core", tags=["core"], dependencies=[Depends(require_admin)])
LOG = logging.getLogger(__name__)
STATE = Path("/data/panel/core-transition.json")
LOCK = threading.Lock()
# Un solo processo uvicorn (Dockerfile attuale). Il lock protegge le transizioni via API,
# non i comandi Docker esterni. Nessun replay automatico dopo un crash.
ACTIVE = {"running", "restarting", "paused", "removing"}
INACTIVE = {"created", "exited"}


def enabled():
    return os.environ.get("CORE_EXCLUSIVE_ENABLED") == "1"


def guard_legacy(sid=None):
    if sid in RETIRED_GROUPS:
        raise HTTPException(404, "Servizio ritirato dal Core")
    if vpn.required() and (sid is None or sid == "download"):
        raise HTTPException(409, "VPN obbligatoria: usa la pagina Moduli del Core.")
    if enabled() and (sid is None or sid in MANAGED_GROUPS):
        raise HTTPException(409, "Modalità esclusiva: usa la pagina Moduli del Core.")


def read_job():
    try:
        return json.loads(STATE.read_text())
    except FileNotFoundError:
        return None


def write_job(job):
    fd, tmp = tempfile.mkstemp(prefix=".core-", dir=STATE.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(job, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, STATE)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def record_event(job):
    try:
        events.record_transition(job)
    except Exception:
        # L'audit non deve cambiare il risultato Docker già registrato.
        LOG.exception("Evento della transizione non registrato")


def recover():
    if enabled():
        job = read_job()
        if job and job["state"] == "running":
            interrupted = {**job, "state": "interrupted", "error": "Core riavviato: verificare lo stato reale prima di riprovare."}
            write_job(interrupted)
            record_event(interrupted)


def inventory(client):
    result = {}
    for name in sorted(MANAGED_NAMES | set(RETIRED_NAMES)):
        try:
            c = client.containers.get(name)
        except NotFound:
            continue
        if c.labels.get("com.docker.compose.project") != os.environ.get("CORE_COMPOSE_PROJECT", "homeserver"):
            raise HTTPException(409, f"Container {name} non appartenente al progetto atteso.")
        result[name] = c
    return result


def describe(containers):
    rows = []
    for sid, module in MODULES.items():
        states = {name: containers[name].status if name in containers else "not_created"
                  for name in module.containers}
        required = set(module.containers) - module.optional
        present = [v for k, v in states.items() if k not in module.optional or k in containers]
        rows.append({"id": sid, "name": module.name, "containers": states,
                     "installed": required <= containers.keys(),
                     "active": any(v not in INACTIVE for v in present if v != "not_created"),
                     "running": bool(present) and all(v == "running" for v in present)})
    return rows


def plan(containers, target):
    if target != "eco" and target not in MODULES:
        raise HTTPException(404, "Modulo sconosciuto")
    if target != "eco":
        m = MODULES[target]
        missing = [n for n in m.containers if n not in containers and n not in m.optional]
        if missing:
            raise HTTPException(409, "Modulo non predisposto: " + ", ".join(missing))
    if target == "download":
        vpn.require_preflight(containers)
    stop = [n for sid, m in MODULES.items() if sid != target
            for n in reversed(m.containers) if n in containers]
    # Eventuali vecchi Plex/RomM sono inclusi nel piano di arresto, mai in avvio.
    stop.extend(n for n in RETIRED_NAMES if n in containers)
    start = [] if target == "eco" else [n for n in MODULES[target].containers if n in containers]
    # Stato sconosciuto, dead o in rimozione: non fare ipotesi e non avviare altri moduli.
    for name in stop + start:
        if containers[name].status not in INACTIVE | {"running", "restarting"}:
            raise HTTPException(409, f"Stato non gestibile di {name}: {containers[name].status}")
    signature = json.dumps([target, sorted((n, c.id, c.status) for n, c in containers.items())],
                           separators=(",", ":"))
    return {"target": target, "stop": [n for n in stop if containers[n].status not in INACTIVE],
            "keep_stopped": stop, "start": start,
            "plan_id": hashlib.sha256(signature.encode()).hexdigest()}


def remember(name, action):
    desired.record_strict([name], action)


def wait_running(container, timeout=180):
    deadline = time.monotonic() + timeout
    while True:
        container.reload()
        health = container.attrs.get("State", {}).get("Health", {}).get("Status")
        if container.status == "running" and health in (None, "healthy"):
            return
        if container.status in {"dead", "exited", "removing"} or health == "unhealthy" or time.monotonic() >= deadline:
            raise RuntimeError(f"{container.name}: avvio o controllo di salute non riuscito")
        time.sleep(1)


def require_backup_idle(client):
    """Usa il riepilogo Docker, senza reload per ID di job Restic legacy.

    I job creati prima del Gate (o con una diversa immagine Restic) possono
    essere rifiutati da inspect per ID. Non occorre leggerne Config, log o
    mount per sapere se sono attivi. In caso di errore non si commuta.
    """
    try:
        rows = client.api.containers(all=True)
    except DockerException as exc:
        raise HTTPException(503, "Impossibile verificare lo stato dei backup: transizione annullata") from exc
    for row in rows:
        names = row.get("Names") or []
        labels = row.get("Labels") or {}
        if "/" + backup.JOB_NAME in names or backup.LABEL in labels:
            if row.get("State") not in INACTIVE:
                raise HTTPException(409, "Backup in corso o non in stato sicuro")


def execute(client, target, expected_plan=None):
    """Preflight completo, arresto in ordine inverso e verifica prima dell'avvio.
    Un errore interrompe la sequenza; non si riavviano automaticamente altri moduli.
    """
    with backup._archive_write_lock():
        require_backup_idle(client)
        containers = inventory(client)
        p = plan(containers, target)
        if expected_plan is not None and p["plan_id"] != expected_plan:
            raise HTTPException(409, "Il piano è cambiato: consultalo e confermalo di nuovo")
        for name in p["keep_stopped"]:
            c = containers[name]
            c.reload()
            if c.status not in INACTIVE:
                c.stop(timeout=30)
                c.reload()
            if c.status not in INACTIVE:
                raise RuntimeError(f"{name}: arresto non confermato")
            remember(name, "stop")
        # Verifica di nuovo anche i container eventualmente comparsi durante l'arresto.
        containers = inventory(client)
        rechecked = plan(containers, target)
        if rechecked["stop"]:
            raise RuntimeError("Un altro modulo è ancora attivo: avvio annullato")
        if rechecked["start"] != p["start"]:
            raise RuntimeError("L'inventario del modulo è cambiato durante l'arresto")
        # Valutazione DOPO aver liberato le risorse degli altri moduli.
        # Non è una garanzia contro OOM: non riserva RAM a livello kernel.
        if any(containers[n].status in INACTIVE for n in p["start"]):
            resources.admit(target)
        for name in p["start"]:
            c = containers[name]
            c.reload()
            if target == "download" and name == "qbittorrent":
                if "gluetun" in containers:
                    containers["gluetun"].reload()
                vpn.require_ready(containers)
            if c.status in INACTIVE:
                c.start()
            wait_running(c)
            remember(name, "start")
        final = inventory(client)
        if target == "download":
            vpn.require_ready(final, traffic=True)
        result = describe(final)
        active = [m["id"] for m in result if m["active"]]
        retired_active = any(n in final and final[n].status not in INACTIVE for n in RETIRED_NAMES)
        if (retired_active or active != ([] if target == "eco" else [target])
                or (target != "eco" and not any(m["id"] == target and m["running"] for m in result))):
            raise RuntimeError("Stato finale non esclusivo: controllare i moduli")
        return result


def run_transition(job):
    try:
        execute(get_client(), job["target"], job["plan_id"])
        job = {**job, "state": "completed"}
    except HTTPException as exc:
        job = {**job, "state": "failed", "error": str(exc.detail)}
    except Exception:
        LOG.exception("Transizione Core non riuscita")
        job = {**job, "state": "failed", "error": "Transizione interrotta. Verifica lo stato reale dei container e i log del backend."}
    finally:
        try:
            finished = {**job, "finished_at": time.time()}
            write_job(finished)
            record_event(finished)
        finally:
            LOCK.release()


def current_inventory():
    try:
        return inventory(get_client())
    except DockerException as exc:
        raise HTTPException(503, "Inventario Docker non disponibile") from exc


@router.get("")
def status():
    containers = current_inventory()
    rows = describe(containers)
    retired_active = [n for n in RETIRED_NAMES if n in containers and containers[n].status not in INACTIVE]
    active = [m["id"] for m in rows if m["active"]]
    return {"enabled": enabled(), "modules": rows, "active": active,
            "conflict": len(active) > 1 or bool(retired_active), "busy": LOCK.locked(),
            "retired_active": retired_active,
            "unmanaged": sorted(UNMANAGED_GROUPS), "last_job": read_job(),
            "resources": {"sample": resources.sample(), "policy": resources.policy()}}


@router.get("/plan/{target}")
def preview(target: str):
    return plan(current_inventory(), target)


class Confirmation(BaseModel):
    confirm: StrictBool = False
    plan_id: str = Field(pattern=r"^[0-9a-f]{64}$")


@router.post("/switch/{target}", status_code=202)
def switch(target: str, body: Confirmation, background: BackgroundTasks):
    if not enabled():
        raise HTTPException(409, "Pilota esclusivo disabilitato")
    if not body.confirm:
        raise HTTPException(409, "Conferma esplicita necessaria: controlla prima le attività in corso")
    if not LOCK.acquire(blocking=False):
        raise HTTPException(409, "Transizione già in corso")
    try:
        p = plan(current_inventory(), target)
        if p["plan_id"] != body.plan_id:
            raise HTTPException(409, "Il piano è cambiato: consultalo e confermalo di nuovo")
        job = {"id": uuid.uuid4().hex, "target": target, "plan_id": body.plan_id,
               "state": "running", "started_at": time.time()}
        write_job(job)
        background.add_task(run_transition, job)
        return job
    except BaseException:
        LOCK.release()
        raise
