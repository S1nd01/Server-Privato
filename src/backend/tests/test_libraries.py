import importlib.util
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import threading
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import accounts, main
from app.core import libraries as lib

KEY = "A" * 32


@pytest.fixture(autouse=True)
def reset(tmp_path, monkeypatch):
    monkeypatch.setattr(lib, "PANEL", tmp_path)
    monkeypatch.setattr(lib, "CACHE", {mode: {} for mode in lib.MODES})
    monkeypatch.setattr(lib, "state", lambda mode: {
        "installed": True, "running": True, "containers": {mode: "running"}})


def save(mode):
    p = lib.credential_path(mode)
    p.write_text(json.dumps({"api_key": KEY}))
    p.chmod(0o600)
    return p


def test_not_configured_or_stopped_never_contacts_engine(monkeypatch):
    call = Mock()
    monkeypatch.setattr(lib, "call", call)
    assert lib.photos()["configured"] is False
    save("photos")
    monkeypatch.setattr(lib, "state", lambda mode: {
        "installed": True, "running": False, "containers": {mode: "exited"}})
    result = lib.photos()
    assert result["configured"] and not result["running"]
    call.assert_not_called()


def test_key_permissions_symlink_and_separation(tmp_path):
    p = save("photos")
    assert lib.credentials("media") == (None, None)
    assert lib.credentials("photos")[0] == KEY
    p.chmod(0o644)
    with pytest.raises(HTTPException):
        lib.credentials("photos")
    p.unlink()
    other = tmp_path / "secret"
    other.write_text("{}")
    p.symlink_to(other)
    with pytest.raises(HTTPException):
        lib.credentials("photos")


def test_photos_projection_and_sorting(monkeypatch):
    save("photos")
    call = Mock(side_effect=[
        {"images": 5, "videos": 2, "total": 7, "secret": KEY},
        [{"id":"old", "albumName":"Old", "updatedAt":"2025-01-01", "assetCount":2},
         {"id":"new", "albumName":"New", "updatedAt":"2026-01-01", "assetCount":5,
          "owner":{"email":"private@example.org"}, "path":"/private"}],
    ])
    monkeypatch.setattr(lib, "call", call)
    result = lib.photos()
    assert result["counts"] == {"images":5, "videos":2, "total":7}
    assert [r["id"] for r in result["items"]] == ["new","old"]
    assert set(result["items"][0]) == {"id","name","asset_count","updated_at"}
    assert KEY not in json.dumps(result)
    assert lib.photos() == result and call.call_count == 2


def test_media_projection_filters_and_limit(monkeypatch):
    save("media")
    monkeypatch.setattr(lib, "call", Mock(side_effect=[
        {"MovieCount":23, "SeriesCount":2, "EpisodeCount":12},
        {"Items":[{"Id":"x","Name":"Track","Type":"Audio"}] +
         [{"Id":str(i),"Name":"Film","Type":"Movie","ProductionYear":2025,
           "Path":"/private","MediaSources":[{}]} for i in range(23)]}
    ]))
    result = lib.media()
    assert result["reachable"] and len(result["items"]) == 20
    assert set(result["items"][0]) == {"id","name","type","year"}


def test_listing_failure_does_not_erase_counts(monkeypatch):
    save("photos")
    monkeypatch.setattr(lib, "call", Mock(side_effect=[
        {"images":3}, HTTPException(409,"album.read missing")]))
    result = lib.photos()
    assert result["reachable"] and result["counts"]["images"] == 3
    assert result["listing_error"] and result["items"] == []


def test_rejected_key_does_not_log_out_core_and_has_cooldown(monkeypatch):
    save("photos")
    call = Mock(side_effect=HTTPException(409,"Invalid key"))
    monkeypatch.setattr(lib, "call", call)
    result = lib.photos()
    assert result["running"] and not result["reachable"] and result["error"]
    assert lib.photos() == result
    call.assert_called_once()


def test_admin_only(monkeypatch):
    monkeypatch.setattr(accounts, "admin_exists", lambda: True)
    monkeypatch.setattr(accounts, "current", lambda token: None)
    api = TestClient(main.app)
    for endpoint in ("photos","media"):
        assert api.get("/api/"+endpoint).status_code == 401
    monkeypatch.setattr(accounts, "current", lambda token: {"id":2,"username":"standard","role":"standard"})
    for endpoint in ("photos","media"):
        assert api.get("/api/"+endpoint).status_code == 403
    monkeypatch.setattr(accounts, "current", lambda token: {"id":1,"username":"admin","role":"admin"})
    for endpoint in ("photos","media"):
        assert api.get("/api/"+endpoint).json()["configured"] is False
        assert api.post("/api/"+endpoint,headers={"X-HomeServer-Request":"1"}).status_code == 405


@pytest.mark.parametrize("mode,host,header,paths", [
    ("photos","immich_server","x-api-key", ["/api/assets/statistics","/api/albums"]),
    ("media","jellyfin","X-Emby-Token", ["/Items/Counts",
     "/Items?Recursive=true&IncludeItemTypes=Movie,Series&SortBy=DateCreated&SortOrder=Descending&Limit=20&EnableImages=false&EnableUserData=false"])
])
def test_real_unix_socket_fixed_upstream(mode, host, header, paths, tmp_path, monkeypatch):
    path = Path(__file__).resolve().parents[2] / "library-bridge/bridge.py"
    spec = importlib.util.spec_from_file_location("library_bridge", path)
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    calls = []

    class Upstream(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append((self.path, self.headers[header]))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")
        def log_message(self, *_):
            pass

    http = HTTPServer(("127.0.0.1",0), Upstream)
    original = bridge.http.client.HTTPConnection
    def connect(target, port, timeout):
        assert target == host and port in {2283,8096}
        return original("127.0.0.1",http.server_port,timeout=timeout)
    monkeypatch.setattr(bridge.http.client,"HTTPConnection",connect)
    sock = str(tmp_path / "lib.sock")
    unix = bridge.Server(sock,bridge.Handler,mode)
    original_init = lib.UnixConnection.__init__
    def init(self, mode):
        original_init(self,mode)
        self.path = sock
    monkeypatch.setattr(lib.UnixConnection,"__init__",init)
    threads = [threading.Thread(target=server.serve_forever,daemon=True) for server in (http,unix)]
    for thread in threads:
        thread.start()
    try:
        assert lib.call(mode,"counts",KEY) == {}
        assert lib.call(mode,"recent",KEY) == {}
        for verb,endpoint in (("GET","/recent?path=/etc/passwd"),("GET","/delete"),("POST","/counts")):
            c=lib.UnixConnection(mode)
            c.request(verb,endpoint,headers={"X-Library-Key":KEY})
            assert c.getresponse().status in {403,501}
            c.close()
        assert calls == [(path,KEY) for path in paths]
    finally:
        for server in (unix,http):
            server.shutdown()
            server.server_close()
        for thread in threads:
            thread.join(timeout=2)
