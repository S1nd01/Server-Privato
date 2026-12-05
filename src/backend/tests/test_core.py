from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from docker.errors import NotFound

from app.core import orchestrator as core
from app.core.registry import MODULES, MANAGED_NAMES
from app import desired


class Container:
    def __init__(self, name, status, calls):
        self.name = name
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
    calls = []
    containers = {n: Container(n, "exited", calls) for n in MANAGED_NAMES}
    def get(name):
        if name not in containers:
            raise NotFound(name)
        return containers[name]
    client = SimpleNamespace(containers=SimpleNamespace(get=get))
    monkeypatch.setattr(core.backup, "_archive_write_lock", nullcontext)
    monkeypatch.setattr(core.backup, "_current_job", lambda c: None)
    monkeypatch.setattr(desired, "FILE", tmp_path / "stopped.txt")
    monkeypatch.setattr(core, "STATE", tmp_path / "transition.json")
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
    del containers["romm"]
    with pytest.raises(HTTPException):
        core.execute(client, "gaming")
    assert not calls


def test_optional_vpn_not_required(docker):
    client, containers, calls = docker
    del containers["gluetun"]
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
    monkeypatch.setattr(core.backup, "_current_job", lambda c: {"status": "running"})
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
