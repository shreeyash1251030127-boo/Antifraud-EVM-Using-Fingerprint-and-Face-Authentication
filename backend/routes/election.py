import secrets
import sqlite3
import uuid

from flask import Blueprint, current_app, g, request

from database import get_db, transaction
from routes.candidates import cand_dict
from security import ApiError, admin_required, as_int, audit, clean_text, ok
from services import approvals
from services.flow import election, load_session, mask_name, now, require_open, station_info, ward_info

bp = Blueprint("election", __name__, url_prefix="/api")


def election_dict(el):
    return {"name": el["name"], "status": el["status"], "live_results": bool(el["live_results"])}


def results_allowed(el):
    return el["status"] == "closed" or bool(el["live_results"])


@bp.get("/election/status")
def status():
    db = get_db()
    el = election(db)
    n = db.execute("SELECT COUNT(*) c FROM candidates WHERE is_active=1").fetchone()["c"]
    return ok(election=election_dict(el), candidates=n, results_visible=results_allowed(el))


ACTION_TO_OP = {"open": "election.open", "close": "election.close", "reset": "election.reset", "settings": "election.settings"}


@bp.post("/election/state")
@admin_required
def change_state():
    """Opening, closing, resetting and changing election settings are sensitive: this only creates an
    approval request (2 of 3 administrators; reset needs all 3). The change happens when quorum is reached."""
    data = request.get_json(silent=True) or {}
    op = ACTION_TO_OP.get(data.get("action"))
    if not op:
        raise ApiError("VALIDATION", "Unknown action.", 422)
    v = approvals.create_request(get_db(), g.admin, op, data)
    return ok(**approvals.pending_response(v)), 202


@bp.get("/stations")
def stations():
    """Public list used by the polling-station selection screen (no voter data)."""
    rows = get_db().execute(
        "SELECT s.id, s.station_code, s.name, s.ward_id, w.name AS ward_name, w.ward_number FROM polling_stations s "
        "JOIN wards w ON w.id=s.ward_id WHERE s.is_active=1 ORDER BY w.ward_number, s.id").fetchall()
    return ok(stations=[dict(r) for r in rows])


# ------------------------------------------------------------- voter flow
def _station_or_fail(db, raw):
    if raw in (None, ""):
        raise ApiError("STATION_REQUIRED", "Select your polling station first.", 422)
    st = station_info(db, as_int(raw, "Polling station"))
    if not st or not st["is_active"]:
        raise ApiError("STATION_UNAUTHORIZED", "This polling station is not authorised for voting.", 403)
    return st


@bp.post("/election/begin")
def begin():
    data = request.get_json(silent=True) or {}
    db = get_db()
    require_open(db)
    station = _station_or_fail(db, data.get("station_id"))
    code = clean_text(str(data.get("voter_code", "")).upper(), "Voter ID", 3, 16, r"[A-Z0-9-]+")
    v = db.execute("SELECT v.*, (f.voter_id IS NOT NULL) AS face FROM voters v "
                   "LEFT JOIN face_references f ON f.voter_id=v.id WHERE v.voter_code=?", (code,)).fetchone()
    if not v:
        raise ApiError("VOTER_NOT_FOUND", "Voter ID not found. Check the number and try again.", 404)
    if not v["is_active"]:
        raise ApiError("VOTER_INACTIVE", "This voter record is not active.", 403)
    if not v["is_eligible"]:
        raise ApiError("NOT_ELIGIBLE", "This voter is not eligible to vote.", 403)
    if v["has_voted"]:
        raise ApiError("ALREADY_VOTED", "A vote has already been recorded for this voter.", 403)
    if v["ward_id"] is None:
        raise ApiError("NO_WARD", "This voter has no registered ward. Please see the election officer.", 409)
    if not v["face"] or v["fingerprint_template_id"] is None:
        raise ApiError("NOT_ENROLLED", "Biometric enrolment is incomplete. Please see the election officer.", 409)
    token = secrets.token_urlsafe(24)
    t = now()
    with transaction(db):
        # the same voter is already choosing a candidate (here or at another station): do not disturb them
        if db.execute("SELECT 1 FROM vote_sessions WHERE voter_id=? AND status='authorized' AND expires_at>=?", (v["id"], t)).fetchone():
            raise ApiError("VOTER_IN_PROGRESS", "This voter is already voting at a polling station. Wait a few minutes.", 409)
        db.execute("DELETE FROM vote_sessions WHERE status IN ('used','expired','cancelled') AND created_at < ?", (t - 86400,))
        db.execute("UPDATE vote_sessions SET status='cancelled' WHERE voter_id=? AND status IN ('verifying','authorized')", (v["id"],))
        db.execute("INSERT INTO vote_sessions(token, voter_id, created_at, expires_at, polling_station_id) VALUES (?,?,?,?,?)",
                   (token, v["id"], t, t + current_app.config["VERIFY_WINDOW"], station["id"]))
        audit(db, "kiosk", "VERIFICATION_STARTED", f"{v['voter_code']} at {station['station_code']}")
    # Only the masked name is returned: ward and full name appear after BOTH biometric checks succeed.
    return ok(flow=token, voter={"voter_code": v["voter_code"], "display_name": mask_name(v["full_name"])},
              station={"id": station["id"], "code": station["station_code"], "ward_name": station["ward_name"]})


