"""Coda persistente locale. Nessuna esecuzione di comandi o accesso a file da un evento.

Consegna almeno una volta: il destinatario deve essere idempotente rispetto a event_id.
Gli endpoint del pilota sono amministrativi; i client dei moduli avranno identità
dedicate in una fase successiva.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
import time
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from ..auth import require_admin
from .registry import MODULES

DB = Path("/data/panel/core-events.sqlite3")
MAX_EVENTS = 10000
MAX_ATTEMPTS = 5
LEASE_SECONDS = 120
DESTINATIONS = frozenset({"files", "media", "music"})
router = APIRouter(prefix="/api/core/events", tags=["core-events"],
                   dependencies=[Depends(require_admin)])


@contextmanager
def transaction():
    connection = None
    try:
        # Non creare directory esterne al volume già assegnato al pannello.
        fd = os.open(DB, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        os.close(fd)
        connection = sqlite3.connect(DB, timeout=5, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout=5000")
        connection.execute("PRAGMA synchronous=FULL")
        connection.execute("""CREATE TABLE IF NOT EXISTS events (
            event_id TEXT PRIMARY KEY, topic TEXT NOT NULL, source TEXT NOT NULL,
            destination TEXT, payload TEXT NOT NULL, state TEXT NOT NULL,
            created_at REAL NOT NULL, updated_at REAL NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0, lease_until REAL, lease_token TEXT
        )""")
        connection.execute("""CREATE INDEX IF NOT EXISTS events_delivery
            ON events(destination, state, created_at)""")
        connection.execute("BEGIN IMMEDIATE")
        yield connection
        connection.commit()
    except (OSError, sqlite3.Error) as exc:
        if connection is not None:
            connection.rollback()
        raise HTTPException(503, "Archivio eventi non disponibile") from exc
    except BaseException:
        if connection is not None:
            connection.rollback()
        raise
    finally:
        if connection is not None:
            connection.close()


def public(row, *, lease=False):
    data = dict(row)
    data["payload"] = json.loads(data["payload"])
    if not lease:
        data.pop("lease_token", None)
    return data


def _insert(db, event_id, topic, source, destination, payload, state, now):
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    previous = db.execute("SELECT * FROM events WHERE event_id=?", (event_id,)).fetchone()
    if previous:
        if tuple(previous[k] for k in ("topic", "source", "destination", "payload")) != (
                topic, source, destination, encoded):
            raise HTTPException(409, "Identificativo evento già utilizzato per un altro contenuto")
        return public(previous)
    if db.execute("SELECT COUNT(*) FROM events").fetchone()[0] >= MAX_EVENTS:
        raise HTTPException(409, "Archivio eventi pieno: esportare e archiviare lo storico")
    db.execute("""INSERT INTO events
        (event_id, topic, source, destination, payload, state, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (event_id, topic, source, destination, encoded, state, now, now))
    return public(db.execute("SELECT * FROM events WHERE event_id=?", (event_id,)).fetchone())


def record_transition(job):
    """Registro delle transizioni, non una conferma di operazioni interne ai moduli."""
    state = job.get("state")
    target = job.get("target")
    if state not in {"completed", "failed", "interrupted"} or not job.get("id"):
        return
    if target not in {*MODULES, "eco", "plex", "gaming"}:
        return
    job_id = str(UUID(job["id"]))
    with transaction() as db:
        _insert(db, f"transition:{job_id}:{state}", f"core.transition.{state}", "core", None,
                {"job_id": job_id, "target": target}, "recorded", time.time())


def record_download(digest):
    """Audit deduplicato del completamento dichiarato dal motore, senza consegna di file."""
    with transaction() as db:
        return _insert(db, "download:" + digest, "download.completed", "download", None,
                       {"torrent_hash": digest}, "recorded", time.time())


def record_import(artifact_id, destination, digest, size):
    """Audit only, emitted by the local import CLI after verified publication."""
    with transaction() as db:
        return _insert(db, "import:" + artifact_id, "storage.import.completed", "storage", None,
                       {"artifact_id": artifact_id, "destination": destination, "sha256": digest, "bytes": size},
                       "recorded", time.time())


class Handoff(BaseModel):
    event_id: UUID
    artifact_id: UUID
    destination: Literal["files", "media", "music"]


def publish_handoff(event):
    # ID opaco: nessun percorso host, URL, credenziale o comando nel messaggio.
    # music è un destinatario riservato al futuro adapter, non un modulo installato.
    with transaction() as db:
        return _insert(db, str(event.event_id), "artifact.ready", "download",
                       event.destination, {"artifact_id": str(event.artifact_id)},
                       "pending", time.time())


def _expire(db, now):
    db.execute("""UPDATE events SET state=CASE WHEN attempts>=? THEN 'failed' ELSE 'pending' END,
        lease_token=NULL, lease_until=NULL, updated_at=?
        WHERE state='leased' AND lease_until<=?""", (MAX_ATTEMPTS, now, now))


def claim(destination, now=None):
    if destination not in DESTINATIONS:
        raise HTTPException(404, "Destinatario non registrato")
    now = time.time() if now is None else now
    with transaction() as db:
        _expire(db, now)
        row = db.execute("""SELECT event_id FROM events WHERE destination=? AND state='pending'
            AND attempts<? ORDER BY created_at, event_id LIMIT 1""",
            (destination, MAX_ATTEMPTS)).fetchone()
        if row is None:
            return None
        token = uuid4().hex
        db.execute("""UPDATE events SET state='leased', attempts=attempts+1,
            lease_token=?, lease_until=?, updated_at=? WHERE event_id=?""",
            (token, now + LEASE_SECONDS, now, row["event_id"]))
        return public(db.execute("SELECT * FROM events WHERE event_id=?",
                                 (row["event_id"],)).fetchone(), lease=True)


def settle(destination, event_id, token, success, now=None):
    if destination not in DESTINATIONS:
        raise HTTPException(404, "Destinatario non registrato")
    now = time.time() if now is None else now
    with transaction() as db:
        row = db.execute("""SELECT * FROM events WHERE event_id=? AND destination=?
            AND state='leased' AND lease_token=? AND lease_until>?""",
            (str(event_id), destination, token, now)).fetchone()
        if row is None:
            raise HTTPException(409, "Consegna scaduta, già confermata o non valida")
        state = "acked" if success else "failed" if row["attempts"] >= MAX_ATTEMPTS else "pending"
        db.execute("""UPDATE events SET state=?, lease_token=NULL, lease_until=NULL,
            updated_at=? WHERE event_id=?""", (state, now, str(event_id)))
        return public(db.execute("SELECT * FROM events WHERE event_id=?", (str(event_id),)).fetchone())


@router.get("")
def list_events(limit: int = Query(30, ge=1, le=100)):
    with transaction() as db:
        _expire(db, time.time())
        counts = {r["state"]: r["n"] for r in db.execute("SELECT state, COUNT(*) n FROM events GROUP BY state")}
        rows = db.execute("SELECT * FROM events ORDER BY created_at DESC, event_id DESC LIMIT ?", (limit,))
        return {"counts": counts, "events": [public(r) for r in rows], "capacity": MAX_EVENTS}


@router.post("/handoff", status_code=201)
def enqueue(body: Handoff):
    return publish_handoff(body)


@router.post("/claim/{destination}")
def receive(destination: str):
    return claim(destination)


class Receipt(BaseModel):
    event_id: UUID
    lease_token: UUID
    outcome: Literal["ack", "retry"]


@router.post("/receipt/{destination}")
def receipt(destination: str, body: Receipt):
    return settle(destination, body.event_id, body.lease_token.hex, body.outcome == "ack")
