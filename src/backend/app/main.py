from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, closing, contextmanager
from threading import Lock

import logging
import os
from pathlib import Path
from typing import Literal
import sqlite3
import time

import anyio.to_thread

from docker.errors import DockerException, NotFound
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import access, accounts, backup, desired, login_history, stats, tailscale
from .auth import _client_key, _too_many_failures, require_access
from .dockerutil import get_client as _client
from .services import DEPENDENCIES, HEALTH_PROVIDERS, MODES, SERVICES, operation_batches


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Le funzioni sincrone girano in un pool di thread (40 di serie). Il client Docker condiviso ha 16 connessioni
    # (dockerutil.py): piu' thread di cosi' resterebbero solo in coda sulla stessa connessione.
    anyio.to_thread.current_default_thread_limiter().total_tokens = 16
    retention_stop = backup.start_retention_worker()
    try:
        yield
    finally:
        retention_stop.set()


app = FastAPI(
    title="Homeserver API",
    version="0.5.0",
    dependencies=[Depends(require_access)],
    lifespan=lifespan,
)
app.include_router(access.router)
app.include_router(tailscale.router)
app.include_router(backup.router)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    if request.method == "POST" and request.url.path in {"/api/session/login", "/api/users", "/api/host/reboot"}:
        return JSONResponse({"detail": "Controlla i campi inseriti."}, status_code=422)
    return await request_validation_exception_handler(request, exc)


def _snapshot(client) -> dict[str, str]:
    """Stato di tutti i container con UNA sola chiamata a Docker (prima ne serviva una per container)."""
    try:
        rows = client.api.containers(all=True)
    except DockerException as exc:
        raise HTTPException(503, f"Docker non raggiungibile: {exc}")
    states: dict[str, str] = {}
    for row in rows:
        for n in row.get("Names") or []:
            states[n.lstrip("/")] = row.get("State") or "unknown"
    return states


def _service_status(states: dict[str, str], sid: str) -> dict:
    meta = SERVICES[sid]
    optional = set(meta.get("optional", ()))
    # un container opzionale che non esiste (per esempio gluetun senza VPN) non conta: ne' nell'elenco ne' nello stato del gruppo
    containers = [{"name": n, "status": states.get(n, "not_created")} for n in meta["containers"]
                  if not (n in optional and n not in states)]
    statuses = {c["status"] for c in containers}
    if statuses == {"running"}:
        overall = "running"
    elif statuses <= {"not_created"}:
        overall = "not_created"
    elif "running" in statuses:
        overall = "partial"
    else:
        overall = "stopped"
    return {
        "id": sid,
        "name": meta["name"],
        "description": meta["description"],
        "scheme": meta["scheme"],
        "url_port": meta["url_port"],
        "path": meta.get("path", ""),
        "ts_only": meta.get("ts_only", False),
        "group": meta.get("group", ""),
        "can_stop": meta.get("allow_stop", True),
        "status": overall,
        "containers": containers,
    }


def _get_or_404(sid: str):
    if sid not in SERVICES:
        raise HTTPException(404, f"Servizio sconosciuto: {sid}")


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/session")
def session(request: Request):
    return _public_user(request.state.user)


@app.post("/api/session")
def login():
    try:
        login_history.daily_counts(record=True)
    except sqlite3.Error:
        logging.getLogger(__name__).warning("Storico accessi non scrivibile", exc_info=True)
    return {"ok": True}


def _public_user(user):
    return {"username": user["username"], "role": user["role"]}


class Credentials(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(min_length=1, max_length=128)


class StandardUser(Credentials):
    services: list[str] = Field(max_length=len(accounts.ASSIGNABLE))


def _check_password(request, username, password):
    if _too_many_failures("password:" + _client_key(request), time.monotonic()):
        raise HTTPException(429, "Troppi tentativi. Attendi un minuto.", headers={"Retry-After": "60"})
    return accounts.verify_password(username, password)


@app.post("/api/session/login")
def login_with_password(body: Credentials, request: Request, response: Response):
    if not accounts.admin_exists():
        raise HTTPException(503, "Crea l’account admin dal terminale del server.")
    user = _check_password(request, body.username, body.password)
    token = accounts.new_session(user) if user else None
    if not token:
        raise HTTPException(401, "Username o password non validi")
    accounts.logout(request.cookies.get(accounts.COOKIE))
    response.set_cookie(accounts.COOKIE, token, max_age=accounts.SESSION_SECONDS,
                        secure=True, httponly=True, samesite="strict", path="/api")
    login()
    return _public_user(user)


@app.post("/api/session/logout", status_code=204)
def logout(request: Request, response: Response):
    accounts.logout(request.cookies.get(accounts.COOKIE))
    response.delete_cookie(accounts.COOKIE, path="/api", secure=True, httponly=True, samesite="strict")


@app.get("/api/users")
def list_users():
    return {
        "users": accounts.list_standard(),
        "services": [{"id": sid, "name": SERVICES[sid]["name"]} for sid in SERVICES if sid in accounts.ASSIGNABLE],
    }


@app.post("/api/users", status_code=201)
def create_user(body: StandardUser):
    try:
        accounts.save_user(body.username, body.password, services=body.services)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "Username già in uso") from exc
    return {"username": accounts.normalize_username(body.username)}