@bp.get("/election/session")
def session_state():
    db = get_db()
    s = load_session(db, request.args.get("flow"), allow=("verifying", "authorized"))
    return ok(status=s["status"], face_ok=bool(s["face_ok"]), fp_ok=bool(s["fp_ok"]),
              voter={"voter_code": s["voter_code"], "display_name": mask_name(s["full_name"])})


@bp.post("/election/authorize-voter")
def authorize():
    """STEP 5-6: after BOTH biometric checks, re-read the central database (eligibility, voted flag,
    registered ward, polling-station ward) and compare the wards."""
    data = request.get_json(silent=True) or {}
    db = get_db()
    with transaction(db):
        s = load_session(db, data.get("flow"))
        require_open(db)
        if not (s["face_ok"] and s["fp_ok"]):
            raise ApiError("NOT_VERIFIED", "Face and fingerprint must both be verified first.", 403)
        if not (s["is_active"] and s["is_eligible"]) or s["has_voted"]:
            raise ApiError("NOT_ELIGIBLE", "This voter can no longer vote.", 403)
        if s["ward_id"] is None:
            raise ApiError("NO_WARD", "This voter has no registered ward.", 409)
        station = station_info(db, s["polling_station_id"]) if s["polling_station_id"] else None
        if not station or not station["is_active"]:
            raise ApiError("STATION_UNAUTHORIZED", "This polling station is not authorised for voting.", 403)
        ward = ward_info(db, s["ward_id"])
        inter = ward["id"] != station["ward_id"]
        db.execute("UPDATE vote_sessions SET status='authorized', expires_at=? WHERE token=?",
                   (now() + current_app.config["BALLOT_WINDOW"], s["token"]))
        audit(db, "kiosk", "VOTER_AUTHORIZED",
              f"{s['voter_code']} ward={ward['name']} station={station['station_code']} {'INTER-WARD' if inter else 'same-ward'}")
    return ok(authorized=True, seconds=current_app.config["BALLOT_WINDOW"], inter_ward=inter,
              registered_ward={"id": ward["id"], "name": ward["name"], "number": ward["ward_number"]},
              station={"id": station["id"], "code": station["station_code"], "ward_name": station["ward_name"]})


@bp.get("/election/ballot")
def ballot():
    """Candidates of the voter's REGISTERED ward - chosen on the server from the verified session,
    never from anything the browser sends."""
    db = get_db()
    s = load_session(db, request.args.get("flow"), allow=("authorized",))
    require_open(db)
    ward = ward_info(db, s["ward_id"])
    station = station_info(db, s["polling_station_id"])
    cands = db.execute("SELECT * FROM candidates WHERE is_active=1 AND ward_id=? ORDER BY id", (s["ward_id"],)).fetchall()
    return ok(candidates=[cand_dict(c) for c in cands], voter={"full_name": s["full_name"]},
              seconds_left=max(0, s["expires_at"] - now()), election=election(db)["name"],
              registered_ward={"id": ward["id"], "name": ward["name"], "number": ward["ward_number"]},
              station={"id": station["id"], "code": station["station_code"], "ward_name": station["ward_name"]},
              inter_ward=ward["id"] != station["ward_id"])


