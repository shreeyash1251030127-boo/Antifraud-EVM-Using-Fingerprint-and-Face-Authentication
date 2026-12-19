import json
import logging
import math
import re
import sqlite3

from flask import Blueprint, Response, current_app, g, request

from database import backup_db, get_db
from routes.election import results_payload
from security import ApiError, admin_required, audit, ok
from services import approvals, csv_service

bp = Blueprint("system", __name__, url_prefix="/api")
log = logging.getLogger("evm.events")
_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,24}")
_TYPE_RE = re.compile(r"[A-Z0-9_]{2,32}")
_STATUS_RE = re.compile(r"[^A-Za-z0-9_ .:-]")


def event_sink_factory(db_path):
    """Called by the serial bridge for each 'log' line the Arduino sends over USB.
    Every valid event is stored in SQLite; malformed ones are logged and skipped."""
    from database import connect

    def sink(msg):
        eid = str(msg.get("event_id", "")).strip()
        etype = str(msg.get("event_type", "")).strip().upper()
        if not _ID_RE.fullmatch(eid) or not _TYPE_RE.fullmatch(etype):
            log.warning("Ignored malformed hardware event: %r", msg)
            return
        fid = msg.get("fingerprint_id")
        fid = fid if isinstance(fid, int) and not isinstance(fid, bool) and 0 <= fid <= 1000 else None
        try:
            elapsed = float(msg.get("elapsed_seconds", 0) or 0)
        except (TypeError, ValueError):
            elapsed = 0.0
        if not math.isfinite(elapsed) or elapsed < 0:
            elapsed = 0.0
        status = _STATUS_RE.sub("", str(msg.get("status", "")))[:40]
        conn = connect(db_path)
        try:
            conn.execute(
                "INSERT INTO hardware_events(event_id,event_type,fingerprint_id,status,elapsed_seconds) VALUES (?,?,?,?,?)",
                (eid, etype, fid, status, elapsed))
        finally:
            conn.close()
    return sink


def _events(db, limit=15):
    return [dict(r) for r in db.execute(
        "SELECT event_id,event_type,fingerprint_id,status,elapsed_seconds,recorded_at "
        "FROM hardware_events ORDER BY id DESC LIMIT ?", (limit,))]


@bp.get("/hardware/status")
def hardware_status_public():
    s = current_app.bridge.snapshot()
    face = current_app.face.status()
    return ok(arduino=s["connected"], sensor=bool(s["connected"] and s["sensor_ok"]),
              face_engine=face["ready"])


def ward_breakdown(db):
    """Turnout per ward (counts only - never who voted for whom)."""
    rows = db.execute(
        "SELECT w.id, w.name, w.ward_number, "
        " (SELECT COUNT(*) FROM voters v WHERE v.ward_id=w.id AND v.is_active=1) AS voters, "
        " (SELECT COUNT(*) FROM voters v WHERE v.ward_id=w.id AND v.has_voted=1) AS voted, "
        " (SELECT COUNT(*) FROM candidates c WHERE c.ward_id=w.id AND c.is_active=1) AS candidates, "
        " (SELECT COUNT(*) FROM ballots b JOIN candidates c ON c.id=b.candidate_id WHERE c.ward_id=w.id) AS ballots "
        "FROM wards w ORDER BY w.ward_number").fetchall()
    return [dict(r) for r in rows]


def station_breakdown(db):
    rows = db.execute(
        "SELECT s.id, s.station_code, s.name, s.is_active, w.name AS ward_name, w.ward_number, "
        " (SELECT COUNT(*) FROM voter_participation p WHERE p.polling_station_id=s.id) AS votes_cast, "
        " (SELECT COUNT(*) FROM voter_participation p JOIN voters v ON v.id=p.voter_id "
        "   WHERE p.polling_station_id=s.id AND v.ward_id<>s.ward_id) AS inter_ward_votes "
        "FROM polling_stations s JOIN wards w ON w.id=s.ward_id ORDER BY w.ward_number, s.id").fetchall()
    return [dict(r) for r in rows]


@bp.get("/wards")
@admin_required
def wards():
    db = get_db()
    return ok(wards=ward_breakdown(db), stations=station_breakdown(db))


