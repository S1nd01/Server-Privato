"""Disposable role-intersection launcher; no live service addresses or operations."""
from dataclasses import dataclass
import http.client
import json
import re
import secrets
from threading import Lock
from time import monotonic
from urllib.parse import urlencode

from fastapi import HTTPException, Request
from fastapi.responses import PlainTextResponse, RedirectResponse

SERVICES = {"jellyfin": "Jellyfin", "vaultwarden": "Vaultwarden"}
HOMARR_COOKIE = "homarr.session-token"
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


def session_identity(req, trusted_host):
    token = req.cookies.get(HOMARR_COOKIE, "")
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
    name, perms = user.get("name"), user.get("permissions")
    if not isinstance(name, str) or not isinstance(perms, list):
        raise HTTPException(401)
    return name, "admin" in perms


def redirect(url):
    return RedirectResponse(url, status_code=303, headers={
        "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@dataclass
class Launcher:
    trusted_host: str
    panel_origin: str
    accounts: object

    def __post_init__(self):
        self.launches = Tickets()
        self.arrivals = Tickets()

    def start(self, req, sid):
        if sid not in SERVICES:
            raise HTTPException(404)
        name, admin = session_identity(req, self.trusted_host)
        # Standard Homarr identities may only reach this explicitly shareable
        # fixture service, even with FastAPI admin credentials.
        if not admin and sid != "jellyfin":
            raise HTTPException(403)
        ticket = self.launches.issue((name, admin, sid))
        return redirect(self.panel_origin + "/api/services?" + urlencode({"open": sid, "ticket": ticket}))

    def grants(self, user, admin, sid):
        if not user or user["id"] is None:
            raise HTTPException(401)
        if sid not in SERVICES:
            raise HTTPException(404)
        if sid != "jellyfin" and (not admin or user["role"] != "admin"):
            raise HTTPException(403)
        if user["role"] != "admin" and sid not in self.accounts.grants(user["id"]):
            raise HTTPException(403)

    def complete(self, req, user, sid, ticket):
        name, admin, target = self.launches.take(ticket)
        if user["username"] != name or target != sid:
            raise HTTPException(403)
        self.grants(user, admin, sid)
        nonce = self.arrivals.issue((user["id"], sid, admin))
        return redirect(self.panel_origin + f"/api/fixture-service/{sid}?" + urlencode({"ticket": nonce}))

    def arrival(self, req, sid, nonce):
        user = self.accounts.current(req.cookies.get(self.accounts.COOKIE))
        if not user:
            raise HTTPException(401)
        uid, target, admin = self.arrivals.take(nonce)
        if uid != user["id"] or target != sid:
            raise HTTPException(403)
        self.grants(user, admin, sid)
        return PlainTextResponse("SYNTHETIC LAUNCH: " + SERVICES[sid], headers={
            "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
