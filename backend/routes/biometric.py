"""Face + fingerprint enrolment (admin) and verification (voter kiosk)."""
import sqlite3
import threading

from flask import Blueprint, current_app, g, request

from database import connect, get_db, transaction
from face_verification import METHOD, FaceError
from security import ApiError, admin_required, as_int, audit, is_admin, ok
from services import approvals
from services.flow import cancel_session, load_session, require_open

bp = Blueprint("biometric", __name__, url_prefix="/api")

ENROLL_ERRORS = {
    "timeout": "No finger was placed in time. Try again.",
    "cancelled": "Enrolment was cancelled.",
    "mismatch": "The two scans did not match. Use the same finger both times.",
    "bad_image": "The scan was unclear. Clean the glass and press a little firmer.",
    "duplicate_finger": "This finger is already enrolled for another voter.",
    "storage": "The sensor could not store the template.",
    "sensor": "The fingerprint sensor reported an error.",
    "sensor_not_found": "Fingerprint sensor not detected.",
    "bad_id": "Template ID is outside the sensor range.",
}


# Template slots that an enrolment is currently writing. Without this, two enrolments
# started at the same moment would both pick the same free slot and the second scan
# would silently overwrite the first voter's fingerprint on the sensor.
_pending_slots = set()
_pending_lock = threading.Lock()


def _voter(db, vid):
    row = db.execute("SELECT * FROM voters WHERE id=?", (vid,)).fetchone()
    if not row:
        raise ApiError("NOT_FOUND", "Voter not found.", 404)
    return row


def _face():
    return current_app.face


# ------------------------------------------------------------------ face
@bp.post("/face/enroll")
@admin_required
def face_enroll():
    data = request.get_json(silent=True) or {}
    db = get_db()
    voter = _voter(db, as_int(data.get("voter_id"), "Voter"))
    if not voter["is_active"]:
        raise ApiError("VOTER_INACTIVE", "This voter is deactivated.", 409)
    if db.execute("SELECT 1 FROM face_references WHERE voter_id=?", (voter["id"],)).fetchone():
        raise ApiError("BIOMETRIC_LOCKED", "A face is already enrolled for this voter. Resetting it needs approval "
                       "from 2 administrators (Approvals -> Request).", 409)
    images = data.get("images")
    if not isinstance(images, list) or not (2 <= len(images) <= 5):
        raise ApiError("VALIDATION", "Send 2 to 5 camera frames.", 422)
    face = _face()
    vectors, last_error = [], None
    for url in images:
        try:
            vectors.append(face.embed(face.decode_image(url)))
        except FaceError as exc:
            if exc.code == "MODELS_MISSING":
                raise ApiError(exc.code, exc.message, 503)
            last_error = exc
    if len(vectors) < 2:
        msg = last_error.message if last_error else "Face not clear enough."
        raise ApiError(last_error.code if last_error else "NO_FACE", msg, 422)
    mean = face.average(vectors)
    if min(face.similarity(v, mean) for v in vectors) < 0.55:
        raise ApiError("INCONSISTENT", "The frames looked like different faces. Keep still and try again.", 422)
    with transaction(db):
        try:
            db.execute("INSERT INTO face_references(voter_id, embedding_enc, samples, method) VALUES (?,?,?,?)",
                       (voter["id"], face.seal(mean), len(vectors), METHOD))
        except sqlite3.IntegrityError:
            raise ApiError("BIOMETRIC_LOCKED", "A face is already enrolled for this voter.", 409)
        audit(db, g.admin["username"], "FACE_ENROLLED", voter["voter_code"], admin_id=g.admin["id"])
    return ok(samples=len(vectors), method=METHOD)


def _reset_request(vid):
    v = approvals.create_request(get_db(), g.admin, "voter.biometric_reset", {"voter_id": vid})
    return ok(**approvals.pending_response(v)), 202


@bp.delete("/face/<int:vid>")
@admin_required
def face_delete(vid):
    """Removing enrolled biometrics lets someone else be enrolled under this voter ID, so it needs 2 approvals.
    (It resets BOTH face and fingerprint of the voter.)"""
    return _reset_request(vid)


