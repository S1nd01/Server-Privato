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


def _fake_group(action_api, monkeypatch, missing=()):
    api, lookup, record = action_api
    calls = []
    def get(name):
        if name in missing:
            raise NotFound("Container assente")
        return SimpleNamespace(
            start=lambda: calls.append(("start", name)),
            stop=lambda: calls.append(("stop", name)),
            restart=lambda: calls.append(("restart", name)),
        )
    lookup.side_effect = get
    monkeypatch.setattr(main, "_snapshot", lambda client: {})
    monkeypatch.setattr(main, "_wait_healthy", lambda c, n: calls.append(("healthy", n)))
    return api, lookup, record, calls


def test_immich_avvio_e_arresto_ordinati(action_api, monkeypatch):
    api, _, _, calls = _fake_group(action_api, monkeypatch)
    assert api.post("/api/services/immich/start").status_code == 200
    assert calls == [
        ("start", "immich_redis"), ("start", "immich_postgres"),
        ("healthy", "immich_redis"), ("healthy", "immich_postgres"),
        ("start", "immich_server"),
    ]
    calls.clear()
    assert api.post("/api/services/immich/stop").status_code == 200
    assert calls == [("stop", "immich_server"), ("stop", "immich_postgres"), ("stop", "immich_redis")]


def test_restart_romm_rispetta_dipendenze(action_api, monkeypatch):
    api, _, _, calls = _fake_group(action_api, monkeypatch)
    assert api.post("/api/services/romm/restart").status_code == 200
    assert calls == [
        ("stop", "romm"), ("stop", "romm-db"),
        ("start", "romm-db"), ("healthy", "romm-db"), ("start", "romm"),
    ]


def test_download_senza_vpn_e_ordine_con_vpn(action_api, monkeypatch):
    api, _, _, calls = _fake_group(action_api, monkeypatch, missing=("gluetun",))
    assert api.post("/api/services/download/start").status_code == 200
    assert ("start", "gluetun") not in calls
    assert calls.index(("start", "qbittorrent")) < calls.index(("start", "radarr"))
    api, _, _, calls = _fake_group(action_api, monkeypatch)
    assert api.post("/api/services/download/stop").status_code == 200
    assert calls.index(("stop", "qbittorrent")) < calls.index(("stop", "gluetun"))


def test_gruppo_incompleto_non_modifica_container(action_api, monkeypatch):
    api, _, record, calls = _fake_group(action_api, monkeypatch, missing=("immich_postgres",))
    assert api.post("/api/services/immich/start").status_code == 409
    assert calls == []
    record.assert_not_called()


def test_healthcheck_fallito_non_avvia_dipendente(action_api, monkeypatch):
    api, _, _, calls = _fake_group(action_api, monkeypatch)
    def fail(c, name):
        raise main.HTTPException(502, "healthcheck non pronto")
    monkeypatch.setattr(main, "_wait_healthy", fail)
    assert api.post("/api/services/immich/start").status_code == 502
    assert ("start", "immich_server") not in calls


def test_modalita_normale_rispetta_dipendenze(action_api, monkeypatch):
    api, _, _, calls = _fake_group(action_api, monkeypatch, missing=("gluetun",))
    response = api.post("/api/modes/normale/apply")
    assert response.status_code == 200
    assert response.json()["skipped"] == ["gluetun"]
    assert calls.index(("healthy", "immich_postgres")) < calls.index(("start", "immich_server"))
    assert calls.index(("start", "qbittorrent")) < calls.index(("start", "radarr"))


def test_operazioni_concorrenti_rifiutate(action_api):
    api, lookup, _ = action_api
    with main._exclusive_operation():
        assert api.post("/api/services/jellyfin/start").status_code == 409
        assert api.post("/api/modes/normale/apply").status_code == 409
    lookup.assert_not_called()


def test_healthcheck_timeout(monkeypatch):
    container = Mock()
    container.attrs = {"State": {"Health": {"Status": "starting"}}}
    monkeypatch.setattr(main, "HEALTH_WAIT_S", 0)
    with pytest.raises(main.HTTPException) as error:
        main._wait_healthy(container, "immich_postgres")
    assert error.value.status_code == 502
    container.reload.assert_called_once()


def test_modalita_salta_dipendenti_di_provider_assente(action_api, monkeypatch):
    api, _, _, calls = _fake_group(action_api, monkeypatch, missing=("immich_postgres",))
    response = api.post("/api/modes/normale/apply")
    assert response.status_code == 200
    assert {"immich_postgres", "immich_server"} <= set(response.json()["skipped"])
    assert ("start", "immich_server") not in calls
    assert ("start", "qbittorrent") in calls


def test_modalita_salute_fallita_ferma_lotti_successivi(action_api, monkeypatch):
    api, _, _, calls = _fake_group(action_api, monkeypatch)
    def fail(c, name):
        if name == "gluetun":
            raise main.HTTPException(502, "VPN non pronta")
    monkeypatch.setattr(main, "_wait_healthy", fail)
    response = api.post("/api/modes/normale/apply")
    assert response.status_code == 502
    assert "gluetun" in response.json()["detail"]
    assert ("start", "qbittorrent") not in calls
    assert ("start", "immich_server") not in calls


def test_catalogo_dipendenze_aciclico_e_ordinato():
    from app.services import DEPENDENCIES, SERVICES, operation_batches
    names = {name for service in SERVICES.values() for name in service["containers"]}
    for action in ("start", "stop"):
        stages = operation_batches(sorted(names), action)
        ranks = {name: index for index, batch in enumerate(stages) for name in batch}
        assert set(ranks) == names
        for name, providers in DEPENDENCIES.items():
            for provider in providers:
                if action == "start":
                    assert ranks[provider] < ranks[name]
                else:
                    assert ranks[name] < ranks[provider]
