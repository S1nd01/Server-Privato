from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from docker.errors import APIError, NotFound
from fastapi.testclient import TestClient

from app import main


@pytest.fixture
def action_api(monkeypatch):
    token = "test-" + "x" * 40
    monkeypatch.delenv("API_TOKEN_HASH", raising=False)
    monkeypatch.setenv("API_TOKEN", token)
    lookup = Mock()
    record = Mock()
    monkeypatch.setattr(main, "_client", lambda: SimpleNamespace(containers=SimpleNamespace(get=lookup)))
    monkeypatch.setattr(main.desired, "record", record)
    return TestClient(main.app, headers={"X-API-Token": token}), lookup, record


@pytest.mark.parametrize("action", ["start", "stop", "restart"])
def test_rifiuto_docker_risponde_502(action_api, action):
    api, lookup, record = action_api
    getattr(lookup.return_value, action).side_effect = APIError("Operazione rifiutata")

    response = api.post(f"/api/services/jellyfin/{action}")

    assert response.status_code == 502
    assert "jellyfin" in response.json()["detail"]
    assert "Operazione rifiutata" in response.json()["detail"]
    record.assert_not_called()


@pytest.mark.parametrize("error, status", [(APIError("Errore Docker"), 502), (NotFound("Container assente"), 409)])
def test_errore_ricerca_container(action_api, error, status):
    api, lookup, record = action_api
    lookup.side_effect = error

    assert api.post("/api/services/jellyfin/start").status_code == status
    record.assert_not_called()


def test_azione_sul_singolo_container(action_api, monkeypatch):
    api, lookup, record = action_api
    monkeypatch.setattr(main, "_snapshot", lambda client: {"jellyfin": "running"})
    assert api.post("/api/services/jellyfin/containers/jellyfin/start").status_code == 200
    lookup.return_value.start.assert_called_once()
    record.assert_called_once_with(["jellyfin"], "start")
    assert api.post("/api/services/jellyfin/containers/tailscale/stop").status_code == 404
    assert api.post("/api/services/tailscale/containers/tailscale/stop").status_code == 409


@pytest.mark.parametrize("action", ["stop", "restart"])
def test_dns_non_arrestabile_dal_pannello(action_api, action):
    api, lookup, record = action_api
    assert api.post(f"/api/services/pihole/{action}").status_code == 409
    for name in ("pihole", "unbound"):
        assert api.post(f"/api/services/pihole/containers/{name}/{action}").status_code == 409
    lookup.assert_not_called()
    record.assert_not_called()


def test_richiesta_riavvio_facoltativa_e_unica(action_api, monkeypatch, tmp_path):
    api, _, _ = action_api
    request = tmp_path / "reboot.request"
    monkeypatch.setattr(main, "_REBOOT_REQUEST", request)
    monkeypatch.delenv("PANEL_HOST_REBOOT", raising=False)
    assert api.post("/api/host/reboot").status_code == 409
    assert not request.exists()
    monkeypatch.setenv("PANEL_HOST_REBOOT", "1")
    assert api.post("/api/host/reboot").status_code == 202
    assert request.is_file()
    assert api.post("/api/host/reboot").status_code == 409


def test_log_limitati_al_container_del_servizio(action_api, monkeypatch):
    api, _, _ = action_api
    def chunks():
        yield b"x" * (129 * 1024)

    logs = Mock(return_value=chunks())
    monkeypatch.setattr(main, "_client", lambda: SimpleNamespace(api=SimpleNamespace(logs=logs)))
    assert api.get("/api/services/jellyfin/containers/tailscale/logs").status_code == 404
    assert api.get("/api/services/jellyfin/containers/jellyfin/logs?tail=201").status_code == 422
    result = api.get("/api/services/jellyfin/containers/jellyfin/logs").json()
    logs.assert_called_once_with("jellyfin", timestamps=True, tail=200, stream=True, follow=False)
    assert result["truncated"] is True and len(result["text"]) == 128 * 1024
