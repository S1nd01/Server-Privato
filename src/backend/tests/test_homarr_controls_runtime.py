"""Runtime asset mount and real API handlers with temporary native identities."""
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app import accounts, main

WIDGET = "https://controls.homeserver.test"
HOMARR = "https://homarr.homeserver.test"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("HOMARR_CONTROLS_ORIGIN", raising=False)
    monkeypatch.delenv("HOMARR_CONTROLS_WIDGET_ORIGIN", raising=False)
    return TestClient(main.app, base_url=WIDGET)


def enable(monkeypatch, homarr=HOMARR, widget=WIDGET):
    monkeypatch.setenv("HOMARR_CONTROLS_ORIGIN", homarr)
    monkeypatch.setenv("HOMARR_CONTROLS_WIDGET_ORIGIN", widget)


def test_default_off_and_private_fixed_origin_assets(client, monkeypatch):
    assert client.get("/controls/").status_code == 404
    enable(monkeypatch)
    index = client.get("/controls/")
    assert index.status_code == 200
    assert 'data-homarr-origin="' + HOMARR + '"' in index.text
    assert index.headers["cache-control"] == "private, no-store"
    policy = index.headers["content-security-policy"]
    assert policy.endswith("frame-ancestors " + HOMARR)
    assert "connect-src 'self' " + HOMARR + ";" in policy
    assert "unsafe-inline" not in policy and "*" not in policy
    assert "http://" not in index.text
    for name in ("widget.css","runtime.js","management.js","metrics.js"):
        response = client.get("/controls/" + name)
        assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
        assert "fixture" not in response.text.lower()
    assert client.get("/controls/runtime.js", headers={"Host":"other.homeserver.test"}).status_code == 404
    assert client.get("/controls/backup.py").status_code == 404
    assert client.get("/controls/api/services").status_code == 404
    assert client.post("/controls/runtime.js").status_code == 405


@pytest.mark.parametrize("wrong", ["http://homarr.homeserver.test", "https://homarr.homeserver.test/",
    "https://foo@homarr.homeserver.test", "https://homarr.homeserver.test:443", WIDGET,
    "https://homarr.homeserver.test;script-src *", "https://homarr.homeserver.test:65536"])
def test_invalid_or_same_homarr_origin_fails_closed(client, monkeypatch, wrong):
    enable(monkeypatch, homarr=wrong)
    assert client.get("/controls/").status_code == 404


def test_real_services_guards_and_calls_without_real_docker(client, monkeypatch, tmp_path):
    enable(monkeypatch)
    monkeypatch.setattr(accounts, "DB", tmp_path / "accounts.db")
    user_pw = "Test-Passphrase-716!"
    accounts.save_user("synthetic-admin", user_pw, admin=True)
    accounts.save_user("synthetic-viewer", user_pw, services=["jellyfin"])
    mock = Mock()
    selected = Mock()
    mock.containers.get.return_value = selected
    mock.api.containers.return_value = [{"Names":["/jellyfin"],"State":"running"}]
    monkeypatch.setattr(main, "_client", lambda: mock)
    monkeypatch.setattr(main.desired, "record", Mock())

    detail = "/api/services/jellyfin"
    stop = detail + "/stop"
    assert client.get(detail).status_code == 401
    headers = {"X-HomeServer-Request":"1"}
    viewer = accounts.verify_password("synthetic-viewer", user_pw)
    client.cookies.set(accounts.COOKIE, accounts.new_session(viewer))
    assert [row["id"] for row in client.get("/api/services").json()] == ["jellyfin"]
    assert client.get(detail).status_code == 403
    assert client.post(stop, headers=headers).status_code == 403
    selected.stop.assert_not_called()

    admin = accounts.verify_password("synthetic-admin", user_pw)
    client.cookies.set(accounts.COOKIE, accounts.new_session(admin))
    response = client.get(detail)
    assert response.status_code == 200 and response.json()["id"] == "jellyfin"
    assert client.post(stop).status_code == 403
    assert client.post(detail + "/containers/unassigned/stop", headers=headers).status_code == 404
    selected.stop.assert_not_called()
    assert client.post(stop, headers=headers).status_code == 200
    selected.stop.assert_called_once()
