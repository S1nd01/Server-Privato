import base64
from contextlib import nullcontext
import importlib.util
import json
from pathlib import Path
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import accounts, main
from app.core import downloads as d, events

H = "a" * 40
OTHER = "b" * 40


def row(**overrides):
    return {"hash": H, "category": d.CATEGORY, "save_path": d.SAVE_PATH + "/",
            "name": "File di prova", "progress": 1, "amount_left": 0, "size": 1024,
            "state": "stoppedUP", "dlspeed": 0, "upspeed": 0, **overrides}


def test_magnet_only_hash():
    assert d.canonical_magnet("magnet:?xt=urn:btih:" + H.upper() + "&tr=http://127.0.0.1/") == H
    b32 = base64.b32encode(bytes.fromhex(H)).decode()
    assert d.canonical_magnet("magnet:?xt=urn:btih:" + b32) == H


@pytest.mark.parametrize("value", ["https://example.org/file", "magnet:?xt=urn:btmh:abc",
                                    "magnet:?xt=urn:btih:" + H + "&xt=urn:btih:" + OTHER])
def test_bad_magnets(value):
    with pytest.raises(HTTPException):
        d.canonical_magnet(value)


def test_add_canonical_stopped_and_duplicate(monkeypatch):
    monkeypatch.setattr(d, "mutation", nullcontext)
    monkeypatch.setattr(d, "check_disk", Mock())
    rows = Mock(return_value=[])
    monkeypatch.setattr(d, "torrent_rows", rows)
    call = Mock(return_value=b"Ok.")
    monkeypatch.setattr(d, "call", call)
    body = d.AddRequest(magnet="magnet:?xt=urn:btih:" + H + "&tr=http://example.org", authorized=True)
    assert d.add(body)["hash"] == H
    sent = call.call_args.args[2]
    assert sent["urls"] == "magnet:?xt=urn:btih:" + H
    assert sent["category"] == d.CATEGORY and sent["savepath"] == d.SAVE_PATH
    assert sent["stopped"] == "true" and sent["autoTMM"] == "false"
    rows.return_value = [row(category="radarr")]
    call.reset_mock()
    with pytest.raises(HTTPException) as exc:
        d.add(body)
    assert exc.value.status_code == 409
    call.assert_not_called()


def test_explicit_permission():
    with pytest.raises(HTTPException):
        d.add(d.AddRequest(magnet="magnet:?xt=urn:btih:" + H))


@pytest.mark.parametrize("change", [{"category": "sonarr"}, {"save_path": "/media/Film"}, {"hash": OTHER}])
def test_foreign_torrent_cannot_be_controlled(monkeypatch, change):
    monkeypatch.setattr(d, "mutation", nullcontext)
    monkeypatch.setattr(d, "torrent_rows", lambda **kw: [row(**change)])
    call = Mock()
    monkeypatch.setattr(d, "call", call)
    with pytest.raises(HTTPException) as exc:
        d.control(H, "remove")
    assert exc.value.status_code == 404
    call.assert_not_called()


def test_remove_keeps_files(monkeypatch):
    monkeypatch.setattr(d, "mutation", nullcontext)
    monkeypatch.setattr(d, "torrent_rows", lambda **kw: [row()])
    call = Mock(return_value=b"")
    monkeypatch.setattr(d, "call", call)
    d.control(H, "remove")
    call.assert_called_once_with("POST", "torrents/delete", {"hashes": H, "deleteFiles": "false"}, decode=False)


def test_completed_event_idempotent(tmp_path, monkeypatch):
    monkeypatch.setattr(events, "DB", tmp_path / "events.sqlite3")
    monkeypatch.setattr(d, "mutation", nullcontext)
    monkeypatch.setattr(d, "torrent_rows", lambda **kw: [row()])
    first = d.control(H, "record")
    assert first["topic"] == "download.completed"
    assert d.control(H, "record") == first
    assert events.list_events(10)["counts"] == {"recorded": 1}
    monkeypatch.setattr(d, "torrent_rows", lambda **kw: [row(state="checkingUP")])
    with pytest.raises(HTTPException):
        d.control(H, "record")


def test_add_response_compatibility():
    assert d.accepted_add(b"Ok.")
    assert d.accepted_add(b'{"success_count":0,"pending_count":1,"failure_count":0}')
    assert not d.accepted_add(b'{"success_count":0,"pending_count":0,"failure_count":1}')
    assert not d.accepted_add(b"Fails.")


