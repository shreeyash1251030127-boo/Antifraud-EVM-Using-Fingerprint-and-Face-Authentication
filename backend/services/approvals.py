"""Multi-administrator approval engine (2-of-3 and 3-of-3).

Life cycle of a request (the database enforces it with triggers, see migrations/m001):

    pending --(enough DISTINCT approvals)--> executing --> executed | failed
    pending --> rejected (any other administrator vetoes) | cancelled (requester withdraws) | expired

* The requester's own approval is stored as vote #1; the others must come from different administrators.
* Everything that decides an outcome happens inside one BEGIN IMMEDIATE transaction, so two administrators
  approving at the same instant can never execute an operation twice (status is also compare-and-swapped).
* "db" operations run inside that same transaction (effect + status change are atomic).
  "hardware" operations (they talk to the fingerprint sensor) are claimed in one transaction
  (pending->executing), run outside it, then finished in a second one - still at most once.
"""
import hashlib
import json
import sqlite3
import time
from dataclasses import dataclass
from typing import Callable

from flask import current_app

from database import transaction, transaction_if_needed
from security import ApiError, audit

OPS = {}
EXEC_STUCK_AFTER = 600   # seconds a 'executing' request may stay unfinished before it is marked failed


@dataclass
class Operation:
    key: str
    label: str
    required: int
    validate: Callable      # (db, raw) -> normalised payload dict   (raises ApiError)
    precheck: Callable      # (db, payload) -> None                  (raises ApiError if impossible right now)
    describe: Callable      # (db, payload) -> str
    execute: Callable       # (db, payload, ctx) -> (audit_action, audit_detail, result_dict)
    kind: str = "db"        # "db" | "hardware"


def register(op):
    OPS[op.key] = op


def now():
    return int(time.time())


def _canon(payload):
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def _hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def ttl():
    return int(current_app.config.get("APPROVAL_TTL", 1800))


# ----------------------------------------------------------------- views
def _admin_names(db):
    return {r["id"]: r["display_name"] or r["username"] for r in db.execute("SELECT id, username, display_name FROM admins")}


def view(db, r, names=None, detail=False):
    names = names or _admin_names(db)
    votes = db.execute("SELECT admin_id, decision, reason, at FROM approval_votes WHERE request_id=? ORDER BY id", (r["id"],)).fetchall()
    op = OPS.get(r["op_type"])
    approvers = [v for v in votes if v["decision"] == "approve"]
    out = {
        "id": r["id"], "op_type": r["op_type"], "label": op.label if op else r["op_type"],
        "description": r["description"], "status": r["status"], "required": r["required_approvals"],
        "approvals": len(approvers),
        "requested_by": {"id": r["requested_by"], "name": names.get(r["requested_by"], "?")},
        "approved_by": [{"id": v["admin_id"], "name": names.get(v["admin_id"], "?"), "at": v["at"]} for v in approvers],
        "created_at": r["created_at"], "expires_at": r["expires_at"],
        "seconds_left": max(0, r["expires_at"] - now()) if r["status"] == "pending" else 0,
        "decided_at": r["decided_at"], "executed_at": r["executed_at"],
        "rejection_reason": r["rejection_reason"], "error": r["error"],
    }
    if detail:
        out["votes"] = [{"admin_id": v["admin_id"], "name": names.get(v["admin_id"], "?"), "decision": v["decision"],
                         "reason": v["reason"], "at": v["at"]} for v in votes]
        out["payload"] = json.loads(r["payload_json"])
        out["result"] = json.loads(r["result_json"]) if r["result_json"] else None
        out["audit"] = [dict(a) for a in db.execute(
            "SELECT at, actor, action, detail, approval_status, reason FROM audit_logs WHERE request_id=? ORDER BY id", (r["id"],))]
    return out


def get_view(db, request_id, detail=True):
    r = db.execute("SELECT * FROM approval_requests WHERE id=?", (request_id,)).fetchone()
    if not r:
        raise ApiError("NOT_FOUND", "Approval request not found.", 404)
    return view(db, r, detail=detail)


# ------------------------------------------------------------ housekeeping
def expire_stale(db):
    """Mark overdue pending requests as expired (and unfinished executions as failed). Call inside a transaction."""
    t = now()
    for r in db.execute("SELECT id, requested_by FROM approval_requests WHERE status='pending' AND expires_at < ?", (t,)).fetchall():
        done = db.execute("UPDATE approval_requests SET status='expired', decided_at=datetime('now') "
                          "WHERE id=? AND status='pending'", (r["id"],))
        if done.rowcount:
            audit(db, "system", "APPROVAL_EXPIRED", f"request #{r['id']} timed out without enough approvals",
                  admin_id=r["requested_by"], request_id=r["id"], status="expired")
    for r in db.execute("SELECT id FROM approval_requests WHERE status='executing' AND CAST(strftime('%s',decided_at) AS INTEGER) < ?",
                        (t - EXEC_STUCK_AFTER,)).fetchall():
        db.execute("UPDATE approval_requests SET status='failed', error='Execution was interrupted.' WHERE id=? AND status='executing'", (r["id"],))
        audit(db, "system", "APPROVAL_EXEC_FAILED", f"request #{r['id']} execution was interrupted", request_id=r["id"], status="failed")


