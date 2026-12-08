import sqlite3

import monitor


def torrent(hash_char="a", completion=0, progress=0.5):
    return {"hash": hash_char * 40, "name": "Test download", "added_on": 50,
            "completion_on": completion, "progress": progress,
            "amount_left": 0 if progress == 1 else 100,
            "size": 200, "dlspeed": 10, "eta": 10, "state": "downloading",
            "magnet_uri": "not for the panel", "content_path": "/private/file"}


def test_first_scan_and_restarts(tmp_path):
    path = tmp_path / "events.sqlite"
    conn = monitor.database(path)
    monitor.record_completions(conn, [torrent("a", 80, 1), torrent("b")], 100)
    assert conn.execute("SELECT status FROM events").fetchall() == [("sent",)]
    monitor.record_completions(conn, [torrent("a", 80, 1), torrent("b", 110, 1)], 120)
    assert conn.execute("SELECT count(*) FROM events WHERE status='pending'").fetchone()[0] == 1
    conn.close()
    conn = monitor.database(path)
    monitor.record_completions(conn, [torrent("b", 110, 1), torrent("c", 115, 1)], 130)
    assert conn.execute("SELECT count(*) FROM events WHERE status='pending'").fetchone()[0] == 2
    conn.close()


def test_retry_and_dedup(monkeypatch, tmp_path):
    from urllib.error import URLError

    conn = monitor.database(tmp_path / "events.sqlite")
    monitor.record_completions(conn, [], 100)
    row = torrent("a", 110, 1)
    monitor.record_completions(conn, [row], 120)
    assert monitor.publish_pending(conn, "", "homeserver") == "not_configured"

    def failure(*args, **kwargs):
        raise URLError("unavailable")

    monkeypatch.setattr(monitor, "read_response", failure)
    assert monitor.publish_pending(conn, "test-token", "homeserver") == "unavailable"
    sent = []
    def success(opener, request, limit):
        sent.append(request.data.decode())
        assert request.full_url == "http://ntfy/homeserver"
        return b"{}"

    monkeypatch.setattr(monitor, "read_response", success)
    assert monitor.publish_pending(conn, "test-token", "homeserver") == "ready"
    monitor.record_completions(conn, [row], 140)
    assert monitor.publish_pending(conn, "test-token", "homeserver") == "ready"
    assert len(sent) == 1
    assert row["name"] not in sent[0]
    conn.close()


def test_snapshot_contains_only_public_fields():
    status = monitor.snapshot([torrent(), torrent("b", 110, 1)])
    assert status["active_count"] == 1
    assert status["downloads"][0]["progress"] == 0.5
    assert status["recent"][0]["completed_at"] == 110
    for item in status["downloads"] + status["recent"]:
        assert "magnet_uri" not in item and "content_path" not in item
