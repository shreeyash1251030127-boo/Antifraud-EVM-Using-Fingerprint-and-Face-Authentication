"""Approval workflow API + audit log (read-only) + administrator roster."""
import time

from flask import Blueprint, g, request

from database import get_db
from security import ApiError, admin_required, as_int, ok, verify_audit_chain
from services import approvals as eng

bp = Blueprint("approvals", __name__, url_prefix="/api")

STATUS_FILTERS = {
    "pending": ("pending", "executing"),
    "approved": ("executed",),
    "rejected": ("rejected", "cancelled"),
    "expired": ("expired",),
    "failed": ("failed",),
}


@bp.get("/approvals/summary")
@admin_required
def summary():
    db = get_db()
    with_tx = db  # read-only; stale requests are expired lazily on writes and on this read:
    from database import transaction
    with transaction(db):
        eng.expire_stale(db)
    t = int(time.time())
    counts = {r["status"]: r["c"] for r in db.execute("SELECT status, COUNT(*) c FROM approval_requests GROUP BY status")}
    admins = []
    for a in db.execute("SELECT id, username, display_name, is_active, last_login_at FROM admins ORDER BY id"):
        online = db.execute("SELECT 1 FROM admin_sessions WHERE admin_id=? AND revoked_at IS NULL AND expires_at>? AND last_seen>?",
                            (a["id"], t, t - 900)).fetchone() is not None
        pend = db.execute("SELECT COUNT(*) FROM approval_requests r WHERE r.status='pending' AND r.requested_by<>? AND NOT EXISTS "
                          "(SELECT 1 FROM approval_votes v WHERE v.request_id=r.id AND v.admin_id=?)", (a["id"], a["id"])).fetchone()[0]
        admins.append({"id": a["id"], "username": a["username"], "display_name": a["display_name"] or a["username"],
                       "is_active": bool(a["is_active"]), "online": online, "last_login_at": a["last_login_at"],
                       "waiting_for_decision": pend, "is_me": a["id"] == g.admin["id"]})
    return ok(
        total_admins=len(admins), active_admins=sum(1 for a in admins if a["is_active"]), admins=admins,
        counts={"pending": counts.get("pending", 0) + counts.get("executing", 0), "approved": counts.get("executed", 0),
                "rejected": counts.get("rejected", 0) + counts.get("cancelled", 0), "expired": counts.get("expired", 0),
                "failed": counts.get("failed", 0), "total": sum(counts.values())},
        operations=[{"key": o.key, "label": o.label, "required": o.required} for o in eng.OPS.values()],
        ttl_minutes=int(__import__("flask").current_app.config["APPROVAL_TTL"] // 60))


@bp.get("/approvals")
@admin_required
def list_requests():
    db = get_db()
    from database import transaction
    with transaction(db):
        eng.expire_stale(db)
    flt = request.args.get("status", "all")
    limit = min(max(as_int(request.args.get("limit", 100), "Limit"), 1), 300)
    sql, args = "SELECT * FROM approval_requests", []
    if flt in STATUS_FILTERS:
        marks = ",".join("?" * len(STATUS_FILTERS[flt]))
        sql += f" WHERE status IN ({marks})"
        args += list(STATUS_FILTERS[flt])
    rows = db.execute(sql + " ORDER BY id DESC LIMIT ?", args + [limit]).fetchall()
    names = eng._admin_names(db)
    mine = {r["request_id"] for r in db.execute("SELECT request_id FROM approval_votes WHERE admin_id=?", (g.admin["id"],))}
    out = []
    for r in rows:
        v = eng.view(db, r, names)
        v["can_approve"] = r["status"] == "pending" and r["id"] not in mine
        v["can_reject"] = v["can_approve"] and r["requested_by"] != g.admin["id"]
        v["can_withdraw"] = r["status"] == "pending" and r["requested_by"] == g.admin["id"]
        out.append(v)
    return ok(requests=out)


@bp.get("/approvals/<int:rid>")
@admin_required
def one_request(rid):
    return ok(request=eng.get_view(get_db(), rid))


@bp.post("/approvals")
@admin_required
def create():
    data = request.get_json(silent=True) or {}
    v = eng.create_request(get_db(), g.admin, str(data.get("operation", "")), data.get("payload") or {})
    return ok(**eng.pending_response(v)), 202


@bp.post("/approvals/<int:rid>/approve")
@admin_required
def approve(rid):
    return ok(request=eng.approve(get_db(), g.admin, rid))


@bp.post("/approvals/<int:rid>/reject")
@admin_required
def reject(rid):
    data = request.get_json(silent=True) or {}
    return ok(request=eng.reject(get_db(), g.admin, rid, data.get("reason")))


@bp.post("/approvals/<int:rid>/cancel")
@admin_required
def cancel(rid):
    return ok(request=eng.cancel(get_db(), g.admin, rid))


# ------------------------------------------------------------ audit log
@bp.get("/audit")
@admin_required
def audit_list():
    db = get_db()
    limit = min(max(as_int(request.args.get("limit", 100), "Limit"), 1), 500)
    offset = max(as_int(request.args.get("offset", 0), "Offset"), 0)
    sql, args = ("SELECT id, at, actor, action, detail, admin_id, request_id, approval_status, approver_ids, reason, "
                 "(entry_hash IS NOT NULL) AS chained FROM audit_logs WHERE 1=1"), []
    if request.args.get("request_id"):
        sql += " AND request_id=?"
        args.append(as_int(request.args["request_id"], "Request"))
    if request.args.get("action"):
        sql += " AND action=?"
        args.append(request.args["action"][:40])
    if request.args.get("q"):
        like = request.args["q"][:60].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        sql += " AND (actor LIKE ? ESCAPE '\\' OR detail LIKE ? ESCAPE '\\' OR action LIKE ? ESCAPE '\\')"
        args += [f"%{like}%"] * 3
    total = db.execute("SELECT COUNT(*) FROM (" + sql + ")", args).fetchone()[0]
    rows = db.execute(sql + " ORDER BY id DESC LIMIT ? OFFSET ?", args + [limit, offset]).fetchall()
    names = eng._admin_names(db)
    out = []
    for r in rows:
        d = dict(r)
        d["admin_name"] = names.get(r["admin_id"]) if r["admin_id"] else None
        d["approver_names"] = [names.get(int(i), "?") for i in r["approver_ids"].split(",")] if r["approver_ids"] else []
        out.append(d)
    return ok(entries=out, total=total, actions=[r[0] for r in db.execute("SELECT DISTINCT action FROM audit_logs ORDER BY action")])


@bp.get("/audit/verify")
@admin_required
def audit_verify():
    return ok(**verify_audit_chain(get_db()))
