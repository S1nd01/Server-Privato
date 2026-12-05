from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from docker.errors import APIError, NotFound

from app.core import orchestrator as core
from app.core.registry import MODULES, MANAGED_NAMES
from app import desired


class Container:
    def __init__(self, name, status, calls):
        self.name = name
        self.id = name + '-id'
        self.status = status
        self.calls = calls
        self.labels = {"com.docker.compose.project": "homeserver"}
        self.attrs = {"State": {}}

    def reload(self):
        pass

    def stop(self, timeout):
        self.calls.append(("stop", self.name))
        self.status = "exited"

    def start(self):
        self.calls.append(("start", self.name))
        self.status = "running"


@pytest.fixture
def docker(monkeypatch, tmp_path):
    monkeypatch.setenv("CORE_RESOURCE_GUARD", "0")
    monkeypatch.setenv("CORE_REQUIRE_DOWNLOAD_VPN", "0")
    calls = []
    containers = {n: Container(n, "exited", calls) for n in MANAGED_NAMES}
    containers["qbittorrent"].attrs["HostConfig"] = {"NetworkMode": "container:" + containers["gluetun"].id}
    containers["gluetun"].attrs.update({
        "State": {"Health": {"Status": "healthy"}},
        "Config": {"Env": ["FIREWALL=on", "VPN_TYPE=wireguard", "FIREWALL_OUTBOUND_SUBNETS=10.89.14.0/27"]},
    })
    def get(name):
        if name not in containers:
            raise NotFound(name)
        return containers[name]
    client = SimpleNamespace(containers=SimpleNamespace(get=get),
                             api=SimpleNamespace(containers=Mock(return_value=[])))
    monkeypatch.setattr(core.backup, "_archive_write_lock", nullcontext)
    monkeypatch.setattr(desired, "FILE", tmp_path / "stopped.txt")
    monkeypatch.setattr(core, "STATE", tmp_path / "transition.json")
    monkeypatch.setattr(core.events, "DB", tmp_path / "events.sqlite3")
    return client, containers, calls


def test_exclusive_switch_stops_before_starting(docker):
    client, containers, calls = docker
    for name in MODULES["photos"].containers:
        containers[name].status = "running"
    result = core.execute(client, "download")
    assert calls == ([("stop", n) for n in reversed(MODULES["photos"].containers)]
                     + [("start", n) for n in MODULES["download"].containers])
    assert [m["id"] for m in result if m["active"]] == ["download"]
    assert set(MODULES["photos"].containers) <= set(desired.read())


def test_eco_never_starts(docker):
    client, containers, calls = docker
    containers["jellyfin"].status = "running"
    assert not any(m["active"] for m in core.execute(client, "eco"))
    assert calls == [("stop", "jellyfin")]


def test_missing_target_does_not_stop_existing(docker):
    client, containers, calls = docker
    containers["jellyfin"].status = "running"
    del containers["copyparty"]
    with pytest.raises(HTTPException):
        core.execute(client, "files")
    assert not calls


def test_optional_vpn_not_required(docker):
    client, containers, calls = docker
    del containers["gluetun"]
    containers["qbittorrent"].attrs["HostConfig"]["NetworkMode"] = "homeserver_arr"
    core.execute(client, "download")
    assert ("start", "gluetun") not in calls
    assert containers["qbittorrent"].status == "running"


def test_stop_failure_prevents_start(docker, monkeypatch):
    client, containers, calls = docker
    containers["jellyfin"].status = "running"
    monkeypatch.setattr(containers["jellyfin"], "stop", Mock(side_effect=RuntimeError("stop")))
    with pytest.raises(RuntimeError):
        core.execute(client, "download")
    assert not calls


def test_backup_blocks_switch(docker, monkeypatch):
    client, containers, calls = docker
    client.api.containers.return_value = [{"Names": ["/restic_job"], "State": "running"}]
    with pytest.raises(HTTPException):
        core.execute(client, "eco")
    assert not calls


