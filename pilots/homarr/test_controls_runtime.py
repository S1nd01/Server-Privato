"""Real Homarr + production static module and actual API. Only the broker and effects are local CI adapters."""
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

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from playwright.sync_api import expect, sync_playwright
import uvicorn

import test_native_runtime as native
from launcher_fixture import HOMARR_COOKIE, Tickets, session_identity
from app import accounts, main

WIDGET_ORIGIN = "https://" + native.PANEL + ":17444"
WIDGET = WIDGET_ORIGIN + "/controls/"
HOME = native.HOME


class ProofRequest(BaseModel):
    method: str
    target: str


@contextmanager
def server(root):
    accounts.DB = root / "ephemeral.db"
    passwords = {name: secrets.token_urlsafe(25) for name in native.BOARDS}
    # Native account storage creates its schema only when the first admin is provisioned.
    accounts.save_user("pilot-admin", passwords["pilot-admin"], admin=True)
    accounts.save_user("pilot-standard", passwords["pilot-standard"], services=["jellyfin"])
    outer = FastAPI()
    proofs = Tickets()
    cors = {"Access-Control-Allow-Origin": WIDGET_ORIGIN, "Access-Control-Allow-Credentials": "true",
            "Access-Control-Allow-Methods": "POST", "Access-Control-Allow-Headers": "content-type", "Vary":"Origin"}

    def require_proof_origin(req):
        if req.url.netloc != native.HOMARR + ":17443" or req.headers.get("origin") != WIDGET_ORIGIN:
            raise HTTPException(403)

    @outer.options("/__launch/proof")
    def options(req: Request):
        require_proof_origin(req)
        return Response(status_code=204, headers=cors)

    @outer.post("/__launch/proof")
    def issue(req: Request, body: ProofRequest):
        require_proof_origin(req)
        if body.method not in {"GET","POST","DELETE"} or not body.target.startswith("/api/"):
            raise HTTPException(400)
        uid, admin = session_identity(req.cookies.get(HOMARR_COOKIE, ""), native.HOMARR + ":17443")
        return JSONResponse({"proof":proofs.issue((uid,admin,body.method,body.target))}, headers=cors)

    @outer.middleware("http")
    async def simulated_broker(req, next_call):
        path = req.url.path
        if not path.startswith("/api/"):
            return await next_call(req)
        if req.url.netloc != native.PANEL + ":17444":
            return Response(status_code=404)
        if (req.method,path) in {("GET","/api/session"),("POST","/api/session/login"),
                                 ("POST","/api/session/logout")}:
            return await next_call(req)
        user = accounts.current(req.cookies.get(accounts.COOKIE))
        if user is None:
            return Response(status_code=401)
        try:
            uid, admin, method, target = proofs.take(req.headers.get("x-homarr-proof"))
        except HTTPException:
            return Response(status_code=403)
        actual = path + ("?" + req.url.query if req.url.query else "")
        if (uid != user["username"] or admin != (user["role"] == "admin")
                or method != req.method or target != actual):
            return Response(status_code=403)
        return await next_call(req)

    outer.mount("/", main.app)
    docker = Mock()
    item = Mock()
    docker.containers.get.return_value = item
    docker.api.containers.return_value = [{"Names":["/" + c],"State":"running"}
        for group in main.SERVICES.values() for c in group["containers"]]
    cert, key = root / "cert.pem", root / "key.pem"
    subprocess.run(["openssl","req","-x509","-nodes","-newkey","rsa:2048","-days","1",
                    "-subj","/CN=" + native.PANEL,"-keyout",str(key),"-out",str(cert)],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    instance = uvicorn.Server(uvicorn.Config(outer, host="127.0.0.1", port=17444,
        ssl_keyfile=str(key), ssl_certfile=str(cert), lifespan="off", log_level="error"))
    thread = threading.Thread(target=instance.run, daemon=True)
    with patch.dict(os.environ, {"HOMARR_CONTROLS_ORIGIN":HOME,"HOMARR_CONTROLS_WIDGET_ORIGIN":WIDGET_ORIGIN}), \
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
            yield passwords, item
        finally:
            instance.should_exit = True
            thread.join(5)


def check(root):
    native.WIDGET = WIDGET
    native.widget_url = lambda _: WIDGET
    with server(root) as (passwords,item), sync_playwright() as pw:
        with pw.chromium.launch(args=["--no-proxy-server","--host-resolver-rules=MAP *.homeserver.test 127.0.0.1"]) as browser:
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
        print("PASS: production controls assets, live Homarr UI, real FastAPI routes with test-only proof adapter and mock effects")
