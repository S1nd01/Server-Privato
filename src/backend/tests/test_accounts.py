from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import accounts, auth, main

ADMIN_PASSWORD = "Quattro fiumi corrono verso il mare"
STANDARD_PASSWORD = "La bicicletta blu gira intorno al mondo"
WRITE = {"X-HomeServer-Request": "1"}


@pytest.fixture
def setup_accounts(tmp_path, monkeypatch):
    monkeypatch.setattr(accounts, "DB", tmp_path / "accounts.sqlite3")
    monkeypatch.setattr(auth, "_fails", {})
    monkeypatch.setenv("API_TOKEN", "x" * 40)
    monkeypatch.delenv("API_TOKEN_HASH", raising=False)
    monkeypatch.setattr(main.login_history, "daily_counts", lambda **kwargs: [])
    monkeypatch.setattr(main, "_client", lambda: SimpleNamespace())
    monkeypatch.setattr(main, "_snapshot", lambda client: {"jellyfin": "running"})
    accounts.save_user("admin", ADMIN_PASSWORD, admin=True)


def login(client, username, password):
    return client.post("/api/session/login", headers=WRITE, json={"username": username, "password": password})


def test_account_e_isolamento_dei_ruoli(setup_accounts):
    admin = TestClient(main.app, base_url="https://localhost")
    standard = TestClient(main.app, base_url="https://localhost")

    denied = admin.get("/api/session", headers={"X-API-Token": "x" * 40})
    assert denied.status_code == 401
    response = login(admin, "ADMIN", ADMIN_PASSWORD)
    assert response.json() == {"username": "admin", "role": "admin"}
    assert {"HttpOnly", "Secure", "SameSite=strict"} <= set(response.headers["set-cookie"].split("; "))

    user_catalog = admin.get("/api/users", headers=WRITE).json()
    assert any(category["id"] == "download" for category in user_catalog["categories"])
    assert any(service["id"] == "download" for service in user_catalog["services"])
    assert "syncthing" in accounts.ASSIGNABLE

    data = {"username": "Mattia", "password": STANDARD_PASSWORD, "services": ["jellyfin"]}
    assert admin.post("/api/users", json=data).status_code == 403
    assert admin.post("/api/users", json={**data, "password": "password123456789"}, headers=WRITE).status_code == 422
    assert admin.post("/api/users", json={**data, "services": ["portainer"]}, headers=WRITE).status_code == 422
    assert admin.post("/api/users", json=data, headers=WRITE).status_code == 201
    assert admin.post("/api/users", json={**data, "username": "mattia"}, headers=WRITE).status_code == 409
    assert login(standard, "Mattia", STANDARD_PASSWORD).json()["role"] == "standard"
    services = standard.get("/api/services").json()
    assert [service["id"] for service in services] == ["jellyfin"]
    assert services[0]["containers"] == []
    for method, path in [
        ("GET", "/api/services/jellyfin"),
        ("GET", "/api/stats"),
        ("GET", "/api/backup/status"),
        ("GET", "/api/services/jellyfin/containers/jellyfin/logs"),
        ("GET", "/api/users"),
        ("POST", "/api/services/jellyfin/start"),
        ("POST", "/api/host/reboot"),
        ("POST", "/api/backup/jobs"),
    ]:
        assert standard.request(method, path, headers=WRITE).status_code == 403

    with accounts.database() as db:
        values = [row["password"] for row in db.execute("SELECT password FROM users")]
        assert all(value.startswith("$argon2id$") for value in values)
        assert len(db.execute("SELECT digest FROM sessions").fetchone()[0]) == 64

    assert admin.delete("/api/users/mattia", headers=WRITE).status_code == 204
    assert standard.get("/api/services").status_code == 401



def test_autorizzazione_reverse_proxy_per_servizio(setup_accounts):
    admin = TestClient(main.app, base_url="https://localhost")
    standard = TestClient(main.app, base_url="https://localhost")
    anonymous = TestClient(main.app, base_url="https://localhost")

    assert anonymous.get("/api/proxy-auth/download").status_code == 401
    assert login(admin, "admin", ADMIN_PASSWORD).status_code == 200
    accounts.save_user("utente", STANDARD_PASSWORD, services=["download"])
    response = login(standard, "utente", STANDARD_PASSWORD)
    assert response.status_code == 200
    assert "Path=/" in response.headers["set-cookie"]

    assert standard.get("/api/proxy-auth/download").status_code == 204
    same_origin = {
        "X-Forwarded-Method": "POST",
        "X-Forwarded-Host": "homeserver.example.ts.net:7878",
        "X-HS-Expected-Port": "7878",
        "Origin": "https://homeserver.example.ts.net:7878",
    }
    assert standard.get("/api/proxy-auth/download", headers=same_origin).status_code == 204
    cross_port = {**same_origin, "Origin": "https://homeserver.example.ts.net:5055"}
    assert standard.get("/api/proxy-auth/download", headers=cross_port).status_code == 403
    missing_origin = {k: v for k, v in same_origin.items() if k != "Origin"}
    assert standard.get("/api/proxy-auth/download", headers=missing_origin).status_code == 403
    assert standard.get("/api/proxy-auth/seerr").status_code == 403
    assert standard.get("/api/proxy-auth/portainer").status_code == 403
    assert standard.get("/api/proxy-auth/servizio-inesistente").status_code == 404

    # L'amministratore conserva l'accesso a tutti i servizi, anche quelli non assegnabili agli account standard.
    assert admin.get("/api/proxy-auth/portainer").status_code == 204


def test_conferma_riavvio_e_revoca_sessione(setup_accounts, tmp_path, monkeypatch):
    request = tmp_path / "reboot.request"
    monkeypatch.setenv("PANEL_HOST_REBOOT", "1")
    monkeypatch.setattr(main, "_REBOOT_REQUEST", request)
    with TestClient(main.app, base_url="https://localhost") as admin:
        assert login(admin, "admin", ADMIN_PASSWORD).status_code == 200
        assert admin.post("/api/host/reboot", headers=WRITE, json={"password": "errata"}).status_code == 403
        assert not request.exists()
        assert admin.post("/api/host/reboot", headers=WRITE, json={"password": ADMIN_PASSWORD}).status_code == 202
        assert request.exists()
        assert admin.post("/api/session/logout", headers=WRITE).status_code == 204
        assert admin.get("/api/session").status_code == 401
        assert login(admin, "admin", ADMIN_PASSWORD).status_code == 200
        accounts.save_user("admin", STANDARD_PASSWORD, admin=True)
        assert admin.get("/api/session").status_code == 401
