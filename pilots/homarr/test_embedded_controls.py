"""Browser proof: narrowly framed controls, original FastAPI identity, synthetic effects."""
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, PlainTextResponse
from launcher_fixture import Launcher
from playwright.sync_api import sync_playwright
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src/backend"))
from app import accounts, auth  # noqa: E402

HOMARR = "homarr.homeserver.test"
PANEL = "panel.homeserver.test"
UNTRUSTED = "untrusted.homeserver.test"
SANDBOX = ("allow-scripts allow-same-origin allow-forms allow-popups "
           "allow-top-navigation-by-user-activation")
SCRIPT = """
async function pilotAdminProof(op) {
  const box = document.getElementById("launch-links");
  const owner = box.dataset.origin;
  if (!owner) return null;
  try {
    const reply = await fetch(owner + "/__launch/proof/" + op,
      {credentials: "include", cache: "no-store", redirect: "error", referrerPolicy: "no-referrer"});
    return reply.ok ? (await reply.json()).proof : null;
  } catch {
    return null;
  }
}
async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: {"Content-Type": "application/json", "X-HomeServer-Request": "1"},
    body: JSON.stringify(body),
  };
  const lookup = {"services": "list", "users": "users", "backup/trigger": "backup", "services/jellyfin/restart": "control"};
  if (lookup[path]) {
    const proof = await pilotAdminProof(lookup[path]);
    if (proof) options.headers = {...options.headers, "X-Pilot-Admin-Proof": proof};
  }
  return await fetch("/api/" + path, options);
}
const statusText = document.getElementById("status");
const links = document.getElementById("launch-links");
const launcher = links.dataset.origin;
function renderLaunch(ids) {
  links.replaceChildren();
  if (!launcher) return;
  for (const [id, label] of [["jellyfin", "Jellyfin"], ["vaultwarden", "Vaultwarden"]]) {
    if (!ids.includes(id) || (links.dataset.viewer === "true" && id !== "jellyfin")) continue;
    const link = document.createElement("a");
    link.href = launcher + "/__launch/" + id;
    link.textContent = "Apri " + label;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    links.append(link, document.createTextNode(" "));
  }
}
document.getElementById("login").onsubmit = async (e) => {
  e.preventDefault();
  const data = Object.fromEntries(new FormData(e.target));
  const result = await api("session/login", data);
  statusText.textContent = "login:" + result.status;
};
for (const [id, route, post] of [
  ["services", "services", false], ["users", "users", false],
  ["backup", "backup/trigger", true], ["control", "services/jellyfin/restart", true],
  ["logout", "session/logout", true],
]) {
  const button = document.getElementById(id);
  if (!button) continue;
  button.onclick = async () => {
    const result = await api(route, post ? {} : undefined);
    const ids = id === "services" && result.ok ? (await result.json()).map(row => row.id) : [];
    statusText.textContent = id + ":" + result.status +
      (id === "services" && result.ok ? ":" + ids.join(",") : "");
    if (id === "services" || id === "logout") renderLaunch(ids);
  };
}
"""
FRAME = """<!doctype html><meta charset="utf-8"><link rel="stylesheet" href="/visual-widget.css"><h1>Controlli</h1>__MONITOR__
<form id="login"><label>Utente<input name="username"></label>
<label>Password<input type="password" name="password"></label><button>Accedi</button></form>
<button id="services">Servizi</button>__ADMIN_CONTROLS__
<button id="logout">Esci</button><output id="status"></output><div id="launch-links" data-origin="__LAUNCH_ORIGIN__" data-viewer="__VIEWER__"></div><script src="/widget.js"></script>"""

MONITOR = """<section aria-label="Monitoraggio">
  <h2>Stato servizi</h2><button id="refresh-monitor" type="button">Aggiorna monitoraggio</button>
  <p id="monitor-message" role="status"></p><ul id="monitor-services"></ul>
  __RESOURCE_CHARTS__
</section><script src="/metrics-widget.js" defer></script>"""
RESOURCE_CHARTS = """<div id="monitor-resources" hidden>
  <h2>Risorse host</h2>
  <p>CPU: <output id="value-cpu"></output></p>
  <svg id="chart-cpu" role="img" aria-label="Grafico CPU" width="120" height="56" viewBox="0 0 120 56">
    <polyline stroke="#2563eb" stroke-width="2" fill="none" />
  </svg>
  <p>RAM: <output id="value-ram"></output></p>
  <svg id="chart-ram" role="img" aria-label="Grafico RAM" width="120" height="56" viewBox="0 0 120 56">
    <polyline stroke="#15803d" stroke-width="2" fill="none" />
  </svg>
</div>"""