def test_foreign_project_refused(docker):
    client, containers, calls = docker
    containers["jellyfin"].labels = {"com.docker.compose.project": "other"}
    with pytest.raises(HTTPException):
        core.execute(client, "eco")
    assert not calls


def test_legacy_guard_opt_in(monkeypatch):
    monkeypatch.delenv("CORE_EXCLUSIVE_ENABLED", raising=False)
    core.guard_legacy("download")
    monkeypatch.setenv("CORE_EXCLUSIVE_ENABLED", "1")
    with pytest.raises(HTTPException):
        core.guard_legacy("download")
    with pytest.raises(HTTPException):
        core.guard_legacy()
    core.guard_legacy("tailscale")


def test_interrupted_job_not_replayed(docker, monkeypatch):
    monkeypatch.setenv("CORE_EXCLUSIVE_ENABLED", "1")
    core.write_job({"state": "running", "target": "download"})
    core.recover()
    assert core.read_job()["state"] == "interrupted"
    assert not docker[2]


def test_changed_plan_refused_before_any_stop(docker):
    client, containers, calls = docker
    old = core.plan(core.inventory(client), "download")["plan_id"]
    containers["jellyfin"].status = "running"
    with pytest.raises(HTTPException) as exc:
        core.execute(client, "download", old)
    assert exc.value.status_code == 409
    assert not calls


def test_persistence_failure_prevents_start(docker, monkeypatch):
    client, containers, calls = docker
    containers["jellyfin"].status = "running"
    monkeypatch.setattr(desired, "_write", Mock(side_effect=OSError("disk")))
    with pytest.raises(OSError):
        core.execute(client, "download")
    # I gruppi già spenti vengono registrati prima di raggiungere Jellyfin.
    # Se il primo salvataggio fallisce, non si modifica alcun container.
    assert calls == []


def test_persistence_failure_after_stop_prevents_start(docker, monkeypatch):
    client, containers, calls = docker
    containers["jellyfin"].status = "running"
    record = desired.record_strict

    def fail_on_jellyfin(names, action):
        if names == ["jellyfin"] and action == "stop":
            raise OSError("disk")
        record(names, action)

    monkeypatch.setattr(desired, "record_strict", fail_on_jellyfin)
    with pytest.raises(OSError):
        core.execute(client, "download")
    assert calls == [("stop", "jellyfin")]
    assert containers["jellyfin"].status == "exited"


def test_admin_api_preview_switch_and_guards(docker, monkeypatch):
    from app import accounts, main
    from fastapi.testclient import TestClient

    client, containers, calls = docker
    monkeypatch.setattr(core, "get_client", lambda: client)
    monkeypatch.setattr(accounts, "admin_exists", lambda: True)
    monkeypatch.setattr(accounts, "current", lambda token: None)
    monkeypatch.delenv("CORE_EXCLUSIVE_ENABLED", raising=False)
    api = TestClient(main.app)
    assert api.get("/api/core").status_code == 401
    monkeypatch.setattr(accounts, "current", lambda token: {"id": 2, "username": "standard", "role": "standard"})
    assert api.get("/api/core").status_code == 403
    monkeypatch.setattr(accounts, "current", lambda token: {"id": 1, "username": "admin", "role": "admin"})
    assert api.get("/api/core").json()["enabled"] is False
    preview = api.get("/api/core/plan/download").json()
    body = {"confirm": True, "plan_id": preview["plan_id"]}
    headers = {"X-HomeServer-Request": "1"}
    assert api.post("/api/core/switch/download", json=body, headers=headers).status_code == 409
    monkeypatch.setenv("CORE_EXCLUSIVE_ENABLED", "1")
    assert api.post("/api/core/switch/download", json=body).status_code == 403
    assert api.post("/api/core/switch/download", json={**body, "confirm": False}, headers=headers).status_code == 409
    assert api.post("/api/core/switch/download", json={**body, "plan_id": "0"*64}, headers=headers).status_code == 409
    assert api.post("/api/services/jellyfin/start", headers=headers).status_code == 409
    assert not calls
    assert api.post("/api/core/switch/download", json=body, headers=headers).status_code == 202
    status = api.get("/api/core").json()
    assert status["active"] == ["download"]
    assert status["last_job"]["state"] == "completed"
    assert not status["busy"]
    history = api.get("/api/core/events").json()
    assert history["events"][0]["topic"] == "core.transition.completed"
    assert history["events"][0]["payload"]["target"] == "download"


