"""Shared test tools: a fake Arduino/fingerprint sensor, a fake face engine, three administrator
clients and helpers that walk a request through the 2-of-3 approval workflow.

These are SIMULATED tests (no real Arduino, camera or OpenCV models). They check the Flask backend,
database rules, approval logic and serial-bridge logic - not the physical R307S or the Arduino sketch.
"""
import json
import os
import queue
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))

import numpy as np  # noqa: E402

from app import create_app  # noqa: E402

class FakeArduino:
    """Pretends to be the serial port + Arduino."""
    def __init__(self, sensor=True):
        self.sensor, self.q, self.closed = sensor, queue.Queue(), False
        self.templates, self.next_match, self.seq = {}, None, 0
        self.q.put(b'{"type":"boot","fw":"1.0","boot":1}\n')

    def _send(self, d):
        self.q.put((json.dumps(d) + "\n").encode())

    def readline(self):
        try:
            return self.q.get(timeout=0.2)
        except queue.Empty:
            return b""

    def flush(self):
        pass

    def close(self):
        self.closed = True

    def write(self, data):
        cmd = data.decode().strip().split()
        threading.Thread(target=self._handle, args=(cmd,), daemon=True).start()

    def _log(self, etype, fid, status):
        self.seq += 1
        self._send({"type": "log", "event_id": f"B001-{self.seq:04d}", "event_type": etype,
                    "fingerprint_id": fid, "status": status, "elapsed_seconds": self.seq})

    def _handle(self, cmd):
        c = cmd[0]
        if c == "PING":
            self._send({"type": "pong"})
        elif c == "STATUS":
            self._send({"type": "status", "sensor": self.sensor, "templates": len(self.templates), "uptime_s": 5, "fw": "1.0"})
        elif c == "ENROLL":
            tid = int(cmd[1])
            self._send({"type": "progress", "step": "place_finger"})
            time.sleep(0.05)
            self._send({"type": "progress", "step": "remove_finger"})
            self.templates[tid] = True
            self._log("ENROLL_OK", tid, "OK")
            self._send({"type": "enroll_result", "template_id": tid, "ok": True, "error": "", "event_id": "x"})
        elif c == "VERIFY":
            self._send({"type": "progress", "step": "place_finger"})
            time.sleep(0.05)
            m = self.next_match
            if m == "sensor_error":
                self._send({"type": "fingerprint_result", "verified": False, "template_id": 0, "reason": "sensor_error", "event_id": "x"})
            elif m is None:
                self._send({"type": "fingerprint_result", "verified": False, "template_id": 0, "reason": "no_match", "event_id": "x"})
            else:
                self._send({"type": "fingerprint_result", "verified": True, "template_id": m, "confidence": 120, "reason": "match", "event_id": "x"})
        elif c == "DELETE":
            self.templates.pop(int(cmd[1]), None)
            self._log("DELETE", int(cmd[1]), "OK")
            self._send({"type": "delete_result", "template_id": int(cmd[1]), "ok": True})
        elif c == "EMPTY":
            self.templates.clear()
            self._log("EMPTY_SENSOR", None, "OK")
            self._send({"type": "empty_result", "ok": True})


class FakeFace:
    """Replaces OpenCV: the 'image' is a tiny string like 'face:A' or 'noface'."""
    threshold = 0.363

    def __init__(self):
        from face_verification import FaceService
        from cryptography.fernet import Fernet
        self._real = FaceService(__import__("pathlib").Path("."), Fernet.generate_key())

    def status(self):
        return {"ready": True, "message": "Ready", "models_present": True, "opencv": "fake", "threshold": 0.363, "method": "fake"}

    def decode_image(self, url):
        return url

    def embed(self, img):
        from face_verification import FaceError
        if img == "noface":
            raise FaceError("NO_FACE", "No face found.")
        seed = {"face:A": 1, "face:B": 2}[img]
        v = np.random.default_rng(seed).normal(size=128).astype(np.float32)
        return v / np.linalg.norm(v)

    similarity = staticmethod(lambda a, b: float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b))))
    average = lambda self, vs: self._real.average(vs)
    seal = lambda self, v: self._real.seal(v)
    unseal = lambda self, b: self._real.unseal(b)



