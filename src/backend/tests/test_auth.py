from hashlib import sha256

from fastapi.testclient import TestClient

from app import auth
from app.main import app

TOKEN = "x" * 32


def test_limite_tentativi_e_scadenza(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(auth, "time", type("Clock", (), {"monotonic": lambda: now[0]}))
    monkeypatch.setattr(auth, "_fails", {})
    monkeypatch.setenv("API_TOKEN_HASH", "sha256:" + sha256(TOKEN.encode()).hexdigest())
    client = TestClient(app)

    for _ in range(auth.MAX_FAILS):
        assert client.get("/api/session").status_code == 401

    blocked = client.get("/api/session")
    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"] == "60"
    assert client.get("/api/session", headers={"X-API-Token": TOKEN}).status_code == 200

    now[0] += auth.WINDOW_S
    assert client.get("/api/session").status_code == 401


def test_memoria_del_limite_client(monkeypatch):
    monkeypatch.setattr(auth, "_fails", {})
    monkeypatch.setattr(auth, "MAX_TRACKED_CLIENTS", 2)
    assert not auth._too_many_failures("a", 0)
    assert not auth._too_many_failures("b", 1)
    assert auth._too_many_failures("c", 2)
    assert set(auth._fails) == {"a", "b"}
    assert not auth._too_many_failures("c", auth.WINDOW_S)
    assert set(auth._fails) == {"b", "c"}
