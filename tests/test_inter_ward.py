"""Inter-ward voting tests.  Scenarios 1-10 follow the project brief; the rest cover privacy and failure modes.

SIMULATED backend tests (fake Arduino / fake face engine). Run:  python -m unittest tests.test_inter_ward -v
"""
import os
import sqlite3
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import VotingCase  # noqa: E402


class InterWardTests(VotingCase):
    def setUp(self):
        super().setUp()
        self.login()
        self.cands = {w: self.add_candidates(w, [f"Cand W{w} A", f"Cand W{w} B"]) for w in (1, 2, 3, 4)}
        self.voters = {
            "w1": self.add_voter("Voter Ward One", 1),
            "w2": self.add_voter("Voter Ward Two", 2, face="face:B"),
            "w1b": self.add_voter("Voter Ward One B", 1),
        }
        self.assertEqual(self.set_election("open").status_code, 200)

    def db(self):
        con = sqlite3.connect(str(self.app.config["DB_PATH"]))
        con.row_factory = sqlite3.Row
        return con

    def refused(self, sql, args=()):
        con = self.db()
        try:
            with self.assertRaises(sqlite3.IntegrityError):
                con.execute(sql, args)
        finally:
            con.rollback(); con.close()

    def ballot_ids(self, flow):
        return [c["id"] for c in self.ballot(flow).json["candidates"]]

    # ---- the ten scenarios of the brief -------------------------------------------------------
    def test_1_ward1_voter_at_ward1_is_normal_voting(self):
        flow, job = self.verify(self.voters["w1"], station=1)
        self.assertEqual(job["outcome"], "match")
        a = self.authorize(flow).json
        self.assertFalse(a["inter_ward"])
        self.assertEqual((a["registered_ward"]["name"], a["station"]["ward_name"]), ("Ward 1", "Ward 1"))
        self.assertEqual(self.ballot_ids(flow), self.cands[1])
        self.assertEqual(self.cast(flow, self.cands[1][0]).status_code, 200)

    def test_2_ward1_voter_at_ward3_sees_ward1_candidates_and_vote_counts_for_ward1(self):
        flow, job = self.verify(self.voters["w1"], station=3)
        a = self.authorize(flow).json
        self.assertTrue(a["inter_ward"])
        self.assertEqual((a["registered_ward"]["name"], a["station"]["code"], a["station"]["ward_name"]), ("Ward 1", "PS-W3", "Ward 3"))
        b = self.ballot(flow).json
        self.assertTrue(b["inter_ward"])
        self.assertEqual([c["id"] for c in b["candidates"]], self.cands[1])           # Ward 1 list ...
        self.assertTrue(set(self.cands[3]).isdisjoint(c["id"] for c in b["candidates"]))  # ... never Ward 3's
        r = self.cast(flow, self.cands[1][1]).json
        self.assertEqual((r["counted_for_ward"], r["cast_at_station"], r["inter_ward"]), ("Ward 1", "PS-W3", True))
        con = self.db()
        part = con.execute("SELECT s.station_code FROM voter_participation p JOIN polling_stations s ON s.id=p.polling_station_id").fetchall()
        self.assertEqual([p[0] for p in part], ["PS-W3"])                              # station recorded
        self.set_election("close")
        res = self.kiosk.get("/api/results").json
        by = {w["name"]: w["total_ballots"] for w in res["wards"]}
        self.assertEqual((by["Ward 1"], by["Ward 3"]), (1, 0))                         # counted for Ward 1, not Ward 3
        self.assertEqual(self.admin("get", "/api/dashboard/stats").json["inter_ward_votes"], 1)

    def test_3_ward2_voter_at_ward4_sees_ward2_candidates(self):
        flow, job = self.verify(self.voters["w2"], station=4)
        self.assertEqual(job["outcome"], "match")
        self.assertTrue(self.authorize(flow).json["inter_ward"])
        self.assertEqual(self.ballot_ids(flow), self.cands[2])
        self.assertEqual(self.cast(flow, self.cands[2][0]).status_code, 200)

    def test_4_voter_who_already_voted_is_rejected_everywhere(self):
        self.assertEqual(self.full_vote(self.voters["w1"], station=3)[0].status_code, 200)
        for st in (1, 2, 3, 4):
            r = self.begin(self.voters["w1"]["code"], st)
            self.assertEqual((r.status_code, r.json["error"]), (403, "ALREADY_VOTED"))
        con = self.db()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM ballots").fetchone()[0], 1)

    def test_5_invalid_voter_id_is_rejected(self):
        r = self.begin("NOPE999", 1)
        self.assertEqual((r.status_code, r.json["error"]), (404, "VOTER_NOT_FOUND"))
        self.assertEqual(self.begin("x'; DROP TABLE voters;--", 1).status_code, 422)
        self.assertEqual(self.begin("", 1).status_code, 422)

    def test_6_face_failure_blocks_voting(self):
        flow, r = self.verify(self.voters["w1"], station=3, face="face:B")
        self.assertEqual(r.json["error"], "FACE_MISMATCH")
        self.assertEqual(self.kiosk_req("post", "/api/fingerprint/verify", {"flow": flow}).json["error"], "FACE_FIRST")
        self.assertEqual(self.authorize(flow).status_code, 403)
        self.assertEqual(self.ballot(flow).status_code, 401)
        self.assertEqual(self.cast(flow, self.cands[1][0]).status_code, 401)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM ballots").fetchone()[0], 0)

    def test_7_fingerprint_failure_blocks_voting(self):
        for finger in ("none", "other"):
            flow, job = self.verify(self.voters["w1"], station=3, finger=finger)
            self.assertNotEqual(job["outcome"], "match")
            self.assertEqual(self.authorize(flow).status_code, 403)
            self.assertEqual(self.ballot(flow).status_code, 401)
            self.assertEqual(self.cast(flow, self.cands[1][0]).status_code, 401)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM ballots").fetchone()[0], 0)

    def test_8_other_wards_candidates_are_not_reachable_without_verification(self):
        self.assertEqual(self.anon.get("/api/election/ballot").status_code, 401)
        self.assertEqual(self.anon.get("/api/election/ballot?flow=" + "x" * 30).status_code, 401)
        self.assertEqual(self.anon.get("/api/candidates").status_code, 401)             # no public candidate list
        flow = self.begin(self.voters["w1"]["code"], 3).json["flow"]                    # ID entered, NOT verified yet
        self.assertEqual(self.ballot(flow).status_code, 401)
        self.assertEqual(self.kiosk.get(f"/api/election/ballot?flow={flow}&ward_id=3").status_code, 401)
        # verified voter: a ward_id parameter / body field changes nothing; a foreign candidate id is refused
        flow, _ = self.verify(self.voters["w1b"], station=3)
        self.authorize(flow)
        b = self.kiosk.get(f"/api/election/ballot?flow={flow}&ward_id=3&ward=Ward%203").json
        self.assertEqual([c["id"] for c in b["candidates"]], self.cands[1])
        r = self.req(self.kiosk, "post", "/api/election/cast-vote", {"flow": flow, "candidate_id": self.cands[3][0], "ward_id": 3})
        self.assertEqual((r.status_code, r.json["error"]), (422, "INVALID_CANDIDATE"))
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM ballots").fetchone()[0], 0)
        self.assertEqual(self.cast(flow, self.cands[1][0]).status_code, 200)             # the right ward still works

    def test_9_two_stations_cannot_both_get_the_vote(self):
        v = self.voters["w1"]
        # (a) second station starts while the first is only "verifying": the first session is cancelled
        f1 = self.begin(v["code"], 1).json["flow"]
        f2 = self.begin(v["code"], 3).json["flow"]
        self.assertEqual(self.kiosk_req("post", "/api/face/verify", {"flow": f1, "image": "face:A"}).status_code, 401)
        # (b) while the voter is choosing a candidate at one station, another station cannot start for them
        flow, _ = self.verify(v, station=3)
        self.authorize(flow)
        r = self.begin(v["code"], 1)
        self.assertEqual((r.status_code, r.json["error"]), (409, "VOTER_IN_PROGRESS"))
        # (c) worst case: two fully authorised sessions exist (forced through the database) and six
        #     requests from two stations race. Exactly one ballot may be accepted.
        con = self.db()
        con.execute("UPDATE vote_sessions SET status='cancelled' WHERE voter_id=(SELECT id FROM voters WHERE voter_code=?)", (v["code"],))
        vid = con.execute("SELECT id FROM voters WHERE voter_code=?", (v["code"],)).fetchone()[0]
        import time
        t = int(time.time())
        for tok, st in (("tok-station-1-aaaaaaaaaaaa", 1), ("tok-station-3-bbbbbbbbbbbb", 3)):
            con.execute("INSERT INTO vote_sessions(token,voter_id,face_ok,fp_ok,status,created_at,expires_at,polling_station_id) "
                        "VALUES (?,?,1,1,'authorized',?,?,?)", (tok, vid, t, t + 120, st))
        con.commit(); con.close()
        out = []

        def go(tok):
            cl = self.app.test_client()
            c = cl.get("/api/auth/me").json["csrf_token"]
            out.append(cl.post("/api/election/cast-vote", json={"flow": tok, "candidate_id": self.cands[1][0]}, headers={"X-CSRF-Token": c}).status_code)
        ts = [threading.Thread(target=go, args=(tok,)) for tok in ("tok-station-1-aaaaaaaaaaaa", "tok-station-3-bbbbbbbbbbbb") * 3]
        [x.start() for x in ts]; [x.join() for x in ts]
        self.assertEqual(out.count(200), 1, out)
        con = self.db()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM ballots").fetchone()[0], 1)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM voter_participation").fetchone()[0], 1)
        # and the database constraint alone also stops a second participation row
        self.refused("INSERT INTO voter_participation(voter_id, polling_station_id) VALUES (?,2)", (vid,))

    def test_10_registered_ward_cannot_be_changed_from_the_polling_station(self):
        v = self.voters["w1"]
        self.assertEqual(self.req(self.kiosk, "put", f"/api/voters/{v['vid']}", {"ward_id": 3}).status_code, 401)
        r = self.req(self.kiosk, "post", "/api/election/begin", {"voter_code": v["code"], "station_id": 3, "ward_id": 3, "ward": "Ward 3"})
        flow = r.json["flow"]
        self.kiosk_req("post", "/api/face/verify", {"flow": flow, "image": "face:A", "ward_id": 3})
        self.assertEqual(self.db().execute("SELECT ward_id FROM voters WHERE id=?", (v["vid"],)).fetchone()[0], 1)
        # even administrators cannot move a voter once voting is open (backend rule) ...
        r = self.admin("put", f"/api/voters/{v['vid']}", {"ward_id": 3})
        self.assertEqual((r.status_code, r.json["error"]), (409, "WARD_LOCKED"))
        # ... and the database refuses it too
        self.refused("UPDATE voters SET ward_id=3 WHERE id=?", (v["vid"],))

    # ---- more checks -----------------------------------------------------------------------------
    def test_11_polling_station_must_be_authorised(self):
        code = self.voters["w1"]["code"]
        self.assertEqual(self.req(self.kiosk, "post", "/api/election/begin", {"voter_code": code}).json["error"], "STATION_REQUIRED")
        self.assertEqual(self.begin(code, 99).json["error"], "STATION_UNAUTHORIZED")
        con = self.db(); con.execute("UPDATE polling_stations SET is_active=0 WHERE id=3"); con.commit(); con.close()
        self.assertEqual(self.begin(code, 3).status_code, 403)
        self.assertNotIn(3, [s["id"] for s in self.kiosk.get("/api/stations").json["stations"]])
        self.assertEqual(self.begin(code, 1).status_code, 200)

    def test_12_station_deactivated_mid_session_blocks_the_vote(self):
        flow, _ = self.verify(self.voters["w1"], station=3)
        self.authorize(flow)
        con = self.db(); con.execute("UPDATE polling_stations SET is_active=0 WHERE id=3"); con.commit(); con.close()
        self.assertEqual(self.cast(flow, self.cands[1][0]).json["error"], "STATION_UNAUTHORIZED")
        self.assertEqual(self.db().execute("SELECT has_voted FROM voters WHERE id=?", (self.voters["w1"]["vid"],)).fetchone()[0], 0)

    def test_13_central_database_down_never_allows_voting(self):
        flow, _ = self.verify(self.voters["w1"], station=3)
        self.authorize(flow)
        good = self.app.config["DB_PATH"]
        self.app.config["DB_PATH"] = Path(self.tmp.name) / "no_such_dir" / "evm.db"      # the central DB "disappears"
        try:
            for r in (self.begin(self.voters["w2"]["code"], 1), self.cast(flow, self.cands[1][0]), self.ballot(flow)):
                self.assertEqual((r.status_code, r.json["error"]), (503, "CENTRAL_DB_UNAVAILABLE"))
        finally:
            self.app.config["DB_PATH"] = good
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM ballots").fetchone()[0], 0)
        self.assertEqual(self.cast(flow, self.cands[1][0]).status_code, 200)             # recovers, still exactly one vote

    def test_14_ballot_secrecy_by_design(self):
        self.full_vote(self.voters["w1"], station=3, pick=1)
        self.full_vote(self.voters["w2"], station=2, pick=0)
        con = self.db()
        cols = {t[0]: [c[1] for c in con.execute(f"PRAGMA table_info({t[0]})")]
                for t in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertEqual(cols["ballots"], ["ballot_id", "candidate_id"])
        self.assertEqual(cols["voter_participation"], ["voter_id", "polling_station_id", "voted_at"])
        for table, c in cols.items():
            if table in ("vote_sessions",):
                continue
            self.assertFalse({"voter_id", "candidate_id"} <= set(c), f"{table} links a voter to a candidate")
        # the audit log says who voted and where, never for whom
        rows = con.execute("SELECT action, detail FROM audit_logs WHERE action LIKE 'VOTE%' OR action LIKE 'VERIF%' OR action LIKE 'VOTER_AUTH%'").fetchall()
        self.assertTrue(any(r["action"] == "VOTE_CAST" for r in rows))
        self.assertNotIn("Cand W", " ".join(f"{r['action']} {r['detail']}" for r in rows))
        # no admin endpoint returns a voter-to-candidate relation
        blob = " ".join(self.admin("get", u).get_data(as_text=True) for u in
                        ("/api/voters", "/api/dashboard/stats", "/api/system/events", "/api/audit?limit=500", "/api/wards"))
        self.assertNotIn("candidate_id", blob)
        self.assertFalse(self.admin("get", "/api/results").json["allowed"])    # results stay hidden while voting is open

    def test_15_before_biometrics_only_a_masked_name_is_returned(self):
        r = self.begin(self.voters["w1"]["code"], 3).json
        self.assertEqual(r["voter"]["display_name"], "V**** W*** O**")
        self.assertNotIn("Voter Ward One", str(r))
        self.assertNotIn("ward", str(r["voter"]).lower())
        flow = r["flow"]
        s = self.kiosk.get(f"/api/election/session?flow={flow}").json
        self.assertNotIn("Voter Ward One", str(s))

    def test_16_voter_without_ward_cannot_vote(self):
        # a voter row carried over from an old database whose ward text could not be mapped
        con = self.db()
        con.execute("INSERT INTO voters(voter_code, full_name, ward) VALUES ('OLD0001','Old Voter','Atlantis')"); con.commit(); con.close()
        self.assertEqual(self.begin("OLD0001", 1).json["error"], "NO_WARD")
        # the database also refuses to record a vote for a voter without a ward
        self.refused("INSERT INTO voter_participation(voter_id, polling_station_id) VALUES ((SELECT id FROM voters WHERE voter_code='OLD0001'),1)")

    def test_17_election_needs_two_candidates_in_every_ward_with_voters(self):
        self.set_election("close"); self.set_election("reset")
        con = self.db()
        con.execute("UPDATE candidates SET is_active=0 WHERE ward_id=2 AND id=(SELECT MIN(id) FROM candidates WHERE ward_id=2)"); con.commit(); con.close()
        r = self.admin("post", "/api/election/state", {"action": "open"})
        self.assertEqual((r.status_code, r.json["error"]), (409, "NOT_READY"))
        self.assertIn("Ward 2", r.json["message"])

    def test_18_same_candidate_name_allowed_in_different_wards(self):
        self.set_election("close"); self.set_election("reset")
        for w in (1, 2):
            self.assertEqual(self.gated("post", "/api/candidates", {"name": "NOTA", "ward_id": w}).status_code, 200)
        self.assertEqual(self.admin("post", "/api/candidates", {"name": "NOTA", "ward_id": 1}).json["error"], "DUPLICATE")

    def test_19_integrity_and_results_per_ward(self):
        self.full_vote(self.voters["w1"], station=3, pick=0)
        self.full_vote(self.voters["w2"], station=2, pick=1)
        self.full_vote(self.voters["w1b"], station=1, pick=0)
        st = self.admin("get", "/api/system/status").json["integrity"]
        self.assertEqual((st["ballots"], st["voters_marked_voted"], st["participation_records"], st["consistent"]), (3, 3, 3, True))
        self.set_election("close")
        res = self.kiosk.get("/api/results").json
        w = {x["name"]: x for x in res["wards"]}
        self.assertEqual((w["Ward 1"]["total_ballots"], w["Ward 2"]["total_ballots"], w["Ward 3"]["total_ballots"]), (2, 1, 0))
        self.assertEqual(w["Ward 1"]["winners"], ["Cand W1 A"])
        stations = {s["station_code"]: s for s in self.admin("get", "/api/wards").json["stations"]}
        self.assertEqual((stations["PS-W3"]["votes_cast"], stations["PS-W3"]["inter_ward_votes"], stations["PS-W1"]["inter_ward_votes"]), (1, 1, 0))


if __name__ == "__main__":
    unittest.main(verbosity=2)