def make_app(port, homarr_port=None, enable_launcher=False):
    app = FastAPI()
    events = []
    trusted_origin = f"https://{HOMARR}:{homarr_port or port}"
    panel_origin = f"https://{PANEL}:{port}"
    launch = Launcher(f"{HOMARR}:{homarr_port}", panel_origin, accounts) if enable_launcher else None

    @app.middleware("http")
    async def route_policy(request, call_next):
        host = request.url.hostname
        path = request.url.path
        if host not in {HOMARR, PANEL, UNTRUSTED} or (host != PANEL and path != "/"
                and not (launch and host == HOMARR and path.startswith("/__launch/"))):
            return Response(status_code=404)
        if path.startswith("/api/") and request.method not in {"GET", "HEAD"}:
            expected_origin = (trusted_origin if launch and path == "/api/service-launch/complete"
                               else panel_origin)
            if request.headers.get("origin") != expected_origin:
                return Response(status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/")
    def shell(request: Request):
        if request.url.hostname == PANEL:
            return Response(status_code=404)
        return HTMLResponse(f'<h1>Dashboard</h1><iframe title="Controlli" sandbox="{SANDBOX}" src="{panel_origin}/widget"></iframe>')

    @app.get("/widget")
    @app.get("/widget/viewer")
    def widget(request: Request):
        admin_controls = ('<button id="users">Utenti</button><button id="backup">Backup</button>'
                          '<button id="control">Riavvia servizio</button>') if request.url.path == "/widget" else ""
        return HTMLResponse(FRAME.replace("__ADMIN_CONTROLS__", admin_controls)
                            .replace("__LAUNCH_ORIGIN__", trusted_origin if launch else "")
                            .replace("__VIEWER__", "true" if request.url.path.endswith("/viewer") else "false")
                            .replace("__MONITOR__", MONITOR.replace("__RESOURCE_CHARTS__",
                                RESOURCE_CHARTS if request.url.path == "/widget" else "")), headers={"Content-Security-Policy":
            f"default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self' {trusted_origin if launch else ''}; "
            f"form-action 'self'; base-uri 'none'; frame-ancestors {trusted_origin}"})

    @app.get("/visual-widget.css")
    def visual_widget_css():
        return Response("""
          :root { color-scheme: dark; font-family: system-ui, sans-serif; background: #17191e; color: #e8ebf3; }
          body { max-width: 100%; margin: 0; padding: 12px; }
          h1 { font-size: 1.15rem; margin: 0 0 8px; }
          h2 { font-size: .95rem; margin: 8px 0; }
          form { display:flex; flex-wrap:wrap; gap:8px; }
          input, button { max-width: 100%; margin: 3px; border: 1px solid #536984; border-radius: 6px; padding: 6px; }
          #launch-links { display: grid; grid-template-columns: repeat(auto-fit,minmax(min(126px,100%),1fr)); gap: 6px; }
          #launch-links a { color:#bcd8ff; background:#242a35; padding:6px; border-radius:6px; overflow-wrap:anywhere; }
          #monitor-services { padding-inline-start: 20px; }
          #monitor-resources:not([hidden]) { display:grid; grid-template-columns: 1fr 1fr; gap: 4px; }
          #monitor-resources h2 { grid-column:1/-1; }
          #monitor-resources svg { max-width:100%; }
        """, media_type="text/css")

    @app.get("/widget.js")
    def script():
        return PlainTextResponse(SCRIPT, media_type="application/javascript")

    @app.post("/api/session/login", dependencies=[Depends(auth.require_access)])
    def login(payload: dict, response: Response):
        user = accounts.verify_password(payload["username"], payload["password"])
        if not user:
            raise HTTPException(401)
        response.set_cookie(accounts.COOKIE, accounts.new_session(user),
                            secure=True, httponly=True, samesite="strict", path="/api")
        return {"role": user["role"]}

    @app.get("/metrics-widget.js")
    def metrics_script():
        script = Path(__file__).with_name("metrics-widget.js").read_text(encoding="utf-8")
        return PlainTextResponse(script, media_type="application/javascript")

    @app.get("/api/stats", dependencies=[Depends(auth.require_access)])
    def stats_fixture(req: Request):
        if launch:
            launch.require_admin_operation(req, req.state.user, "stats")
        return {"host": {"cpu_percent": 31.5, "mem_total": 8192, "mem_used": 2048}}

    @app.get("/api/services", dependencies=[Depends(auth.require_access)])
    def services(req: Request, open: str | None = None):
        user = req.state.user
        if open is not None:
            if not launch:
                raise HTTPException(404)
            raise HTTPException(403)
        allowed = sorted(accounts.ASSIGNABLE if user["role"] == "admin" else accounts.grants(user["id"]))
        if launch:
            native_admin = launch.consume_operation(req, user, "list")
            if not native_admin or user["role"] != "admin":
                allowed = [name for name in allowed if name == "jellyfin"]
        return [{"id": name, "name": name.title(),
                 "status": "running" if name == "jellyfin" else "stopped"} for name in allowed]

    @app.get("/api/users", dependencies=[Depends(auth.require_access)])
    def users(req: Request):
        if launch:
            launch.require_admin_operation(req, req.state.user, "users")
        return accounts.list_standard()

    @app.post("/api/backup/trigger", dependencies=[Depends(auth.require_access)])
    def backup(req: Request):
        if launch:
            launch.require_admin_operation(req, req.state.user, "backup")
        events.append("synthetic backup")
        return {}

    @app.post("/api/services/jellyfin/restart", dependencies=[Depends(auth.require_access)])
    def control(req: Request):
        if launch:
            launch.require_admin_operation(req, req.state.user, "control")
        events.append("synthetic restart")
        return {}

    @app.post("/api/session/logout", dependencies=[Depends(auth.require_access)])
    def logout(req: Request, response: Response):
        accounts.logout(req.cookies.get(accounts.COOKIE))
        response.delete_cookie(accounts.COOKIE, path="/api", secure=True, httponly=True, samesite="strict")
        return {}

    if launch:
        @app.get("/__launch/proof/{op}")
        def issue_proof(req: Request, op: str):
            if req.url.hostname != HOMARR:
                raise HTTPException(404)
            return launch.issue_admin_proof(req, op)

        @app.get("/__launch/{sid}")
        def authorize_launch(req: Request, sid: str):
            if req.url.hostname != HOMARR:
                raise HTTPException(404)
            return launch.start(req, sid)

        @app.post("/api/service-launch/complete")
        async def launch_complete(req: Request):
            if req.headers.get("content-type") != "application/x-www-form-urlencoded":
                raise HTTPException(400)
            body = bytearray()
            async for chunk in req.stream():
                body.extend(chunk)
                if len(body) > 1024:
                    raise HTTPException(413)
            try:
                fields = parse_qs(body.decode("ascii"), strict_parsing=True, max_num_fields=2)
                if set(fields) != {"service", "ticket"} or any(len(v) != 1 for v in fields.values()):
                    raise ValueError()
            except ValueError:
                raise HTTPException(400) from None
            return launch.complete(req, fields["service"][0], fields["ticket"][0])

        @app.get("/api/fixture-service/{sid}")
        def launch_destination(req: Request, sid: str):
            return launch.arrival(req, sid)

    return app, events

def run(root):
    accounts.DB = root / "accounts.sqlite3"
    passwords = {name: secrets.token_urlsafe(24) for name in ("pilot-admin", "pilot-user")}
    accounts.save_user("pilot-admin", passwords["pilot-admin"], admin=True)
    accounts.save_user("pilot-user", passwords["pilot-user"], services=("jellyfin",))
    cert, key = root / "cert.pem", root / "key.pem"
    subprocess.run(["openssl", "req", "-x509", "-nodes", "-newkey", "rsa:2048", "-days", "1",
                    "-subj", "/CN=panel.homeserver.test", "-keyout", str(key), "-out", str(cert)],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        app, events = make_app(port)
        server = uvicorn.Server(uvicorn.Config(app, ssl_keyfile=str(key), ssl_certfile=str(cert), log_level="error"))
        thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started
            with sync_playwright() as pw:
                options = {"args": ["--no-proxy-server", "--host-resolver-rules=MAP *.homeserver.test 127.0.0.1"]}
                if os.getenv("HOMARR_TEST_CHROMIUM"):
                    options["executable_path"] = os.environ["HOMARR_TEST_CHROMIUM"]
                with pw.chromium.launch(**options) as browser:
                    for username, privileged in (("pilot-user", False), ("pilot-admin", True)):
                        context = browser.new_context(ignore_https_errors=True)
                        page = context.new_page()
                        home = f"https://{HOMARR}:{port}/"
                        page.goto(home)
                        frame = page.frame_locator('iframe[title="Controlli"]')
                        status = frame.locator("#status")
                        def check(button, value):
                            frame.get_by_role("button", name=button, exact=True).click()
                            from playwright.sync_api import expect
                            expect(status).to_have_text(value)
                        check("Servizi", "services:401")
                        check("Backup", "backup:401")
                        frame.get_by_label("Utente").fill(username)
                        frame.get_by_label("Password").fill(passwords[username])
                        check("Accedi", "login:200")
                        cookie = next(c for c in context.cookies() if c["name"] == accounts.COOKIE)
                        assert cookie["domain"] == PANEL and cookie["httpOnly"] and cookie["secure"] and cookie["sameSite"] == "Strict"
                        expected = ",".join(sorted(accounts.ASSIGNABLE)) if privileged else "jellyfin"
                        check("Servizi", "services:200:" + expected)
                        for button, prefix in [("Utenti", "users"), ("Backup", "backup"), ("Riavvia servizio", "control")]:
                            check(button, prefix + (":200" if privileged else ":403"))
                        assert page.url == home
                        check("Esci", "logout:200")
                        check("Servizi", "services:401")
                        page.goto(f"https://{UNTRUSTED}:{port}/")
                        assert not page.frame_locator("iframe").get_by_role("heading", name="Controlli").count()
                        context.close()
                    assert events == ["synthetic backup", "synthetic restart"]
        finally:
            server.should_exit = True
            thread.join(5)

if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp))
    print("PASS: framed identity, per-user grants, admin-only synthetic operations, logout, untrusted frame blocked")