def test_routes_admin_and_csrf(monkeypatch):
    monkeypatch.setattr(accounts, "admin_exists", lambda: True)
    monkeypatch.setattr(accounts, "current", lambda token: None)
    client = TestClient(main.app)
    assert client.get("/api/downloads").status_code == 401
    monkeypatch.setattr(accounts, "current", lambda token: {"id": 2, "username": "standard", "role": "standard"})
    assert client.get("/api/downloads").status_code == 403
    monkeypatch.setattr(accounts, "current", lambda token: {"id": 1, "username": "admin", "role": "admin"})
    payload = {"magnet": "magnet:?xt=urn:btih:" + H, "authorized": False}
    assert client.post("/api/downloads", json=payload).status_code == 403
    assert client.post("/api/downloads", json=payload, headers={"X-HomeServer-Request": "1"}).status_code == 409


def test_relay_unix_socket_and_fixed_destination(tmp_path, monkeypatch):
    path = Path(__file__).resolve().parents[2] / "download-bridge/bridge.py"
    spec = importlib.util.spec_from_file_location("download_bridge", path)
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    calls = []

    class Upstream(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append((self.path, self.headers["Host"]))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"v5.1.0")
        def log_message(self, *_):
            pass

    http = HTTPServer(("127.0.0.1", 0), Upstream)
    original = bridge.http.client.HTTPConnection
    monkeypatch.setattr(bridge.http.client, "HTTPConnection",
                        lambda host, port, timeout: original("127.0.0.1", http.server_port, timeout=timeout))
    unix = bridge.Server(str(tmp_path / "test.sock"), bridge.Handler)
    monkeypatch.setattr(d, "SOCKET", str(tmp_path / "test.sock"))
    threads = [threading.Thread(target=server.serve_forever, daemon=True) for server in (http, unix)]
    for thread in threads:
        thread.start()
    try:
        status, data, _ = d.exchange("GET", "app/version")
        assert (status, data) == (200, b"v5.1.0")
        assert calls == [("/api/v2/app/version", "qbittorrent:8080")]
        assert d.exchange("GET", "app/preferences")[0] == 403
        assert d.exchange("POST", "torrents/setLocation", {"hashes": H})[0] == 403
        assert d.exchange("POST", "torrents/delete", {"hashes": H, "deleteFiles": "true"})[0] == 403
        assert d.exchange("POST", "torrents/start", {"hashes": "all"})[0] == 403
        assert d.exchange("POST", "torrents/add", {"urls": "https://example.org/file"})[0] == 403
        assert d.exchange("GET", "torrents/info?hashes=all")[0] == 403
        assert len(calls) == 1
    finally:
        for server in (unix, http):
            server.shutdown()
            server.server_close()
        for thread in threads:
            thread.join(timeout=2)


@pytest.mark.parametrize("status,name", [(200,"SID"), (204,"QBT_SID_8080")])
def test_session_cookie_versions(monkeypatch, status, name):
    monkeypatch.setattr(d, "_session", None)
    monkeypatch.setattr(d, "_credential_version", None)
    monkeypatch.setattr(d, "_retry_after", 0.0)
    monkeypatch.setattr(d, "credentials", lambda: ({"username":"admin","password":"test-value"}, (1,1)))
    monkeypatch.setattr(d, "exchange", lambda *a, **k: (status, b"", name+"=synthetic_session; Path=/; HttpOnly"))
    assert d.login() == name+"=synthetic_session"


def test_vpn_policy_blocks_network_actions_but_not_stop(monkeypatch):
    from app.core import vpn
    monkeypatch.setenv("CORE_REQUIRE_DOWNLOAD_VPN", "1")
    monkeypatch.setattr(d, "mutation", nullcontext)
    monkeypatch.setattr(d, "check_disk", Mock())
    monkeypatch.setattr(d.orchestrator, "current_inventory", lambda: {})
    monkeypatch.setattr(d, "torrent_rows", lambda **kw: [row()] if kw.get("hashes") else [])
    call = Mock()
    monkeypatch.setattr(d, "call", call)
    digest = row()["hash"]
    with pytest.raises(HTTPException):
        d.control(digest, "start")
    call.assert_not_called()
    d.control(digest, "stop")
    assert call.call_count == 1