def _in_tx(db):
    return transaction_if_needed(db)


# ---------------------------------------------------------------- create
def create_request(db, admin, op_key, raw):
    op = OPS.get(op_key)
    if not op:
        raise ApiError("VALIDATION", "Unknown operation.", 422)
    payload = op.validate(db, raw if isinstance(raw, dict) else {})
    text = _canon(payload)
    with transaction(db):
        expire_stale(db)
        op.precheck(db, payload)
        dup = db.execute("SELECT id FROM approval_requests WHERE op_type=? AND payload_hash=? AND status='pending'",
                         (op.key, _hash(text))).fetchone()
        if dup:
            raise ApiError("DUPLICATE_REQUEST", f"An identical request (#{dup['id']}) is already waiting for approval.", 409,
                           request_id=dup["id"])
        desc = op.describe(db, payload)
        cur = db.execute(
            "INSERT INTO approval_requests(op_type, description, payload_json, payload_hash, required_approvals, requested_by, expires_at) "
            "VALUES (?,?,?,?,?,?,?)", (op.key, desc, text, _hash(text), op.required, admin["id"], now() + ttl()))
        rid = cur.lastrowid
        db.execute("INSERT INTO approval_votes(request_id, admin_id, decision, session_ref) VALUES (?,?,?,?)",
                   (rid, admin["id"], "approve", _hash(admin["sid"])[:12]))
        audit(db, admin["username"], "APPROVAL_REQUESTED", f"#{rid} {desc} (needs {op.required} approvals)",
              admin_id=admin["id"], request_id=rid, status="pending", approvers=[admin["id"]])
    return get_view(db, rid)


def pending_response(v):
    """Body returned by every gated endpoint instead of performing the change directly."""
    return {"pending_approval": True, "request": v,
            "message": f"Request #{v['id']} created. It needs {v['required']} administrators "
                       f"({v['approvals']} so far). The operation has NOT been carried out yet."}


# ------------------------------------------------------------- decisions
def _check_open(db, req_id):
    r = db.execute("SELECT * FROM approval_requests WHERE id=?", (req_id,)).fetchone()
    if not r:
        raise ApiError("NOT_FOUND", "Approval request not found.", 404)
    return r


def approve(db, admin, req_id):
    late = None
    hw = None
    with transaction(db):
        expire_stale(db)
        r = _check_open(db, req_id)
        if r["status"] == "expired":
            late = ApiError("REQUEST_EXPIRED", "This request has expired and can no longer be approved.", 410)
        elif r["status"] != "pending":
            raise ApiError("NOT_PENDING", f"This request is already {r['status']}.", 409)
        else:
            if db.execute("SELECT 1 FROM approval_votes WHERE request_id=? AND admin_id=?", (req_id, admin["id"])).fetchone():
                raise ApiError("ALREADY_APPROVED", "You have already recorded your decision on this request. "
                               "A different administrator must give the next approval.", 409)
            try:
                db.execute("INSERT INTO approval_votes(request_id, admin_id, decision, session_ref) VALUES (?,?,?,?)",
                           (req_id, admin["id"], "approve", _hash(admin["sid"])[:12]))
            except sqlite3.IntegrityError:
                raise ApiError("ALREADY_APPROVED", "You have already recorded your decision on this request.", 409)
            ids = [v["admin_id"] for v in db.execute(
                "SELECT admin_id FROM approval_votes WHERE request_id=? AND decision='approve' ORDER BY id", (req_id,))]
            audit(db, admin["username"], "APPROVAL_GRANTED", f"#{req_id} {r['description']}", admin_id=admin["id"],
                  request_id=req_id, status="pending", approvers=ids)
            if len(ids) >= r["required_approvals"]:
                hw = _claim_and_maybe_run(db, r, ids)
    if late:
        raise late
    if hw:
        _run_hardware(db, hw)
    return get_view(db, req_id)


def reject(db, admin, req_id, reason):
    reason = " ".join(str(reason or "").split())
    if not (3 <= len(reason) <= 200):
        raise ApiError("VALIDATION", "Give a reason for rejecting (3-200 characters).", 422)
    late = None
    with transaction(db):
        expire_stale(db)
        r = _check_open(db, req_id)
        if r["status"] == "expired":
            late = ApiError("REQUEST_EXPIRED", "This request has already expired.", 410)
        elif r["status"] != "pending":
            raise ApiError("NOT_PENDING", f"This request is already {r['status']}.", 409)
        else:
            if r["requested_by"] == admin["id"]:
                raise ApiError("OWN_REQUEST", "You requested this operation. Use Withdraw to cancel it.", 409)
            if db.execute("SELECT 1 FROM approval_votes WHERE request_id=? AND admin_id=?", (req_id, admin["id"])).fetchone():
                raise ApiError("ALREADY_APPROVED", "You have already recorded your decision on this request.", 409)
            db.execute("INSERT INTO approval_votes(request_id, admin_id, decision, reason, session_ref) VALUES (?,?,?,?,?)",
                       (req_id, admin["id"], "reject", reason, _hash(admin["sid"])[:12]))
            done = db.execute("UPDATE approval_requests SET status='rejected', rejection_reason=?, decided_at=datetime('now') "
                              "WHERE id=? AND status='pending'", (reason, req_id))
            if done.rowcount != 1:
                raise ApiError("NOT_PENDING", "This request is no longer pending.", 409)
            ids = [v["admin_id"] for v in db.execute("SELECT admin_id FROM approval_votes WHERE request_id=? AND decision='approve'", (req_id,))]
            audit(db, admin["username"], "APPROVAL_REJECTED", f"#{req_id} {r['description']}", admin_id=admin["id"],
                  request_id=req_id, status="rejected", approvers=ids, reason=reason)
    if late:
        raise late
    return get_view(db, req_id)


