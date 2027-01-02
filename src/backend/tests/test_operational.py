import gzip
import importlib.util
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "src/scripts" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


audit = load("audit-ripristino")
report = load("report-operativo")
checkpoint = load("checkpoint-immagini")


def database(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE example (name TEXT)")
        db.execute("INSERT INTO example VALUES ('recovery test')")


def test_audit_success_and_corruption(tmp_path):
    database(tmp_path / "panel/accounts.sqlite3")
    database(tmp_path / "vaultwarden/db.sqlite3")
    dump = tmp_path / "immich/upload/backups/example.sql.gz"
    dump.parent.mkdir(parents=True)
    with gzip.open(dump, "wb") as stream:
        stream.write(b"SELECT 1;")
    required = {"panel", "vaultwarden", "immich"}
    assert audit.audit(tmp_path, required)["passed"]
    dump.write_bytes(b"corrupt")
    assert not audit.audit(tmp_path, required)["passed"]
    dump.unlink()
    assert not audit.audit(tmp_path, required)["passed"]


def test_audit_rejects_link_outside(tmp_path):
    outside = tmp_path / "outside"
    database(outside / "accounts.sqlite3")
    root = tmp_path / "restored"
    root.mkdir()
    (root / "panel").symlink_to(outside, target_is_directory=True)
    assert not audit.audit(root, {"panel"})["passed"]


def test_rpo_report_missing_and_stale(tmp_path):
    now = datetime(2026, 12, 4, tzinfo=timezone.utc)
    assert report.backup_status(tmp_path, "/repo", now, 24)["recorded_rpo"] == "unknown"
    (tmp_path / "backup.json").write_text(json.dumps({"last_complete_backup_at": "2026-12-01T00:00:00Z"}))
    (tmp_path / "restore-verified.json").write_text(json.dumps({"repo": "/other", "at": "2026-12-03T00:00:00Z"}))
    result = report.backup_status(tmp_path, "/repo", now, 24)
    assert result["recorded_rpo"] == "missed"
    assert result["last_file_restore_age_hours"] is None
    assert report.backup_status(tmp_path, "/repo", now, 168)["recorded_rpo"] == "met"


def test_checkpoint_only_actual_images(monkeypatch):
    labels = {"com.docker.compose.project": "homeserver", "com.docker.compose.service": "jellyfin"}
    image = "sha256:" + "a" * 64
    calls = []
    def docker(*args):
        calls.append(args)
        return json.dumps(labels) + "\t" + image + "\ttrue"
    monkeypatch.setattr(checkpoint, "docker", docker)
    services, manifest = checkpoint.capture("homeserver", ["abc"], "test")
    assert manifest["jellyfin"]["image_id"] == image
    assert manifest["jellyfin"]["running"]
    assert services["jellyfin"]["pull_policy"] == "never"
    assert len(calls) == 1 and calls[0][0] == "inspect"
    with pytest.raises(ValueError):
        checkpoint.capture("other", ["abc"], "test")


def test_checkpoint_rejects_differing_replicas(monkeypatch):
    labels = {"com.docker.compose.project": "homeserver", "com.docker.compose.service": "jellyfin"}
    monkeypatch.setattr(checkpoint, "docker", lambda *args: json.dumps(labels) +
                        "\tsha256:" + args[-1] * 64 + "\ttrue")
    with pytest.raises(ValueError):
        checkpoint.capture("homeserver", ["a", "b"], "test")
