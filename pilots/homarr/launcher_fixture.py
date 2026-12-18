"""Disposable role-intersection launcher; no live service addresses or operations."""
from dataclasses import dataclass
from html import escape
import http.client
import json
import re
import secrets
from threading import Lock
from time import monotonic

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse

from release_catalog import GROUPS, ROOT, catalog

_SERVICE_DEFS = catalog(ROOT / "src/backend/app/services.py")
SERVICE_CATEGORIES = {
    sid: title for title, ids in GROUPS for sid in ids
}
SERVICES = {sid: _SERVICE_DEFS[sid]["name"] for sid in SERVICE_CATEGORIES}
HOMARR_COOKIE = "homarr.session-token"
ARRIVAL_COOKIE = "pilot_service_arrival"
ADMIN_OPS = frozenset({"users", "backup", "control", "stats"})
COOKIE_TOKEN = re.compile(r"[A-Za-z0-9._~%=-]{16,512}")


class Tickets:
    def __init__(self):
        self._data = {}
        self._lock = Lock()

    def issue(self, value):
        now = monotonic()
        with self._lock:
            self._data = {k: v for k, v in self._data.items() if v[0] > now}
            if len(self._data) >= 512:
                raise HTTPException(503)
            ticket = secrets.token_urlsafe(32)
            self._data[ticket] = (now + 15, value)
            return ticket

    def take(self, ticket):
        if not ticket or not COOKIE_TOKEN.fullmatch(ticket):
            raise HTTPException(403)
        with self._lock:
            entry = self._data.pop(ticket, None)
        if not entry or entry[0] < monotonic():
            raise HTTPException(403)
        return entry[1]


def session_identity(token, trusted_host):
    if not COOKIE_TOKEN.fullmatch(token):
        raise HTTPException(401)
    # Private pinned upstream. No auto-follow, no forward of browser headers
    # or other cookies, and fail closed on any invalid/unavailable response.
    c = http.client.HTTPConnection("127.0.0.1", 17575, timeout=3)
    try:
        c.request("GET", "/api/auth/session", headers={
            "Host": trusted_host, "X-Forwarded-Host": trusted_host,
            "X-Forwarded-Proto": "https", "Cookie": f"{HOMARR_COOKIE}={token}",
        })
        result = c.getresponse()
        if result.status != 200:
            raise HTTPException(401)
        body = result.read(16385)
        if len(body) > 16384:
            raise HTTPException(502)
        info = json.loads(body)
    except (OSError, http.client.HTTPException, ValueError):
        raise HTTPException(503) from None
    finally:
        c.close()
    if not isinstance(info, dict) or not isinstance(info.get("user"), dict):
        raise HTTPException(401)
    user = info["user"]
    uid, perms = user.get("id"), user.get("permissions")
    if not isinstance(uid, str) or not 1 <= len(uid) <= 128 or not isinstance(perms, list):
        raise HTTPException(401)
    return uid, "admin" in perms


