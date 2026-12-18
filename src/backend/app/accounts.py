"""Account del pannello e sessioni revocabili, salvati nel volume del pannello."""

import getpass
import hashlib
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

DB = Path("/data/panel/accounts.sqlite3")
COOKIE = "hs_session"
SESSION_SECONDS = 12 * 60 * 60
ASSIGNABLE = frozenset({"immich", "jellyfin", "plex", "romm", "seerr", "scambio", "vaultwarden", "convertx"})
_hasher = PasswordHasher(time_cost=3, memory_cost=32768, parallelism=1)
_dummy_hash = _hasher.hash(secrets.token_urlsafe(32))


@contextmanager
def database(create=False):
    if create:
        fd = os.open(DB, os.O_CREAT | os.O_RDONLY, 0o600)
        os.close(fd)
    db = sqlite3.connect(DB.resolve().as_uri() + "?mode=rw", uri=True)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        with db:
            if create:
                db.executescript("""
                    CREATE TABLE IF NOT EXISTS users (
                        id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE,
                        password TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin','standard'))
                    );
                    CREATE TABLE IF NOT EXISTS grants (
                        user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                        service TEXT NOT NULL, PRIMARY KEY(user_id, service)
                    );
                    CREATE TABLE IF NOT EXISTS sessions (
                        digest TEXT PRIMARY KEY,
                        user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                        expires INTEGER NOT NULL
                    );
                """)
            yield db
    finally:
        db.close()


def admin_exists():
    if not DB.exists():
        return False
    with database() as db:
        return db.execute("SELECT 1 FROM users WHERE role='admin'").fetchone() is not None


def normalize_username(username):
    username = username.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,31}", username):
        raise ValueError("Usa da 3 a 32 caratteri: lettere ASCII, numeri, punti, trattini o underscore.")
    return username


def validate_password(username, password):
    if not 15 <= len(password) <= 128:
        raise ValueError("Usa una password o passphrase da 15 a 128 caratteri.")
    weak = re.sub(r"[^a-z0-9]", "", password.casefold())
    if (len(set(weak)) < 5 or weak.startswith(("password", "qwerty", "123456", "letmein", "adminadmin", "iloveyou", "changeme"))
            or weak == re.sub(r"[^a-z0-9]", "", username)):
        raise ValueError("Scegli una passphrase meno prevedibile.")
    blocklist = DB.with_name("password-blocklist.sha256")
    if blocklist.is_file():
        digest = _digest(password)
        with blocklist.open(encoding="ascii") as entries:
            if any(entry.strip().lower() == digest for entry in entries):
                raise ValueError("Scegli una password diversa: questa è presente nella lista di blocco.")


def save_user(username, password, *, admin=False, services=()):
    username = normalize_username(username)
    validate_password(username, password)
    if not set(services) <= ASSIGNABLE:
        raise ValueError("Uno o più servizi non sono assegnabili.")
    if username == "admin" and not admin:
        raise ValueError("Username riservato.")
    hashed = _hasher.hash(password)
    with database(create=admin) as db:
        if admin:
            db.execute(
                "INSERT INTO users(username,password,role) VALUES (?,?,'admin') "
                "ON CONFLICT(username) DO UPDATE SET password=excluded.password",
                (username, hashed),
            )
            db.execute("DELETE FROM sessions WHERE user_id=(SELECT id FROM users WHERE username=?)", (username,))
        else:
            uid = db.execute(
                "INSERT INTO users(username,password,role) VALUES (?,?,'standard')", (username, hashed)
            ).lastrowid
            db.executemany("INSERT INTO grants VALUES (?,?)", ((uid, name) for name in sorted(set(services))))


def verify_password(username, password):
    if not DB.exists() or len(password) > 128:
        return None
    with database() as db:
        user = db.execute("SELECT * FROM users WHERE username=?", (username.strip().lower(),)).fetchone()
    try:
        _hasher.verify(user["password"] if user else _dummy_hash, password)
    except VerifyMismatchError:
        return None
    return user


def _digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def new_session(user):
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    with database() as db:
        db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
        # La password potrebbe essere stata reimpostata mentre veniva verificata.
        created = db.execute(
            "INSERT INTO sessions SELECT ?,id,? FROM users WHERE id=? AND password=?",
            (_digest(token), now + SESSION_SECONDS, user["id"], user["password"]),
        )
        return token if created.rowcount else None


def current(token):
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token or "") or not DB.exists():
        return None
    with database() as db:
        return db.execute(
            "SELECT users.id,username,role FROM sessions JOIN users ON users.id=sessions.user_id "
            "WHERE digest=? AND expires>?", (_digest(token), int(time.time())),
        ).fetchone()


def logout(token, *, revoke_homarr=False):
    if token and DB.exists():
        with database() as db:
            if revoke_homarr:
                from .homarr_bridge import bump_generation
                bump_generation(db, token)
            db.execute("DELETE FROM sessions WHERE digest=?", (_digest(token),))


def grants(user_id):
    with database() as db:
        return {r["service"] for r in db.execute("SELECT service FROM grants WHERE user_id=?", (user_id,))} & ASSIGNABLE


def list_standard():
    with database() as db:
        rows = db.execute(
            "SELECT username, service FROM users LEFT JOIN grants ON id=user_id "
            "WHERE role='standard' ORDER BY username,service"
        )
        users = {}
        for row in rows:
            services = users.setdefault(row["username"], [])
            if row["service"] in ASSIGNABLE:
                services.append(row["service"])
    return [{"username": name, "services": services} for name, services in users.items()]


def delete_standard(username):
    with database() as db:
        return bool(db.execute("DELETE FROM users WHERE username=? AND role='standard'", (username,)).rowcount)


if __name__ == "__main__":
    password = getpass.getpass("Nuova password per admin: ")
    if password != getpass.getpass("Ripeti la password: "):
        raise SystemExit("Le password non coincidono.")
    try:
        save_user("admin", password, admin=True)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    print("Account admin pronto. Le precedenti sessioni e il vecchio accesso via token sono disattivati.")