def test_admission_after_stop_before_start(docker, monkeypatch):
    client, containers, calls = docker
    containers["jellyfin"].status = "running"
    def reject(target):
        assert containers["jellyfin"].status == "exited"
        raise HTTPException(409, "RAM")
    monkeypatch.setattr(core.resources, "admit", reject)
    with pytest.raises(HTTPException):
        core.execute(client, "download")
    assert calls == [("stop", "jellyfin")]


def test_retired_services_hidden_and_never_started(docker):
    client, containers, calls = docker
    assert "plex" not in MODULES and "gaming" not in MODULES
    for name in ("plex", "romm", "romm-db"):
        containers[name] = Container(name, "running", calls)
    with pytest.raises(HTTPException) as exc:
        core.plan(core.inventory(client), "gaming")
    assert exc.value.status_code == 404
    assert not calls
    core.execute(client, "files")
    assert calls == [("stop", "plex"), ("stop", "romm"), ("stop", "romm-db"), ("start", "copyparty")]
    assert not any(n in core.UNMANAGED_GROUPS for n in ("plex", "romm"))


def test_retired_legacy_api_rejected(monkeypatch):
    from app import main
    for sid in ("plex", "romm"):
        with pytest.raises(HTTPException) as exc:
            main._get_or_404(sid)
        assert exc.value.status_code == 404


def test_music_exclusive_transition(docker):
    client, containers, calls = docker
    for name in MODULES["download"].containers:
        containers[name].status = "running"
    result = core.execute(client, "music")
    assert calls == ([("stop", n) for n in reversed(MODULES["download"].containers)]
                     + [("start", "navidrome"), ("start", "music-bridge")])
    assert [m["id"] for m in result if m["active"]] == ["music"]


def test_library_transitions_stop_old_bridge_before_engine(docker):
    client, containers, calls = docker
    for name in MODULES["photos"].containers:
        containers[name].status = "running"
    result = core.execute(client, "media")
    assert calls == ([("stop", n) for n in reversed(MODULES["photos"].containers)]
                     + [("start", n) for n in MODULES["media"].containers])
    assert calls[0] == ("stop","photos-bridge")
    assert calls.index(("start","jellyfin")) < calls.index(("start","media-bridge"))
    assert [m["id"] for m in result if m["active"]] == ["media"]


@pytest.mark.parametrize("state", ["exited", "created"])
def test_legacy_inactive_backup_does_not_block_eco(docker, state):
    client, containers, calls = docker
    containers["jellyfin"].status = "running"
    client.api.containers.return_value = [
        {"Names": ["/restic_job"], "State": state, "Labels": {}},
        {"Names": ["/unrelated"], "State": "running"},
    ]
    # A legacy job may be inspectable by name but forbidden by ID.
    # No inspection or mutation of this job is needed for a transition.
    get = client.containers.get
    def restricted(name):
        if name == "restic_job":
            raise APIError("Forbidden")
        return get(name)
    client.containers.get = restricted
    assert not any(m["active"] for m in core.execute(client, "eco"))
    assert calls == [("stop", "jellyfin")]


@pytest.mark.parametrize("state", ["running", "paused", "restarting", "dead", "removing", None])
def test_named_or_labelled_backup_in_unsafe_state_blocks(docker, state):
    client, containers, calls = docker
    containers["jellyfin"].status = "running"
    client.api.containers.return_value = [
        {"Names": ["/another-restic-job"], "Labels": {"hs.restic": "1"}, "State": state}
    ]
    with pytest.raises(HTTPException) as exc:
        core.execute(client, "eco")
    assert exc.value.status_code == 409 and not calls