@bp.post("/election/cast-vote")
def cast_vote():
    data = request.get_json(silent=True) or {}
    cid = as_int(data.get("candidate_id"), "Candidate")
    db = get_db()
    with transaction(db):     # BEGIN IMMEDIATE: the write lock is held from the first check to the commit
        s = load_session(db, data.get("flow"), allow=("authorized",))
        require_open(db)
        if not db.execute("SELECT 1 FROM candidates WHERE id=? AND is_active=1 AND ward_id=?", (cid, s["ward_id"])).fetchone():
            raise ApiError("INVALID_CANDIDATE", "That candidate is not on the ballot for your registered ward.", 422)
        station = station_info(db, s["polling_station_id"])
        if not station or not station["is_active"]:
            raise ApiError("STATION_UNAUTHORIZED", "This polling station is not authorised for voting.", 403)
        done = db.execute("UPDATE voters SET has_voted=1 WHERE id=? AND has_voted=0 AND is_active=1 AND is_eligible=1",
                          (s["voter_id"],))
        if done.rowcount != 1:
            raise ApiError("ALREADY_VOTED", "A vote has already been recorded for this voter.", 403)
        used = db.execute("UPDATE vote_sessions SET status='used' WHERE token=? AND status='authorized'", (s["token"],))
        if used.rowcount != 1:
            raise ApiError("SESSION_INVALID", "This session is no longer valid.", 401)
        try:   # participation: who voted and where. Deliberately NO ballot id and NO candidate.
            db.execute("INSERT INTO voter_participation(voter_id, polling_station_id, voted_at) VALUES (?,?,datetime('now'))",
                       (s["voter_id"], station["id"]))
        except sqlite3.IntegrityError:
            raise ApiError("ALREADY_VOTED", "A vote has already been recorded for this voter.", 403)
        # The ballot row has no voter id, no session token, no station and no timestamp.
        db.execute("INSERT INTO ballots(ballot_id, candidate_id) VALUES (?,?)", (uuid.uuid4().hex, cid))
        ward = ward_info(db, s["ward_id"])
        inter = ward["id"] != station["ward_id"]
        audit(db, "kiosk", "VOTE_CAST", f"{s['voter_code']} station={station['station_code']} counted_for={ward['name']}"
                                       f"{' INTER-WARD' if inter else ''}")  # who/where - never what
    return ok(recorded=True, counted_for_ward=ward["name"], cast_at_station=station["station_code"], inter_ward=inter)


@bp.post("/election/cancel")
def cancel():
    data = request.get_json(silent=True) or {}
    token = data.get("flow")
    if isinstance(token, str):
        get_db().execute("UPDATE vote_sessions SET status='cancelled' WHERE token=? AND status IN ('verifying','authorized')", (token,))
    return ok()


# ---------------------------------------------------------------- results
def results_payload(db):
    """Ward-wise results. Ballots carry no voter, so counts are per candidate; a candidate's ward is fixed."""
    el = election(db)
    if not results_allowed(el):
        return {"allowed": False, "election": election_dict(el),
                "message": "Results are hidden until the election is closed."}
    rows = db.execute(
        "SELECT c.id, c.name, c.party, c.symbol, c.color, c.is_active, c.ward_id, w.name AS ward_name, w.ward_number, "
        "COUNT(b.ballot_id) AS votes FROM candidates c JOIN wards w ON w.id=c.ward_id "
        "LEFT JOIN ballots b ON b.candidate_id=c.id GROUP BY c.id ORDER BY w.ward_number, votes DESC, c.id").fetchall()
    by_ward, flat = {}, []
    for r in rows:
        by_ward.setdefault(r["ward_id"], []).append(r)
    wards, winners = [], []
    for wid, items in by_ward.items():
        total = sum(i["votes"] for i in items)
        cands = [{"id": i["id"], "name": i["name"], "party": i["party"], "symbol": i["symbol"], "color": i["color"],
                  "votes": i["votes"], "ward_id": wid, "ward_name": i["ward_name"],
                  "percent": round(100 * i["votes"] / total, 1) if total else 0.0} for i in items]
        top = cands[0]["votes"]
        wn = [c["name"] for c in cands if top > 0 and c["votes"] == top] if el["status"] == "closed" else []
        wards.append({"id": wid, "name": items[0]["ward_name"], "number": items[0]["ward_number"],
                      "total_ballots": total, "candidates": cands, "winners": wn})
        flat += cands
        winners += wn
    return {"allowed": True, "election": election_dict(el), "total_ballots": sum(w["total_ballots"] for w in wards),
            "candidates": flat, "wards": wards, "winners": winners, "is_final": el["status"] == "closed"}


@bp.get("/results")
def results():
    return ok(**results_payload(get_db()))