@bp.post("/face/verify")
def face_verify():
    data = request.get_json(silent=True) or {}
    db = get_db()
    sess = load_session(db, data.get("flow"))
    require_open(db)
    if sess["face_ok"]:
        return ok(match=True, message="Face already verified.")
    if sess["face_attempts"] >= current_app.config["MAX_ATTEMPTS"]:
        cancel_session(db, sess["token"], "TOO_MANY_ATTEMPTS", "Too many face attempts. Ask the election officer for help.")
    ref = db.execute("SELECT embedding_enc FROM face_references WHERE voter_id=?", (sess["voter_id"],)).fetchone()
    if not ref:
        raise ApiError("FACE_NOT_ENROLLED", "No face is enrolled for this voter.", 409)
    face = _face()
    db.execute("UPDATE vote_sessions SET face_attempts=face_attempts+1 WHERE token=?", (sess["token"],))
    try:
        vec = face.embed(face.decode_image(data.get("image")))
    except FaceError as exc:
        status = 503 if exc.code == "MODELS_MISSING" else 422
        raise ApiError(exc.code, exc.message, status, attempts_left=_left(db, sess["token"]))
    score = face.similarity(vec, face.unseal(ref["embedding_enc"]))
    if score >= face.threshold:
        db.execute("UPDATE vote_sessions SET face_ok=1 WHERE token=?", (sess["token"],))
        return ok(match=True, score=round(score, 3), threshold=face.threshold, message="Face verified.")
    raise ApiError("FACE_MISMATCH", "Face does not match the registered voter.", 401,
                   score=round(score, 3), threshold=face.threshold, attempts_left=_left(db, sess["token"]))


def _left(db, token):
    row = db.execute("SELECT face_attempts, fp_attempts FROM vote_sessions WHERE token=?", (token,)).fetchone()
    return max(0, current_app.config["MAX_ATTEMPTS"] - row["face_attempts"])


# ------------------------------------------------------------ fingerprint
def _lowest_free_template(db):
    used = {r[0] for r in db.execute("SELECT fingerprint_template_id FROM voters WHERE fingerprint_template_id IS NOT NULL")}
    with _pending_lock:
        used |= _pending_slots
    for i in range(1, current_app.config["MAX_TEMPLATE_ID"] + 1):
        if i not in used:
            return i
    raise ApiError("SENSOR_FULL", "No free fingerprint slots left.", 409)


def _enroll_callback(db_path, voter_id, voter_code, actor):
    def cb(job):
        try:
            _enroll_finish(job, db_path, voter_id, voter_code, actor)
        finally:
            with _pending_lock:
                _pending_slots.discard(job.meta.get("template_id"))
    return cb


def _enroll_finish(job, db_path, voter_id, voter_code, actor):
    res = job.result or {}
    if job.status != "done":
        job.outcome, job.message = "hardware_error", job.error or "Arduino did not respond."
        return
    if not res.get("ok"):
        code = str(res.get("error", "sensor"))
        job.outcome = "duplicate" if code == "duplicate_finger" else code
        job.message = ENROLL_ERRORS.get(code, "Enrolment failed.")
        return
    tid = job.meta["template_id"]
    conn = connect(db_path)
    try:
        with transaction(conn):
            conn.execute("UPDATE voters SET fingerprint_template_id=? WHERE id=?", (tid, voter_id))
            audit(conn, actor, "FINGERPRINT_ENROLLED", f"{voter_code} -> template {tid}")
        job.outcome, job.message = "enrolled", f"Fingerprint saved as template #{tid}."
    except sqlite3.IntegrityError:
        job.outcome, job.message = "error", "That template ID is already assigned to someone else."
    finally:
        conn.close()


@bp.post("/fingerprint/enroll")
@admin_required
def fp_enroll():
    data = request.get_json(silent=True) or {}
    db = get_db()
    voter = _voter(db, as_int(data.get("voter_id"), "Voter"))
    if not voter["is_active"]:
        raise ApiError("VOTER_INACTIVE", "This voter is deactivated.", 409)
    if voter["fingerprint_template_id"] is not None:
        raise ApiError("BIOMETRIC_LOCKED", "A fingerprint is already enrolled for this voter. Resetting it needs approval "
                       "from 2 administrators.", 409)
    bridge = current_app.bridge
    good, msg = bridge.sensor_ready(fresh=True)
    if not good:
        raise ApiError("HARDWARE_UNAVAILABLE", msg, 503)
    tid = _lowest_free_template(db)
    with _pending_lock:
        if tid in _pending_slots:
            raise ApiError("HARDWARE_BUSY", "Another enrolment is already using the sensor. Try again in a moment.", 409)
        _pending_slots.add(tid)
    try:
        job = bridge.submit(f"ENROLL {tid}", owner="admin", meta={"template_id": tid},
                            on_complete=_enroll_callback(current_app.config["DB_PATH"], voter["id"],
                                                         voter["voter_code"], g.admin["username"]))
    except BaseException:
        with _pending_lock:
            _pending_slots.discard(tid)
        raise
    return ok(job_id=job.id, template_id=tid)