def test_backup_inventory_error_blocks(docker):
    client, containers, calls = docker
    containers["jellyfin"].status = "running"
    client.api.containers.side_effect = APIError("Forbidden")
    with pytest.raises(HTTPException) as exc:
        core.execute(client, "eco")
    assert exc.value.status_code == 503 and not calls


def test_vpn_required_rejects_direct_before_stopping_photos(docker, monkeypatch):
    client, containers, calls = docker
    monkeypatch.setenv("CORE_REQUIRE_DOWNLOAD_VPN", "1")
    del containers["gluetun"]
    containers["qbittorrent"].attrs["HostConfig"]["NetworkMode"] = "homeserver_arr"
    containers["immich_server"].status = "running"
    with pytest.raises(HTTPException):
        core.execute(client, "download")
    assert not calls


def test_vpn_mismatch_rejected_even_when_optional(docker):
    client, containers, calls = docker
    containers["qbittorrent"].attrs["HostConfig"]["NetworkMode"] = "container:old-id"
    with pytest.raises(HTTPException):
        core.execute(client, "download")
    assert not calls


def test_vpn_missing_health_never_starts_qbittorrent(docker):
    client, containers, calls = docker
    containers["gluetun"].attrs["State"] = {}
    with pytest.raises(HTTPException):
        core.execute(client, "download")
    assert calls == [("start", "gluetun")]


def test_vpn_firewall_disabled_blocks_preflight(docker):
    client, containers, calls = docker
    containers["gluetun"].attrs["Config"]["Env"][0] = "FIREWALL=off"
    with pytest.raises(HTTPException):
        core.execute(client, "download")
    assert not calls


def test_vpn_healthy_required_starts_in_order(docker, monkeypatch):
    from app.core import vpn
    client, containers, calls = docker
    monkeypatch.setenv("CORE_REQUIRE_DOWNLOAD_VPN", "1")
    core.execute(client, "download")
    assert calls[:2] == [("start", "gluetun"), ("start", "qbittorrent")]
    assert vpn.evaluate(containers)["traffic_allowed"]
    containers["gluetun"].attrs["State"]["Health"]["Status"] = "unhealthy"
    assert not vpn.evaluate(containers)["traffic_allowed"]
    with pytest.raises(HTTPException):
        vpn.require_ready(containers, traffic=True)


def test_vpn_status_admin_and_no_secrets(docker, monkeypatch):
    from app import accounts, main
    from fastapi.testclient import TestClient
    client, containers, _ = docker
    containers["gluetun"].attrs["Config"]["Env"].append("WIREGUARD_PRIVATE_KEY=synthetic-secret")
    monkeypatch.setattr(core, "get_client", lambda: client)
    monkeypatch.setattr(accounts, "admin_exists", lambda: True)
    monkeypatch.setattr(accounts, "current", lambda token: None)
    api = TestClient(main.app)
    assert api.get("/api/vpn").status_code == 401
    monkeypatch.setattr(accounts, "current", lambda token: {"id": 2, "username": "standard", "role": "standard"})
    assert api.get("/api/vpn").status_code == 403
    monkeypatch.setattr(accounts, "current", lambda token: {"id": 1, "username": "admin", "role": "admin"})
    response = api.get("/api/vpn")
    assert response.status_code == 200 and response.json()["state"] == "stopped"
    assert "synthetic-secret" not in response.text


def test_http_download_is_exclusive(docker):
    client, containers, calls = docker
    for name in MODULES["download"].containers:
        containers[name].status = "running"
    result = core.execute(client, "download_http")
    assert calls == ([("stop", n) for n in reversed(MODULES["download"].containers)]
                     + [("start", "jdownloader")])
    assert [m["id"] for m in result if m["active"]] == ["download_http"]


def test_http_download_refused_with_required_vpn(docker, monkeypatch):
    client, containers, calls = docker
    containers["jellyfin"].status = "running"
    monkeypatch.setenv("CORE_REQUIRE_DOWNLOAD_VPN", "1")
    with pytest.raises(HTTPException) as exc:
        core.execute(client, "download_http")
    assert exc.value.status_code == 409
    assert not calls