def redirect(url):
    return RedirectResponse(url, status_code=303, headers={
        "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@dataclass
class Launcher:
    trusted_host: str
    panel_origin: str
    accounts: object
    bindings: object

    def __post_init__(self):
        self.launches = Tickets()
        self.arrivals = Tickets()
        self.admin_ops = Tickets()

    def issue_identity(self, req):
        token = req.cookies.get(HOMARR_COOKIE, "")
        uid, admin = session_identity(token, self.trusted_host)
        target = self.bindings.target(uid)
        if target is None:
            raise HTTPException(403)
        # Secret stays only in the bounded, one-use memory ticket; required to re-check
        # the Homarr database session and role. Never serialize or log its contents.
        return (uid, admin, target, token)

    def revalidate(self, req, identity):
        uid, issued_admin, target, token = identity
        principal = self.bindings.current(req.cookies.get(self.accounts.COOKIE))
        if not principal or principal["homarr_id"] != uid or (
            principal["subject"], principal["generation"]) != target:
            raise HTTPException(403)
        current_uid, current_admin = session_identity(token, self.trusted_host)
        # Last possible check immediately before authorizing a synthetic operation.
        latest = self.bindings.current(req.cookies.get(self.accounts.COOKIE))
        if current_uid != uid or not latest or tuple(latest) != tuple(principal):
            raise HTTPException(403)
        return latest, issued_admin and current_admin

    def issue_admin_proof(self, req, op):
        if op not in ADMIN_OPS | {"list"} or req.headers.get("origin") != self.panel_origin:
            raise HTTPException(403)
        identity = self.issue_identity(req)
        if not identity[1] and op != "list":
            raise HTTPException(403)
        return JSONResponse({"proof": self.admin_ops.issue((identity, op))}, headers={
            "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
            "Access-Control-Allow-Origin": self.panel_origin, "Access-Control-Allow-Credentials": "true",
            "Vary": "Origin",
        })

    def require_admin_operation(self, req, user, op):
        if not user or user["id"] is None or user["role"] != "admin":
            raise HTTPException(403)
        if not self.consume_operation(req, user, op):
            raise HTTPException(403)

    def consume_operation(self, req, user, op):
        if not user or user["id"] is None:
            raise HTTPException(401)
        identity, intended_operation = self.admin_ops.take(req.headers.get("x-pilot-admin-proof"))
        if op != intended_operation:
            raise HTTPException(403)
        principal, homarr_admin = self.revalidate(req, identity)
        if principal["id"] != user["id"] or principal["role"] != user["role"]:
            raise HTTPException(403)
        return homarr_admin

    def start(self, req, sid):
        if sid not in SERVICES:
            raise HTTPException(404)
        identity = self.issue_identity(req)
        admin = identity[1]
        # Standard Homarr identities may only reach this explicitly shareable
        # fixture service, even with FastAPI admin credentials.
        if not admin and sid != "jellyfin":
            raise HTTPException(403)
        ticket = self.launches.issue((identity, sid))
        nonce = secrets.token_urlsafe(24)
        action = escape(self.panel_origin + "/api/service-launch/complete", quote=True)
        return HTMLResponse(
            f'<!doctype html><meta charset="utf-8"><title>Avvio servizio</title>'
            f'<form id="handoff" method="post" action="{action}">'
            f'<input type="hidden" name="service" value="{escape(sid, quote=True)}">'
            f'<input type="hidden" name="ticket" value="{escape(ticket, quote=True)}">'
            '<button>Continua</button></form>'
            f'<script nonce="{nonce}">document.getElementById("handoff").submit()</script>',
            headers={"Cache-Control": "no-store", "Referrer-Policy": "origin",
                     "Content-Security-Policy": "default-src 'none'; base-uri 'none'; "
                     f"frame-ancestors 'none'; form-action {self.panel_origin}; script-src 'nonce-{nonce}'"}
        )

    def grants(self, user, admin, sid):
        if not user or user["id"] is None:
            raise HTTPException(401)
        if sid not in SERVICES:
            raise HTTPException(404)
        if sid != "jellyfin" and (not admin or user["role"] != "admin"):
            raise HTTPException(403)
        if user["role"] != "admin" and sid not in self.accounts.grants(user["id"]):
            raise HTTPException(403)

    def complete(self, req, sid, ticket):
        user = self.accounts.current(req.cookies.get(self.accounts.COOKIE))
        if not user:
            raise HTTPException(401)
        identity, target = self.launches.take(ticket)
        if target != sid:
            raise HTTPException(403)
        current, admin = self.revalidate(req, identity)
        self.grants(current, admin, sid)
        nonce = self.arrivals.issue((identity, sid))
        path = f"/api/fixture-service/{sid}"
        response = redirect(self.panel_origin + path)
        response.set_cookie(ARRIVAL_COOKIE, nonce, max_age=15, path=path,
                            secure=True, httponly=True, samesite="strict")
        return response

    def arrival(self, req, sid):
        user = self.accounts.current(req.cookies.get(self.accounts.COOKIE))
        if not user:
            raise HTTPException(401)
        identity, target = self.arrivals.take(req.cookies.get(ARRIVAL_COOKIE))
        if target != sid:
            raise HTTPException(403)
        current, admin = self.revalidate(req, identity)
        self.grants(current, admin, sid)
        response = PlainTextResponse("SYNTHETIC LAUNCH: " + SERVICES[sid], headers={
            "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
        response.delete_cookie(ARRIVAL_COOKIE, path=f"/api/fixture-service/{sid}",
                               secure=True, httponly=True, samesite="strict")
        return response

