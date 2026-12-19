"""Upgrade of a database created by the ORIGINAL project: nothing may be lost, the old admin keeps its password.
Run:  python -m unittest tests.test_migration -v"""
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness  # noqa: E402,F401  (sets sys.path for backend)
from werkzeug.security import generate_password_hash  # noqa: E402


class MigrationTests(unittest.TestCase):
    def make_legacy(self, d):
        con = sqlite3.connect(os.path.join(d, "evm.db"))
        con.executescript(open(os.path.join(os.path.dirname(__file__), "fixtures", "legacy_v1_schema.sql")).read())
        con.execute("INSERT INTO admins(username,password_hash) VALUES('admin',?)", (generate_password_hash("OldPass123"),))
        con.execute("INSERT INTO election(id,name,status) VALUES (1,'Old Election','closed')")
        for n in ("Candidate Alpha", "Candidate Beta"):
            con.execute("INSERT INTO candidates(name,party) VALUES (?,?)", (n, "P"))
        for code, w in (("EVM0001", "Ward 1"), ("EVM0002", "Ward 2"), ("EVM0003", ""), ("EVM0004", "Elsewhere")):
            con.execute("INSERT INTO voters(voter_code,full_name,ward) VALUES (?,?,?)", (code, "Old " + code, w))
        con.execute("UPDATE voters SET has_voted=1 WHERE voter_code='EVM0001'")
        con.execute("INSERT INTO ballots VALUES ('b-old-1', 1)")
        con.execute("INSERT INTO audit_logs(actor,action,detail) VALUES ('admin','LOGIN','old row')")
        con.commit(); con.close()

    def test_legacy_database_is_upgraded_without_losing_anything(self):
        with tempfile.TemporaryDirectory() as d:
            self.make_legacy(d)
            from app import create_app
            app = create_app({"DATA_DIR": d, "TESTING": True})
            con = sqlite3.connect(os.path.join(d, "evm.db")); con.row_factory = sqlite3.Row
            # backup made BEFORE changing anything, and it is the old schema
            bk = [f for f in os.listdir(os.path.join(d, "backups")) if f.startswith("pre_upgrade_")]
            self.assertEqual(len(bk), 1)
            old = sqlite3.connect(os.path.join(d, "backups", bk[0]))
            self.assertNotIn("wards", {r[0] for r in old.execute("SELECT name FROM sqlite_master")})
            self.assertEqual(old.execute("SELECT COUNT(*) FROM voters").fetchone()[0], 4)
            # data preserved, ids unchanged
            self.assertEqual([(r["id"], r["name"]) for r in con.execute("SELECT id,name FROM candidates")], [(1, "Candidate Alpha"), (2, "Candidate Beta")])
            self.assertEqual(con.execute("SELECT COUNT(*) FROM ballots").fetchone()[0], 1)
            self.assertEqual(con.execute("SELECT detail FROM audit_logs WHERE detail='old row'").fetchone()[0], "old row")
            self.assertEqual(con.execute("SELECT status FROM election").fetchone()[0], "closed")
            # wards mapped from the old text; unmappable voters left without a ward (they cannot vote)
            w = {r["voter_code"]: r["ward_id"] for r in con.execute("SELECT voter_code, ward_id FROM voters")}
            self.assertEqual((w["EVM0001"], w["EVM0002"], w["EVM0003"], w["EVM0004"]), (1, 2, None, None))
            self.assertEqual({r[0] for r in con.execute("SELECT ward_id FROM candidates")}, {1})
            # an earlier vote becomes a participation record (station unknown)
            self.assertEqual([tuple(r) for r in con.execute("SELECT voter_id, polling_station_id FROM voter_participation")], [(1, None)])
            self.assertEqual(con.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(con.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            # old admin kept: renamed admin1, SAME password; admin2/3 created
            c = app.test_client(); t = c.get("/api/auth/me").json["csrf_token"]
            self.assertEqual(c.post("/api/auth/login", json={"username": "admin1", "password": "OldPass123"}, headers={"X-CSRF-Token": t}).status_code, 200)
            self.assertEqual([r[0] for r in con.execute("SELECT username FROM admins ORDER BY id")], ["admin1", "admin2", "admin3"])
            self.assertEqual(con.execute("SELECT id FROM admins WHERE username='admin1'").fetchone()[0], 1)
            # old audit row stays; new rows are chained and verifiable
            self.assertTrue(c.get("/api/audit/verify").json["ok"])
            app.bridge.stop()

    def test_running_the_upgrade_twice_changes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            self.make_legacy(d)
            import database
            p = os.path.join(d, "evm.db")
            database.init_db(p)
            con = sqlite3.connect(p)
            before = [con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("voters", "candidates", "wards", "polling_stations", "ballots")]
            n_backups = len(os.listdir(os.path.join(d, "backups")))
            con.close()
            database.init_db(p)
            con = sqlite3.connect(p)
            after = [con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("voters", "candidates", "wards", "polling_stations", "ballots")]
            self.assertEqual(before, after)
            self.assertEqual(len(os.listdir(os.path.join(d, "backups"))), n_backups)      # no second backup: nothing to migrate
            self.assertEqual(con.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0], 2)

    def test_fresh_database_gets_four_wards_and_stations(self):
        with tempfile.TemporaryDirectory() as d:
            import database
            database.init_db(os.path.join(d, "new.db"))
            con = sqlite3.connect(os.path.join(d, "new.db"))
            self.assertEqual([r[0] for r in con.execute("SELECT name FROM wards ORDER BY ward_number")], ["Ward 1", "Ward 2", "Ward 3", "Ward 4"])
            self.assertEqual(con.execute("SELECT COUNT(*) FROM polling_stations").fetchone()[0], 4)
            self.assertFalse(os.path.exists(os.path.join(d, "backups")))                # nothing to back up


if __name__ == "__main__":
    unittest.main(verbosity=2)