@app.delete("/api/users/{username}", status_code=204)
def delete_user(username: str):
    if not accounts.delete_standard(username):
        raise HTTPException(404, "Account standard sconosciuto")


@app.get("/api/session/history")
def session_history():
    try:
        return login_history.daily_counts()
    except sqlite3.Error as exc:
        raise HTTPException(503, "Storico accessi non disponibile") from exc


@app.get("/api/services")
def list_services(request: Request):
    user = request.state.user
    if user["role"] == "standard":
        granted = accounts.grants(user["id"])
        if not granted:
            return []
        states = _snapshot(_client())
        return [
            {**_service_status(states, sid), "containers": [], "can_stop": False}
            for sid in SERVICES if sid in granted
        ]
    states = _snapshot(_client())
    return [_service_status(states, sid) for sid in SERVICES]


@app.get("/api/stats")
def get_stats():
    """Risorse del server e dei servizi (CPU, RAM, dischi, tempo di attivita', salute)."""
    return stats.collect(_client())


@app.get("/api/services/{sid}")
def get_service(sid: str):
    _get_or_404(sid)
    return _service_status(_snapshot(_client()), sid)


_operation_lock = Lock()
HEALTH_WAIT_S = 30.0


@contextmanager
def _exclusive_operation():
    if not _operation_lock.acquire(blocking=False):
        raise HTTPException(409, "Un'altra operazione sui servizi è in corso")
    try:
        yield
    finally:
        _operation_lock.release()


def _wait_healthy(container, name):
    """Aspetta solo i provider che Compose richiede healthy, con un limite finito."""
    deadline = time.monotonic() + HEALTH_WAIT_S
    while True:
        container.reload()
        health = (container.attrs.get("State") or {}).get("Health", {}).get("Status")
        if health == "healthy":
            return
        if time.monotonic() >= deadline:
            raise HTTPException(502, f"{name}: healthcheck non pronto; riprova dopo aver verificato i log")
        time.sleep(0.5)


def _act(sid: str, action: str, container: str | None = None):
    _get_or_404(sid)
    meta = SERVICES[sid]
    if action != "start" and not meta.get("allow_stop", True):
        raise HTTPException(
            409,
            f"{meta['name']} non si ferma dal pannello: se ti stai collegando tramite quel servizio "
            "perderesti l'accesso. Usa il terminale sul server.",
        )
    if container is not None and container not in meta["containers"]:
        raise HTTPException(404, "Container sconosciuto per questo servizio")
    with _exclusive_operation():
        client = _client()
        # Verifica l'esistenza di tutti i container prima di modificare il gruppo.
        containers = {}
        for name in ([container] if container is not None else meta["containers"]):
            try:
                containers[name] = client.containers.get(name)
            except NotFound:
                if container is None and name in meta.get("optional", ()):
                    continue
                profile = f"--profile {meta['compose_profile']} " if meta.get("compose_profile") else ""
                raise HTTPException(409, f"Container '{name}' non esiste: avvia prima con docker compose {profile}up -d")
            except DockerException as exc:
                raise HTTPException(502, f"Operazione {action} non riuscita per {name}: {exc}") from exc

        # Riavviare un gruppo significa prima fermare i dipendenti, poi riavviare
        # i provider. Per un singolo container resta il restart Docker originale.
        actions = ("stop", "start") if action == "restart" and len(containers) > 1 else (action,)
        for step in actions:
            for batch in operation_batches(containers, step):
                # Prima avvia tutti i provider indipendenti, poi verifica la loro salute.
                for name in batch:
                    try:
                        getattr(containers[name], step)()
                    except DockerException as exc:
                        raise HTTPException(502, f"Operazione {step} non riuscita per {name}: {exc}") from exc
                    desired.record([name], step)
                if step == "start":
                    for name in batch:
                        if name in HEALTH_PROVIDERS and any(name in DEPENDENCIES.get(n, ()) for n in containers):
                            try:
                                _wait_healthy(containers[name], name)
                            except DockerException as exc:
                                raise HTTPException(502, f"Healthcheck non riuscito per {name}: {exc}") from exc
        return _service_status(_snapshot(client), sid)


@app.post("/api/services/{sid}/start")
def start(sid: str):
    return _act(sid, "start")


@app.post("/api/services/{sid}/stop")
def stop(sid: str):
    return _act(sid, "stop")


