import socketserver
from threading import Thread

import pytest
from fastapi import HTTPException

from app import backup, probe, stats


def test_probe_only_metadata(monkeypatch, tmp_path):
    monkeypatch.delenv("DATA_PROBE_SOCKET", raising=False)
    monkeypatch.setattr(backup, "LOCAL_DATA", tmp_path)
    (tmp_path / "pihole").mkdir()
    (tmp_path / "pihole" / "secret").write_text("never returned")
    assert probe.dispatch("backup-sources") == ["pihole"]
    with pytest.raises(ValueError):
        probe.dispatch("read /data/datadir/pihole/secret")


def test_probe_rpc_and_fail_closed(monkeypatch, tmp_path):
    socket_path = str(tmp_path / "probe.sock")
    monkeypatch.setattr(probe, "dispatch", lambda op: ["pihole"] if op == "backup-sources" else (_ for _ in ()).throw(ValueError()))
    with socketserver.UnixStreamServer(socket_path, probe.Handler) as server:
        t = Thread(target=server.serve_forever, daemon=True)
        t.start()
        monkeypatch.setenv("DATA_PROBE_SOCKET", socket_path)
        try:
            assert backup._existing_sources() == ["pihole"]
            with pytest.raises(HTTPException) as error:
                probe.request("read /etc/passwd")
            assert error.value.status_code == 503
        finally:
            server.shutdown()
            t.join(timeout=3)
    with pytest.raises(HTTPException):
        backup._existing_sources()
    assert stats._disks() == []
