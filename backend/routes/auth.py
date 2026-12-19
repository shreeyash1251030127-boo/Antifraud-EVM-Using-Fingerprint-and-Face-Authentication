import secrets
import time

from flask import Blueprint, current_app, g, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from database import get_db, transaction
from security import (ApiError, LoginLimiter, admin_required, audit, check_password_strength,
                      current_admin, ensure_csrf, ok)

bp = Blueprint("auth", __name__, url_prefix="/api/auth")
limiter = LoginLimiter()


def admin_dict(a):
    return {"id": a["id"], "username": a["username"], "display_name": a["display_name"] or a["username"]}


@bp.get("/me")
def me():
    token = ensure_csrf()
    a = current_admin()
    return ok(authenticated=bool(a), username=a["username"] if a else None,
              admin=admin_dict(a) if a else None, csrf_token=token,
              idle_timeout=current_app.config["ADMIN_IDLE_TIMEOUT"])


@bp.post("/login")
def login():
    data = request.get_json(silent=True) or {}
    username = str(data.get("username", "")).strip()[:40]
    password = str(data.get("password", ""))
    if not username or not password:
        raise ApiError("VALIDATION", "Enter both username and password.", 422)
    key = f"{username.lower()}|{request.remote_addr}"
    if limiter.blocked(key):
        raise ApiError("LOCKED", "Too many failed attempts. Wait 5 minutes and try again.", 429)
    db = get_db()
    row = db.execute("SELECT * FROM admins WHERE username=?", (username,)).fetchone()
    if not row or not row["is_active"] or not check_password_hash(row["password_hash"], password):
        limiter.record(key)
        audit(db, username or "?", "LOGIN_FAILED", request.remote_addr or "")
        raise ApiError("BAD_CREDENTIALS", "Wrong username or password.", 401)
    limiter.clear(key)
    old = session.get("sid")
    session.clear()
    session.permanent = True
    sid, now = secrets.token_urlsafe(32), int(time.time())
    with transaction(db):
        # one live session per administrator: a new sign-in ends every earlier one (no shared sessions)
        db.execute("UPDATE admin_sessions SET revoked_at=? WHERE admin_id=? AND revoked_at IS NULL", (now, row["id"]))
        db.execute("UPDATE admin_sessions SET revoked_at=? WHERE sid=? AND revoked_at IS NULL", (now, old or ""))
        db.execute("INSERT INTO admin_sessions(sid, admin_id, created_at, last_seen, expires_at, ip) VALUES (?,?,?,?,?,?)",
                   (sid, row["id"], now, now, now + int(current_app.config["PERMANENT_SESSION_LIFETIME"]), request.remote_addr or ""))
        db.execute("UPDATE admins SET last_login_at=datetime('now') WHERE id=?", (row["id"],))
        audit(db, row["username"], "LOGIN", "", admin_id=row["id"])
    session["admin_id"], session["sid"] = row["id"], sid
    token = ensure_csrf()
    return ok(username=row["username"], admin=admin_dict(row), csrf_token=token)


@bp.post("/logout")
def logout():
    sid, aid = session.get("sid"), session.get("admin_id")
    if sid:
        db = get_db()
        done = db.execute("UPDATE admin_sessions SET revoked_at=? WHERE sid=? AND revoked_at IS NULL", (int(time.time()), sid))
        if done.rowcount and aid:
            r = db.execute("SELECT username FROM admins WHERE id=?", (aid,)).fetchone()
            audit(db, r["username"] if r else "admin", "LOGOUT", "", admin_id=aid)
    session.clear()
    return ok()


@bp.post("/change-password")
@admin_required
def change_password():
    data = request.get_json(silent=True) or {}
    db = get_db()
    row = db.execute("SELECT * FROM admins WHERE id=?", (g.admin["id"],)).fetchone()
    if not check_password_hash(row["password_hash"], str(data.get("current_password", ""))):
        raise ApiError("BAD_CREDENTIALS", "Current password is wrong.", 401)
    new = data.get("new_password", "")
    check_password_strength(new)
    with transaction(db):
        db.execute("UPDATE admins SET password_hash=? WHERE id=?", (generate_password_hash(new), row["id"]))
        db.execute("UPDATE admin_sessions SET revoked_at=? WHERE admin_id=? AND sid<>? AND revoked_at IS NULL",
                   (int(time.time()), row["id"], g.admin["sid"]))
        audit(db, row["username"], "PASSWORD_CHANGED", "", admin_id=row["id"])
    return ok()
