from flask import Blueprint, g, request

from database import get_db
from security import ApiError, admin_required, ok
from services import approvals

bp = Blueprint("voters", __name__, url_prefix="/api/voters")

SELECT = ("SELECT v.*, (f.voter_id IS NOT NULL) AS face_enrolled, w.name AS ward_name, w.ward_number, "
          "p.polling_station_id AS voted_station_id, ps.station_code AS voted_station "
          "FROM voters v LEFT JOIN face_references f ON f.voter_id = v.id LEFT JOIN wards w ON w.id = v.ward_id "
          "LEFT JOIN voter_participation p ON p.voter_id = v.id LEFT JOIN polling_stations ps ON ps.id = p.polling_station_id")


def voter_dict(r):
    return {
        "id": r["id"], "voter_code": r["voter_code"], "full_name": r["full_name"], "ward": r["ward_name"] or r["ward"],
        "ward_id": r["ward_id"], "ward_number": r["ward_number"], "voted_station": r["voted_station"],
        "is_active": bool(r["is_active"]), "is_eligible": bool(r["is_eligible"]),
        "has_voted": bool(r["has_voted"]), "face_enrolled": bool(r["face_enrolled"]),
        "fingerprint_template_id": r["fingerprint_template_id"],
        "fingerprint_enrolled": r["fingerprint_template_id"] is not None,
        "created_at": r["created_at"],
    }


def _get(db, vid):
    row = db.execute(SELECT + " WHERE v.id=?", (vid,)).fetchone()
    if not row:
        raise ApiError("NOT_FOUND", "Voter not found.", 404)
    return row


@bp.get("")
@admin_required
def list_voters():
    db = get_db()
    q = request.args.get("search", "").strip()[:60]
    flt = request.args.get("filter", "all")
    sql, args = SELECT + " WHERE 1=1", []
    if q:
        sql += (" AND (v.voter_code LIKE ? ESCAPE '\\' OR v.full_name LIKE ? ESCAPE '\\' "
                "OR w.name LIKE ? ESCAPE '\\')")
        like = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        args += [f"%{like}%"] * 3
    conds = {
        "eligible": "v.is_active=1 AND v.is_eligible=1",
        "voted": "v.has_voted=1",
        "not_voted": "v.has_voted=0 AND v.is_active=1 AND v.is_eligible=1",
        "inactive": "v.is_active=0",
        "face_pending": "v.is_active=1 AND f.voter_id IS NULL",
        "fp_pending": "v.is_active=1 AND v.fingerprint_template_id IS NULL",
    }
    if flt in conds:
        sql += " AND " + conds[flt]
    rows = db.execute(sql + " ORDER BY v.id", args).fetchall()
    return ok(voters=[voter_dict(r) for r in rows])


@bp.get("/<int:vid>")
@admin_required
def get_voter(vid):
    return ok(voter=voter_dict(_get(get_db(), vid)))


def _request(op, payload):
    v = approvals.create_request(get_db(), g.admin, op, payload)
    return ok(**approvals.pending_response(v)), 202


@bp.post("")
@admin_required
def create_voter():
    """Registers a voter ONLY after 2 administrators approve. A registered ward is mandatory."""
    return _request("voter.add", request.get_json(silent=True) or {})


@bp.put("/<int:vid>")
@admin_required
def update_voter(vid):
    return _request("voter.update", dict(request.get_json(silent=True) or {}, voter_id=vid))


@bp.delete("/<int:vid>")
@admin_required
def deactivate_voter(vid):
    return _request("voter.update", {"voter_id": vid, "is_active": False})
