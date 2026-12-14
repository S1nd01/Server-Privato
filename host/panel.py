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


PROGRAMS = {
    "immich": ("Immich", "HOST_PILOT_IMMICH_PORT", "12283", 2283, "/"),
    "jellyfin": ("Jellyfin", "HOST_PILOT_JELLYFIN_PORT", "18096", 8096, "/web/"),
    "ntfy": ("ntfy", "HOST_PILOT_NTFY_PORT", "12586", 2586, "/"),
    "syncthing": ("Syncthing", "HOST_PILOT_SYNC_PORT", "18384", 8384, "/"),
}


def media(name: str, action: Literal["state", "start", "stop", "restart"]):
    try:
        with ServerProxy("http://localhost/RPC2", transport=UnixTransport()) as proxy:
            return getattr(proxy.media, action)(name)
    except (OSError, Error, http.client.HTTPException):
        raise HTTPException(503, "Controllo del processo non disponibile") from None


def service(name: str, admin: bool, request: Request):
    if name not in PROGRAMS:
        raise HTTPException(404, "Servizio non disponibile nel pilota")
    label, port_env, default_port, tailnet_port, path = PROGRAMS[name]
    on_tailnet = (request.url.hostname or "").endswith(".ts.net")
    state = media(name, "state")
    status = "running" if state == "RUNNING" else "partial" if state == "STARTING" else "stopped"
    return {
        "id": name,
        "name": label,
        "description": "Istanza di prova isolata",
        "scheme": "http",
        "url_port": tailnet_port if on_tailnet else int(os.getenv(port_env, default_port)),
        "path": path,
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
    granted = None if admin else accounts.grants(user["id"])
    return [service(name, admin, request) for name in PROGRAMS if granted is None or name in granted]


@app.get("/api/services/{name}")
def detail(name: str, request: Request):
    return service(name, True, request)


@app.post("/api/services/{name}/{action}")
def action(name: str, action: Literal["start", "stop", "restart"], request: Request):
    if name not in PROGRAMS:
        raise HTTPException(404, "Servizio non disponibile nel pilota")
    state = media(name, "state")
    if action == "start" and state in ("RUNNING", "STARTING"):
        return service(name, True, request)
    if action == "stop" and state in ("STOPPED", "EXITED", "FATAL"):
        return service(name, True, request)
    media(name, action)
    return service(name, True, request)


@app.get("/api/modes")
def modes():
    return []
