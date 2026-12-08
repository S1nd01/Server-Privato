"""Read-only qBittorrent monitor; publishes completed downloads through ntfy.

Credentials live in /config/credentials.json, never in the browser or logs.
All persistent files are written in /state. No Docker socket or published port.
"""
import http.cookiejar
import json
import math
import os
import re
import sqlite3
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, Request, build_opener

QBIT = "http://qbittorrent:8080"
NTFY = "http://ntfy"
STATE = Path("/state")
CONFIG = Path("/config/credentials.json")
POLL = 20
MAX_BODY = 16 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def read_response(opener, request, limit=MAX_BODY):
    with opener.open(request, timeout=8) as response:
        body = response.read(limit + 1)
        if len(body) > limit:
            raise ValueError("Response too large")
        return body


class Qbit:
    def __init__(self):
        self.reset()

    def reset(self):
        self.opener = build_opener(NoRedirect(), HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.credentials = None
        self.logged_in = False

    def login(self, username, password):
        self.opener = build_opener(NoRedirect(), HTTPCookieProcessor(http.cookiejar.CookieJar()))
        body = urlencode({"username": username, "password": password}).encode()
        response = read_response(self.opener, Request(QBIT + "/api/v2/auth/login", data=body, headers={"Referer": QBIT + "/", "Origin": QBIT}), 1024)
        if response.strip() != b"Ok.":
            raise ValueError("Login failed")
        self.logged_in = True

    def torrents(self, username, password):
        if self.credentials != (username, password):
            self.reset()
            self.credentials = (username, password)
        if not self.logged_in:
            self.login(username, password)
        request = Request(QBIT + "/api/v2/torrents/info", headers={"Referer": QBIT + "/", "Origin": QBIT})
        try:
            raw = read_response(self.opener, request)
        except HTTPError as exc:
            if exc.code not in (401, 403):
                raise
            self.logged_in = False
            self.login(username, password)
            raw = read_response(self.opener, request)
        rows = json.loads(raw)
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError("Invalid torrent list")
        return rows


def integer(row, key, default=0):
    try:
        return int(row.get(key, default))
    except (ValueError, TypeError, OverflowError):
        return default


def progress(row):
    try:
        p = float(row.get("progress", 0))
        return min(1.0, max(0.0, p)) if math.isfinite(p) else 0.0
    except (TypeError, ValueError):
        return 0.0


def complete(row):
    return progress(row) >= 1 and integer(row, "amount_left", -1) == 0 and integer(row, "completion_on", -1) > 0


def event_key(row):
    torrent_hash = str(row.get("hash", "")).lower()
    if not re.fullmatch(r"[a-f0-9]{40,64}", torrent_hash):
        return None
    return f"{torrent_hash}:{integer(row, 'added_on')}:{integer(row, 'completion_on')}"


def database(path):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value INTEGER NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, name TEXT NOT NULL, status TEXT NOT NULL, created INTEGER NOT NULL)")
    return conn


def record_completions(conn, rows, now):
    """First successful poll establishes a baseline; existing finished torrents do not notify."""
    with conn:
        baseline = conn.execute("SELECT value FROM meta WHERE key='baseline'").fetchone()
        first = baseline is None
        since = now if first else baseline[0]
        if first:
            conn.execute("INSERT INTO meta VALUES ('baseline', ?)", (now,))
        for row in rows:
            if not complete(row):
                continue
            key = event_key(row)
            if not key:
                continue
            status = "sent" if first or integer(row, "completion_on") < since else "pending"
            name = str(row.get("name", "Download"))[:300]
            conn.execute("INSERT OR IGNORE INTO events VALUES (?, ?, ?, ?)", (key, name, status, now))


def publish_pending(conn, token, topic, include_names=False):
    if not token:
        return "not_configured"
    opener = build_opener(NoRedirect())
    pending = conn.execute("SELECT id, name FROM events WHERE status='pending' ORDER BY created, id LIMIT 10").fetchall()
    for key, name in pending:
        message = ("Download terminato: " + name) if include_names else "Un download è terminato. Apri il pannello HomeServer per i dettagli."
        request = Request(NTFY + "/" + topic, data=message.encode("utf-8"), headers={
            "Authorization": "Bearer " + token,
            "Title": "Download completato",
            "Content-Type": "text/plain; charset=utf-8",
            "Tags": "white_check_mark",
        })
        try:
            read_response(opener, request, 65536)
        except (URLError, OSError, ValueError):
            return "unavailable"
        with conn:
            conn.execute("UPDATE events SET status='sent' WHERE id=?", (key,))
    return "ready"


def public_torrent(row):
    # No trackers, magnet links, file paths, passwords or cookies in the panel.
    return {
        "id": str(row.get("hash", ""))[:64],
        "name": str(row.get("name", "Download"))[:300],
        "progress": progress(row),
        "size": max(0, integer(row, "size")),
        "remaining": max(0, integer(row, "amount_left")),
        "speed": max(0, integer(row, "dlspeed")),
        "eta": integer(row, "eta", -1),
        "state": str(row.get("state", "unknown"))[:50],
        "category": str(row.get("category", ""))[:80],
        "completed_at": integer(row, "completion_on", -1),
    }


def snapshot(rows):
    active = [r for r in rows if not complete(r)]
    done = sorted((r for r in rows if complete(r)), key=lambda r: integer(r, "completion_on"), reverse=True)
    return {
        "active_count": len(active),
        "total_speed": sum(max(0, integer(r, "dlspeed")) for r in active),
        "downloads": [public_torrent(r) for r in active[:200]],
        "recent": [public_torrent(r) for r in done[:10]],
    }


def write_status(status):
    path = STATE / "status.json"
    temp = STATE / "status.tmp"
    with temp.open("w", encoding="utf-8") as file:
        json.dump({"updated_at": int(time.time()), **status}, file, ensure_ascii=False, allow_nan=False)
    temp.replace(path)


def config():
    with CONFIG.open(encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, dict) or not isinstance(data.get("username"), str) or not isinstance(data.get("password"), str) or not data["username"] or not data["password"]:
        raise ValueError("Credentials missing")
    token = data.get("ntfy_token", "")
    if not isinstance(token, str):
        raise ValueError("Invalid token")
    topic = os.environ.get("NTFY_TOPIC", "homeserver").split(",")[0].strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", topic):
        raise ValueError("Invalid topic")
    return data["username"], data["password"], token, topic, data.get("include_names") is True


def main():
    os.umask(0o077)
    conn = database(STATE / "events.sqlite3")
    qbit = Qbit()
    while True:
        delay = POLL
        try:
            username, password, token, topic, include_names = config()
        except (OSError, ValueError):
            write_status({"status": "not_configured", "notifications": "not_configured"})
        else:
            try:
                rows = qbit.torrents(username, password)
                record_completions(conn, rows, int(time.time()))
                notifications = publish_pending(conn, token, topic, include_names)
                pending = conn.execute("SELECT count(*) FROM events WHERE status='pending'").fetchone()[0]
                write_status({"status": "ready", "notifications": notifications, "pending_notifications": pending, **snapshot(rows)})
            except (URLError, OSError, ValueError):
                qbit.reset()
                write_status({"status": "unavailable", "notifications": "unknown"})
                delay = 90  # avoid repeated failed logins / IP bans
        time.sleep(delay)


if __name__ == "__main__":
    main()
