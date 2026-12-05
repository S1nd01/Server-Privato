from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import accounts, main
from app.core import events


@pytest.fixture(autouse=True)
def database(tmp_path, monkeypatch):
    monkeypatch.setattr(events, "DB", tmp_path / "events.sqlite3")


def message(destination="files"):
    return events.Handoff(event_id=uuid4(), artifact_id=uuid4(), destination=destination)


def test_persistent_handoff_and_idempotent_publish():
    event = message()
    original = events.publish_handoff(event)
    assert original["state"] == "pending"
    assert events.publish_handoff(event) == original
    assert events.claim("media", now=100) is None
    delivery = events.claim("files", now=100)
    assert delivery["event_id"] == str(event.event_id)
    assert delivery["payload"] == {"artifact_id": str(event.artifact_id)}
    assert events.claim("files", now=101) is None
    result = events.settle("files", event.event_id, delivery["lease_token"], True, now=101)
    assert result["state"] == "acked"
    assert "lease_token" not in result
    assert events.publish_handoff(event)["state"] == "acked"


def test_reused_id_different_payload_rejected():
    event = message()
    events.publish_handoff(event)
    with pytest.raises(HTTPException) as exc:
        events.publish_handoff(event.model_copy(update={"artifact_id": uuid4()}))
    assert exc.value.status_code == 409


def test_expired_delivery_retried_and_old_receipt_rejected():
    event = message("music")
    events.publish_handoff(event)
    first = events.claim("music", now=100)
    second = events.claim("music", now=221)
    assert second["attempts"] == 2
    assert first["lease_token"] != second["lease_token"]
    with pytest.raises(HTTPException):
        events.settle("music", event.event_id, first["lease_token"], True, now=222)
    with pytest.raises(HTTPException):
        events.settle("files", event.event_id, second["lease_token"], True, now=222)
    assert events.settle("music", event.event_id, second["lease_token"], True, now=222)["state"] == "acked"


def test_attempt_limit_and_failed_history():
    event = message()
    events.publish_handoff(event)
    for i in range(events.MAX_ATTEMPTS):
        delivery = events.claim("files", now=100+i)
        result = events.settle("files", event.event_id, delivery["lease_token"], False, now=100+i)
    assert result["state"] == "failed"
    assert events.claim("files", now=200) is None
    assert events.list_events(10)["counts"]["failed"] == 1


def test_concurrent_claim_only_one_receiver():
    events.publish_handoff(message())
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: events.claim("files"), range(4)))
    assert sum(r is not None for r in results) == 1


def test_capacity_does_not_discard_pending(monkeypatch):
    monkeypatch.setattr(events, "MAX_EVENTS", 1)
    event = message()
    events.publish_handoff(event)
    with pytest.raises(HTTPException):
        events.publish_handoff(message())
    assert events.publish_handoff(event)["state"] == "pending"


def test_lifecycle_record_deduplicated_no_delivery():
    job = {"id": uuid4().hex, "state": "completed", "target": "files"}
    events.record_transition(job)
    events.record_transition(job)
    assert events.list_events(10)["counts"] == {"recorded": 1}
    assert events.claim("files") is None


def test_routes_admin_and_csrf(monkeypatch):
    monkeypatch.setattr(accounts, "admin_exists", lambda: True)
    monkeypatch.setattr(accounts, "current", lambda token: None)
    api = TestClient(main.app)
    assert api.get("/api/core/events").status_code == 401
    monkeypatch.setattr(accounts, "current", lambda token: {"id": 2, "username": "standard", "role": "standard"})
    assert api.get("/api/core/events").status_code == 403
    monkeypatch.setattr(accounts, "current", lambda token: {"id": 1, "username": "admin", "role": "admin"})
    body = message().model_dump(mode="json")
    headers = {"X-HomeServer-Request": "1"}
    assert api.post("/api/core/events/handoff", json=body).status_code == 403
    assert api.post("/api/core/events/handoff", json=body, headers=headers).status_code == 201
    assert api.post("/api/core/events/handoff", json={**body, "destination": "gaming"}, headers=headers).status_code == 422
    delivery = api.post("/api/core/events/claim/files", headers=headers).json()
    assert "lease_token" not in api.get("/api/core/events").json()["events"][0]
    result = api.post("/api/core/events/receipt/files", headers=headers, json={
        "event_id": delivery["event_id"], "lease_token": delivery["lease_token"], "outcome": "ack"})
    assert result.status_code == 200 and result.json()["state"] == "acked"
