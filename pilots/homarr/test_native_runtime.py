"""Browser test against real pinned Homarr and a separate, synthetic FastAPI fixture."""
from contextlib import contextmanager
import json
import os
import re
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import quote

from identity_bindings import Bindings

import bcrypt
from playwright.sync_api import expect, sync_playwright
import uvicorn

from launcher_fixture import SERVICES
from test_embedded_controls import HOMARR, PANEL, SANDBOX, accounts, make_app


ROLE_MISMATCH = {"pilot-homarr-admin": (True, False), "pilot-panel-admin": (False, True)}
HOMARR_PORT = 17443
PANEL_PORT = 17444
HOME = f"https://{HOMARR}:{HOMARR_PORT}"
WIDGET = f"https://{PANEL}:{PANEL_PORT}/widget"
BOARDS = {"pilot-standard": "pilot-service-board", "pilot-admin": "pilot-admin-board"}


def widget_url(name):
    return WIDGET if name == BOARDS["pilot-admin"] else WIDGET + "/viewer"
# Safe, disposable fixture only. Do not mount production appdata or reuse these credentials.
HOMARR_PASSWORD = "Homarr-Pilot-CI-Only-773!"


def seed_native_board(path):
    if not path.is_file():
        raise ValueError(f"Uninitialized Homarr SQLite fixture: {path}")
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA foreign_keys = ON")
        if db.execute('SELECT count(*) FROM "user"').fetchone()[0]:
            raise ValueError("This fixture must start with an empty Homarr database")
        pw_hash = bcrypt.hashpw(HOMARR_PASSWORD.encode(), bcrypt.gensalt(rounds=10)).decode()
        db.execute("DELETE FROM onboarding")
        db.execute("INSERT INTO onboarding (id, step, previous_step) VALUES ('pilot', 'finish', 'setup')")
        for username, board in BOARDS.items():
            db.execute(
                'INSERT INTO "user" (id,name,provider,password,completed_manage_tour,completed_board_tour) '
                "VALUES (?,?,'credentials',?,1,1)", (username, username, pw_hash)
            )
            # Shared viewer board, still private; the separate admin board has no viewer grant.
            db.execute("INSERT INTO board (id,name,is_public) VALUES (?,?,0)", (board, board))
            db.execute('UPDATE "user" SET home_board_id=?,mobile_home_board_id=? WHERE id=?', (board, board, username))
            db.executemany(
                "INSERT INTO layout (id,name,board_id,column_count,breakpoint,role) VALUES (?,?,?,?,?,?)",
                [(board + "-layout", "Base", board, 12, 768, "base"),
                 (board + "-mobile", "Mobile", board, 3, 0, "mobile")]
            )
            db.execute(
                "INSERT INTO section (id,board_id,kind,x_offset,y_offset) VALUES (?,?, 'empty',0,0)",
                (board + "-section", board)
            )
        db.executemany("UPDATE board SET creator_id='pilot-admin' WHERE id=?", [(board,) for board in BOARDS.values()])
        db.execute('INSERT INTO "group" (id,name,owner_id,position) VALUES (?,?,?,?)',
                   ("pilot-group", "credentials-admin", "pilot-admin", 1))
        db.execute("INSERT INTO groupPermission (group_id,permission) VALUES ('pilot-group','admin')")
        db.execute("INSERT INTO groupMember (group_id,user_id) VALUES ('pilot-group','pilot-admin')")
        db.execute("INSERT INTO boardUserPermission (board_id,user_id,permission) VALUES (?,?, 'view')",
                   (BOARDS["pilot-standard"], "pilot-standard"))
        for username, (homarr_admin, _) in ROLE_MISMATCH.items():
            db.execute(
                'INSERT INTO "user" (id,name,provider,password,completed_manage_tour,completed_board_tour) '
                "VALUES (?,?,'credentials',?,1,1)", (username, username, pw_hash)
            )
            db.execute("INSERT INTO boardUserPermission (board_id,user_id,permission) VALUES (?,?, 'view')",
                       (BOARDS["pilot-standard"], username))
            if homarr_admin:
                db.execute("INSERT INTO groupMember (group_id,user_id) VALUES ('pilot-group',?)", (username,))


