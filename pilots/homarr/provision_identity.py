"""Offline SQLite maintenance for the isolated Homarr identity candidate."""
import argparse
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import re
import sqlite3
from uuid import UUID, uuid4

DDL = (
    """CREATE TABLE IF NOT EXISTS pilot_subjects(
       user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
       subject TEXT NOT NULL UNIQUE, generation INTEGER NOT NULL DEFAULT 0)""",
    """CREATE TABLE IF NOT EXISTS pilot_bindings(
       homarr_id TEXT PRIMARY KEY, subject TEXT NOT NULL UNIQUE
       REFERENCES pilot_subjects(subject) ON DELETE CASCADE,
       active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)))""",
    """CREATE TRIGGER IF NOT EXISTS homarr_remove_legacy_identity AFTER DELETE ON users
       BEGIN
         DELETE FROM pilot_bindings WHERE subject IN
           (SELECT subject FROM pilot_subjects WHERE user_id=OLD.id);
         DELETE FROM pilot_subjects WHERE user_id=OLD.id;
       END""",
    """CREATE TRIGGER IF NOT EXISTS homarr_immutable_account_id BEFORE UPDATE OF id ON users
       WHEN NEW.id != OLD.id BEGIN SELECT RAISE(ABORT,'account ID is immutable'); END""",
)
ID = re.compile(r"[A-Za-z0-9_-]{1,128}", re.ASCII)


def connection(path, mode):
    path = Path(path).resolve(strict=True)
    if not path.is_file():
        raise ValueError("database must be a regular file")
    db = sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, timeout=3)
    db.execute("PRAGMA foreign_keys=ON")
    return db


def check_panel(db):
    for table, required in (
        ("users", {"id", "username", "password", "role"}),
        ("sessions", {"digest", "user_id", "expires"}),
        ("grants", {"user_id", "service"}),
    ):
        if {r[1] for r in db.execute(f"PRAGMA table_info({table})")} != required:
            raise ValueError("unexpected panel schema")
    for table in ("sessions", "grants"):
        if not any(r[2:5] == ("users", "user_id", "id") and r[6] == "CASCADE"
                   for r in db.execute(f"PRAGMA foreign_key_list({table})")):
            raise ValueError("unexpected native delete behavior")
    if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise ValueError("existing foreign key violations")


@contextmanager
def transaction(path, apply):
    with closing(connection(path, "rw" if apply else "ro")) as db:
        if apply:
            db.execute("BEGIN IMMEDIATE")
        else:
            db.execute("BEGIN")
        try:
            check_panel(db)
            yield db
            if apply:
                db.commit()
        except BaseException:
            db.rollback()
            raise


def count(db, sql):
    return db.execute(sql).fetchone()[0]


def tables(db):
    return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def migrate(path, apply):
    with transaction(path, apply) as db:
        if apply:
            for statement in DDL:
                db.execute(statement)
            for (user,) in db.execute("SELECT id FROM users WHERE id NOT IN (SELECT user_id FROM pilot_subjects)").fetchall():
                db.execute("INSERT INTO pilot_subjects(user_id,subject) VALUES (?,?)", (user, str(uuid4())))
        return {"accounts": count(db, "SELECT count(*) FROM users"), "applied": apply}


def confirm_schema(db):
    if not {"pilot_subjects", "pilot_bindings"} <= tables(db):
        raise ValueError("apply migration first")


def audit(path):
    with transaction(path, False) as db:
        if not {"pilot_subjects", "pilot_bindings"} <= tables(db):
            return {"migration_required": True, "accounts": count(db, "SELECT count(*) FROM users")}
        return dict(zip(("accounts", "subjects", "active", "revoked"), (
            count(db, "SELECT count(*) FROM users"),
            count(db, "SELECT count(*) FROM pilot_subjects"),
            count(db, "SELECT count(*) FROM pilot_bindings WHERE active=1"),
            count(db, "SELECT count(*) FROM pilot_bindings WHERE active=0"),
        )))


def subject_for(path, uid):
    with transaction(path, False) as db:
        confirm_schema(db)
        row = db.execute("SELECT subject FROM pilot_subjects WHERE user_id=?", (uid,)).fetchone()
        if row is None:
            raise ValueError("no subject; migrate before pairing")
        return {"subject": row[0]}


