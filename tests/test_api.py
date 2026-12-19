"""REGRESSION suite: everything the original project did must still work (now through the approval workflow).

SIMULATED tests (fake Arduino, fake face matcher): they check the Flask backend, database rules and the
serial-bridge logic. They do NOT prove the physical R307S, the Arduino sketch, the camera or OpenCV models work.

Run:  python tests/test_api.py      (or)   python -m unittest discover -s tests -v
"""
import os
import sqlite3
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import FakeArduino, FakeFace, VotingCase  # noqa: E402,F401  (FakeArduino re-exported for e2e_browser.py)


class EvmTests(VotingCase):
    def setup_election(self, enrol=True):
        self.login()
        self.add_candidates(1, ["Alpha One", "Beta Two"])
        self.v = self.add_voter("Test Voter", 1, enrol)
        self.vid, self.code, self.tid = self.v["vid"], self.v["code"], self.v["tid"]

    def open(self):
        r = self.set_election("open")
        self.assertEqual(r.status_code, 200, r.json)

    def verify_voter(self, face="face:A", finger="own"):
        return self.verify(self.v, 1, face=face, finger=finger)

    # ---------------------------------------------------------------- tests
    def test_01_login_and_protection(self):
        self.assertEqual(self.admin("get", "/api/voters").status_code, 401)
        self.assertEqual(self.admin("post", "/api/auth/login", {"username": "admin1", "password": "bad"}).status_code, 401)
        self.login()
        self.assertEqual(self.admin("get", "/api/voters").status_code, 200)
        self.assertEqual(self.c.post("/api/auth/logout").status_code, 403)  # CSRF header missing
        self.admin("post", "/api/auth/logout")
        self.assertEqual(self.admin("get", "/api/voters").status_code, 401)

    def test_02_login_lockout(self):
        for _ in range(5):
            self.admin("post", "/api/auth/login", {"username": "admin1", "password": "bad"})
        r = self.admin("post", "/api/auth/login", {"username": "admin1", "password": "Admin1@12345"})
        self.assertEqual(r.status_code, 429)
        from routes.auth import limiter
        limiter.fails.clear()

    def test_03_voter_validation_and_duplicate(self):
        self.login()
        self.assertEqual(self.admin("post", "/api/voters", {"full_name": "<script>", "ward_id": 1}).status_code, 422)
        self.assertEqual(self.admin("post", "/api/voters", {"full_name": "No Ward Person"}).status_code, 422)   # ward is mandatory
        self.assertEqual(self.gated("post", "/api/voters", {"full_name": "Asha Test", "voter_code": "T-1", "ward_id": 1}).status_code, 200)
        self.assertEqual(self.gated("post", "/api/voters", {"full_name": "Other Test", "voter_code": "T-1", "ward_id": 1}).status_code, 409)

    def test_04_full_vote_flow_and_secrecy(self):
        self.setup_election()
        self.open()
        flow, job = self.verify_voter()
        self.assertEqual(job["outcome"], "match", job)
        r = self.authorize(flow)
        self.assertEqual(r.status_code, 200, r.json)
        cands = self.ballot(flow).json["candidates"]
        r = self.cast(flow, cands[0]["id"])
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual(self.cast(flow, cands[0]["id"]).status_code, 401)            # same session again
        self.assertEqual(self.begin(self.code).json["error"], "ALREADY_VOTED")        # brand-new session
        con = sqlite3.connect(str(self.app.config["DB_PATH"]))
        self.assertEqual([r[1] for r in con.execute("PRAGMA table_info(ballots)")], ["ballot_id", "candidate_id"])
        audit = " ".join(str(r) for r in con.execute(
            "SELECT * FROM audit_logs WHERE action IN ('VOTE_CAST','VOTER_AUTHORIZED','VERIFICATION_STARTED')"))
        self.assertIn("VOTE_CAST", audit)
        for c in cands:
            self.assertNotIn(c["name"], audit)
        self.assertFalse(self.kiosk.get("/api/results").json["allowed"])
        self.assertEqual(self.set_election("close").status_code, 200)
        res = self.kiosk.get("/api/results").json
        self.assertTrue(res["allowed"])
        self.assertEqual(res["total_ballots"], 1)
        self.assertEqual(res["winners"], ["Alpha One"])
        self.assertTrue(self.admin("get", "/api/system/status").json["integrity"]["consistent"])

    def test_05_wrong_finger_and_unknown_finger(self):
        self.setup_election()
        self.open()
        self.assertEqual(self.verify_voter(finger="other")[1]["outcome"], "mismatch")
        self.assertEqual(self.verify_voter(finger="none")[1]["outcome"], "unknown")

    def test_06_face_mismatch_and_no_face_and_lockout(self):
        self.setup_election()
        self.open()
        flow, r = self.verify_voter(face="face:B")
        self.assertEqual(r.json["error"], "FACE_MISMATCH")
        r = self.kiosk_req("post", "/api/face/verify", {"flow": flow, "image": "noface"})
        self.assertEqual(r.json["error"], "NO_FACE")
        self.kiosk_req("post", "/api/face/verify", {"flow": flow, "image": "face:B"})
        r = self.kiosk_req("post", "/api/face/verify", {"flow": flow, "image": "face:A"})
        self.assertEqual(r.json["error"], "TOO_MANY_ATTEMPTS")

    def test_07_cannot_authorize_without_both_checks(self):
        self.setup_election()
        self.open()
        flow = self.begin(self.code).json["flow"]
        self.assertEqual(self.authorize(flow).status_code, 403)
        self.assertEqual(self.kiosk_req("post", "/api/fingerprint/verify", {"flow": flow}).json["error"], "FACE_FIRST")
        self.assertEqual(self.cast(flow, 1).status_code, 401)

    def test_08_election_closed_and_not_ready(self):
        self.setup_election()
        self.assertEqual(self.begin(self.code).json["error"], "ELECTION_CLOSED")
        self.open()
        self.assertEqual(self.admin("post", "/api/candidates", {"name": "Late Entry", "ward_id": 1}).json["error"], "ELECTION_LOCKED")

    def test_09_hardware_unavailable_blocks_everything(self):
        self.setup_election()
        self.open()
        flow = self.begin(self.code).json["flow"]
        self.kiosk_req("post", "/api/face/verify", {"flow": flow, "image": "face:A"})
        self.fake.sensor = False
        self.app.bridge.refresh_status()
        r = self.kiosk_req("post", "/api/fingerprint/verify", {"flow": flow})
        self.assertEqual((r.status_code, r.json["error"]), (503, "HARDWARE_UNAVAILABLE"))
        self.assertEqual(self.admin("post", "/api/fingerprint/enroll", {"voter_id": self.vid}).status_code, 409)  # already enrolled -> locked first
        v2 = self.gated("post", "/api/voters", {"full_name": "Second Person", "ward_id": 1}).json["request"]["result"]["voter_id"]
        self.assertEqual(self.admin("post", "/api/fingerprint/enroll", {"voter_id": v2}).status_code, 503)

    def test_10_arduino_disconnected(self):
        self.setup_election(enrol=False)
        self.app.bridge._close("unplugged")
        self.assertEqual(self.admin("post", "/api/fingerprint/enroll", {"voter_id": self.vid}).status_code, 503)
        self.assertFalse(self.app.bridge.snapshot()["connected"])

    def test_11_usb_events_validated_and_never_dropped(self):
        self.login()
        sink = self.app.bridge.event_sink
        sink({"event_id": "B009-0001", "event_type": "VERIFY_MATCH", "fingerprint_id": 3, "status": "match", "elapsed_seconds": 12.5})
        sink({"event_id": "B009-0001", "event_type": "VERIFY_MATCH", "fingerprint_id": 3, "status": "match", "elapsed_seconds": 13})
        sink({"event_id": "bad id!", "event_type": "X", "fingerprint_id": None, "status": "", "elapsed_seconds": 1})
        sink({"event_id": "B009-0002", "event_type": "BOOT", "fingerprint_id": None, "status": "O<K>", "elapsed_seconds": "nan"})
        ev = [e for e in self.admin("get", "/api/system/events").json["events"] if e["event_id"].startswith("B009")]
        self.assertEqual(len(ev), 3, ev)
        boot = [e for e in ev if e["event_type"] == "BOOT"][0]
        self.assertEqual((boot["status"], boot["elapsed_seconds"], boot["fingerprint_id"]), ("OK", 0.0, None))
        csv_body = self.admin("get", "/api/logs/export").data.decode()
        self.assertTrue(csv_body.startswith("event_id,event_type,fingerprint_id,status,elapsed_seconds,recorded_at"))
        self.assertIn("B009-0001,VERIFY_MATCH,3,match", csv_body)

    def test_12_live_events_recorded_and_sd_endpoints_gone(self):
        self.setup_election()
        time.sleep(0.3)
        self.assertTrue(any(e["event_type"] == "ENROLL_OK" for e in self.admin("get", "/api/system/events").json["events"]))
        for url, method in (("/api/logs/import", "post"), ("/api/logs/imports", "get")):
            self.assertIn(self.admin(method, url).status_code, (404, 405))
        self.assertNotIn("sd", self.kiosk.get("/api/hardware/status").json)

    def test_13_database_restart_keeps_data(self):
        self.setup_election()
        self.app.bridge.stop()
        from app import create_app
        app2 = create_app({"DATA_DIR": self.tmp.name, "TESTING": True})
        c2 = app2.test_client()
        tok = c2.get("/api/auth/me").json["csrf_token"]
        c2.post("/api/auth/login", json={"username": "admin1", "password": "Admin1@12345"}, headers={"X-CSRF-Token": tok})
        voters = c2.get("/api/voters").json["voters"]
        self.assertEqual(len(voters), 1)
        self.assertTrue(voters[0]["face_enrolled"] and voters[0]["fingerprint_enrolled"] and voters[0]["ward_id"] == 1)
        self.assertEqual(sqlite3.connect(str(self.app.config["DB_PATH"])).execute("SELECT COUNT(*) FROM admins").fetchone()[0], 3)

    def test_14_concurrent_double_vote_only_one_wins(self):
        self.setup_election()
        self.open()
        flow, job = self.verify_voter()
        self.authorize(flow)
        results = []

        def vote():
            cl = self.app.test_client()
            tok = cl.get("/api/auth/me").json["csrf_token"]
            results.append(cl.post("/api/election/cast-vote", json={"flow": flow, "candidate_id": 1}, headers={"X-CSRF-Token": tok}).status_code)
        ts = [threading.Thread(target=vote) for _ in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(results.count(200), 1, results)
        self.set_election("close")
        self.assertEqual(self.kiosk.get("/api/results").json["total_ballots"], 1)

    def test_15_reset_and_embedding_encrypted(self):
        self.setup_election()
        con = sqlite3.connect(str(self.app.config["DB_PATH"]))
        self.assertTrue(bytes(con.execute("SELECT embedding_enc FROM face_references").fetchone()[0]).startswith(b"gAAAA"))
        self.assertEqual(self.admin("post", "/api/election/state", {"action": "reset"}).status_code, 422)
        self.assertEqual(self.gated("post", "/api/election/state", {"action": "reset", "confirm": "RESET"}).status_code, 200)

    def test_16_biometric_reset_and_sensor_erase(self):
        self.setup_election()
        self.assertIn(self.tid, self.fake.templates)
        self.assertEqual(self.admin("post", "/api/fingerprint/enroll", {"voter_id": self.vid}).status_code, 409)  # no silent overwrite
        self.assertEqual(self.admin("post", "/api/face/enroll", {"voter_id": self.vid, "images": ["face:B"] * 2}).status_code, 409)
        self.assertEqual(self.gated("delete", f"/api/fingerprint/{self.vid}").status_code, 200)
        self.assertNotIn(self.tid, self.fake.templates)
        self.assertEqual(self.admin("delete", f"/api/fingerprint/{self.vid}").status_code, 409)     # nothing left to reset
        v = self.admin("get", f"/api/voters/{self.vid}").json["voter"]
        self.assertFalse(v["fingerprint_enrolled"] or v["face_enrolled"])
        r = self.admin("post", "/api/fingerprint/enroll", {"voter_id": self.vid})
        self.assertEqual(self.wait_job(self.c, r.json["job_id"])["outcome"], "enrolled")
        self.assertEqual(self.admin("post", "/api/fingerprint/erase-all", {}).status_code, 422)
        self.assertEqual(self.gated("post", "/api/fingerprint/erase-all", {"confirm": "ERASE"}).status_code, 200)
        self.assertEqual(self.fake.templates, {})
        self.assertFalse(self.admin("get", f"/api/voters/{self.vid}").json["voter"]["fingerprint_enrolled"])
        time.sleep(0.3)
        types = {e["event_type"] for e in self.admin("get", "/api/system/events").json["events"]}
        self.assertTrue({"DELETE", "EMPTY_SENSOR"} <= types)

    def test_17_hardware_fault_does_not_use_up_voter_attempts(self):
        self.setup_election()
        self.open()
        flow = self.begin(self.code).json["flow"]
        self.kiosk_req("post", "/api/face/verify", {"flow": flow, "image": "face:A"})
        for _ in range(5):
            self.fake.next_match = "sensor_error"
            r = self.kiosk_req("post", "/api/fingerprint/verify", {"flow": flow})
            self.assertEqual(r.status_code, 200, r.json)
            self.assertEqual(self.wait_job(self.kiosk, r.json["job_id"], flow)["outcome"], "hardware_error")
        self.fake.next_match = self.tid
        r = self.kiosk_req("post", "/api/fingerprint/verify", {"flow": flow})
        self.assertEqual(self.wait_job(self.kiosk, r.json["job_id"], flow)["outcome"], "match")

    def test_18_wrong_finger_attempts_still_limited(self):
        self.setup_election()
        self.open()
        flow = self.begin(self.code).json["flow"]
        self.kiosk_req("post", "/api/face/verify", {"flow": flow, "image": "face:A"})
        for _ in range(3):
            self.fake.next_match = None
            r = self.kiosk_req("post", "/api/fingerprint/verify", {"flow": flow})
            self.assertEqual(self.wait_job(self.kiosk, r.json["job_id"], flow)["outcome"], "unknown")
        self.assertEqual(self.kiosk_req("post", "/api/fingerprint/verify", {"flow": flow}).json["error"], "TOO_MANY_ATTEMPTS")
        self.assertEqual(self.authorize(flow).status_code, 401)

    def test_19_concurrent_enrolments_never_share_a_sensor_slot(self):
        self.setup_election(enrol=False)
        vid2 = self.add_voter("Second Voter", 1, enrol=False)["vid"]
        r1 = self.admin("post", "/api/fingerprint/enroll", {"voter_id": self.vid})
        self.assertEqual(r1.status_code, 200, r1.json)
        r2 = self.admin("post", "/api/fingerprint/enroll", {"voter_id": vid2})
        if r2.status_code == 200:
            self.assertNotEqual(r2.json["template_id"], r1.json["template_id"])
            self.wait_job(self.c, r2.json["job_id"])
        else:
            self.assertEqual(r2.status_code, 503)
        self.wait_job(self.c, r1.json["job_id"])
        from routes import biometric
        self.assertEqual(biometric._pending_slots, set())

    def test_20_election_management_backup_audit_password(self):
        self.setup_election()
        st = self.gated("post", "/api/election/state", {"action": "settings", "name": "College Poll 2026", "live_results": True})
        self.assertEqual(st.status_code, 200, st.json)
        self.assertTrue(self.kiosk.get("/api/results").json["allowed"])
        self.assertEqual(self.admin("post", "/api/election/state", {"action": "close"}).status_code, 409)   # not open yet
        self.open()
        self.assertEqual(self.admin("post", "/api/election/state", {"action": "open"}).status_code, 409)
        cands = self.admin("get", "/api/candidates?all=1").json["candidates"]
        self.assertEqual(self.admin("put", f"/api/candidates/{cands[0]['id']}", {"name": "Renamed"}).json["error"], "ELECTION_LOCKED")
        self.set_election("close")
        self.set_election("reset")
        self.assertEqual(self.gated("put", f"/api/candidates/{cands[0]['id']}", {"name": "Renamed One"}).status_code, 200)
        self.assertEqual(self.gated("delete", f"/api/candidates/{cands[1]['id']}").status_code, 200)
        self.assertEqual(self.gated("put", f"/api/voters/{self.vid}", {"full_name": "Edited Voter", "is_eligible": False}).status_code, 200)
        self.assertEqual(self.gated("delete", f"/api/voters/{self.vid}").status_code, 200)
        self.assertFalse(self.admin("get", f"/api/voters/{self.vid}").json["voter"]["is_active"])
        self.assertEqual(self.admin("get", "/api/voters?search=%25").json["voters"], [])
        self.assertEqual(len(self.admin("get", "/api/voters?search=Edited").json["voters"]), 1)
        b = self.admin("post", "/api/system/backup")
        self.assertEqual(b.status_code, 200)
        self.assertTrue((self.app.config["BACKUP_DIR"] / b.json["file"]).exists())
        pw = lambda cur, new: self.admin("post", "/api/auth/change-password", {"current_password": cur, "new_password": new}).status_code
        self.assertEqual(pw("wrong", "Newpass123"), 401)
        self.assertEqual(pw("Admin1@12345", "short"), 422)
        self.assertEqual(pw("Admin1@12345", "Newpass123"), 200)
        actions = {a["action"] for a in self.admin("get", "/api/system/events").json["audit"]}
        self.assertTrue({"LOGIN", "BACKUP", "PASSWORD_CHANGED", "ELECTION_OPEN", "ELECTION_RESET", "CANDIDATE_ADDED", "VOTER_ADDED"} <= actions, actions)

    def test_21_old_database_with_sd_tables_is_migrated(self):
        import database
        path = os.path.join(self.tmp.name, "legacy.db")
        con = sqlite3.connect(path)
        con.executescript("""
            CREATE TABLE hardware_events(id INTEGER PRIMARY KEY, event_id TEXT NOT NULL UNIQUE, event_type TEXT NOT NULL,
              fingerprint_id INTEGER, status TEXT NOT NULL DEFAULT '', elapsed_seconds REAL NOT NULL DEFAULT 0,
              source TEXT NOT NULL CHECK(source IN ('live','sd_import')), recorded_at TEXT NOT NULL DEFAULT (datetime('now')));
            CREATE TABLE sd_imports(id INTEGER PRIMARY KEY, filename TEXT);
            INSERT INTO hardware_events(event_id,event_type,source) VALUES ('B001-0001','BOOT','sd_import'),('B001-0002','BOOT','live');
        """)
        con.commit(); con.close()
        database.init_db(path)
        database.init_db(path)
        con = sqlite3.connect(path)
        self.assertNotIn("sd_imports", {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")})
        self.assertEqual(con.execute("SELECT COUNT(*) FROM hardware_events").fetchone()[0], 2)
        self.assertNotIn("source", [r[1] for r in con.execute("PRAGMA table_info(hardware_events)")])
        con.execute("INSERT INTO hardware_events(event_id,event_type) VALUES ('B001-0001','BOOT')")
        con.close()

    def test_22_unicode_csrf_header_is_rejected_cleanly(self):
        self.assertEqual(self.c.post("/api/auth/logout", headers={"X-CSRF-Token": "t\u00e9st"}).status_code, 403)


if __name__ == "__main__":
    unittest.main(verbosity=2)
