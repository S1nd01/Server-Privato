"""Fail-closed Homarr gate for the native FastAPI controls (opt-in)."""
from asyncio import sleep
from concurrent.futures import TimeoutError
from hashlib import sha256
import http.client
import json
import os
import re
import secrets
import sqlite3
from threading import BoundedSemaphore, Lock
from time import monotonic, time
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from . import accounts

router = APIRouter(include_in_schema=False)
COOKIE = "homarr.session-token"
SAFE_COOKIE = re.compile(r"[A-Za-z0-9._~%=-]{16,512}", re.ASCII)
PANEL_COOKIE = re.compile(r"[A-Za-z0-9_-]{43}", re.ASCII)
TICKET = re.compile(r"[A-Za-z0-9_-]{43}", re.ASCII)
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.ASCII)
ID = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}"
ARTIFACTS = {"/controls/", "/controls/widget.css", "/controls/runtime.js",
             "/controls/management.js", "/controls/metrics.js"}
LOGIN = {("POST", "/api/session/login"), ("POST", "/api/session/logout"),
         ("GET", "/api/session")}
ADMIN_GET = frozenset({
    "/api/access", "/api/tailscale/status", "/api/stats", "/api/session/history",
    "/api/host/reboot", "/api/modes", "/api/backup/status", "/api/backup/snapshots",
    "/api/users",
})
ADMIN_POST = frozenset({"/api/host/reboot", "/api/backup/jobs", "/api/users"})
PROOF_PATH = "/__launch/proof"
INTERNAL = ("homarr", 7575)  # only the fixed private Compose DNS name; no caller input
_read_slots = BoundedSemaphore(4)
_lock = Lock()
_proofs = {}


def enabled():
    return os.environ.get("HOMARR_BRIDGE_ENABLED") == "1"


def setup():
    pairs = []
    for key in ("HOMARR_ORIGIN", "HOMARR_CONTROLS_WIDGET_ORIGIN"):
        origin = os.environ.get(key, "")
        u = urlsplit(origin)
        host = u.hostname or ""
        parts = host.split(".")
        if origin != "https://" + host or len(parts) < 3 or parts[-1].isdigit() or len(host) > 253 or not all(
            LABEL.fullmatch(part) for part in parts
        ):
            raise ValueError("Expected an exact HTTPS DNS origin on port 443")
        pairs.append((origin, host))
    if pairs[0] == pairs[1]:
        raise ValueError("Homarr and controls origins must be distinct")
    return pairs


def allowed(method, target):
    """Return required role; exact route, method and bounded query only."""
    if not target.startswith("/") or len(target) > 180:
        return None
    path, sep, query = target.partition("?")
    if sep and not (method == "GET" and re.fullmatch(r"tail=(?:[1-9]|[1-9][0-9]|1[0-9]{2}|200)", query)):
        return None
    if method == "GET" and (path == "/api/backup/jobs/current/logs" or
            re.fullmatch(rf"/api/services/{ID}/containers/{ID}/logs", path)):
        return "admin"
    if sep:
        return None
    if method == "GET" and path == "/api/services":
        return "matched"
    if method == "GET" and (path in ADMIN_GET or re.fullmatch(rf"/api/services/{ID}", path)):
        return "admin"
    if method == "POST" and (path in ADMIN_POST or
            re.fullmatch(rf"/api/services/{ID}(?:/containers/{ID})?/(?:start|stop|restart)", path) or
            re.fullmatch(rf"/api/modes/{ID}/apply", path)):
        return "admin"
    if method == "DELETE" and re.fullmatch(r"/api/users/[a-z0-9][a-z0-9._-]{2,31}", path):
        return "admin"
    return None


def actual_target(req):
    path = req.scope["path"]
    raw = req.scope.get("raw_path", b"")
    query = req.scope.get("query_string", b"")
    if not path.isascii() or raw != path.encode() or not query.isascii():
        raise HTTPException(404)
    return path + (("?" + query.decode("ascii")) if query else "")