def pair(path, homarr, subject, target, apply):
    if str(UUID(subject, version=4)) != subject or not ID.fullmatch(target):
        raise ValueError("expected canonical UUIDv4 and Homarr user ID")
    if Path(path).resolve() == Path(homarr).resolve():
        raise ValueError("expected distinct databases")
    # Both app writers must be stopped for any applied pairing. Never read passwords.
    with closing(connection(homarr, "ro")) as other:
        if other.execute('SELECT 1 FROM "user" WHERE id=?', (target,)).fetchone() is None:
            raise ValueError("Homarr ID not found")
        with transaction(path, apply) as db:
            confirm_schema(db)
            if not db.execute("SELECT 1 FROM pilot_subjects WHERE subject=?", (subject,)).fetchone():
                raise ValueError("unknown backend subject")
            if db.execute("SELECT 1 FROM pilot_bindings WHERE subject=? OR homarr_id=?", (subject, target)).fetchone():
                raise ValueError("subject or ID already paired; revoked mappings are not reactivated")
            if apply:
                db.execute("INSERT INTO pilot_bindings(homarr_id,subject) VALUES (?,?)", (target, subject))
    return {"eligible": True, "applied": apply}


def revoke(path, subject, apply):
    with transaction(path, apply) as db:
        confirm_schema(db)
        row = db.execute("SELECT active FROM pilot_bindings WHERE subject=?", (subject,)).fetchone()
        if not row:
            raise ValueError("unknown binding")
        if apply and row[0]:
            db.execute("UPDATE pilot_bindings SET active=0 WHERE subject=?", (subject,))
            db.execute("UPDATE pilot_subjects SET generation=generation+1 WHERE subject=?", (subject,))
    return {"already_revoked": not row[0], "applied": apply}


def copy_database(source, dest, restore):
    # Never overwrite or auto-swap. Dest parent must be operator-owned/private.
    dest = Path(dest)
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)
    try:
        with closing(connection(source, "ro")) as src, closing(connection(dest, "rw")) as out:
            check_panel(src)
            src.backup(out)
            if out.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise ValueError("backup integrity check failed")
            if restore:
                with out:
                    check_panel(out)
                    out.execute("DELETE FROM sessions")
                    if {"pilot_subjects", "pilot_bindings"} <= tables(out):
                        out.execute("UPDATE pilot_bindings SET active=0")
                        out.execute("UPDATE pilot_subjects SET generation=generation+1")
            check_panel(out)
    except BaseException:
        dest.unlink()
        raise
    return {"restored_to_new_file": restore, "snapshot_created": not restore}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", required=True)
    commands = p.add_subparsers(dest="verb", required=True)
    for name in ("migrate", "audit", "subject", "pair", "revoke", "snapshot", "stage-restore"):
        cmd = commands.add_parser(name)
        if name != "audit" and name != "subject":
            cmd.add_argument("--apply", action="store_true")
        if name == "subject":
            cmd.add_argument("user_id", type=int)
        if name in {"pair", "revoke"}:
            cmd.add_argument("subject")
        if name == "pair":
            cmd.add_argument("--homarr-db", required=True)
            cmd.add_argument("--homarr-id", required=True)
        if name in {"snapshot", "stage-restore"}:
            cmd.add_argument("dest")
    a = p.parse_args()
    try:
        if a.verb == "audit":
            result = audit(a.db)
        elif a.verb == "migrate":
            result = migrate(a.db, a.apply)
        elif a.verb == "subject":
            result = subject_for(a.db, a.user_id)
        elif a.verb == "pair":
            result = pair(a.db, a.homarr_db, a.subject, a.homarr_id, a.apply)
        elif a.verb == "revoke":
            result = revoke(a.db, a.subject, a.apply)
        else:
            result = (copy_database(a.db, a.dest, a.verb == "stage-restore") if a.apply else
                      {"source": audit(a.db), "destination_exists": Path(a.dest).exists(), "applied": False})
        print(json.dumps(result, sort_keys=True))
    except (ValueError, OSError, sqlite3.Error) as exc:
        p.exit(2, f"Refused: {exc}\n")


if __name__ == "__main__":
    main()