@app.post("/api/services/{sid}/restart")
def restart(sid: str):
    return _act(sid, "restart")


@app.post("/api/services/{sid}/containers/{name}/{action}")
def container_action(sid: str, name: str, action: Literal["start", "stop", "restart"]):
    return _act(sid, action, container=name)


@app.get("/api/services/{sid}/containers/{name}/logs")
def container_logs(sid: str, name: str, tail: int = Query(200, ge=1, le=200)):
    _get_or_404(sid)
    if name not in SERVICES[sid]["containers"]:
        raise HTTPException(404, "Container sconosciuto per questo servizio")
    chunks = bytearray()
    limit = 128 * 1024
    truncated = False
    try:
        with closing(_client().api.logs(name, timestamps=True, tail=tail, stream=True, follow=False)) as stream:
            for chunk in stream:
                remaining = limit - len(chunks)
                chunks.extend(chunk[:remaining])
                if len(chunk) > remaining:
                    truncated = True
                    break
    except NotFound as exc:
        raise HTTPException(404, "Container non ancora creato") from exc
    except DockerException as exc:
        raise HTTPException(502, "Impossibile leggere i log del container") from exc
    return {"text": chunks.decode("utf-8", errors="replace"), "truncated": truncated}


_REBOOT_REQUEST = Path("/data/panel/reboot.request")


@app.get("/api/host/reboot")
def reboot_status():
    return {"enabled": os.environ.get("PANEL_HOST_REBOOT") == "1"}


class RebootConfirmation(BaseModel):
    password: str = Field(min_length=1, max_length=128)


@app.post("/api/host/reboot", status_code=202)
def request_reboot(request: Request, body: RebootConfirmation | None = None):
    if not reboot_status()["enabled"]:
        raise HTTPException(409, "Riavvio host disabilitato")
    user = request.state.user
    if user["id"] is not None and (body is None or not _check_password(request, user["username"], body.password)):
        raise HTTPException(403, "Password di conferma non valida")
    try:
        _REBOOT_REQUEST.touch(mode=0o600, exist_ok=False)
    except FileExistsError as exc:
        raise HTTPException(409, "Riavvio già richiesto") from exc
    except OSError as exc:
        raise HTTPException(503, "Impossibile registrare la richiesta di riavvio") from exc
    logging.getLogger(__name__).warning("Riavvio del server richiesto da %s", user["username"])
    return {"accepted": True}


# ---------------------------------------------------------------- modalita'
@app.get("/api/modes")
def list_modes():
    """Le modalita' definite in services.py (nessuna chiamata a Docker: lo stato "attiva" lo ricava il pannello dai servizi)."""
    return [
        {"id": mid, "name": m["name"], "description": m["description"], "action": m["action"], "services": m["services"]}
        for mid, m in MODES.items()
    ]


@app.post("/api/modes/{mid}/apply")
def apply_mode(mid: str):
    """Applica la modalità a lotti di dipendenze, fino a quattro container in parallelo."""
    if mid not in MODES:
        raise HTTPException(404, f"Modalita' sconosciuta: {mid}")
    with _exclusive_operation():
        return _apply_mode(mid)


def _apply_mode(mid: str):
    mode = MODES[mid]
    action = mode["action"]
    client = _client()
    targets = []
    optional = set()
    for sid in mode["services"]:
        meta = SERVICES[sid]
        if action == "stop" and not meta.get("allow_stop", True):
            continue
        targets.extend(meta["containers"])
        optional.update(meta.get("optional", ()))
    selected = set(targets)
    skipped = set()

    def one(name):
        try:
            # Una dipendenza opzionale assente (Gluetun) non blocca qBittorrent.
            if action == "start" and (set(DEPENDENCIES.get(name, ())) & (skipped - optional)):
                return name, "skipped"
            c = client.containers.get(name)
            getattr(c, action)()
            desired.record([name], action)
            if action == "start" and name in HEALTH_PROVIDERS and any(name in DEPENDENCIES.get(n, ()) for n in selected):
                _wait_healthy(c, name)
            return name, "ok"
        except NotFound:
            return name, "skipped"
        except (DockerException, HTTPException) as exc:
            detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
            return name, f"error: {detail}"

    results = []
    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="mode") as pool:
        for batch in operation_batches(targets, action):
            current = list(pool.map(one, batch))
            results.extend(current)
            skipped.update(n for n, r in current if r == "skipped")
            errors = [f"{n} ({r[7:]})" for n, r in current if r.startswith("error")]
            if errors:
                raise HTTPException(502, "Operazione parziale; lotti successivi non eseguiti: " + ", ".join(errors))
    states = _snapshot(client)
    return {
        "mode": mid,
        "skipped": [n for n, r in results if r == "skipped"],
        "services": [_service_status(states, sid) for sid in SERVICES],
    }
