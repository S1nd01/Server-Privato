from contextlib import nullcontext
from unittest.mock import Mock
import pytest
from docker.errors import NotFound
from fastapi import HTTPException
from app import backup


def fixture(monkeypatch, warnings=()):
    state = {}
    cfg = {"repo":"/synthetic/repo","image":"fixture","data":"/synthetic/source","photos":""}
    replacements = {
        "_cfg": lambda: cfg,
        "_archive_write_lock": nullcontext,
        "_problems": lambda _: [],
        "_require_disk": lambda _: None,
        "_initialized": lambda _: True,
        "_load_state": lambda: state.copy(),
        "_save_state": lambda value: (state.clear(), state.update(value)),
        "_current_job": lambda _: None,
        "_existing_sources": lambda: ["test-config"],
        "_vaultwarden_dump": lambda _: list(warnings),
        "_immich_dump_warnings": lambda: [],
        "_base_volumes": lambda _: {},
        "_job_info": lambda _: {"kind":"backup","started_at":"2026-01-01T00:00:00Z"},
    }
    for k,v in replacements.items():
        monkeypatch.setattr(backup,k,v)
    client = Mock()
    client.containers.list.return_value=[]
    client.containers.get.side_effect=NotFound("no previous job")
    return client,state


@pytest.mark.parametrize("preserve,warnings,expected_pending", [
    (True, [], False),
    (True, ["synthetic warning"], False),
    (False, [], True),
    (False, ["synthetic warning"], False),
])
def test_pre_migration_backup_does_not_schedule_forget(monkeypatch,preserve,warnings,expected_pending):
    client,state=fixture(monkeypatch,warnings)
    backup.start_job(client,"backup",preserve_existing=preserve)
    args,kwargs=client.containers.run.call_args
    assert args[1][2]=="backup"
    assert "forget" not in args[1] and "prune" not in args[1]
    assert bool(state.get("retention_pending")) is expected_pending
    if preserve:
        assert "conservazione" in state["retention_error"].lower()
        # A retention-worker iteration cannot schedule a prune when preservation is requested.
        backup._advance_retention(client)
        assert client.containers.run.call_count==1


def test_preserve_is_valid_only_for_backup():
    client=Mock()
    with pytest.raises(HTTPException) as error:
        backup.start_job(client,"check",preserve_existing=True)
    assert error.value.status_code==422
    client.containers.run.assert_not_called()


def test_job_request_preserves_legacy_default():
    assert backup.JobRequest(kind="backup").preserve_existing is False
    assert backup.JobRequest(kind="backup",preserve_existing=True).preserve_existing is True


def test_authenticated_status_exposes_preservation_capability(monkeypatch):
    from fastapi.testclient import TestClient
    from app import accounts, main

    client, _ = fixture(monkeypatch)
    monkeypatch.setattr(backup, "get_client", lambda: client)
    monkeypatch.setattr(backup, "_disk_info", lambda _: None)
    monkeypatch.setattr(backup, "_last_backup_at", lambda _: None)
    monkeypatch.setattr(backup, "_verified_restore", lambda _: None)
    original_cfg = backup._cfg
    monkeypatch.setattr(backup, "_cfg", lambda: {**original_cfg(), "keep": {"last": 1}, "warn_days": 0})
    monkeypatch.setattr(accounts, "admin_exists", lambda: True)
    monkeypatch.setattr(accounts, "current", lambda token: (
        {"id": 1, "username": "synthetic", "role": token} if token in {"admin", "standard"} else None
    ))
    # No context manager/lifespan: no worker, actual auth dependency and status handler.
    endpoint = "/api/backup/status"
    transport = TestClient(main.app, base_url="https://synthetic.test")
    assert transport.get(endpoint).status_code == 401
    transport.cookies.set(accounts.COOKIE, "standard")
    assert transport.get(endpoint).status_code == 403
    transport.cookies.set(accounts.COOKIE, "admin")
    response = transport.get(endpoint)
    assert response.status_code == 200
    assert response.json()["capabilities"] == {"preserve_existing": True}
    client.containers.run.assert_not_called()
