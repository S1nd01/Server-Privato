import hashlib
import importlib.util
import json
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import urlencode

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import accounts, main
from app.core import music


@pytest.fixture(autouse=True)
def reset(monkeypatch, tmp_path):
    monkeypatch.setattr(music, "CREDENTIALS", tmp_path / "music.json")
    monkeypatch.setattr(music, "CACHE", {"version": None, "until": 0.0, "data": None})
    monkeypatch.setattr(music, "FAILED", {"version": None, "until": 0.0})
    monkeypatch.setattr(music, "state", lambda: {"installed": True, "running": True})


def save(value):
    music.CREDENTIALS.write_text(json.dumps(value))
    music.CREDENTIALS.chmod(0o600)


def test_absent_key_no_network(monkeypatch):
    call = Mock()
    monkeypatch.setattr(music, "call", call)
    assert music.status()["configured"] is False
    call.assert_not_called()


def test_stopped_module_no_network(monkeypatch):
    save({"username": "listener", "password": "synthetic"})
    monkeypatch.setattr(music, "state", lambda: {"installed": True, "running": False})
    call = Mock()
    monkeypatch.setattr(music, "call", call)
    assert not music.status()["running"]
    call.assert_not_called()


def test_bad_permissions_and_symlink(tmp_path):
    save({"username": "listener", "password": "synthetic"})
    music.CREDENTIALS.chmod(0o644)
    with pytest.raises(HTTPException):
        music.credentials()
    music.CREDENTIALS.unlink()
    target = tmp_path / "elsewhere"
    target.write_text("{}")
    music.CREDENTIALS.symlink_to(target)
    with pytest.raises(HTTPException):
        music.credentials()


def test_auth_token_and_key(monkeypatch):
    monkeypatch.setattr(music.secrets, "token_hex", lambda _: "a"*32)
    assert music.auth({"username": "listener", "password": "synthetic"}) == {
        "u": "listener", "s": "a"*32,
        "t": hashlib.md5(("synthetic"+"a"*32).encode()).hexdigest()}
    key = "nds_"+"A"*22
    assert music.auth({"apiKey": key}) == {"apiKey": key}


def test_library_projection_cache_and_cooldown(monkeypatch):
    save({"username": "listener", "password": "synthetic"})
    call = Mock(return_value={"serverVersion": "0.65.0", "albumList2": {"album": [
        {"id":"album-1", "name":"Test", "artist":"Artist", "songCount":1,
         "path":"/secret", "url":"https://example.org", "duration":10}]}})
    monkeypatch.setattr(music, "call", call)
    result = music.status()
    assert result["albums"] == [{"id":"album-1","name":"Test","artist":"Artist","songCount":1,"duration":10}]
    assert result["reachable"]
    assert music.status() == result
    call.assert_called_once()
    music.CACHE["until"] = 0
    call.side_effect = HTTPException(409, "bad auth")
    with pytest.raises(HTTPException):
        music.status()
    with pytest.raises(HTTPException):
        music.status()
    assert call.call_count == 2


def test_relay_allowlist():
    path = Path(__file__).resolve().parents[2] / "music-bridge/bridge.py"
    spec = importlib.util.spec_from_file_location("music_bridge", path)
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    data = {"apiKey": "nds_"+"A"*22}
    assert bridge.parameters("/albums", urlencode(data).encode()) == {
        **data, "v":"1.16.1", "c":"HomeServer", "f":"json","type":"newest","size":"30"}
    for endpoint in ("/stream", "/startScan", "/albums?size=500", "http://example.org/"):
        assert bridge.parameters(endpoint, urlencode(data).encode()) is None
    assert bridge.parameters("/ping", urlencode({**data, "u":"x"}).encode()) is None


def test_admin_route(monkeypatch):
    monkeypatch.setattr(accounts, "admin_exists", lambda: True)
    monkeypatch.setattr(accounts, "current", lambda token: None)
    client = TestClient(main.app)
    assert client.get("/api/music").status_code == 401
    monkeypatch.setattr(accounts, "current", lambda token: {"id":2,"username":"standard","role":"standard"})
    assert client.get("/api/music").status_code == 403
    monkeypatch.setattr(accounts, "current", lambda token: {"id":1,"username":"admin","role":"admin"})
    assert client.get("/api/music").json()["configured"] is False
