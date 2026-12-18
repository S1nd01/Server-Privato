"""Pilot-only durable subject binding. No runtime registration or public mutation."""
from hashlib import sha256
import re
from time import time
from uuid import uuid4

TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")


class Bindings:
    def __init__(self, accounts):
        self.accounts = accounts
        with accounts.database() as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS pilot_subjects (
                user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                subject TEXT NOT NULL UNIQUE,
                generation INTEGER NOT NULL DEFAULT 0
              );
              CREATE TABLE IF NOT EXISTS pilot_bindings (
                homarr_id TEXT PRIMARY KEY,
                subject TEXT NOT NULL UNIQUE REFERENCES pilot_subjects(subject) ON DELETE CASCADE,
                active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1))
              );
            """)

    def provision(self, homarr_id, backend_id):
        """Operator-only, explicit immutable pairing; call offline or on a temporary fixture."""
        with self.accounts.database() as db:
            db.execute("INSERT INTO pilot_subjects(user_id,subject) VALUES (?,?) "
                       "ON CONFLICT(user_id) DO NOTHING", (backend_id, str(uuid4())))
            db.execute("INSERT INTO pilot_bindings(homarr_id,subject) "
                       "SELECT ?,subject FROM pilot_subjects WHERE user_id=?", (homarr_id, backend_id))

    def current(self, token):
        if not TOKEN.fullmatch(token or ""):
            return None
        with self.accounts.database() as db:
            return db.execute("""
                SELECT users.id, users.role, s.subject, s.generation, b.homarr_id
                FROM sessions JOIN users ON sessions.user_id=users.id
                JOIN pilot_subjects s ON s.user_id=users.id
                JOIN pilot_bindings b ON b.subject=s.subject AND b.active=1
                WHERE sessions.digest=? AND sessions.expires>?
            """, (sha256(token.encode()).hexdigest(), int(time()))).fetchone()

    def target(self, homarr_id):
        with self.accounts.database() as db:
            row = db.execute("""
              SELECT s.subject,s.generation FROM pilot_bindings b
              JOIN pilot_subjects s ON b.subject=s.subject
              WHERE homarr_id=? AND active=1
            """, (homarr_id,)).fetchone()
            return tuple(row) if row else None

    def forget_proofs(self, token):
        if not TOKEN.fullmatch(token or ""):
            return
        with self.accounts.database() as db:
            db.execute("""
              UPDATE pilot_subjects SET generation=generation+1
              WHERE user_id IN (SELECT user_id FROM sessions WHERE digest=? AND expires>?)
            """, (sha256(token.encode()).hexdigest(), int(time())))