@contextmanager
def controls(root):
    accounts.DB = root / "accounts.sqlite3"
    passwords = {name: secrets.token_urlsafe(24) for name in (*BOARDS, *ROLE_MISMATCH)}
    accounts.save_user("pilot-admin", passwords["pilot-admin"], admin=True)
    accounts.save_user("pilot-standard", passwords["pilot-standard"], services=("jellyfin",))
    for username, (_, panel_admin) in ROLE_MISMATCH.items():
        accounts.save_user(username, passwords[username], admin=panel_admin, services=("jellyfin",))
    cert, key = root / "cert.pem", root / "key.pem"
    subprocess.run(["openssl", "req", "-x509", "-nodes", "-newkey", "rsa:2048", "-days", "1",
                    "-subj", f"/CN={PANEL}", "-keyout", str(key), "-out", str(cert)],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    bindings = Bindings(accounts)
    for name in passwords:
        with accounts.database() as db:
            backend_id = db.execute("SELECT id FROM users WHERE username=?", (name,)).fetchone()["id"]
        # Explicit test provisioning only; the resolver never compares usernames.
        bindings.provision(name, backend_id)
    app, events = make_app(PANEL_PORT, homarr_port=HOMARR_PORT, enable_launcher=True, bindings=bindings)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PANEL_PORT,
                                           ssl_keyfile=str(key), ssl_certfile=str(cert), log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        if not server.started:
            raise RuntimeError("Controls fixture did not start")
        yield passwords, events
    finally:
        server.should_exit = True
        thread.join(5)


def board_route(name):
    return "/boards/" + name


def native_read(ctx, name, permitted):
    url = HOME + "/api/trpc/board.getBoardByName?input=" + quote(json.dumps({"json": {"name": name}}))
    response = ctx.request.get(url)
    assert response.status == (200 if permitted else 404), (name, response.status, response.text()[:400])
    if not permitted:
        assert WIDGET not in response.text(), "Private board data disclosed"
        return None
    data = response.json()["result"]["data"]["json"]
    assert data["isPublic"] is False
    return data


def write_native_layout(ctx, name, permitted):
    board = native_read(ctx, name, True)
    assert board["id"] == name and len(board["sections"]) == 1
    section = board["sections"][0]
    assert section["kind"] == "empty" and section["id"] == name + "-section"
    if permitted:
        assert not board["items"], "Refusing to overwrite an existing layout"
    else:
        assert len(board["items"]) == 1, "Fixture must already be initialized"
    options = {"embedUrl": widget_url(name), "allowScrolling": True}
    options |= {key: False for key in ("allowFullScreen", "allowPayment", "allowAutoPlay",
                                       "allowMicrophone", "allowCamera", "allowGeolocation", "allowModals")}
    placements = [
        {"layoutId": layout["id"], "sectionId": section["id"], "xOffset": 0, "yOffset": 0,
         "width": layout["columnCount"], "height": 6 if layout["columnCount"] >= 12 else 10}
        for layout in board["layouts"]
    ]
    content = {"id": board["id"], "sections": [section], "items": [
        {"id": name + "-widget", "kind": "iframe", "options": options, "advancedOptions": {},
         "integrationIds": [], "layouts": placements}
    ]}
    result = ctx.request.post(HOME + "/api/trpc/board.saveBoard", data={"json": content})
    assert result.status == (200 if permitted else 404), (result.status, result.text()[:400])
    created = native_read(ctx, name, True)["items"]
    assert len(created) == len(content["items"])
    assert next(item for item in created if item["kind"] == "iframe")["options"]["embedUrl"] == widget_url(name)


def homarr_login(page, username, board):
    target = board_route(board)
    page.goto(HOME + "/auth/login?callbackUrl=" + quote(target, safe=""))
    page.wait_for_function(
        """() => { const form = document.querySelector("form");
          return form && Object.keys(form).some(key => key.startsWith("__reactProps$")); }"""
    )
    page.get_by_label("Username").fill(username)
    page.locator("#password").fill(HOMARR_PASSWORD)
    page.locator("button[type=submit]").click()
    page.wait_for_url(HOME + target, timeout=60000)


PANEL_HOME = f"https://{PANEL}:{PANEL_PORT}"


def launcher_denials(ctx, anon=False):
    for path in ("/api/services?open=jellyfin", "/api/fixture-service/jellyfin"):
        response = ctx.request.get(PANEL_HOME + path, max_redirects=0)
        assert response.status == (401 if anon else 403), (response.status, path)


def panel_login_api(ctx, username, password):
    response = ctx.request.post(PANEL_HOME + "/api/session/login",
        headers={"Origin": PANEL_HOME, "X-HomeServer-Request": "1"},
        data={"username": username, "password": password})
    assert response.ok


def launch_as_browser(ctx, frame, text, expected):
    with ctx.expect_page() as popup_info:
        frame.get_by_role("link", name="Apri " + text, exact=True).click()
    popup = popup_info.value
    expect(popup.get_by_text(expected, exact=True)).to_be_visible(timeout=15000)
    assert popup.url.startswith(PANEL_HOME + "/api/fixture-service/") and "?" not in popup.url
    assert popup.reload().status == 403  # final URL is not reusable
    popup.close()


def navigate_launch(ctx, sid, expected):
    page = ctx.new_page()
    # Either the Homarr-side gate rejects the link immediately, or the real
    # browser submits the token contained in the one-use handoff form.
    with page.expect_response(lambda r: (
        r.url.startswith(PANEL_HOME + "/api/fixture-service/") or
        (r.url == PANEL_HOME + "/api/service-launch/complete" and r.status != 303) or
        (r.url == HOME + "/__launch/" + sid and r.status != 200)
    ), timeout=15000) as receipt:
        page.goto(HOME + "/__launch/" + sid)
    response = receipt.value
    assert response.status == expected, (response.status, sid, response.url)
    assert "?" not in response.url
    page.close()


def capture(layout_page, widget, label):
    for text in ("Streaming", "Foto", "Downloader", "Utility", "Sicurezza", "Altro"):
        expect(widget.get_by_role("heading", name=text, exact=True)).to_be_visible(timeout=30000)
    expect(widget.locator("#login")).to_be_hidden()
    assert widget.locator("#admin-tools").evaluate("el => !el.open")
    expect(widget.locator("#launch-links a")).to_have_count(len(SERVICES))
    assert widget.locator(".category").nth(4).get_by_role("link").evaluate_all(
        'links => links.map(el => el.getAttribute("aria-label"))'
    ) == ["Apri Vaultwarden", "Apri Pi-hole"]
    assert widget.locator(".tiles").first.evaluate(
        "el => getComputedStyle(el).gridTemplateColumns.split(' ').length"
    ) == 2
    if label == "desktop":
        assert widget.locator("#launch-links a").evaluate_all(
            "links => links.filter(el => el.getBoundingClientRect().bottom <= 580).length"
        ) >= 12
    assert layout_page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    assert widget.locator("body").evaluate(
        "el => el.scrollWidth <= el.ownerDocument.documentElement.clientWidth + 1"
    )
    screenshots = os.environ.get("HOMARR_VISUAL_ARTIFACTS")
    if screenshots:
        target = Path(screenshots)
        target.mkdir(parents=True, exist_ok=True)
        layout_page.screenshot(path=str(target / (label + ".png")), full_page=True)


def assert_management(frame, admin_password):
    def click(label):
        frame.get_by_role("button", name=label, exact=True).click()

    def change(label):
        click(label)
        click("Conferma")

    click("Gestione servizi")
    click("Dettagli Jellyfin")
    expect(frame.get_by_role("heading", name="Jellyfin · Attivo")).to_be_visible()
    click("Leggi risorse")
    expect(frame.get_by_text("CPU: 10.2% · RAM: 2 MiB", exact=True)).to_be_visible()
    click("Ferma Jellyfin")
    click("Annulla")
    expect(frame.get_by_role("heading", name="Jellyfin · Attivo")).to_be_visible()
    change("Ferma Jellyfin")
    expect(frame.get_by_role("heading", name="Jellyfin · Fermo")).to_be_visible()
    change("Avvia Jellyfin")
    expect(frame.get_by_role("heading", name="Jellyfin · Attivo")).to_be_visible()
    frame.get_by_text("jellyfin-fixture · Attivo", exact=True).click()
    click("Leggi log")
    expect(frame.locator("#management-view pre")).to_contain_text("warning synthetic")
    frame.get_by_label("Filtro log").select_option("Errori")
    expect(frame.locator("#management-view pre")).to_have_text("error synthetic <script>fixture</script>")
    assert frame.locator("#management-view pre script").count() == 0
    change("Riavvia jellyfin-fixture")
    expect(frame.locator("#management-notice")).to_have_text("Operazione completata.")
    click("Dettagli Pi-hole")
    expect(frame.get_by_role("heading", name="Pi-hole · Attivo")).to_be_visible()
    expect(frame.get_by_role("button", name="Ferma Pi-hole", exact=True)).to_have_count(0)
    click("Modalità")
    change("Applica Risparmio")
    expect(frame.locator("#management-notice")).to_contain_text("Container saltati: 1")
    click("Backup e snapshot")
    expect(frame.get_by_text("Avvio copia non disponibile:", exact=False)).to_be_visible()
    expect(frame.get_by_role("button", name="Avvia copia conservativa", exact=True)).to_have_count(0)
    click("Leggi snapshot")
    expect(frame.get_by_text("11111111", exact=False)).to_be_visible()
    click("Leggi log backup")
    expect(frame.locator("#management-view pre")).to_have_text("synthetic log backup")
    change("Verifica archivio")
    expect(frame.locator("#management-notice")).to_contain_text("Operazione accodata")
    click("Backup e snapshot")
    change("Avvia copia conservativa")
    expect(frame.locator("#management-notice")).to_contain_text("Operazione accodata")
    click("Leggi snapshot")
    expect(frame.get_by_text("11111111", exact=False)).to_be_visible()
    expect(frame.get_by_text("22222222", exact=False)).to_be_visible()
    click("Utenti e permessi")
    frame.get_by_label("Nome utente", exact=True).fill("temporary-fixture")
    frame.get_by_label("Password nuova", exact=True).fill("Azure-Line+Test-525!")
    frame.get_by_label("Jellyfin", exact=True).check()
    click("Crea utente standard")
    expect(frame.get_by_text("temporary-fixture · jellyfin", exact=True)).to_be_visible()
    change("Revoca temporary-fixture")
    expect(frame.get_by_text("temporary-fixture · jellyfin", exact=True)).to_have_count(0)
    expect(frame.locator("#management-notice")).to_have_text("Account revocato.")
    click("Rete e sessione")
    expect(frame.get_by_text("fixture-device · Offline", exact=True)).to_be_visible()
    expect(frame.get_by_text("HTTPS Tailscale: attivo", exact=True)).to_be_visible()
    expect(frame.get_by_text("Sessione: pilot-admin · admin", exact=True)).to_be_visible()
    click("Accessi")
    frame.get_by_text("Servizio sintetico", exact=True).click()
    expect(frame.locator("#management-view pre")).to_have_text("echo synthetic")
    click("Amministrazione")
    try:
        expect(frame.get_by_text("Accessi degli ultimi sette giorni")).to_be_visible()
    except AssertionError:
        print("Synthetic admin view notice:", frame.locator("#management-notice").text_content())
        raise
    expect(frame.get_by_text("Fixture: 1 MiB usati", exact=True)).to_be_visible()
    click("Riavvia host")
    frame.get_by_label("Password amministratore", exact=True).fill("wrong-synthetic")
    click("Conferma riavvio host")
    expect(frame.locator("#management-notice")).to_contain_text("(403)")
    expect(frame.get_by_label("Password amministratore", exact=True)).to_have_value("")
    frame.get_by_label("Password amministratore", exact=True).fill(admin_password)
    click("Conferma riavvio host")
    expect(frame.locator("#management-notice")).to_have_text("Richiesta di riavvio accettata.")


def browser_check(root):
    with controls(root) as (passwords, events), sync_playwright() as pw:
        hosts = "--host-resolver-rules=MAP *.homeserver.test 127.0.0.1"
        with pw.chromium.launch(args=["--no-proxy-server", hosts]) as browser:
            anonymous = browser.new_context(ignore_https_errors=True, service_workers="block")
            for name in BOARDS.values():
                native_read(anonymous, name, False)
                page = anonymous.new_page()
                page.goto(HOME + board_route(name))
                expect(page.locator(f'iframe[src^="{WIDGET}"]')).to_have_count(0)
            assert anonymous.request.get(HOME + "/__launch/jellyfin", max_redirects=0).status == 401
            launcher_denials(anonymous, anon=True)
            anonymous.close()

            admin_setup = browser.new_context(ignore_https_errors=True, service_workers="block")
            homarr_login(admin_setup.new_page(), "pilot-admin", BOARDS["pilot-admin"])
            # New installs present a release-notes modal over the whole admin board.
            # Acknowledge it using the real Homarr operation, not a bypassed browser click.
            release_notes = admin_setup.request.post(HOME + "/api/trpc/updateChecker.markWhatsNewSeen",
                                                     data={"json": None, "meta": {"values": ["undefined"]}})
            assert release_notes.ok, (release_notes.status, release_notes.text()[:400])
            for name in BOARDS.values():
                write_native_layout(admin_setup, name, True)
            admin_setup.close()

            for username, board in BOARDS.items():
                admin = username == "pilot-admin"
                ctx = browser.new_context(ignore_https_errors=True, service_workers="block",
                                          color_scheme="dark", viewport={"width": 1440, "height": 1000})
                page = ctx.new_page()
                homarr_login(page, username, board)
                if not admin:
                    write_native_layout(ctx, board, False)
                if not admin:
                    # An ordinary authenticated user can query all global App records
                    # in Homarr, so none of these private catalog entries belong there.
                    response = ctx.request.get(HOME + "/api/trpc/app.selectable")
                    assert response.ok
                    assert "Vaultwarden" not in response.text() and WIDGET not in response.text()
                    expect(page.get_by_text("Vaultwarden", exact=True)).to_have_count(0)
                iframe = page.locator(f'iframe[src^="{WIDGET}"]')
                expect(iframe).to_be_visible(timeout=30000)
                expect(iframe).to_have_attribute("src", widget_url(board))
                expect(iframe).to_have_attribute("sandbox", SANDBOX)
                frame = iframe.content_frame
                expect(frame.get_by_role("heading", name="Controlli")).to_be_visible()

                def check(button, value):
                    frame.get_by_role("button", name=button, exact=True).click()
                    expect(frame.locator("#status")).to_have_text(value)

                check("Servizi", "services:401")
                refresh = frame.get_by_role("button", name="Aggiorna monitoraggio")
                refresh.click()
                expect(frame.locator("#monitor-message")).to_contain_text("Dati non disponibili")
                frame.get_by_label("Utente").fill(username)
                frame.get_by_label("Password").fill(passwords[username])
                check("Accedi", "login:200")
                expect(frame.locator("#login")).to_be_hidden()
                frame.locator("#admin-tools summary").click()
                expected = ",".join(sorted(SERVICES)) if admin else "jellyfin"
                check("Servizi", "services:200:" + expected)
                refresh.click()
                expect(frame.get_by_text("Jellyfin: Attivo", exact=True)).to_be_visible()
                assert ctx.request.get(PANEL_HOME + "/api/stats").status == 403
                if admin:
                    expect(frame.get_by_role("img", name="Grafico CPU")).to_be_visible()
                    expect(frame.get_by_role("img", name="Grafico RAM")).to_be_visible()
                    expect(frame.locator("#value-cpu")).to_have_text("31.5%")
                    expect(frame.locator("#value-ram")).to_have_text("25.0%")
                    refresh.click()
                    expect(frame.locator("#chart-cpu polyline")).to_have_attribute("points", re.compile(r"^4,[^ ]+ 14,"))
                    # An authorized operation proof is one-use and cannot change operation.
                    for op, endpoint in [("stats", "/api/stats"), ("users", "/api/stats")]:
                        issue = ctx.request.get(HOME + "/__launch/proof/" + op, headers={"Origin": PANEL_HOME})
                        assert issue.ok
                        proof = issue.json()["proof"]
                        result = ctx.request.get(PANEL_HOME + endpoint, headers={"X-Pilot-Admin-Proof": proof})
                        assert result.status == (200 if op == "stats" else 403)
                        assert ctx.request.get(PANEL_HOME + endpoint, headers={"X-Pilot-Admin-Proof": proof}).status == 403
                else:
                    expect(frame.get_by_role("img", name="Grafico CPU")).to_have_count(0)
                    expect(frame.locator("#monitor-services li")).to_have_count(1)
                launcher_denials(ctx)
                forged = ctx.request.post(PANEL_HOME + "/api/service-launch/complete",
                    headers={"Origin": PANEL_HOME, "Content-Type": "application/x-www-form-urlencoded"},
                    data="service=jellyfin&ticket=not-allowed")
                assert forged.status == 403
                for cookie in ctx.cookies():
                    if cookie["name"] == accounts.COOKIE:
                        assert cookie["domain"] == PANEL and cookie["httpOnly"] and cookie["sameSite"] == "Strict"
                    if cookie["name"] == "homarr.session-token":
                        assert cookie["domain"] == HOMARR and cookie["httpOnly"]
                launch_as_browser(ctx, frame, "Jellyfin", "SYNTHETIC LAUNCH: Jellyfin")
                if admin:
                    launch_as_browser(ctx, frame, "Vaultwarden", "SYNTHETIC LAUNCH: Vaultwarden")
                else:
                    expect(frame.get_by_role("link", name="Apri Vaultwarden")).to_have_count(0)
                    assert ctx.request.get(HOME + "/__launch/vaultwarden", max_redirects=0).status == 403
                if admin:
                    assert_management(frame, passwords[username])
                    frame.get_by_role("button", name="Backup e snapshot", exact=True).click()
                    expect(frame.get_by_role("heading", name="Backup e ripristino")).to_be_visible()
                    frame.locator("#admin-tools summary").click()
                    capture(layout_page=page, widget=frame, label="desktop")
                    frame.locator("#admin-tools summary").click()
                else:
                    expect(frame.locator("#management")).to_have_count(0)
                    for route in ("/api/services/jellyfin", "/api/modes", "/api/backup/status",
                                  "/api/tailscale/status", "/api/access", "/api/session/history", "/api/host/reboot", "/api/users"):
                        assert frame.locator("body").evaluate("async (_, url) => (await fetch(url)).status", route) == 403
                assert page.url == HOME + board_route(board)
                check("Esci", "logout:200")
                check("Servizi", "services:401")
                if not admin:
                    restricted = BOARDS["pilot-admin"]
                    native_read(ctx, restricted, False)
                    page.goto(HOME + board_route(restricted))
                    expect(page.locator(f'iframe[src^="{WIDGET}"]')).to_have_count(0)
                ctx.close()

            mobile = browser.new_context(ignore_https_errors=True, service_workers="block", color_scheme="dark",
                                         viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            page = mobile.new_page()
            homarr_login(page, "pilot-admin", BOARDS["pilot-admin"])
            frame = page.locator(f'iframe[src^="{WIDGET}"]').content_frame
            frame.get_by_label("Utente").fill("pilot-admin")
            frame.get_by_label("Password").fill(passwords["pilot-admin"])
            frame.get_by_role("button", name="Accedi", exact=True).click()
            expect(frame.locator("#status")).to_have_text("login:200")
            frame.get_by_role("button", name="Aggiorna monitoraggio").click()
            expect(frame.locator("#value-cpu")).to_have_text("31.5%")
            expect(frame.locator("#value-ram")).to_have_text("25.0%")
            capture(layout_page=page, widget=frame, label="mobile")
            frame.locator("#admin-tools summary").click()
            frame.get_by_role("button", name="Gestione servizi", exact=True).click()
            frame.get_by_role("button", name="Dettagli Jellyfin", exact=True).click()
            expect(frame.get_by_role("heading", name="Jellyfin · Fermo")).to_be_visible()
            assert frame.locator("body").evaluate(
                "el => el.scrollWidth <= document.documentElement.clientWidth + 1"
            )
            frame.get_by_role("button", name="Backup e snapshot", exact=True).click()
            expect(frame.get_by_role("heading", name="Backup e ripristino")).to_be_visible()
            frame.get_by_role("button", name="Utenti e permessi", exact=True).click()
            expect(frame.get_by_role("heading", name="Utenti e permessi")).to_be_visible()
            assert frame.locator("body").evaluate(
                "el => el.scrollWidth <= document.documentElement.clientWidth + 1"
            )
            mobile.close()

            for username in ROLE_MISMATCH:
                ctx = browser.new_context(ignore_https_errors=True, service_workers="block")
                homarr_login(ctx.new_page(), username, BOARDS["pilot-standard"])
                panel_login_api(ctx, username, passwords[username])
                # Same username with different effective roles cannot launch privileged destinations.
                navigate_launch(ctx, "vaultwarden", 403)
                navigate_launch(ctx, "jellyfin", 200)
                list_proof = ctx.request.get(HOME + "/__launch/proof/list", headers={"Origin": PANEL_HOME})
                assert list_proof.ok
                enumerated = ctx.request.get(PANEL_HOME + "/api/services",
                    headers={"X-Pilot-Admin-Proof": list_proof.json()["proof"]})
                assert enumerated.ok and [entry["id"] for entry in enumerated.json()] == ["jellyfin"]
                for op, path in (("stats", "/api/stats"), ("users", "/api/users"),
                                 ("backup", "/api/backup/trigger"),
                                 ("control", "/api/services/jellyfin/restart")):
                    method = "POST" if op in {"backup", "control"} else "GET"
                    issue = ctx.request.get(HOME + "/__launch/proof/" + op, headers={"Origin": PANEL_HOME})
                    if ROLE_MISMATCH[username][0]:
                        assert issue.ok
                        headers = {"X-Pilot-Admin-Proof": issue.json()["proof"]}
                    else:
                        assert issue.status == 403
                        headers = {}
                    headers |= {"Origin": PANEL_HOME, "X-HomeServer-Request": "1"}
                    assert ctx.request.fetch(PANEL_HOME + path, method=method, headers=headers).status == 403
                ctx.close()

            ctx = browser.new_context(ignore_https_errors=True, service_workers="block")
            homarr_login(ctx.new_page(), "pilot-standard", BOARDS["pilot-standard"])
            # Authenticated Homarr alone does not grant panel service access.
            navigate_launch(ctx, "jellyfin", 401)
            panel_login_api(ctx, "pilot-admin", passwords["pilot-admin"])
            navigate_launch(ctx, "jellyfin", 403)
            # Same immutable binding survives a legitimate backend rename.
            with accounts.database() as db:
                row = db.execute("SELECT id FROM users WHERE username='pilot-standard'").fetchone()
                original_id = row["id"]
                db.execute("UPDATE users SET username='panel-renamed' WHERE id=?", (original_id,))
            panel_login_api(ctx, "panel-renamed", passwords["pilot-standard"])
            navigate_launch(ctx, "jellyfin", 200)

            # Panel revocation kills outstanding proofs, even after re-login.
            issue = ctx.request.get(HOME + "/__launch/proof/list", headers={"Origin": PANEL_HOME})
            assert issue.ok
            headers = {"X-Pilot-Admin-Proof": issue.json()["proof"]}
            logout = ctx.request.post(PANEL_HOME + "/api/session/logout",
                headers={"Origin": PANEL_HOME, "X-HomeServer-Request": "1"}, data={})
            assert logout.ok
            panel_login_api(ctx, "panel-renamed", passwords["pilot-standard"])
            assert ctx.request.get(PANEL_HOME + "/api/services", headers=headers).status == 403

            # Homarr's own DB-backed logout session must also be revalidated at consumption.
            issue = ctx.request.get(HOME + "/__launch/proof/list", headers={"Origin": PANEL_HOME})
            assert issue.ok
            csrf = ctx.request.get(HOME + "/api/auth/csrf").json()["csrfToken"]
            logged_out = ctx.request.post(HOME + "/api/auth/signout",
                form={"csrfToken": csrf, "callbackUrl": HOME + "/"}, max_redirects=0)
            assert logged_out.status in (200, 302, 303)
            revoked = ctx.request.get(PANEL_HOME + "/api/services",
                headers={"X-Pilot-Admin-Proof": issue.json()["proof"]})
            assert revoked.status in (401, 403)

            # Delete and recreate with both the original username and exact numeric ID.
            homarr_login(ctx.new_page(), "pilot-standard", BOARDS["pilot-standard"])
            issue = ctx.request.get(HOME + "/__launch/proof/list", headers={"Origin": PANEL_HOME})
            assert issue.ok
            with accounts.database() as db:
                old_hash = db.execute("SELECT password FROM users WHERE id=?", (original_id,)).fetchone()["password"]
                db.execute("DELETE FROM users WHERE id=?", (original_id,))
                db.execute("""INSERT INTO users (id, username, password, role)
                              VALUES (?, 'pilot-standard', ?, 'standard')""", (original_id, old_hash))
                db.execute("INSERT INTO grants VALUES (?, 'jellyfin')", (original_id,))
                assert db.execute("SELECT 1 FROM pilot_subjects WHERE user_id=?", (original_id,)).fetchone() is None
            panel_login_api(ctx, "pilot-standard", passwords["pilot-standard"])
            denied = ctx.request.get(PANEL_HOME + "/api/services",
                headers={"X-Pilot-Admin-Proof": issue.json()["proof"]})
            assert denied.status == 403
            assert ctx.request.get(HOME + "/__launch/proof/list", headers={"Origin": PANEL_HOME}).status == 403
            assert ctx.request.get(HOME + "/__launch/not-an-upstream?url=https%3A%2F%2Fexample.invalid",
                                   max_redirects=0).status == 404
            assert ctx.request.get(HOME + "/api/auth/register", max_redirects=0).status == 404
            ctx.close()
        assert events == [("service", "jellyfin", None, "stop"), ("service", "jellyfin", None, "start"),
                          ("service", "jellyfin", "jellyfin-fixture", "restart"),
                          ("mode", "risparmio"), ("backup", "check", False), ("backup", "backup", True),
                          ("host", "reboot-ack-only")], events


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "seed":
        seed_native_board(Path(sys.argv[2]))
    else:
        with tempfile.TemporaryDirectory() as work:
            browser_check(Path(work))
        print("PASS: real Homarr native iframe, private board permissions and FastAPI role enforcement")


