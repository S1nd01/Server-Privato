from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest
from playwright.sync_api import expect, sync_playwright

DIST = Path(__file__).resolve().parents[1] / "dist"
PASSWORD = "passphrase riservata per il browser"


@pytest.fixture
def frontend_url():
    handler = partial(SimpleHTTPRequestHandler, directory=DIST)
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_login_backup_e_controlli(frontend_url):
    payloads = {
        "/api/session": {"username": "admin", "role": "admin"},
        "/api/services": [{
            "id": "jellyfin", "name": "Jellyfin", "can_stop": True,
            "status": "running", "containers": [{"name": "jellyfin", "status": "running"}],
        }],
        "/api/stats": {},
        "/api/host/reboot": {"enabled": False},
        "/api/services/jellyfin/containers/jellyfin/logs": {
            "text": "INFO avviato\nERROR connessione\nWARNING tentativo", "truncated": False,
        },
        "/api/services/jellyfin/containers/jellyfin/start": {"status": "running"},
        "/api/modes": [],
        "/api/tailscale/status": {},
        "/api/access": {"items": []},
        "/api/backup/snapshots": [],
        "/api/backup/status": {
            "configured": True,
            "initialized": True,
            "keep": {"daily": 7, "weekly": 4, "monthly": 6},
            "sources": [],
            "last_complete_backup_at": "2026-01-01T12:00:00Z",
            "last_partial_backup_at": "2026-01-02T12:00:00Z",
            "last_verified_restore": {
                "at": "2026-01-03T12:00:00Z",
                "snapshot": "01234567" * 8,
            },
        },
    }

    active = False

    def api(route):
        nonlocal active
        path = route.request.url.removeprefix(frontend_url).split("?", 1)[0]
        if path == "/api/session/login":
            assert route.request.post_data_json == {"username": "admin", "password": PASSWORD}
            assert route.request.headers["x-homeserver-request"] == "1"
            active = True
            route.fulfill(json=payloads["/api/session"])
        elif not active:
            route.fulfill(status=401, json={"detail": "Accedi al pannello"})
        elif path in payloads:
            route.fulfill(json=payloads[path])
        else:
            route.fulfill(status=404)

    with sync_playwright() as playwright:
        with playwright.chromium.launch() as browser:
            page = browser.new_page(service_workers="block")
            page.route("**/api/**", api)
            page.goto(frontend_url)
            page.get_by_label("Username").fill("admin")
            page.get_by_label("Password", exact=True).fill(PASSWORD)
            page.get_by_role("button", name="Accedi", exact=True).click()
            page.get_by_role("navigation").get_by_text("Backup", exact=True).click()
            expect(page.get_by_text("Ultimo backup completo")).to_be_visible()
            expect(page.get_by_text("Ultimo backup parziale")).to_be_visible()
            expect(page.get_by_text("Ultimo ripristino Restic verificato")).to_be_visible()
            expect(page.get_by_text("01234567", exact=False)).to_be_visible()
            assert page.evaluate("localStorage.getItem('hs_token')") is None
            page.get_by_role("navigation").get_by_text("Controlli", exact=True).click()
            page.get_by_text("Comandi supportati", exact=True).click()
            expect(page.get_by_text("spegni radarr, sonarr", exact=True)).to_be_visible()
            expect(page.get_by_text("riavvia il server", exact=True)).to_be_visible()
            page.get_by_label("Comando").fill("log jellyfin errori")
            page.get_by_role("button", name="Esegui").click()
            output = page.get_by_label("Output dei log")
            expect(output).to_have_text("ERROR connessione")
            page.get_by_label("Filtro").select_option("avvisi")
            expect(output).to_have_text("WARNING tentativo")
            page.get_by_label("Comando").fill("accendi jellyfin")
            page.get_by_role("button", name="Esegui").click()
            expect(page.get_by_role("status")).to_have_text("jellyfin: completato")



