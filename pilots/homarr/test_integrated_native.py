"""Real Homarr + production controls, immutable native bridge and FastAPI; only effects are mocked."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
import os
import secrets
import subprocess
import sys
import threading
import time

from playwright.sync_api import expect, sync_playwright
import uvicorn

import test_native_runtime as native
from provision_identity import migrate, pair
from app import accounts, main, homarr_bridge, backup

WIDGET_ORIGIN = "https://" + native.PANEL
WIDGET = WIDGET_ORIGIN + "/controls/"
HOME = "https://" + native.HOMARR


@contextmanager
def server(root):
    accounts.DB = root / "ephemeral.db"
    passwords = {name: secrets.token_urlsafe(25) for name in native.BOARDS}
    accounts.save_user("pilot-admin", passwords["pilot-admin"], admin=True)
    accounts.save_user("pilot-standard", passwords["pilot-standard"], services=["jellyfin"])
    migrate(accounts.DB, True)
    for name in native.BOARDS:
        with accounts.database() as db:
            subject = db.execute("SELECT subject FROM pilot_subjects s JOIN users u ON u.id=s.user_id WHERE username=?", (name,)).fetchone()[0]
        pair(accounts.DB, Path(os.environ["SYNTHETIC_HOMARR_DB"]), subject, name, True)
    docker = Mock()
    item = Mock()
    docker.containers.get.return_value = item
    docker.api.containers.return_value = [{"Names":["/" + c],"State":"running"}
        for group in main.SERVICES.values() for c in group["containers"]]
    instance = uvicorn.Server(uvicorn.Config(main.app,host="127.0.0.1",port=17444,log_level="error"))
    thread = threading.Thread(target=instance.run, daemon=True)
    jobs = Mock(return_value={"kind":"backup","status":"queued"})
    with patch.dict(os.environ, {"HOMARR_BRIDGE_ENABLED":"1","HOMARR_ORIGIN":HOME,
                                 "HOMARR_CONTROLS_ORIGIN":HOME,"HOMARR_CONTROLS_WIDGET_ORIGIN":WIDGET_ORIGIN}), \
         patch.object(homarr_bridge,"INTERNAL",("127.0.0.1",17575)), \
         patch.object(backup,"start_retention_worker",threading.Event), \
         patch.object(backup,"start_job",jobs), patch.object(backup,"get_client",lambda:docker), \
         patch.object(main,"_client",lambda:docker), patch.object(main.desired,"record",Mock()), \
         patch.object(main.login_history,"FILE",root / "ephemeral-history.db"), \
         patch.object(main.stats,"collect",lambda _: {"host":{"cpu_percent":31.5,"mem_total":8000,"mem_used":2000}}):
        thread.start()
        try:
            for _ in range(100):
                if instance.started:
                    break
                time.sleep(0.04)
            assert instance.started
            yield passwords, item, jobs
        finally:
            instance.should_exit = True
            thread.join(5)


def check(root):
    native.HOME = HOME
    native.WIDGET = WIDGET
    native.widget_url = lambda _: WIDGET
    with server(root) as (passwords,item,jobs), sync_playwright() as pw:
        with pw.chromium.launch(args=["--no-proxy-server","--host-resolver-rules=MAP *.homeserver.test 127.0.0.1"]) as browser:
            anon = browser.new_context(ignore_https_errors=True)
            assert anon.request.get(HOME + "/__launch/jellyfin").status == 404
            assert anon.request.get(WIDGET_ORIGIN + "/pannello/").status == 404
            anon.close()
            setup = browser.new_context(ignore_https_errors=True, service_workers="block")
            native.homarr_login(setup.new_page(),"pilot-admin",native.BOARDS["pilot-admin"])
            check_notes = setup.request.post(HOME + "/api/trpc/updateChecker.markWhatsNewSeen",
                                             data={"json":None,"meta":{"values":["undefined"]}})
            assert check_notes.ok
            for board in native.BOARDS.values():
                native.write_native_layout(setup,board,True)
            setup.close()

            for username,viewport,expected in (("pilot-admin",1440,20),("pilot-standard",390,1)):
                context = browser.new_context(ignore_https_errors=True, service_workers="block",
                    viewport={"width":viewport,"height":940})
                page = context.new_page()
                native.homarr_login(page,username,native.BOARDS[username])
                frame = page.locator(f'iframe[src="{WIDGET}"]').content_frame
                observed = []
                page.on("response", lambda response: observed.append((response.request.method, response.url.split("?")[0], response.status))
                        if "/__launch/proof" in response.url or "/api/session" in response.url or "/api/services" in response.url else None)
                frame.get_by_label("Utente", exact=True).fill(username)
                frame.get_by_label("Password", exact=True).fill(passwords[username])
                frame.get_by_role("button",name="Accedi",exact=True).click()
                try:
                    expect(frame.locator(".tile")).to_have_count(expected)
                except AssertionError:
                    print("Browser request statuses:", observed)
                    print("Widget status:", frame.locator("#monitor-message").text_content())
                    raise
                expect(frame.locator("#login")).to_be_hidden()
                expect(frame.locator("#launch-links a")).to_have_count(0)
                assert frame.locator("body").evaluate("el => el.scrollWidth <= el.ownerDocument.documentElement.clientWidth + 1")
                assert context.request.get(WIDGET_ORIGIN + "/api/services").status == 403
                assert context.request.post(HOME + "/__launch/proof", headers={"Origin":WIDGET_ORIGIN},
                    data={"method":"GET","target":"/api/fixture-service/jellyfin"}).status == 404
                assert context.request.get(HOME + "/__launch/jellyfin").status == 404
                if username == "pilot-admin":
                    expect(frame.locator("#value-cpu")).to_have_text("31.5%")
                    frame.locator("#admin-tools summary").click()
                    frame.get_by_role("button",name="Gestione servizi",exact=True).click()
                    expect(frame.get_by_role("button",name="Dettagli RomM",exact=True)).to_have_count(0)
                    frame.get_by_role("button",name="Dettagli Jellyfin",exact=True).click()
                    expect(frame.get_by_text("Film, serie e musica in streaming",exact=True)).to_be_visible()
                    frame.get_by_role("button",name="Ferma Jellyfin",exact=True).click()
                    item.stop.assert_not_called()
                    frame.get_by_role("button",name="Conferma",exact=True).click()
                    expect(frame.locator("#management-notice")).to_have_text("Operazione completata.")
                    item.stop.assert_called_once()
                    issued = context.request.post(HOME + "/__launch/proof", headers={"Origin":WIDGET_ORIGIN},
                        data={"method":"POST","target":"/api/backup/jobs"})
                    assert issued.ok
                    outcome = context.request.post(WIDGET_ORIGIN + "/api/backup/jobs",
                        headers={"Origin":WIDGET_ORIGIN,"X-HomeServer-Request":"1","X-Homarr-Proof":issued.json()["proof"]},
                        data={"kind":"backup","preserve_existing":True})
                    assert outcome.status == 202, outcome.text()
                    assert jobs.call_args.args[1] == "backup" and jobs.call_args.kwargs == {"preserve_existing":True}
                else:
                    expect(frame.locator("#management")).to_be_hidden()
                    expect(frame.get_by_text("Vaultwarden",exact=True)).to_have_count(0)
                context.close()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "seed":
        native.seed_native_board(Path(sys.argv[2]))
    else:
        with TemporaryDirectory() as work:
            check(Path(work))
        print("PASS: production controls assets, native Homarr, native immutable role bridge, real FastAPI and mocked effects")
