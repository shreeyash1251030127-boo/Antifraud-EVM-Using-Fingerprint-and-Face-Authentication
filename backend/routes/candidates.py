"""Candidate management. Candidates belong to ONE ward.

Adding / changing / deleting a candidate is a sensitive operation: these endpoints do not change
anything themselves, they open an approval request (2 of 3 administrators) - see services/operations.py.
Listing is for administrators only; voters receive their ward's candidates from /api/election/ballot
after both biometric checks.
"""
from flask import Blueprint, g, request

from database import get_db
from security import ApiError, admin_required, as_int, ok
from services import approvals

bp = Blueprint("candidates", __name__, url_prefix="/api/candidates")


def cand_dict(r):
    return {"id": r["id"], "name": r["name"], "party": r["party"], "symbol": r["symbol"],
            "color": r["color"], "is_active": bool(r["is_active"]), "ward_id": r["ward_id"]}


@bp.get("")
@admin_required
def list_candidates():
    db = get_db()
    sql, args = ("SELECT c.*, w.name AS ward_name, w.ward_number FROM candidates c JOIN wards w ON w.id=c.ward_id WHERE 1=1"), []
    if request.args.get("all") != "1":
        sql += " AND c.is_active=1"
    if request.args.get("ward_id"):
        sql += " AND c.ward_id=?"
        args.append(as_int(request.args["ward_id"], "Ward"))
    rows = db.execute(sql + " ORDER BY w.ward_number, c.id", args).fetchall()
    return ok(candidates=[dict(cand_dict(r), ward_name=r["ward_name"], ward_number=r["ward_number"]) for r in rows])


def _request(op, payload):
    v = approvals.create_request(get_db(), g.admin, op, payload)
    return ok(**approvals.pending_response(v)), 202


@bp.post("")
@admin_required
def add_candidate():
    return _request("candidate.add", request.get_json(silent=True) or {})


@bp.put("/<int:cid>")
@admin_required
def edit_candidate(cid):
    return _request("candidate.update", dict(request.get_json(silent=True) or {}, candidate_id=cid))


@bp.delete("/<int:cid>")
@admin_required
def delete_candidate(cid):
    return _request("candidate.delete", {"candidate_id": cid})
