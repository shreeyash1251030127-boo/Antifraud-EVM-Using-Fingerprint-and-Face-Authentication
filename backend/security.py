"""Shared helpers: JSON responses, auth guard, CSRF, validation, rate limit."""
import datetime
import hashlib
import re
import secrets
import threading
import time
from functools import wraps

from flask import g, jsonify, session

from database import get_db, transaction_if_needed


class ApiError(Exception):
    def __init__(self, code, message, status=400, **extra):
        super().__init__(message)
        self.code, self.message, self.status, self.extra = code, message, status, extra


def ok(**data):
    return jsonify({"ok": True, **data})


def ensure_csrf():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(24)
    return session["csrf"]


def current_admin(db=None):
    """The signed-in administrator, validated against the SERVER-SIDE session register.
    A copied/old cookie, a logged-out session, an idle session or a disabled account all fail here."""
    from flask import current_app
    sid, aid = session.get("sid"), session.get("admin_id")
    if not sid or not aid:
        return None
    db = db or get_db()
    now = int(time.time())
    idle = current_app.config.get("ADMIN_IDLE_TIMEOUT", 900)
    row = db.execute(
        "SELECT a.id, a.username, a.display_name, s.sid, s.last_seen FROM admin_sessions s JOIN admins a ON a.id=s.admin_id "
        "WHERE s.sid=? AND s.admin_id=? AND s.revoked_at IS NULL AND s.expires_at>? AND s.last_seen>? AND a.is_active=1",
        (sid, aid, now, now - idle)).fetchone()
    if row and now - row["last_seen"] > 20:
        db.execute("UPDATE admin_sessions SET last_seen=? WHERE sid=?", (now, sid))
    return row


def admin_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        row = current_admin()
        if not row:
            session.pop("admin_id", None)
            session.pop("sid", None)
            raise ApiError("AUTH_REQUIRED", "Please sign in as administrator.", 401)
        g.admin = row
        return fn(*a, **kw)
    return wrapper


def is_admin():
    return current_admin() is not None


def clean_text(value, label, min_len=1, max_len=80, pattern=None):
    if not isinstance(value, str):
        raise ApiError("VALIDATION", f"{label} is required.", 422)
    value = " ".join(value.split())
    if not (min_len <= len(value) <= max_len):
        raise ApiError("VALIDATION", f"{label} must be {min_len}-{max_len} characters.", 422)
    if pattern and not re.fullmatch(pattern, value):
        raise ApiError("VALIDATION", f"{label} contains characters that are not allowed.", 422)
    return value


def as_int(value, label):
    try:
        if isinstance(value, bool):
            raise ValueError
        return int(value)
    except (TypeError, ValueError):
        raise ApiError("VALIDATION", f"{label} must be a number.", 422)


def check_password_strength(pw):
    if not isinstance(pw, str) or len(pw) < 8:
        raise ApiError("WEAK_PASSWORD", "Password must be at least 8 characters.", 422)
    if not (re.search(r"[A-Za-z]", pw) and re.search(r"\d", pw)):
        raise ApiError("WEAK_PASSWORD", "Password needs letters and numbers.", 422)


class LoginLimiter:
    """5 failed sign-ins in 5 minutes lock that username+address for 5 minutes."""
    def __init__(self, limit=5, window=300):
        self.limit, self.window, self.fails, self.lock = limit, window, {}, threading.Lock()

    def _recent(self, key):
        now = time.time()
        self.fails[key] = [t for t in self.fails.get(key, []) if now - t < self.window]
        return self.fails[key]

    def blocked(self, key):
        with self.lock:
            return len(self._recent(key)) >= self.limit

    def record(self, key):
        with self.lock:
            self._recent(key).append(time.time())

    def clear(self, key):
        with self.lock:
            self.fails.pop(key, None)


_AUDIT_FIELDS = ("at", "actor", "action", "detail", "admin_id", "request_id", "approval_status", "approver_ids", "reason")


def _audit_hash(prev, row):
    text = "|".join([prev or "GENESIS"] + ["" if row[k] is None else str(row[k]) for k in _AUDIT_FIELDS])
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def audit(db, actor, action, detail="", *, admin_id=None, request_id=None, status=None, approvers=None, reason=None):
    """Append one entry to the audit log. Entries are hash-chained (each hash covers the previous
    one) and the table is append-only at database level, so edits are detectable and, via the
    application, impossible. `approvers` is a list of administrator ids."""
    row = {"at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
           "actor": actor, "action": action, "detail": detail, "admin_id": admin_id, "request_id": request_id,
           "approval_status": status, "approver_ids": ",".join(str(a) for a in approvers) if approvers else None,
           "reason": reason}
    with transaction_if_needed(db):      # the chain head must be read and extended under one write lock
        prev = db.execute("SELECT entry_hash FROM audit_logs WHERE entry_hash IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
        prev = prev[0] if prev else None
        db.execute("INSERT INTO audit_logs(at,actor,action,detail,admin_id,request_id,approval_status,approver_ids,reason,"
                   "prev_hash,entry_hash) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                   (*[row[k] for k in _AUDIT_FIELDS], prev or "GENESIS", _audit_hash(prev, row)))


def verify_audit_chain(db):
    """Recompute the hash chain. Returns {ok, checked, first_bad_id}. Rows written before the upgrade have no hash."""
    prev, checked = None, 0
    for r in db.execute("SELECT * FROM audit_logs WHERE entry_hash IS NOT NULL ORDER BY id"):
        if r["prev_hash"] != (prev or "GENESIS") or r["entry_hash"] != _audit_hash(prev, r):
            return {"ok": False, "checked": checked, "first_bad_id": r["id"]}
        prev, checked = r["entry_hash"], checked + 1
    return {"ok": True, "checked": checked, "first_bad_id": None}
