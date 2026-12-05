import importlib.util
from pathlib import Path
import hashlib

import pytest
from app.core import storage
from fastapi import HTTPException

spec = importlib.util.spec_from_file_location("storage_import", Path(__file__).resolve().parents[2] / "scripts/storage-import.py")
imp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(imp)


@pytest.fixture
def tree(tmp_path, monkeypatch):
    for rel in ("media/downloads/hs-personal", "media/Film", "media/Serie TV", "music"):
        (tmp_path / rel).mkdir(parents=True)
    monkeypatch.setattr(storage, "DATA", tmp_path)
    return tmp_path


def test_import_copy_digest_and_no_overwrite(tree):
    source = tree / imp.SOURCE / "example.mkv"
    source.write_bytes(b"synthetic film data")
    out = tree / "media/Film/example.mkv"
    assert imp.copy_file(tree, "films", "example.mkv", 0)["bytes"] == len(source.read_bytes())
    assert not out.exists()
    result = imp.copy_file(tree, "films", "example.mkv", 0, True)
    assert source.read_bytes() == out.read_bytes()
    assert result["sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    with pytest.raises(FileExistsError):
        imp.copy_file(tree, "films", "example.mkv", 0, True)
    assert not list(out.parent.glob(".hs-import-*"))


@pytest.mark.parametrize("relative", ["../example.mkv", "/example.mkv", "a/../example.mkv", "bad.exe"])
def test_import_invalid_path(tree, relative):
    with pytest.raises(ValueError):
        imp.copy_file(tree, "films", relative, 0, True)


def test_import_symlink_and_reserve(tree):
    source = tree / imp.SOURCE / "example.mkv"
    other = tree / "other.mkv"
    other.write_bytes(b"data")
    source.symlink_to(other)
    with pytest.raises(OSError):
        imp.copy_file(tree, "films", "example.mkv", 0, True)
    source.unlink()
    source.write_bytes(b"data")
    with pytest.raises(RuntimeError, match="Spazio"):
        imp.copy_file(tree, "films", "example.mkv", 10**20, True)


def test_browse_scoped_and_no_symlinks(tree):
    (tree / imp.SOURCE / "file.mkv").write_bytes(b"file")
    (tree / imp.SOURCE / "secret").symlink_to(tree / "other")
    assert [r["name"] for r in storage.entries("downloads", 50)["entries"]] == ["file.mkv"]
    with pytest.raises(HTTPException):
        storage.entries("data", 50)


def test_storage_deduplicates_filesystem(tree, monkeypatch):
    monkeypatch.setattr(storage.backup, "capacity", lambda cfg: None)
    data = storage.status()
    assert len(data["volumes"]) == 1
    assert "Musica" in data["volumes"][0]["roots"]


def test_import_audit_is_idempotent_and_opaque(tmp_path, monkeypatch):
    from app.core import events
    monkeypatch.setattr(events, "DB", tmp_path / "events.sqlite3")
    value = {"destination": "films", "name": "private name.mkv", "sha256": "a" * 64, "bytes": 42}
    a = storage.record_import_receipt(value)
    b = storage.record_import_receipt(value)
    assert a["event_id"] == b["event_id"] and a["topic"] == "storage.import.completed"
    assert "private name" not in str(a)
