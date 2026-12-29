"""Autorizzazione del pannello e compatibilità temporanea prima della migrazione."""

import hashlib
import hmac
import os
import re
import time
from collections import deque
from threading import Lock

from fastapi import HTTPException, Request

from . import accounts

TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{32,128}")
HASH_RE = re.compile(r"[0-9a-f]{64}")
MAX_FAILS = 10
WINDOW_S = 60.0

MAX_TRACKED_CLIENTS = 1024
_fails: dict[str, deque[float]] = {}
_fails_lock = Lock()


def _too_many_failures(key: str, now: float) -> bool:
    with _fails_lock:
        recent = _fails.get(key)
        if recent is None:
            if len(_fails) >= MAX_TRACKED_CLIENTS:
                for client, failures in list(_fails.items()):
                    if now - failures[-1] >= WINDOW_S:
                        del _fails[client]
                if len(_fails) >= MAX_TRACKED_CLIENTS:
                    return True
            recent = _fails[key] = deque()
        while recent and now - recent[0] >= WINDOW_S:
            recent.popleft()
        if len(recent) >= MAX_FAILS:
            return True
        recent.append(now)
        return False


def _expected_digest() -> str | None:
    """None = token non configurato. Configurazione non valida => errore (si chiude, non si apre)."""
    configured = os.environ.get("API_TOKEN_HASH", "").strip()
    if configured:
        algo, _, digest = configured.partition(":")
        if algo != "sha256" or not HASH_RE.fullmatch(digest):
            raise HTTPException(503, "API_TOKEN_HASH non valido: rigenera con src/scripts/gen-api-token.sh")
        return digest
    legacy = os.environ.get("API_TOKEN", "")
    if legacy:
        return hashlib.sha256(legacy.encode()).hexdigest()
    return None


def _client_key(request: Request) -> str:
    # X-Real-IP lo imposta nginx (che sovrascrive quello del client); il backend non e' pubblicato.
    return request.headers.get("x-real-ip") or (request.client.host if request.client else "?")


def require_token(request: Request) -> None:
    if request.url.path == "/api/health":
        return
    expected = _expected_digest()
    if expected is None:
        raise HTTPException(503, "Token non configurato: esegui src/scripts/gen-api-token.sh")

    given = request.headers.get("x-api-token", "")
    ok = bool(TOKEN_RE.fullmatch(given)) and hmac.compare_digest(
        hashlib.sha256(given.encode()).hexdigest(), expected
    )
    if ok:
        return  # un token valido passa sempre: indovinarlo e' impossibile (256 bit), il limite serve contro il rumore

    if _too_many_failures(_client_key(request), time.monotonic()):
        raise HTTPException(429, "Troppi tentativi, riprova tra un minuto", headers={"Retry-After": "60"})
    raise HTTPException(401, "Token mancante o errato")


def check_browser_write(request):
    if request.headers.get("x-homeserver-request") != "1":
        raise HTTPException(403, "Richiesta del pannello non valida")


def require_access(request: Request):
    path = request.url.path
    method = request.method
    if path == "/api/health":
        return
    if path == "/api/session/login" and method == "POST":
        check_browser_write(request)
        return

    user = accounts.current(request.cookies.get(accounts.COOKIE))
    if user is None:
        if not accounts.admin_exists():
            legacy_configured = os.environ.get("API_TOKEN_HASH") or os.environ.get("API_TOKEN")
            if path != "/api/session/logout" and not path.startswith("/api/users") and (
                request.headers.get("x-api-token") or legacy_configured
            ):
                require_token(request)
                request.state.user = {"id": None, "username": "admin", "role": "admin"}
                return
            if path != "/api/session" and not legacy_configured:
                raise HTTPException(503, "Crea l’account admin dal terminale del server.")
        raise HTTPException(401, "Accedi al pannello")

    request.state.user = user
    if method not in ("GET", "HEAD", "OPTIONS"):
        check_browser_write(request)
    if user["role"] == "admin":
        return
    if (method == "GET" and path in {"/api/session", "/api/services"}) or (
        method == "POST" and path == "/api/session/logout"
    ):
        return
    raise HTTPException(403, "Operazione riservata all’amministratore")


def require_admin(request: Request):
    if not getattr(request.state, "user", None) or request.state.user["role"] != "admin":
        raise HTTPException(403, "Operazione riservata all’amministratore")


def check_password(request, username, password):
    if _too_many_failures("password:" + _client_key(request), time.monotonic()):
        raise HTTPException(429, "Troppi tentativi. Attendi un minuto.", headers={"Retry-After": "60"})
    return accounts.verify_password(username, password)