def _single(req, name):
    values = req.headers.getlist(name)
    return values[0] if len(values) == 1 else ""


def _configuration():
    try:
        return setup()
    except ValueError:
        raise HTTPException(503, "Homarr ingress is not configured") from None


def _check_host(req, expected):
    if _single(req, "host") != expected:
        raise HTTPException(421, "Unexpected Host")


def _homarr_user(token, host):
    if not SAFE_COOKIE.fullmatch(token):
        raise HTTPException(401, "Sign in to Homarr")
    if not _read_slots.acquire(blocking=False):
        raise HTTPException(503, "Homarr authorization busy")
    try:
        # No redirects, no arbitrary destination or client forwarding. DNS is
        # reachable only on the dedicated private app network in the overlay.
        c = http.client.HTTPConnection(*INTERNAL, timeout=2)
        try:
            c.request("GET", "/api/auth/session", headers={
                "Host": host, "X-Forwarded-Host": host, "X-Forwarded-Proto": "https",
                "Cookie": f"{COOKIE}={token}", "Accept": "application/json",
            })
            result = c.getresponse()
            if result.status != 200:
                raise HTTPException(401, "Sign in to Homarr")
            raw = result.read(16385)
            if len(raw) > 16384:
                raise HTTPException(503, "Invalid Homarr authorization response")
            obj = json.loads(raw)
        except (OSError, http.client.HTTPException, ValueError, TimeoutError):
            raise HTTPException(503, "Homarr authorization unavailable") from None
        finally:
            c.close()
    finally:
        _read_slots.release()
    user = obj.get("user") if isinstance(obj, dict) else None
    i = user.get("id") if isinstance(user, dict) else None
    perms = user.get("permissions") if isinstance(user, dict) else None
    if not isinstance(i, str) or not 1 <= len(i) <= 128 or not isinstance(perms, list):
        raise HTTPException(401, "Sign in to Homarr")
    return i, "admin" in perms


def _native(token):
    if not PANEL_COOKIE.fullmatch(token or "") or not accounts.DB.is_file():
        return None
    try:
        with accounts.database() as db:
            row = db.execute("""
                SELECT users.id,users.username,users.role,s.subject,s.generation,b.homarr_id
                FROM sessions JOIN users ON users.id=sessions.user_id
                JOIN pilot_subjects s ON s.user_id=users.id
                JOIN pilot_bindings b ON b.subject=s.subject AND b.active=1
                WHERE sessions.digest=? AND sessions.expires>?
            """, (sha256(token.encode()).hexdigest(), int(time()))).fetchone()
    except sqlite3.Error:
        raise HTTPException(503, "Identity bindings unavailable") from None
    return dict(row) if row else None


def _target(uid):
    try:
        with accounts.database() as db:
            row = db.execute("""
                SELECT s.subject,s.generation FROM pilot_subjects s
                JOIN pilot_bindings b ON b.subject=s.subject
                WHERE b.homarr_id=? AND b.active=1
            """, (uid,)).fetchone()
    except sqlite3.Error:
        raise HTTPException(503, "Identity bindings unavailable") from None
    return tuple(row) if row else None


def bump_generation(db, token):
    if not PANEL_COOKIE.fullmatch(token or ""):
        return
    # Called by accounts.logout in the same transaction as native session deletion.
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='pilot_subjects' AND type='table'").fetchone():
        db.execute("""
            UPDATE pilot_subjects SET generation=generation+1 WHERE user_id IN
            (SELECT user_id FROM sessions WHERE digest=? AND expires>?)
        """, (sha256(token.encode()).hexdigest(), int(time())))


def _expire(now):
    for key, item in tuple(_proofs.items()):
        if item[0] <= now:
            _proofs.pop(key)


async def reap_expired_proofs():
    try:
        while True:
            await sleep(2)
            with _lock:
                _expire(monotonic())
    finally:
        with _lock:
            _proofs.clear()


