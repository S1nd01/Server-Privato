import json
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from app import accounts
from check_ingress_evidence import validate
from identity_bindings import Bindings

CLI = Path(__file__).with_name("provision_identity.py")


class Provision(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.panel = Path(self.tmp.name) / "accounts.sqlite3"
        self.homarr = self.panel.with_name("homarr.sqlite")
        old = accounts.DB
        self.addCleanup(setattr, accounts, "DB", old)
        accounts.DB = self.panel
        self.password = secrets.token_urlsafe(30)
        accounts.save_user("owner", self.password, admin=True)
        accounts.save_user("viewer", self.password, services=["jellyfin"])
        with accounts.database() as db:
            self.uid = db.execute("SELECT id FROM users WHERE username='viewer'").fetchone()[0]
        with sqlite3.connect(self.homarr) as db:
            db.executescript('CREATE TABLE "user"(id TEXT PRIMARY KEY,name TEXT);'
                             'INSERT INTO "user" VALUES (\'native-001\',\'different name\');')

    def cli(self, *args, db=None, fail=False):
        p = subprocess.run([sys.executable, str(CLI), "--db", str(db or self.panel), *map(str, args)],
                           text=True, capture_output=True)
        self.assertEqual(p.returncode, 2 if fail else 0, p.stderr)
        self.assertNotIn(self.password, p.stdout + p.stderr)
        return None if fail else json.loads(p.stdout)

    def test_migrate_pair_revoke_restore_and_recreate(self):
        token = accounts.new_session(accounts.verify_password("viewer", self.password))
        before = self.panel.read_bytes()
        self.assertEqual(self.cli("migrate"), {"accounts": 2, "applied": False})
        self.assertEqual(self.panel.read_bytes(), before)
        self.cli("migrate", "--apply")
        self.assertEqual(self.cli("audit")["subjects"], 2)
        s = self.cli("subject", self.uid)["subject"]
        self.cli("migrate", "--apply")
        self.assertEqual(s, self.cli("subject", self.uid)["subject"])
        self.cli("pair", s, "--homarr-db", self.homarr, "--homarr-id", "bad", "--apply", fail=True)
        args = ("pair", s, "--homarr-db", self.homarr, "--homarr-id", "native-001")
        self.cli(*args)
        self.assertEqual(self.cli("audit")["active"], 0)
        self.cli(*args, "--apply")
        self.cli(*args, "--apply", fail=True)
        with accounts.database() as db:
            db.execute("UPDATE users SET username='renamed' WHERE id=?", (self.uid,))
        self.assertEqual(s, self.cli("subject", self.uid)["subject"])
        bridge = Bindings(accounts)
        self.assertEqual(bridge.current(token)["subject"], s)
        self.assertEqual(bridge.target("native-001"), (s, 0))
        self.assertIsNotNone(accounts.current(token))
        self.assertEqual(accounts.grants(self.uid), {"jellyfin"})
        snap = self.panel.with_name("snapshot.sqlite")
        staged = self.panel.with_name("restore.sqlite")
        self.cli("snapshot", snap)
        self.assertFalse(snap.exists())
        self.cli("snapshot", snap, "--apply")
        self.assertEqual(snap.stat().st_mode & 0o777, 0o600)
        self.cli("snapshot", snap, "--apply", fail=True)
        self.cli("revoke", s)
        self.assertEqual(self.cli("audit")["active"], 1)
        self.cli("revoke", s, "--apply")
        self.assertIsNone(bridge.current(token))
        self.assertIsNone(bridge.target("native-001"))
        self.assertIsNotNone(accounts.current(token))
        self.assertTrue(self.cli("revoke", s, "--apply")["already_revoked"])
        self.cli(*args, "--apply", fail=True)
        self.cli("stage-restore", staged, "--apply", db=snap)
        self.assertEqual(self.cli("audit", db=staged)["active"], 0)
        with sqlite3.connect(staged) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM sessions").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT generation FROM pilot_subjects WHERE subject=?",(s,)).fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM grants").fetchone()[0], 1)
        self.cli("stage-restore", self.panel, "--apply", db=snap, fail=True)
        self.assertTrue(accounts.delete_standard("renamed"))
        accounts.save_user("viewer", self.password, services=[])
        with accounts.database() as db:
            uid = db.execute("SELECT id FROM users WHERE username='viewer'").fetchone()[0]
        self.assertEqual(uid, self.uid)
        self.assertEqual(self.cli("audit")["revoked"], 0)
        self.cli("migrate", "--apply")
        self.assertNotEqual(s, self.cli("subject", uid)["subject"])
        self.cli(*args, "--apply", fail=True)


class Ingress(unittest.TestCase):
    def test_fail_closed_shape(self):
        entries = {k: True for k in ("authoritative_grants_tests", "legacy_acl_review", "listen_audit",
                                    "docker_publish_audit", "network_membership_audit", "route_allowlist_review")}
        matrix = {role: dict(entry="allow" if role in ("owner", "viewer") else "deny",
                             admin_route="allow" if role == "owner" else "deny",
                             unlisted_route="deny", wrong_host="deny", wrong_port="deny",
                             direct_origin="deny")
                  for role in ("owner", "viewer", "ungranted", "outside-tailnet")}
        data = dict(origins=dict(homarr="https://homarr.example.test", controls="https://panel.example.test"),
                    tls_validated=True, funnel=False, test_matrix=matrix, network_evidence=entries)
        validate(data)
        for bad in ("http://homarr.example.test", "https://*.example.test", "https://homarr.example.test/path",
                    "https://homarr.example.test:443", "https://user@homarr.example.test"):
            with self.assertRaises(ValueError):
                validate(dict(data, origins=dict(data["origins"], homarr=bad)))
        with self.assertRaises(ValueError):
            validate(dict(data, funnel=True))
        matrix["viewer"]["direct_origin"] = "allow"
        with self.assertRaises(ValueError):
            validate(data)


if __name__ == "__main__":
    unittest.main()
