"""Isolated pilot API: reuse production login and limit controls to Jellyfin."""
import http.client
import os
import socket
from typing import Literal
from xmlrpc.client import Error, ServerProxy, Transport

from fastapi import Depends, FastAPI, HTTPException, Request

from app import accounts, main
from app.auth import require_access

app = FastAPI(title="Homeserver host pilot", dependencies=[Depends(require_access)])
for route, handler, method, status_code in (
    ("/api/health", main.health, "GET", 200),
    ("/api/session", main.session, "GET", 200),
    ("/api/session/login", main.login_with_password, "POST", 200),
    ("/api/session/logout", main.logout, "POST", 204),
    ("/api/host/reboot", main.reboot_status, "GET", 200),
):
    app.add_api_route(route, handler, methods=[method], status_code=status_code)


class UnixHTTPConnection(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect("/run/homeserver/control.sock")


class UnixTransport(Transport):
    def make_connection(self, host):
        if self._connection[0] != host:
            self._connection = (host, UnixHTTPConnection(host, timeout=30))
        return self._connection[1]


def media(action: Literal["state", "start", "stop", "restart"]):
    try:
        with ServerProxy("http://localhost/RPC2", transport=UnixTransport()) as proxy:
            return getattr(proxy.media, action)()
    except (OSError, Error, http.client.HTTPException):
        raise HTTPException(503, "Controllo Jellyfin non disponibile") from None


def service(admin: bool):
    state = media("state")
    status = "running" if state == "RUNNING" else "partial" if state == "STARTING" else "stopped"
    return {
        "id": "jellyfin",
        "name": "Jellyfin",
        "description": "Riproduzione multimediale (istanza di prova)",
        "scheme": "http",
        "url_port": int(os.getenv("HOST_PILOT_JELLYFIN_PORT", "18096")),
        "path": "/web/",
        "ts_only": False,
        "group": "",
        "can_stop": admin,
        "status": status,
        "containers": [],
    }


@app.get("/api/services")
def services(request: Request):
    user = request.state.user
    admin = user["role"] == "admin"
    return [service(admin)] if admin or "jellyfin" in accounts.grants(user["id"]) else []


@app.get("/api/services/jellyfin")
def jellyfin():
    return service(True)


@app.post("/api/services/jellyfin/{action}")
def action(action: Literal["start", "stop", "restart"]):
    state = media("state")
    if action == "start" and state in ("RUNNING", "STARTING"):
        return service(True)
    if action == "stop" and state in ("STOPPED", "EXITED", "FATAL"):
        return service(True)
    media(action)
    return service(True)


@app.get("/api/modes")
def modes():
    return []