@bp.delete("/fingerprint/<int:vid>")
@admin_required
def fp_delete(vid):
    return _reset_request(vid)


@bp.post("/fingerprint/erase-all")
@admin_required
def fp_erase_all():
    v = approvals.create_request(get_db(), g.admin, "system.erase_sensor", request.get_json(silent=True) or {})
    return ok(**approvals.pending_response(v)), 202


def _refund_attempt(db_path, token):
    conn = connect(db_path)
    try:
        conn.execute("UPDATE vote_sessions SET fp_attempts=MAX(0, fp_attempts-1) WHERE token=?", (token,))
    finally:
        conn.close()


def _verify_callback(db_path, token):
    def cb(job):
        res = job.result or {}
        if job.status != "done" or res.get("reason") in ("sensor_error", "sensor_not_found"):
            _refund_attempt(db_path, token)   # a hardware fault is not the voter's fault
            job.outcome, job.message = "hardware_error", job.error or "The fingerprint sensor reported an error."
            return
        if res.get("verified"):
            conn = connect(db_path)
            try:
                row = conn.execute("SELECT v.fingerprint_template_id t FROM vote_sessions s JOIN voters v "
                                   "ON v.id=s.voter_id WHERE s.token=? AND s.status='verifying'", (token,)).fetchone()
                if row and row["t"] == res.get("template_id"):
                    conn.execute("UPDATE vote_sessions SET fp_ok=1 WHERE token=?", (token,))
                    job.outcome, job.message = "match", "Fingerprint verified."
                else:
                    job.outcome, job.message = "mismatch", "This fingerprint does not belong to the selected voter."
            finally:
                conn.close()
            return
        reason = str(res.get("reason", "no_match"))
        table = {"no_match": ("unknown", "Fingerprint not recognised."),
                 "timeout": ("timeout", "No finger detected. Please try again."),
                 "bad_image": ("bad_image", "The scan was unclear. Clean the glass and try again."),
                 "cancelled": ("cancelled", "Scan cancelled."),
                 "sensor_error": ("hardware_error", "The fingerprint sensor reported an error."),
                 "sensor_not_found": ("hardware_error", "Fingerprint sensor not detected.")}
        job.outcome, job.message = table.get(reason, ("unknown", "Fingerprint not recognised."))
    return cb


@bp.post("/fingerprint/verify")
def fp_verify():
    data = request.get_json(silent=True) or {}
    db = get_db()
    sess = load_session(db, data.get("flow"))
    require_open(db)
    if not sess["face_ok"]:
        raise ApiError("FACE_FIRST", "Verify the face before the fingerprint.", 409)
    if sess["fp_ok"]:
        return ok(already=True, message="Fingerprint already verified.")
    if sess["fp_attempts"] >= current_app.config["MAX_ATTEMPTS"]:
        cancel_session(db, sess["token"], "TOO_MANY_ATTEMPTS", "Too many fingerprint attempts. Ask the election officer for help.")
    bridge = current_app.bridge
    if bridge.busy():
        raise ApiError("HARDWARE_BUSY", "The sensor is busy. Try again in a moment.", 409)
    good, msg = bridge.sensor_ready(fresh=True)
    if not good:
        raise ApiError("HARDWARE_UNAVAILABLE", msg, 503)
    db.execute("UPDATE vote_sessions SET fp_attempts=fp_attempts+1 WHERE token=?", (sess["token"],))
    job = bridge.submit("VERIFY", owner="flow:" + sess["token"][:6], meta={"flow": sess["token"]},
                        on_complete=_verify_callback(current_app.config["DB_PATH"], sess["token"]))
    return ok(job_id=job.id, attempts_left=current_app.config["MAX_ATTEMPTS"] - sess["fp_attempts"] - 1)


@bp.get("/fingerprint/job/<job_id>")
def fp_job(job_id):
    job = current_app.bridge.get_job(job_id)
    if not job:
        raise ApiError("NOT_FOUND", "Unknown job.", 404)
    allowed = is_admin() and job.owner == "admin"
    if not allowed and job.meta.get("flow") and job.meta["flow"] == request.args.get("flow"):
        allowed = True
    if not allowed:
        raise ApiError("FORBIDDEN", "Not allowed to view this job.", 403)
    return ok(job=job.to_dict())