def _mint(record):
    now = monotonic()
    with _lock:
        _expire(now)
        if len(_proofs) >= 512:
            raise HTTPException(503, "Proof store busy")
        secret = secrets.token_urlsafe(32)
        _proofs[secret] = (now + 15, record)
        return secret


def _take(secret):
    if not TICKET.fullmatch(secret):
        raise HTTPException(403, "Homarr proof required")
    with _lock:
        item = _proofs.pop(secret, None)
    if not item or item[0] <= monotonic():
        raise HTTPException(403, "Invalid Homarr proof")
    return item[1]


class ProofRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    method: str = Field(max_length=6)
    target: str = Field(max_length=180)


def _cors(req):
    (_, homarr), (controls, _) = _configuration()
    if not enabled() or actual_target(req) != PROOF_PATH:
        raise HTTPException(404)
    _check_host(req, homarr)
    if _single(req, "origin") != controls:
        raise HTTPException(403)
    return homarr, {
        "Access-Control-Allow-Origin": controls, "Access-Control-Allow-Credentials": "true",
        "Vary": "Origin", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
    }


@router.options(PROOF_PATH)
def preflight(req: Request):
    _, headers = _cors(req)
    if _single(req, "access-control-request-method") != "POST":
        raise HTTPException(403)
    if _single(req, "access-control-request-headers").lower() != "content-type":
        raise HTTPException(403)
    headers.update({"Access-Control-Allow-Methods": "POST", "Access-Control-Allow-Headers": "Content-Type"})
    return Response(status_code=204, headers=headers)


@router.post(PROOF_PATH)
def issue(req: Request, body: ProofRequest):
    homarr, headers = _cors(req)
    needed = allowed(body.method, body.target)
    if not needed:
        raise HTTPException(404)
    token = req.cookies.get(COOKIE, "")
    uid, admin = _homarr_user(token, homarr)
    binding = _target(uid)
    if binding is None or (needed == "admin" and not admin):
        raise HTTPException(403)
    # The opaque ticket stays only in memory; browser never sees Homarr token/ID.
    value = _mint((body.method, body.target, uid, admin, binding, token))
    return JSONResponse({"proof": value}, headers=headers)


def authorize(req):
    target = actual_target(req)
    method = req.method
    if target == "/api/health" and method == "GET":
        return
    (home, homarr), (controls, host) = _configuration()
    if target == PROOF_PATH and method in {"OPTIONS", "POST"}:
        _check_host(req, homarr)
        return
    _check_host(req, host)
    if method == "GET" and target in ARTIFACTS:
        return
    if method not in {"GET", "HEAD", "OPTIONS"} and (
        _single(req, "origin") != controls or _single(req, "x-homeserver-request") != "1"
    ):
        raise HTTPException(403, "Invalid control request")
    panel_cookie = req.cookies.get(accounts.COOKIE)
    if (method, target) in LOGIN:
        if target == "/api/session/login":
            return
        user = accounts.current(panel_cookie)
        if not user:
            raise HTTPException(401, "Sign in to FastAPI")
        req.state.user = user
        return
    needed = allowed(method, target)
    if not needed:
        raise HTTPException(404)
    principal = _native(panel_cookie)
    if not principal:
        raise HTTPException(401, "Native session or identity pairing missing")
    m, t, uid, was_admin, (subject, gen), token = _take(_single(req, "x-homarr-proof"))
    if (method, target) != (m, t) or (uid, subject, gen) != (
            principal["homarr_id"], principal["subject"], principal["generation"]):
        raise HTTPException(403)
    live_id, admin = _homarr_user(token, homarr)
    if live_id != uid or _native(panel_cookie) != principal:
        raise HTTPException(403)
    native_admin = principal["role"] == "admin"
    if (needed == "admin" and not native_admin) or admin != native_admin or admin != was_admin:
        raise HTTPException(403)
    req.state.user = principal
    req.state.homarr_authorized = True