@bp.get("/dashboard/stats")
@admin_required
def stats():
    db = get_db()
    q = lambda sql: db.execute(sql).fetchone()[0]
    el = db.execute("SELECT * FROM election WHERE id=1").fetchone()
    eligible = q("SELECT COUNT(*) FROM voters WHERE is_active=1 AND is_eligible=1")
    cast = q("SELECT COUNT(*) FROM ballots")
    s = current_app.bridge.snapshot()
    return ok(
        election={"name": el["name"], "status": el["status"], "live_results": bool(el["live_results"])},
        voters_total=q("SELECT COUNT(*) FROM voters"),
        voters_active=q("SELECT COUNT(*) FROM voters WHERE is_active=1"),
        eligible=eligible,
        face_enrolled=q("SELECT COUNT(*) FROM face_references f JOIN voters v ON v.id=f.voter_id WHERE v.is_active=1"),
        fingerprint_enrolled=q("SELECT COUNT(*) FROM voters WHERE is_active=1 AND fingerprint_template_id IS NOT NULL"),
        fully_enrolled=q("SELECT COUNT(*) FROM voters v JOIN face_references f ON f.voter_id=v.id "
                         "WHERE v.is_active=1 AND v.is_eligible=1 AND v.fingerprint_template_id IS NOT NULL"),
        votes_cast=cast, remaining=q("SELECT COUNT(*) FROM voters WHERE is_active=1 AND is_eligible=1 AND has_voted=0"),
        candidates=q("SELECT COUNT(*) FROM candidates WHERE is_active=1"),
        recent_events=_events(db, 6),
        hardware={"arduino": s["connected"], "port": s["port"], "sensor": bool(s["connected"] and s["sensor_ok"]), "error": s["last_error"]},
        face_engine=current_app.face.status(),
        results=results_payload(db),
        wards=ward_breakdown(db), stations=station_breakdown(db),
        inter_ward_votes=q("SELECT COUNT(*) FROM voter_participation p JOIN voters v ON v.id=p.voter_id "
                           "JOIN polling_stations s ON s.id=p.polling_station_id WHERE s.ward_id<>v.ward_id"),
        approvals={"pending": q("SELECT COUNT(*) FROM approval_requests WHERE status IN ('pending','executing')"),
                   "approved": q("SELECT COUNT(*) FROM approval_requests WHERE status='executed'"),
                   "rejected": q("SELECT COUNT(*) FROM approval_requests WHERE status IN ('rejected','cancelled')")},
        admins_total=q("SELECT COUNT(*) FROM admins"),
        voters_without_ward=q("SELECT COUNT(*) FROM voters WHERE is_active=1 AND ward_id IS NULL"),
    )


@bp.get("/system/status")
@admin_required
def system_status():
    db = get_db()
    snap = current_app.bridge.snapshot()
    try:
        db.execute("SELECT 1").fetchone()
        db_ok, db_msg = True, "Connected"
    except sqlite3.Error as exc:
        db_ok, db_msg = False, str(exc)
    ballots = db.execute("SELECT COUNT(*) FROM ballots").fetchone()[0]
    voted = db.execute("SELECT COUNT(*) FROM voters WHERE has_voted=1").fetchone()[0]
    parts = db.execute("SELECT COUNT(*) FROM voter_participation").fetchone()[0]
    return ok(
        serial=snap, ports=current_app.bridge.list_ports(), face=current_app.face.status(),
        database={"ok": db_ok, "message": db_msg, "path": str(current_app.config["DB_PATH"])},
        integrity={"ballots": ballots, "voters_marked_voted": voted, "participation_records": parts,
                   "consistent": ballots == voted == parts},
        backups=sorted(p.name for p in current_app.config["BACKUP_DIR"].glob("*.db"))[-5:],
    )


@bp.post("/system/serial")
@admin_required
def serial_config():
    """Changing the Arduino port is a critical system setting: needs 2 administrators."""
    v = approvals.create_request(get_db(), g.admin, "system.serial_port", request.get_json(silent=True) or {})
    return ok(**approvals.pending_response(v)), 202


@bp.post("/system/backup")
@admin_required
def backup():
    dst = backup_db(current_app.config["DB_PATH"], current_app.config["BACKUP_DIR"])
    audit(get_db(), g.admin["username"], "BACKUP", dst.name, admin_id=g.admin["id"])
    return ok(file=dst.name)


@bp.get("/system/events")
@admin_required
def events():
    db = get_db()
    audit_rows = [dict(r) for r in db.execute("SELECT at,actor,action,detail,request_id,approval_status,reason FROM audit_logs ORDER BY id DESC LIMIT 60")]
    return ok(events=_events(db, 60), audit=audit_rows)


@bp.get("/logs/export")
@admin_required
def logs_export():
    body = csv_service.export_events(get_db())
    return Response(body, mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=hardware_events.csv"})
