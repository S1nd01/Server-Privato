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
from launcher_fixture import Launcher, SERVICES, SERVICE_CATEGORIES
from management_fixture import mount as mount_management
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
function renderLaunch(rows) {
  links.replaceChildren();
  if (!launcher || !rows.length) return;
  const symbols = {Streaming:"▶", Foto:"▧", Downloader:"↓", Utility:"◇", Sicurezza:"⬡", Altro:"✦"};
  const groups = new Map();
  for (const service of rows) {
    const {id, name, category, status} = service;
    if (!/^[a-z0-9-]+$/.test(id) || !Object.hasOwn(symbols, category)) continue;
    if (links.dataset.viewer === "true" && id !== "jellyfin") continue;
    if (!groups.has(category)) {
      const section = document.createElement("section"), h = document.createElement("h2"), grid = document.createElement("div");
      section.className = "category";
      h.textContent = category;
      grid.className = "tiles";
      section.append(h, grid);
      links.append(section);
      groups.set(category, grid);
    }
    const link = document.createElement("a"), icon = document.createElement("span");
    const title = document.createElement("strong"), badge = document.createElement("small");
    link.href = launcher + "/__launch/" + id;
    link.setAttribute("aria-label", "Apri " + name);
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    icon.textContent = symbols[category]; icon.className = "tile-icon"; icon.setAttribute("aria-hidden", "true");
    title.textContent = name;
    badge.textContent = status === "running" ? "Attivo" : status === "stopped" ? "Fermo" : "Non disponibile";
    badge.className = status === "running" ? "online" : status === "stopped" ? "offline" : "";
    link.append(icon, title, badge);
    groups.get(category).append(link);
  }
}
document.getElementById("login").onsubmit = async (e) => {
  e.preventDefault();
  const data = Object.fromEntries(new FormData(e.target));
  const result = await api("session/login", data);
  statusText.textContent = "login:" + result.status;
  if (result.ok && launcher) {
    e.target.reset();
    e.target.hidden = true;
    document.getElementById("admin-tools").open = false;
    document.getElementById("refresh-monitor").click();
  }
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
    const rows = id === "services" && result.ok ? (await result.json()) : [];
    const ids = rows.map(row => row.id).sort();
    statusText.textContent = id + ":" + result.status +
      (id === "services" && result.ok ? ":" + ids.join(",") : "");
    if (id === "services" || id === "logout") renderLaunch(rows);
    if (id === "logout" && result.ok) document.getElementById("login").hidden = false;
  };
}
"""
FRAME = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><link rel="stylesheet" href="/visual-widget.css"><h1>Controlli</h1>__MONITOR__
<form id="login"><label>Utente<input name="username"></label>
<label>Password<input type="password" name="password"></label><button>Accedi</button></form>
<div id="launch-links" data-origin="__LAUNCH_ORIGIN__" data-viewer="__VIEWER__"></div>
<details id="admin-tools" open><summary>Comandi</summary><button id="services">Servizi</button>__ADMIN_CONTROLS__
__MANAGEMENT__<button id="logout">Esci</button><output id="status"></output></details><script src="/widget.js"></script>"""

