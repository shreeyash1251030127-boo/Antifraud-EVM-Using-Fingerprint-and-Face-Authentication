"""Voting-session helpers shared by the face, fingerprint and election routes."""
import time

from security import ApiError


def now():
    return int(time.time())


def election(db):
    return db.execute("SELECT * FROM election WHERE id=1").fetchone()


def require_open(db):
    el = election(db)
    if el["status"] != "open":
        msg = "Voting has not started yet." if el["status"] == "setup" else "Voting is closed."
        raise ApiError("ELECTION_CLOSED", msg, 409)
    return el


def load_session(db, token, allow=("verifying",)):
    if not isinstance(token, str) or not (10 <= len(token) <= 64):
        raise ApiError("SESSION_INVALID", "Start again by entering the voter ID.", 401)
    row = db.execute(
        "SELECT s.*, v.voter_code, v.full_name, v.ward, v.ward_id, v.fingerprint_template_id, v.is_active, "
        "v.is_eligible, v.has_voted FROM vote_sessions s JOIN voters v ON v.id = s.voter_id WHERE s.token=?",
        (token,)).fetchone()
    if not row:
        raise ApiError("SESSION_INVALID", "Start again by entering the voter ID.", 401)
    if row["status"] in ("verifying", "authorized") and row["expires_at"] < now():
        db.execute("UPDATE vote_sessions SET status='expired' WHERE token=?", (token,))
        raise ApiError("SESSION_EXPIRED", "Your session timed out. Please start again.", 401)
    if row["status"] not in allow:
        raise ApiError("SESSION_INVALID", "This session is no longer valid. Please start again.", 401)
    return row


def cancel_session(db, token, reason_code, message):
    db.execute("UPDATE vote_sessions SET status='cancelled' WHERE token=?", (token,))
    raise ApiError(reason_code, message, 429)


def mask_name(name):
    """'Test Voter One' -> 'T*** V**** O**'. Shown before the biometric checks so a stranger who only
    knows a voter ID cannot read the voter's full name off the public screen."""
    return " ".join(w[0] + "*" * (len(w) - 1) for w in (name or "").split())


def station_info(db, station_id):
    return db.execute("SELECT s.id, s.station_code, s.name, s.is_active, s.ward_id, w.name AS ward_name, w.ward_number "
                      "FROM polling_stations s JOIN wards w ON w.id=s.ward_id WHERE s.id=?", (station_id,)).fetchone()


def ward_info(db, ward_id):
    return db.execute("SELECT id, name, ward_number FROM wards WHERE id=?", (ward_id,)).fetchone()