def cancel(db, admin, req_id):
    with transaction(db):
        r = _check_open(db, req_id)
        if r["requested_by"] != admin["id"]:
            raise ApiError("FORBIDDEN", "Only the administrator who made the request can withdraw it.", 403)
        done = db.execute("UPDATE approval_requests SET status='cancelled', decided_at=datetime('now') "
                          "WHERE id=? AND status='pending'", (req_id,))
        if done.rowcount != 1:
            raise ApiError("NOT_PENDING", f"This request is already {r['status']}.", 409)
        audit(db, admin["username"], "APPROVAL_CANCELLED", f"#{req_id} {r['description']}", admin_id=admin["id"],
              request_id=req_id, status="cancelled", reason="withdrawn by requester")
    return get_view(db, req_id)


# ------------------------------------------------------------- execution
def _claim_and_maybe_run(db, r, approver_ids):
    """Quorum reached. Claim the request (compare-and-swap) and, for db operations, run it now,
    inside the caller's transaction. Returns hardware work to do after commit, or None."""
    op = OPS.get(r["op_type"])
    if op is None:
        raise ApiError("SERVER_ERROR", "Unknown operation type in request.", 500)
    if _hash(r["payload_json"]) != r["payload_hash"]:
        raise ApiError("TAMPERED", "The stored request does not match its fingerprint. It was NOT executed.", 409)
    try:
        claimed = db.execute("UPDATE approval_requests SET status='executing', decided_at=datetime('now') WHERE id=? AND status='pending'", (r["id"],))
    except sqlite3.IntegrityError as exc:       # the database trigger refused: no quorum, expired or rejected
        raise ApiError("NOT_EXECUTABLE", f"Cannot execute: {exc}", 409)
    if claimed.rowcount != 1:
        raise ApiError("NOT_PENDING", "This request is no longer pending.", 409)
    ctx = {"request_id": r["id"], "requested_by": r["requested_by"], "approver_ids": approver_ids}
    payload = json.loads(r["payload_json"])
    if op.kind == "hardware":
        return {"req": dict(r), "ctx": ctx, "payload": payload, "op": op}
    _finish(db, r["id"], op, payload, ctx)
    return None


def _finish(db, req_id, op, payload, ctx, hardware=False):
    """Run the handler and record the outcome. Inside a transaction for db ops (SAVEPOINT keeps a failed
    handler from leaving half-done changes behind while still recording that it failed)."""
    r = db.execute("SELECT description, requested_by FROM approval_requests WHERE id=?", (req_id,)).fetchone()
    names = _admin_names(db)
    actor = names.get(ctx["requested_by"], "?")
    try:
        if not hardware:
            db.execute("SAVEPOINT op_exec")
        action, detail, result = op.execute(db, payload, ctx)
        if not hardware:
            db.execute("RELEASE op_exec")
    except (ApiError, sqlite3.IntegrityError) as exc:
        if not hardware:
            db.execute("ROLLBACK TO op_exec")
            db.execute("RELEASE op_exec")
        msg = exc.message if isinstance(exc, ApiError) else f"Database refused the change: {exc}"
        with _in_tx(db):
            db.execute("UPDATE approval_requests SET status='failed', error=? WHERE id=? AND status='executing'", (msg, req_id))
            audit(db, actor, "APPROVAL_EXEC_FAILED", f"#{req_id} {r['description']}: {msg}", admin_id=ctx["requested_by"],
                  request_id=req_id, status="failed", approvers=ctx["approver_ids"], reason=msg)
        return
    with _in_tx(db):
        done = db.execute("UPDATE approval_requests SET status='executed', executed_at=datetime('now'), result_json=? "
                          "WHERE id=? AND status='executing'", (json.dumps(result or {}), req_id))
        if done.rowcount != 1:
            raise ApiError("NOT_PENDING", "Execution state changed unexpectedly.", 409)
        audit(db, actor, action, detail, admin_id=ctx["requested_by"], request_id=req_id, status="executed",
              approvers=ctx["approver_ids"])
        audit(db, actor, "APPROVAL_EXECUTED", f"#{req_id} {r['description']}", admin_id=ctx["requested_by"],
              request_id=req_id, status="executed", approvers=ctx["approver_ids"])


def _run_hardware(db, job):
    _finish(db, job["req"]["id"], job["op"], job["payload"], job["ctx"], hardware=True)