MANAGEMENT = """<div id="management" hidden>
<nav id="management-nav" aria-label="Gestione server"></nav>
<p id="management-notice" role="status"></p><section id="management-view"></section>
</div><script src="/management-widget.js" defer></script>"""
MONITOR = """<section aria-label="Monitoraggio">
  <h2>Stato servizi</h2><button id="refresh-monitor" type="button">Aggiorna monitoraggio</button>
  __RESOURCE_CHARTS__
  <p id="monitor-message" role="status"></p><ul id="monitor-services"></ul>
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

def make_app(port, homarr_port=None, enable_launcher=False, bindings=None):
    app = FastAPI()
    events = []
    trusted_origin = f"https://{HOMARR}:{homarr_port or port}"
    panel_origin = f"https://{PANEL}:{port}"
    launch = Launcher(f"{HOMARR}:{homarr_port}", panel_origin, accounts, bindings) if enable_launcher else None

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
                          '<button id="control">Riavvia servizio</button>') if request.url.path == "/widget" and not launch else ""
        return HTMLResponse(FRAME.replace("__ADMIN_CONTROLS__", admin_controls)
                            .replace("__MANAGEMENT__", MANAGEMENT if launch and request.url.path == "/widget" else "")
                            .replace("__LAUNCH_ORIGIN__", trusted_origin if launch else "")
                            .replace("__VIEWER__", "true" if request.url.path.endswith("/viewer") else "false")
                            .replace("__MONITOR__", MONITOR.replace("__RESOURCE_CHARTS__",
                                RESOURCE_CHARTS if request.url.path == "/widget" else "")), headers={"Content-Security-Policy":
            f"default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self' {trusted_origin if launch else ''}; "
            f"form-action 'self'; base-uri 'none'; frame-ancestors {trusted_origin}"})

    @app.get("/visual-widget.css")
    def visual_widget_css():
        return Response("""
          :root { color-scheme:dark; font-family:system-ui,sans-serif; background:#14161b; color:#e7edf7; }
          * { box-sizing:border-box; }
          body { margin:0; padding:16px; }
          [hidden] { display:none !important; }
          h1 { font-size:1.35rem; margin:0; letter-spacing:.02em; }
          h2 { font-size:.84rem; margin:0 0 8px; color:#c8d6ed; }
          section[aria-label="Monitoraggio"] { margin:8px 0; padding:10px; background:#1b2029; border:1px solid #293345; border-radius:12px; }
          #refresh-monitor { float:right; }
          #monitor-message { font-size:.72rem; color:#9eafca; margin:4px 0; }
          #monitor-services { display:flex; gap:8px; overflow:hidden; padding:0; margin:5px 0 0; list-style:none; max-height:1.35rem; }
          #monitor-services li { flex:0 0 auto; padding:1px 5px; background:#273243; border-radius:5px; font-size:.73rem; }
          #monitor-resources:not([hidden]) { display:grid; grid-template-columns:auto minmax(0,1fr) auto minmax(0,1fr); align-items:center; gap:4px 8px; clear:both; }
          #monitor-resources h2 { grid-column:1/-1; margin:3px 0 0; }
          #monitor-resources p { margin:0; font-size:.83rem; font-weight:650; }
          #monitor-resources svg { max-width:100%; height:24px; }
          #launch-links { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:8px; margin:10px 0; }
          .category { min-width:0; padding:8px; border:1px solid #293345; border-radius:10px; background:#1b2029; }
          .category h2 { font-weight:700; letter-spacing:.035em; }
          .tiles { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:5px; }
          .tiles a { min-width:0; min-height:48px; display:grid; grid-template-columns:20px minmax(0,1fr); align-items:center; column-gap:5px; padding:4px 6px; border:1px solid #344462; border-radius:7px; color:#dcecff; background:#232b3a; text-decoration:none; }
          .tiles a:hover, .tiles a:focus-visible { background:#2e405b; outline:2px solid #8bbff0; }
          .tile-icon { grid-row:1/3; color:#92c6ff; font-size:1.1rem; text-align:center; }
          .tiles strong { font-size:.73rem; line-height:1.15; overflow-wrap:anywhere; }
          .tiles small { font-size:.64rem; color:#b6c1d0; line-height:1.1; }
          .tiles small.online { color:#91e1b5; }
          .tiles small.offline { color:#ffadae; }
          #admin-tools { border:1px solid #293345; border-radius:8px; padding:7px; font-size:.78rem; }
          summary { cursor:pointer; }
          #management { padding:6px 0; border-top:1px solid #394355; margin-top:6px; }
          #management-nav { display:flex; flex-wrap:wrap; }
          #management-view { overflow-wrap:anywhere; }
          #management-view label { display:flex; align-items:center; flex-wrap:wrap; gap:3px; }
          #management-view fieldset { min-width:0; }
          #management-view pre { max-height:12rem; overflow:auto; white-space:pre-wrap; }
          #management-view details, #management-view [data-confirm] { padding:6px; margin:4px 0; border:1px solid #394355; border-radius:6px; }
          form { display:flex; flex-wrap:wrap; gap:8px; }
          input, button { max-width:100%; margin:2px; border:1px solid #536984; border-radius:6px; padding:4px 6px; }
          @media (max-width:750px) { #launch-links { grid-template-columns:repeat(2,minmax(0,1fr)); } }
          @media (max-width:480px) { body { padding:8px; } #launch-links { grid-template-columns:1fr; gap:6px; } }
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

    @app.get("/management-widget.js")
    def management_script():
        return PlainTextResponse(Path(__file__).with_name("management-widget.js").read_text(encoding="utf-8"),
                                 media_type="application/javascript")

    @app.get("/metrics-widget.js")
    def metrics_script():
        script = Path(__file__).with_name("metrics-widget.js").read_text(encoding="utf-8")
        return PlainTextResponse(script, media_type="application/javascript")

    @app.get("/api/stats", dependencies=[Depends(auth.require_access)])
    def stats_fixture(req: Request):
        if launch:
            launch.require_admin_operation(req, req.state.user, "stats")
        return {"host": {"cpu_percent": 31.5, "mem_total": 8589934592, "mem_used": 2147483648,
                         "temp_c": 50, "uptime_s": 1800, "disks": [{"label": "Fixture", "used": 1048576}]},
                "services": {"jellyfin": {"cpu_percent": 10.2, "mem_bytes": 2097152}}}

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
            else:
                allowed = list(SERVICES)
            return [{"id": sid, "name": SERVICES[sid], "category": SERVICE_CATEGORIES[sid],
                     "status": "stopped" if sid in {"immich-ml", "plex"} else "running"} for sid in allowed]
        return [{"id": name, "name": name.title(),
                 "status": "running" if name == "jellyfin" else "stopped"} for name in allowed]

    @app.get("/api/users", dependencies=[Depends(auth.require_access)])
    def users(req: Request):
        if launch:
            launch.require_admin_operation(req, req.state.user, "users")
        if launch:
            return {"users": accounts.list_standard(),
                    "services": [{"id": sid, "name": SERVICES[sid]} for sid in SERVICES if sid in accounts.ASSIGNABLE]}
        return accounts.list_standard()

    @app.post("/api/backup/trigger", dependencies=[Depends(auth.require_access)])
    def backup(req: Request):
        if launch:
            launch.require_admin_operation(req, req.state.user, "backup")
        events.append("synthetic backup")
        return {}

    if launch:
        mount_management(app, launch, auth.require_access, events, accounts)

    @app.post("/api/services/jellyfin/restart", dependencies=[Depends(auth.require_access)])
    def control(req: Request):
        if launch:
            launch.require_admin_operation(req, req.state.user, "control")
        events.append("synthetic restart")
        return {}

    @app.post("/api/session/logout", dependencies=[Depends(auth.require_access)])
    def logout(req: Request, response: Response):
        if launch:
            launch.bindings.forget_proofs(req.cookies.get(accounts.COOKIE))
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