def test_standard_vede_solo_i_servizi(frontend_url):
    requested = []

    def api(route):
        path = route.request.url.removeprefix(frontend_url)
        requested.append(path)
        if path == "/api/session":
            route.fulfill(json={"username": "mattia", "role": "standard"})
        elif path == "/api/services":
            route.fulfill(json=[{"id": "jellyfin", "name": "Jellyfin", "status": "running",
                                 "scheme": "http", "url_port": 8096}])
        else:
            route.fulfill(status=403)

    with sync_playwright() as playwright:
        with playwright.chromium.launch() as browser:
            page = browser.new_page(service_workers="block")
            page.route("**/api/**", api)
            page.goto(frontend_url + "/#/controls")
            expect(page.get_by_role("heading", name="I tuoi servizi")).to_be_visible()
            expect(page.get_by_role("link", name="Apri Jellyfin")).to_have_attribute("href", "http://127.0.0.1:8096")
            expect(page.get_by_role("navigation")).to_have_count(0)
            assert set(requested) == {"/api/session", "/api/services"}


def test_stato_pc_admin(frontend_url):
    payload = {
        "sampled_at": "2026-01-01T12:00:00Z",
        "cpu": {"model": "CPU di prova", "logical_cores": 8, "percent": 12, "load": [1, 2, 3]},
        "uptime_seconds": 600,
        "memory": {"total": 8000, "available": 3000, "swap_total": 2000, "swap_free": 400},
        "power": {"ac_online": False, "batteries": [{"name": "BAT0", "status": "Discharging", "charge_percent": 18, "health_percent": 62.7}]},
        "temperatures": [{"id": "test", "label": "coretemp", "kind": "cpu", "celsius": 67}],
        "disks": [{"labels": ["Dati"], "total": 1000, "used": 300, "available": 650}],
    }
    def api(route):
        path = route.request.url.removeprefix(frontend_url).split("?", 1)[0]
        if path == "/api/session":
            route.fulfill(json={"username": "admin", "role": "admin"})
        elif path == "/api/host/status":
            route.fulfill(json=payload)
        elif path in ("/api/services", "/api/modes"):
            route.fulfill(json=[])
        else:
            route.fulfill(json={})
    with sync_playwright() as playwright:
        with playwright.chromium.launch() as browser:
            page = browser.new_page(service_workers="block")
            page.route("**/api/**", api)
            page.goto(frontend_url + "/#/host")
            expect(page.get_by_role("heading", name="Stato del PC")).to_be_visible()
            expect(page.get_by_text("62,7%", exact=True)).to_be_visible()
            expect(page.get_by_text("18%", exact=True)).to_be_visible()
            expect(page.get_by_text("67 °C", exact=True)).to_be_visible()
            expect(page.get_by_text("Batteria in scarica con carica al 20% o inferiore.")).to_be_visible()


@pytest.mark.parametrize("role", ["admin", "standard"])
def test_terminal_role_and_fixed_external_link(frontend_url, role):
    requests = []
    def api(route):
        path = route.request.url.removeprefix(frontend_url).split("?", 1)[0]
        requests.append((route.request.method, path))
        if path == "/api/session":
            route.fulfill(json={"username": "testuser", "role": role})
        elif path in ("/api/services", "/api/modes"):
            route.fulfill(json=[])
        else:
            route.fulfill(json={})
    with sync_playwright() as playwright:
        with playwright.chromium.launch() as browser:
            page = browser.new_page(service_workers="block")
            page.route("**/api/**", api)
            page.goto(frontend_url + "/#/terminal")
            link = page.get_by_role("link", name="Apri console SSH Tailscale ↗")
            if role == "admin":
                expect(page.get_by_role("heading", name="Terminale Linux del server")).to_be_visible()
                expect(link).to_have_attribute("href", "https://login.tailscale.com/admin/machines")
                expect(link).to_have_attribute("target", "_blank")
                expect(link).to_have_attribute("rel", "noopener noreferrer")
                expect(page.locator("iframe")).to_have_count(0)
            else:
                expect(page.get_by_role("heading", name="I tuoi servizi")).to_be_visible()
                expect(link).to_have_count(0)
                expect(page.get_by_role("navigation")).to_have_count(0)
            assert all(method == "GET" and not path.startswith("/api/terminal") for method, path in requests)
