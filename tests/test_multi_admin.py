"""Multi-administrator (2-of-3 / 3-of-3) approval tests.  Scenarios 1-9 follow the project brief.

SIMULATED backend tests (fake Arduino / fake face engine) - see tests/harness.py.
Run:  python -m unittest tests.test_multi_admin -v
"""
import os
import sqlite3
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import PASSWORDS, VotingCase  # noqa: E402


class MultiAdminTests(VotingCase):
    def cand_names(self):
        return [c["name"] for c in self.admin("get", "/api/candidates?all=1").json["candidates"]]

    def ask_candidate(self, name="Alice Test", ward=1):
        r = self.admin("post", "/api/candidates", {"name": name, "ward_id": ward})
        return self.pending(r)

    def refused(self, sql, args=(), before=()):
        """Run raw SQL as someone with file access would: the database itself must refuse it."""
        con = self.db()
        try:
            for stmt, a in before:
                con.execute(stmt, a)
            con.commit()
            with self.assertRaises(sqlite3.IntegrityError):
                con.execute(sql, args)
        finally:
            con.rollback(); con.close()

    def db(self):
        con = sqlite3.connect(str(self.app.config["DB_PATH"]))
        con.row_factory = sqlite3.Row
        return con

    # ---- the nine scenarios of the brief -----------------------------------------------------
    def test_1_admin1_logs_in(self):
        r = self.adm(1, "post", "/api/auth/login", {"username": "admin1", "password": PASSWORDS[1]})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json["admin"]["display_name"], "Admin 1")
        self.csrf[id(self.cl[1])] = r.json["csrf_token"]
        self.assertEqual(self.adm(1, "post", "/api/auth/login", {"username": "admin1", "password": "wrong"}).status_code, 401)

    def test_2_3_request_stays_pending_until_second_approval(self):
        self.login()
        v = self.ask_candidate()
        self.assertEqual((v["status"], v["approvals"], v["required"]), ("pending", 1, 2))
        self.assertNotIn("Alice Test", self.cand_names())            # NOT executed with one approval
        self.assertEqual(self.view(v["id"])["status"], "pending")

    def test_4_second_admin_approval_executes(self):
        self.login()
        v = self.ask_candidate()
        r = self.approve(2, v["id"])
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual(r.json["request"]["status"], "executed")
        self.assertEqual([a["name"] for a in r.json["request"]["approved_by"]], ["Admin 1", "Admin 2"])
        self.assertIn("Alice Test", self.cand_names())

    def test_5_same_admin_cannot_approve_twice(self):
        self.login()
        v = self.ask_candidate()
        r = self.approve(1, v["id"])                                  # requester already counts as approval #1
        self.assertEqual((r.status_code, r.json["error"]), (409, "ALREADY_APPROVED"))
        self.assertNotIn("Alice Test", self.cand_names())
        # 3-of-3 request: Admin 2 approves, then tries again
        rv = self.pending(self.admin("post", "/api/election/state", {"action": "reset", "confirm": "RESET"}))
        self.assertEqual(self.approve(2, rv["id"]).status_code, 200)
        r = self.approve(2, rv["id"])
        self.assertEqual((r.status_code, r.json["error"]), (409, "ALREADY_APPROVED"))
        self.assertEqual(self.view(rv["id"])["approvals"], 2)
        # the database itself refuses a duplicate vote
        self.refused("INSERT INTO approval_votes(request_id, admin_id, decision) VALUES (?,2,'approve')", (rv["id"],))

    def test_6_unauthorised_user_cannot_approve(self):
        self.login()
        v = self.ask_candidate()
        self.assertEqual(self.req(self.anon, "post", f"/api/approvals/{v['id']}/approve").status_code, 401)     # no session
        self.assertEqual(self.req(self.kiosk, "post", f"/api/approvals/{v['id']}/reject", {"reason": "nope nope"}).status_code, 401)
        self.assertEqual(self.anon.post(f"/api/approvals/{v['id']}/approve").status_code, 403)                 # no CSRF token
        self.assertEqual(self.req(self.anon, "get", "/api/approvals").status_code, 401)
        # forged cookie
        forged = self.app.test_client()
        forged.set_cookie("session", "eyJhZG1pbl9pZCI6MiwiY3NyZiI6IngifQ.aaaa.bbbb")
        tok = forged.get("/api/auth/me").json["csrf_token"]
        self.assertEqual(forged.post(f"/api/approvals/{v['id']}/approve", headers={"X-CSRF-Token": tok}).status_code, 401)
        # deactivated administrator loses access immediately
        con = self.db(); con.execute("UPDATE admins SET is_active=0 WHERE id=2"); con.commit(); con.close()
        self.assertEqual(self.approve(2, v["id"]).status_code, 401)
        self.assertNotIn("Alice Test", self.cand_names())

    def test_6b_logged_out_or_replaced_session_cannot_be_replayed(self):
        self.login()
        stolen = self.cl[2].get_cookie("session").value
        thief = self.app.test_client(); thief.set_cookie("session", stolen)
        self.assertEqual(thief.get("/api/voters").status_code, 200)                  # valid while logged in
        self.adm(2, "post", "/api/auth/logout")
        self.assertEqual(thief.get("/api/voters").status_code, 401)                  # revoked on the SERVER
        # signing in again elsewhere ends the earlier session (no shared sessions)
        second = self.app.test_client()
        t = second.get("/api/auth/me").json["csrf_token"]
        second.post("/api/auth/login", json={"username": "admin1", "password": PASSWORDS[1]}, headers={"X-CSRF-Token": t})
        self.assertEqual(self.adm(1, "get", "/api/voters").status_code, 401)         # Admin 1's first browser was signed out
        self.assertEqual(second.get("/api/voters").status_code, 200)

    def test_6c_idle_session_expires(self):
        self.login()
        con = self.db(); con.execute("UPDATE admin_sessions SET last_seen=last_seen-100000 WHERE admin_id=3"); con.commit(); con.close()
        self.assertEqual(self.adm(3, "get", "/api/voters").status_code, 401)
        self.assertEqual(self.adm(1, "get", "/api/voters").status_code, 200)

    def test_7_rejected_request_does_not_execute(self):
        self.login()
        v = self.ask_candidate()
        self.assertEqual(self.adm(2, "post", f"/api/approvals/{v['id']}/reject", {"reason": ""}).status_code, 422)   # reason mandatory
        r = self.adm(2, "post", f"/api/approvals/{v['id']}/reject", {"reason": "Candidate not on the nomination list"})
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual(r.json["request"]["status"], "rejected")
        self.assertEqual(self.approve(3, v["id"]).json["error"], "NOT_PENDING")      # cannot be revived by a later approval
        self.assertNotIn("Alice Test", self.cand_names())
        row = self.db().execute("SELECT * FROM audit_logs WHERE action='APPROVAL_REJECTED'").fetchone()
        self.assertEqual((row["reason"], row["admin_id"], row["request_id"]), ("Candidate not on the nomination list", 2, v["id"]))
        # requester cannot "reject" their own request but can withdraw it
        v2 = self.ask_candidate("Bob Test")
        self.assertEqual(self.admin("post", f"/api/approvals/{v2['id']}/reject", {"reason": "changed my mind"}).json["error"], "OWN_REQUEST")
        self.assertEqual(self.adm(2, "post", f"/api/approvals/{v2['id']}/cancel").status_code, 403)
        self.assertEqual(self.admin("post", f"/api/approvals/{v2['id']}/cancel").json["request"]["status"], "cancelled")
        self.assertEqual(self.approve(2, v2["id"]).json["error"], "NOT_PENDING")

    def test_8_three_of_three_cannot_run_with_two(self):
        self.login()
        self.add_candidates(1, ["A One", "B Two"])
        voter = self.add_voter()
        self.set_election("open")
        self.full_vote(voter)                                                        # one ballot exists
        rv = self.pending(self.admin("post", "/api/election/state", {"action": "reset", "confirm": "RESET"}))
        self.assertEqual(rv["required"], 3)
        r = self.approve(2, rv["id"])
        self.assertEqual((r.json["request"]["status"], r.json["request"]["approvals"]), ("pending", 2))
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM ballots").fetchone()[0], 1)    # still there
        self.assertEqual(self.approve(1, rv["id"]).status_code, 409)
        # even a direct attempt on the database is refused: only 2 distinct approvals
        self.refused("UPDATE approval_requests SET status='executing' WHERE id=?", (rv["id"],))
        r = self.approve(3, rv["id"])
        self.assertEqual(r.json["request"]["status"], "executed")
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM ballots").fetchone()[0], 0)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM voter_participation").fetchone()[0], 0)

    def test_9_expired_request_cannot_execute(self):
        self.login()
        v = self.ask_candidate()
        con = self.db(); con.execute("UPDATE approval_requests SET expires_at=? WHERE id=?", (int(time.time()) - 5, v["id"])); con.commit()
        r = self.approve(2, v["id"])
        self.assertEqual((r.status_code, r.json["error"]), (410, "REQUEST_EXPIRED"))
        self.assertEqual(self.view(v["id"])["status"], "expired")
        self.assertNotIn("Alice Test", self.cand_names())
        self.assertEqual(self.approve(3, v["id"]).status_code, 410)
        con.close()
        # database-level: a pending-but-overdue request cannot be moved to executing
        v2 = self.ask_candidate("Carl Test")
        self.refused("UPDATE approval_requests SET status='executing' WHERE id=?", (v2["id"],),
                     before=[("UPDATE approval_requests SET expires_at=? WHERE id=?", (int(time.time()) - 5, v2["id"])),
                             ("INSERT INTO approval_votes(request_id, admin_id, decision) VALUES (?,2,'approve')", (v2["id"],))])

    # ---- races, failures, audit ----------------------------------------------------------------
    def test_10_simultaneous_approvals_execute_exactly_once(self):
        self.login()
        v = self.ask_candidate()
        out = []
        ts = [threading.Thread(target=lambda n=n: out.append(self.approve(n, v["id"]).status_code)) for n in (2, 3)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(sorted(out), [200, 409], out)
        self.assertEqual(self.cand_names().count("Alice Test"), 1)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM audit_logs WHERE action='CANDIDATE_ADDED'").fetchone()[0], 1)

    def test_11_execution_failure_is_recorded_not_half_done(self):
        self.login()
        self.add_candidates(1, ["A One", "B Two"]); voter = self.add_voter()
        v = self.ask_candidate("Late Name")
        self.set_election("open")                                                   # situation changed while waiting
        r = self.approve(2, v["id"])
        self.assertEqual(r.json["request"]["status"], "failed")
        self.assertIn("before the election opens", r.json["request"]["error"])
        self.assertNotIn("Late Name", self.cand_names())

    def test_12_duplicate_pending_request_refused(self):
        self.login()
        self.ask_candidate()
        r = self.admin("post", "/api/candidates", {"name": "Alice Test", "ward_id": 1})
        self.assertEqual((r.status_code, r.json["error"]), (409, "DUPLICATE_REQUEST"))

    def test_13_every_gated_endpoint_only_creates_requests(self):
        self.login()
        self.add_candidates(1, ["A One", "B Two"])
        voter = self.add_voter("Existing Voter", 1)
        cid = self.admin("get", "/api/candidates?all=1").json["candidates"][0]["id"]
        calls = [("post", "/api/voters", {"full_name": "New Person", "ward_id": 1}),
                 ("put", f"/api/voters/{voter['vid']}", {"full_name": "Changed Name"}),
                 ("delete", f"/api/voters/{voter['vid']}", None),
                 ("post", "/api/candidates", {"name": "Zed Person", "ward_id": 2}),
                 ("put", f"/api/candidates/{cid}", {"name": "Renamed Cand"}),
                 ("delete", f"/api/candidates/{cid}", None),
                 ("post", "/api/election/state", {"action": "open"}),
                 ("post", "/api/election/state", {"action": "settings", "name": "Other Name"}),
                 ("post", "/api/system/serial", {"port": "COM9"}),
                 ("post", "/api/fingerprint/erase-all", {"confirm": "ERASE"}),
                 ("delete", f"/api/fingerprint/{voter['vid']}", None)]
        for m, u, b in calls:
            r = self.admin(m, u, b)
            self.assertEqual(r.status_code, 202, (m, u, r.json))
        # removing the face is the same operation (both biometrics are reset together): no second identical request
        self.assertEqual(self.admin("delete", f"/api/face/{voter['vid']}").json["error"], "DUPLICATE_REQUEST")
        con = self.db()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM voters").fetchone()[0], 1)
        self.assertEqual(con.execute("SELECT full_name FROM voters").fetchone()[0], "Existing Voter")
        self.assertEqual(con.execute("SELECT COUNT(*) FROM candidates").fetchone()[0], 2)
        self.assertEqual(con.execute("SELECT status FROM election").fetchone()[0], "setup")
        self.assertEqual(self.fake.templates.keys(), {voter["tid"]})
        self.assertEqual(con.execute("SELECT COUNT(*) FROM approval_requests WHERE status='pending'").fetchone()[0], len(calls))

    def test_14_non_sensitive_actions_need_no_approval(self):
        self.login()
        for url in ("/api/dashboard/stats", "/api/voters", "/api/candidates", "/api/wards", "/api/system/status", "/api/approvals/summary"):
            self.assertEqual(self.admin("get", url).status_code, 200, url)
        self.assertEqual(self.admin("post", "/api/system/backup").status_code, 200)

    def test_15_dashboard_summary(self):
        self.login()
        a = self.ask_candidate("Alice Test")
        self.approve(2, a["id"])
        b = self.ask_candidate("Bob Test")
        self.adm(3, "post", f"/api/approvals/{b['id']}/reject", {"reason": "duplicate nomination"})
        self.ask_candidate("Carl Test")
        s = self.admin("get", "/api/approvals/summary").json
        self.assertEqual(s["total_admins"], 3)
        self.assertEqual({x["username"] for x in s["admins"] if x["online"]}, {"admin1", "admin2", "admin3"})
        self.assertEqual((s["counts"]["approved"], s["counts"]["rejected"], s["counts"]["pending"]), (1, 1, 1))
        lst = self.adm(2, "get", "/api/approvals?status=pending").json["requests"]
        self.assertTrue(lst[0]["can_approve"] and lst[0]["can_reject"] and not lst[0]["can_withdraw"])
        self.assertTrue(self.admin("get", "/api/approvals?status=pending").json["requests"][0]["can_withdraw"])
        d = self.admin("get", f"/api/approvals/{a['id']}").json["request"]
        self.assertEqual([x["name"] for x in d["votes"]], ["Admin 1", "Admin 2"])
        self.assertIn("APPROVAL_EXECUTED", [x["action"] for x in d["audit"]])

    def test_16_audit_log_append_only_and_tamper_evident(self):
        self.login()
        v = self.ask_candidate(); self.approve(2, v["id"])
        con = self.db()
        for sql in ("UPDATE audit_logs SET actor='x'", "DELETE FROM audit_logs"):
            self.refused(sql)
        for m in ("put", "delete", "post"):                                         # no edit endpoints exist
            self.assertIn(self.admin(m, "/api/audit").status_code, (403, 404, 405))
        vr = self.admin("get", "/api/audit/verify").json
        self.assertTrue(vr["ok"] and vr["checked"] > 5)
        rows = self.admin("get", f"/api/audit?request_id={v['id']}").json["entries"]
        self.assertEqual([r["action"] for r in rows][::-1][:2], ["APPROVAL_REQUESTED", "APPROVAL_GRANTED"])
        self.assertEqual(rows[0]["approver_names"], ["Admin 1", "Admin 2"])
        # someone with raw file access drops the trigger and edits a row -> the hash chain exposes it
        con.execute("DROP TRIGGER trg_audit_no_update")
        con.execute("UPDATE audit_logs SET detail='forged' WHERE id=(SELECT MIN(id) FROM audit_logs WHERE entry_hash IS NOT NULL)")
        con.commit()
        vr = self.admin("get", "/api/audit/verify").json
        self.assertFalse(vr["ok"])

    def test_17_request_content_cannot_be_edited_in_the_database(self):
        self.login()
        v = self.ask_candidate()
        self.refused("UPDATE approval_requests SET payload_json='{}' WHERE id=?", (v["id"],))
        self.refused("UPDATE approval_requests SET required_approvals=2 WHERE id=?", (v["id"],))
        self.refused("DELETE FROM approval_votes")

    def test_18_biometric_reset_is_gated_and_blocks_silent_replacement(self):
        self.login()
        self.add_candidates(1, ["A One", "B Two"])
        voter = self.add_voter()
        self.assertEqual(self.admin("post", "/api/face/enroll", {"voter_id": voter["vid"], "images": ["face:B"] * 2}).status_code, 409)
        rv = self.pending(self.admin("delete", f"/api/fingerprint/{voter['vid']}"))
        self.assertIn(voter["tid"], self.fake.templates)                            # nothing deleted yet
        self.approve(3, rv["id"])
        self.assertNotIn(voter["tid"], self.fake.templates)
        self.assertEqual(self.admin("post", "/api/face/enroll", {"voter_id": voter["vid"], "images": ["face:B"] * 2}).status_code, 200)


if __name__ == "__main__":
    unittest.main(verbosity=2)