PASSWORDS = {1: "Admin1@12345", 2: "Admin2@12345", 3: "Admin3@12345"}


class R(SimpleNamespace):
    """Tiny response stand-in used by gated(): has .status_code and .json."""


class EvmCase(unittest.TestCase):
    """Base class: one app, a kiosk client, and three administrator clients (self.cl[1..3])."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app({"DATA_DIR": self.tmp.name, "TESTING": True})
        self.app.face = FakeFace()
        self.fake = FakeArduino()
        self.app.bridge._open_serial = lambda port: self.fake
        self.app.bridge.configured_port = "COM_FAKE"
        self.app.bridge._try_connect()
        self.cl = {n: self.app.test_client() for n in (1, 2, 3)}
        self.c = self.cl[1]                       # legacy name: "the administrator" is Admin 1
        self.kiosk = self.app.test_client()
        self.anon = self.app.test_client()
        self.csrf = {}
        for cl in list(self.cl.values()) + [self.kiosk, self.anon]:
            self.csrf[id(cl)] = cl.get("/api/auth/me").json["csrf_token"]

    def tearDown(self):
        self.app.bridge.stop()
        self.tmp.cleanup()

    # ---------------------------------------------------------- plain requests
    def req(self, client, method, url, body=None, **kw):
        h = {"X-CSRF-Token": self.csrf[id(client)]}
        return getattr(client, method)(url, json=body, headers=h, **kw)

    def adm(self, n, method, url, body=None, **kw):
        return self.req(self.cl[n], method, url, body, **kw)

    def admin(self, method, url, body=None, **kw):          # Admin 1
        return self.adm(1, method, url, body, **kw)

    def kiosk_req(self, method, url, body=None):
        return self.req(self.kiosk, method, url, body)

    def login(self, which=(1, 2, 3)):
        for n in which:
            r = self.adm(n, "post", "/api/auth/login", {"username": f"admin{n}", "password": PASSWORDS[n]})
            self.assertEqual(r.status_code, 200, r.json)
            self.csrf[id(self.cl[n])] = r.json["csrf_token"]

    # ---------------------------------------------------------- approval helpers
    def pending(self, resp):
        """Assert that a gated endpoint answered 'pending approval' and return the request view."""
        self.assertEqual(resp.status_code, 202, resp.json)
        self.assertTrue(resp.json["pending_approval"])
        return resp.json["request"]

    def approve(self, n, rid):
        return self.adm(n, "post", f"/api/approvals/{rid}/approve")

    def view(self, rid):
        return self.admin("get", f"/api/approvals/{rid}").json["request"]

    def gated(self, method, url, body=None, approvers=None):
        """Admin 1 asks; the other administrators approve until it runs. Mimics the old direct call:
        returns a response-like object (200 + request, or the error status if the REQUEST was refused)."""
        r = self.admin(method, url, body)
        if r.status_code != 202:
            return r
        v = r.json["request"]
        for n in (approvers or [2, 3]):
            if v["status"] != "pending":
                break
            a = self.approve(n, v["id"])
            self.assertEqual(a.status_code, 200, a.json)
            v = a.json["request"]
        if v["status"] == "executed":
            return R(status_code=200, json={"ok": True, "request": v, "result": v.get("result")})
        return R(status_code=409, json={"ok": False, "error": "EXEC_" + v["status"].upper(), "message": v.get("error"), "request": v})

    def result(self, r):
        return self.view(r.json["request"]["id"])["result"]


class VotingCase(EvmCase):
    """Adds helpers for registering voters/candidates through the approval workflow and driving the kiosk."""

    def wait_job(self, client, job_id, flow=None):
        for _ in range(100):
            url = f"/api/fingerprint/job/{job_id}" + (f"?flow={flow}" if flow else "")
            j = client.get(url).json["job"]
            if j["finished"]:
                return j
            time.sleep(0.05)
        self.fail("job never finished")

    def add_candidates(self, ward_id, names):
        ids = []
        for n in names:
            r = self.gated("post", "/api/candidates", {"name": n, "symbol": "A", "ward_id": ward_id})
            self.assertEqual(r.status_code, 200, r.json)
            ids.append(r.json["request"]["result"]["candidate_id"])
        return ids

    def add_voter(self, name="Test Voter", ward_id=1, enrol=True, code=None, face="face:A"):
        body = {"full_name": name, "ward_id": ward_id}
        if code:
            body["voter_code"] = code
        r = self.gated("post", "/api/voters", body)
        self.assertEqual(r.status_code, 200, r.json)
        res = r.json["request"]["result"]
        v = {"vid": res["voter_id"], "code": res["voter_code"], "ward_id": ward_id, "tid": None, "face": face}
        if enrol:
            r = self.admin("post", "/api/face/enroll", {"voter_id": v["vid"], "images": [face] * 3})
            self.assertEqual(r.status_code, 200, r.json)
            r = self.admin("post", "/api/fingerprint/enroll", {"voter_id": v["vid"]})
            self.assertEqual(r.status_code, 200, r.json)
            j = self.wait_job(self.c, r.json["job_id"])
            self.assertEqual(j["outcome"], "enrolled", j)
            v["tid"] = r.json["template_id"]
        return v

    def set_election(self, action):
        r = self.gated("post", "/api/election/state", {"action": action, **({"confirm": "RESET"} if action == "reset" else {})})
        return r

    def begin(self, code, station=1, client=None):
        cl = client or self.kiosk
        return self.req(cl, "post", "/api/election/begin", {"voter_code": code, "station_id": station})

    def verify(self, voter, station=1, face=None, finger="own", client=None):
        """STEP 2-4. Returns (flow, last_response_or_job)."""
        cl = client or self.kiosk
        r = self.begin(voter["code"], station, cl)
        self.assertEqual(r.status_code, 200, r.json)
        flow = r.json["flow"]
        r = self.req(cl, "post", "/api/face/verify", {"flow": flow, "image": face or voter["face"]})
        if r.status_code != 200:
            return flow, r
        self.fake.next_match = voter["tid"] if finger == "own" else (None if finger == "none" else 99)
        r = self.req(cl, "post", "/api/fingerprint/verify", {"flow": flow})
        self.assertEqual(r.status_code, 200, r.json)
        return flow, self.wait_job(cl, r.json["job_id"], flow)

    def authorize(self, flow, client=None):
        return self.req(client or self.kiosk, "post", "/api/election/authorize-voter", {"flow": flow})

    def cast(self, flow, cid, client=None):
        return self.req(client or self.kiosk, "post", "/api/election/cast-vote", {"flow": flow, "candidate_id": cid})

    def ballot(self, flow, client=None):
        return (client or self.kiosk).get(f"/api/election/ballot?flow={flow}")

    def full_vote(self, voter, station=1, pick=0, client=None):
        flow, job = self.verify(voter, station, client=client)
        self.assertEqual(job["outcome"], "match", job)
        a = self.authorize(flow, client)
        self.assertEqual(a.status_code, 200, a.json)
        cands = self.ballot(flow, client).json["candidates"]
        r = self.cast(flow, cands[pick]["id"], client)
        return r, cands

    def prepare_open_election(self, wards=(1, 2, 3, 4)):
        """Candidates in each ward, then the election is opened through the approval workflow."""
        self.login()
        cand = {w: self.add_candidates(w, [f"Cand W{w} A", f"Cand W{w} B"]) for w in wards}
        return cand
