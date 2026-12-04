from fastapi.testclient import TestClient

from app.main import app


def test_endpoint_spostati_mantengono_contratto_openapi():
    paths = app.openapi()["paths"]
    expected = {
        "/api/session": {"get": "200", "post": "200"},
        "/api/session/login": {"post": "200"},
        "/api/session/logout": {"post": "204"},
        "/api/users": {"get": "200", "post": "201"},
        "/api/users/{username}": {"delete": "204"},
        "/api/session/history": {"get": "200"},
        "/api/host/reboot": {"get": "200", "post": "202"},
    }
    for path, methods in expected.items():
        assert set(paths[path]) == set(methods)
        for method, status in methods.items():
            assert status in paths[path][method]["responses"]


def test_router_non_aggirano_autenticazione_globale(monkeypatch, tmp_path):
    from app import accounts
    monkeypatch.setattr(accounts, "DB", tmp_path / "accounts.sqlite3")
    monkeypatch.delenv("API_TOKEN", raising=False)
    monkeypatch.delenv("API_TOKEN_HASH", raising=False)
    accounts.save_user("admin", "Una passphrase lunga di prova", admin=True)
    with TestClient(app, base_url="https://localhost") as client:
        for method, path in [
            ("GET", "/api/session"),
            ("POST", "/api/session"),
            ("POST", "/api/session/logout"),
            ("GET", "/api/session/history"),
            ("GET", "/api/users"),
            ("POST", "/api/users"),
            ("DELETE", "/api/users/standard"),
            ("GET", "/api/host/reboot"),
            ("POST", "/api/host/reboot"),
        ]:
            assert client.request(method, path).status_code == 401
        assert client.post("/api/session/login", json={"username": "admin", "password": "x"}).status_code == 403
        assert client.get("/api/health").status_code == 200
