"""Native FastAPI routes with temporary identities and fake Docker effects."""
import asyncio
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import tempfile
from threading import Thread
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from app import accounts, auth, backup, homarr_bridge as bridge, main
from provision_identity import migrate, pair, revoke

import sqlite3

HOMARR = "https://homarr.example.test"
CONTROLS = "https://controls.example.test"
SERVICE_LOGS = "/api/services/jellyfin/containers/jellyfin/logs?tail=200"


class HomarrSession(BaseHTTPRequestHandler):
    def do_GET(self):
        # Exercise the actual native HTTP client and route; no live service.
        assert self.path == "/api/auth/session"
        assert self.headers["Host"] == "homarr.example.test"
        assert self.headers["X-Forwarded-Host"] == "homarr.example.test"
        assert self.headers["X-Forwarded-Proto"] == "https"
        cookie = self.headers.get("Cookie", "").partition("=")[2]
        row = self.server.sessions.get(cookie)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"user": row} if row else {}).encode())

    def log_message(self, *_):
        pass


class NativeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = Path(tmp.name) / "accounts.sqlite3"
        other = db.with_name("homarr.sqlite")
        self.db = db
        self.addCleanup(patch.stopall)
        patch.object(accounts, "DB", db).start()
        patch.object(auth, "_fails", {}).start()  # isolated synthetic deployment per test case
        patch.dict("os.environ", {"HOMARR_BRIDGE_ENABLED": "1", "HOMARR_ORIGIN": HOMARR,
                                  "HOMARR_CONTROLS_WIDGET_ORIGIN": CONTROLS,
                                  "API_TOKEN": "legacy-is-not-real-" * 2}).start()
        patch.object(main.login_history, "daily_counts", return_value={}).start()
        self.fake_docker = Mock()
        self.fake_docker.api.containers.return_value = [{"Names": ["/jellyfin"], "State": "running"}]
        patch.object(main, "_client", return_value=self.fake_docker).start()
        self.passwd = secrets.token_urlsafe(35)
        self.identities = {}
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), HomarrSession)
        self.server.sessions = {}
        Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        patch.object(bridge, "INTERNAL", self.server.server_address).start()
        bridge._proofs.clear()
        self.addCleanup(bridge._proofs.clear)
        with sqlite3.connect(other) as con:
            con.execute('CREATE TABLE "user"(id TEXT PRIMARY KEY)')
        for admin, name in ((True, "owner"), (False, "viewer")):
            accounts.save_user(name, self.passwd, admin=admin, services=() if admin else ("jellyfin",))
        migrate(db, True)
        for admin, name in ((True, "owner"), (False, "viewer")):
            with accounts.database() as con:
                subject = con.execute("SELECT subject FROM pilot_subjects s JOIN users u ON s.user_id=u.id "
                                      "WHERE u.username=?", (name,)).fetchone()[0]
            homarr_id = f"immutable-homarr-{name}"
            with sqlite3.connect(other) as con:
                con.execute('INSERT INTO "user" VALUES (?)', (homarr_id,))
            pair(db, other, subject, homarr_id, True)
            token = secrets.token_urlsafe(32)
            self.server.sessions[token] = {"id": homarr_id, "permissions": ["admin"] if admin else []}
            panel = TestClient(main.app, base_url=CONTROLS)
            self.addCleanup(panel.close)
            self.assertEqual(panel.post("/api/session/login", headers=self.write(),
                                        json={"username": name, "password": self.passwd}).status_code, 200)
            self.identities[name] = (panel, token, subject)
        self.home = TestClient(main.app, base_url=HOMARR)
        self.addCleanup(self.home.close)

    def write(self):
        return {"Origin": CONTROLS, "X-HomeServer-Request": "1"}

    def mint(self, name, method, target, expected=200):
        token = self.identities[name][1]
        if token:
            self.home.cookies.set(bridge.COOKIE, token)
        r = self.home.post("/__launch/proof", headers={"Origin": CONTROLS},
                           json={"method": method, "target": target})
        self.assertEqual(r.status_code, expected, r.text)
        return r.json().get("proof")

    def perform(self, name, method, target, proof=None, **kw):
        panel = self.identities[name][0]
        headers = self.write()
        if proof is not None:
            headers["X-Homarr-Proof"] = proof
        return panel.request(method, target, headers=headers, **kw)

    def test_native_reads_allowlist_and_origin(self):
        self.assertEqual(self.perform("owner", "GET", "/api/services").status_code, 403)
        viewer = self.mint("viewer", "GET", "/api/services")
        out = self.perform("viewer", "GET", "/api/services", viewer)
        self.assertEqual(out.status_code, 200)
        self.assertEqual([s["id"] for s in out.json()], ["jellyfin"])
        self.assertEqual(out.json()[0]["containers"], [])
        self.assertEqual(self.perform("viewer", "GET", "/api/services", viewer).status_code, 403)
        self.mint("viewer", "GET", "/api/users", expected=403)
        self.mint("owner", "POST", "/api/services/jellyfin/delete", expected=404)
        self.mint("owner", "GET", SERVICE_LOGS + "&follow=1", expected=404)
        self.mint("owner", "GET", "http://another.target.test/api/services", expected=404)
        self.assertEqual(self.home.post("/__launch/proof", headers={"Origin": "https://other.example.test"},
                         json={"method": "GET", "target": "/api/services"}).status_code, 403)
        preflight = self.home.options("/__launch/proof", headers={"Origin": CONTROLS,
            "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"})
        self.assertEqual(preflight.status_code, 204)
        self.assertEqual(preflight.headers["Access-Control-Allow-Origin"], CONTROLS)
        anonymous = TestClient(main.app, base_url=CONTROLS)
        self.addCleanup(anonymous.close)
        self.assertEqual(anonymous.get("/api/services", headers={
            "X-API-Token": "legacy-is-not-real-" * 2,
            "X-Forwarded-Host": "controls.example.test",
            "X-Real-IP": "127.0.0.1",
        }).status_code, 401)
        self.assertEqual(self.home.get("/api/services", headers={"X-Forwarded-Host": "controls.example.test"}).status_code, 421)

    def test_mutations_are_actual_controller_and_revocable(self):
        path = "/api/services/jellyfin/start"
        proof = self.mint("owner", "POST", path)
        self.assertEqual(self.perform("owner", "POST", "/api/services/jellyfin/restart", proof).status_code, 403)
        self.fake_docker.containers.get.assert_not_called()
        with patch.object(main.desired, "record") as record:
            proof = self.mint("owner", "POST", path)
            self.assertEqual(self.perform("owner", "POST", path, proof).status_code, 200)
            self.fake_docker.containers.get.return_value.start.assert_called_once()
            record.assert_called_once()
        proof = self.mint("owner", "GET", "/api/users")
        self.server.sessions[self.identities["owner"][1]]["permissions"] = []
        self.assertEqual(self.perform("owner", "GET", "/api/users", proof).status_code, 403)
        self.server.sessions[self.identities["owner"][1]]["permissions"] = ["admin"]
        proof = self.mint("owner", "GET", "/api/users")
        self.assertEqual(self.perform("owner", "POST", "/api/session/logout").status_code, 204)
        self.assertEqual(self.perform("owner", "POST", "/api/session/login", json={"username":"owner", "password":self.passwd}).status_code, 200)
        self.assertEqual(self.perform("owner", "GET", "/api/users", proof).status_code, 403)
        proof = self.mint("owner", "GET", "/api/users")
        revoke(self.db, self.identities["owner"][2], True)
        self.assertEqual(self.perform("owner", "GET", "/api/users", proof).status_code, 401)
        self.assertEqual(self.perform("owner", "GET", "/api/session").status_code, 200)

    def test_bounded_tickets_and_failed_homarr_session(self):
        proof = self.mint("owner", "GET", "/api/users")
        del self.server.sessions[self.identities["owner"][1]]
        self.assertEqual(self.perform("owner", "GET", "/api/users", proof).status_code, 401)
        self.assertEqual(self.perform("owner", "GET", "/api/users", proof).status_code, 403)

        async def purge():
            entered = asyncio.Event()
            delay = asyncio.Event()
            ticks = 0
            async def tick(_):
                nonlocal ticks
                ticks += 1
                if ticks == 1:
                    entered.set()
                    await delay.wait()
                else:
                    await asyncio.Event().wait()
            with patch.object(bridge, "sleep", tick), patch.object(bridge, "monotonic", return_value=100):
                bridge._proofs["expired"] = (1, None)
                bridge._proofs["live"] = (200, None)
                task = asyncio.create_task(bridge.reap_expired_proofs())
                await entered.wait()
                delay.set()
                # One completed tick, then block subsequent ticks.
                await asyncio.sleep(0)
                self.assertNotIn("expired", bridge._proofs)
                self.assertIn("live", bridge._proofs)
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
                self.assertEqual(bridge._proofs, {})
        asyncio.run(purge())

    def test_preserve_mode_and_host_native_password(self):
        target = "/api/backup/jobs"
        with patch.object(backup, "get_client", return_value=object()), patch.object(backup, "start_job", return_value={"ok":True}) as start:
            for body in ({"kind":"forget"}, {"kind":"backup"}):
                r = self.perform("owner", "POST", target, self.mint("owner","POST",target), json=body)
                self.assertEqual(r.status_code, 403)
            start.assert_not_called()
            r = self.perform("owner","POST",target,self.mint("owner","POST",target),
                             json={"kind":"backup","preserve_existing":True})
            self.assertEqual(r.status_code, 202)
            self.assertEqual(start.call_args.kwargs, {"preserve_existing":True})
        reboot = Path(self.db).with_name("reboot.request")
        route = "/api/host/reboot"
        with patch.dict("os.environ", {"PANEL_HOST_REBOOT":"1"}), patch.object(main,"_REBOOT_REQUEST",reboot):
            self.assertEqual(self.perform("owner","POST",route,self.mint("owner","POST",route),
                                         json={"password":"incorrect"}).status_code, 403)
            self.assertFalse(reboot.exists())
            self.assertEqual(self.perform("owner","POST",route,self.mint("owner","POST",route),
                                         json={"password":self.passwd}).status_code, 202)
            self.assertTrue(reboot.is_file())


if __name__ == "__main__":
    unittest.main()
