from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest
from playwright.sync_api import expect, sync_playwright

DIST = Path(__file__).resolve().parents[1] / "dist"
TOKEN = "x" * 32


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
        "/api/session": {"ok": True},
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

    def api(route):
        path = route.request.url.removeprefix(frontend_url).split("?", 1)[0]
        if route.request.headers.get("x-api-token") != TOKEN:
            route.fulfill(status=401, json={"detail": "Token non valido"})
        elif path in payloads:
            route.fulfill(json=payloads[path])
        else:
            route.fulfill(status=404)

    with sync_playwright() as playwright:
        with playwright.chromium.launch() as browser:
            page = browser.new_page(service_workers="block")
            page.route("**/api/**", api)
            page.goto(frontend_url)
            page.get_by_label("Token API").fill(TOKEN)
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
