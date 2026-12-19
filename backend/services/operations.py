"""The sensitive operations that need several administrators (see services/approvals.py).

Each operation has: validate (normalise the request), precheck (can it be done right now?),
describe (one human-readable line), execute (do it; runs only after quorum).
Approval levels:  everything 2-of-3, except election.reset which needs 3-of-3.
"""
import json
import re
import sqlite3

from flask import current_app

from security import ApiError, as_int, clean_text
from services.approvals import Operation, register
from services.flow import election

NAME_RE = r"[\w .'\-]+"


# ------------------------------------------------------------- helpers
def _ward(db, raw, required=True):
    """Resolve a ward from ward_id, or from a name/number ('Ward 3', '3')."""
    if raw.get("ward_id") not in (None, ""):
        row = db.execute("SELECT * FROM wards WHERE id=?", (as_int(raw["ward_id"], "Ward"),)).fetchone()
    elif str(raw.get("ward", "") or "").strip():
        t = str(raw["ward"]).strip()
        m = re.fullmatch(r"(?:ward\s*)?(\d+)", t, re.I)
        row = db.execute("SELECT * FROM wards WHERE ward_number=?", (int(m.group(1)),)).fetchone() if m else \
            db.execute("SELECT * FROM wards WHERE lower(name)=lower(?)", (t,)).fetchone()
    else:
        row = None
        if required:
            raise ApiError("VALIDATION", "Choose the voter's / candidate's registered ward.", 422)
        return None
    if not row:
        raise ApiError("VALIDATION", "That ward does not exist.", 422)
    return row


def _need_setup(db):
    if election(db)["status"] != "setup":
        raise ApiError("ELECTION_LOCKED", "This can only be changed before the election opens.", 409)


def _candidate(db, cid):
    row = db.execute("SELECT * FROM candidates WHERE id=?", (cid,)).fetchone()
    if not row:
        raise ApiError("NOT_FOUND", "Candidate not found.", 404)
    return row


def _voter(db, vid):
    row = db.execute("SELECT * FROM voters WHERE id=?", (vid,)).fetchone()
    if not row:
        raise ApiError("NOT_FOUND", "Voter not found.", 404)
    return row


def _cand_fields(raw, cur=None):
    cur = cur or {}
    name = clean_text(raw.get("name", cur.get("name")), "Candidate name", 2, 60, NAME_RE)
    party = raw.get("party", cur.get("party", "")) or ""
    party = clean_text(party, "Party / group", 1, 60, r"[\w .'\-&]+") if party else ""
    symbol = " ".join(str(raw.get("symbol", cur.get("symbol", "")) or "").split())[:6]
    color = str(raw.get("color", cur.get("color", "#1B3463")) or "#1B3463")
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
        raise ApiError("VALIDATION", "Colour must look like #1B3463.", 422)
    return {"name": name, "party": party, "symbol": symbol, "color": color}


def _no_dup_candidate(db, ward_id, name, exclude=None):
    if db.execute("SELECT 1 FROM candidates WHERE ward_id=? AND name=? AND id IS NOT ?", (ward_id, name, exclude)).fetchone():
        raise ApiError("DUPLICATE", "A candidate with this name already exists in that ward.", 409)


def _wname(db, wid):
    r = db.execute("SELECT name FROM wards WHERE id=?", (wid,)).fetchone()
    return r["name"] if r else "no ward"


# ------------------------------------------------------------ candidates
def cand_add_validate(db, raw):
    f = _cand_fields(raw)
    f["ward_id"] = _ward(db, raw)["id"]
    return f


def cand_add_pre(db, p):
    _need_setup(db)
    _no_dup_candidate(db, p["ward_id"], p["name"])


def cand_add_exec(db, p, ctx):
    cand_add_pre(db, p)      # conditions may have changed while the request waited for approval
    cur = db.execute("INSERT INTO candidates(name,party,symbol,color,ward_id) VALUES (?,?,?,?,?)",
                     (p["name"], p["party"], p["symbol"], p["color"], p["ward_id"]))
    return "CANDIDATE_ADDED", p["name"], {"candidate_id": cur.lastrowid}


register(Operation("candidate.add", "Add candidate", 2, cand_add_validate, cand_add_pre,
                   lambda db, p: f"Add candidate '{p['name']}' to {_wname(db, p['ward_id'])}", cand_add_exec))


def cand_upd_validate(db, raw):
    cid = as_int(raw.get("candidate_id"), "Candidate")
    cur = _candidate(db, cid)
    f = _cand_fields(raw, dict(cur))
    f["candidate_id"] = cid
    f["is_active"] = bool(raw.get("is_active", cur["is_active"]))
    return f


def cand_upd_pre(db, p):
    _need_setup(db)
    cur = _candidate(db, p["candidate_id"])
    _no_dup_candidate(db, cur["ward_id"], p["name"], exclude=cur["id"])


def cand_upd_exec(db, p, ctx):
    cur = _candidate(db, p["candidate_id"])
    _need_setup(db)
    _no_dup_candidate(db, cur["ward_id"], p["name"], exclude=cur["id"])
    db.execute("UPDATE candidates SET name=?,party=?,symbol=?,color=?,is_active=? WHERE id=?",
               (p["name"], p["party"], p["symbol"], p["color"], int(p["is_active"]), p["candidate_id"]))
    return "CANDIDATE_UPDATED", p["name"], {"candidate_id": p["candidate_id"]}


register(Operation("candidate.update", "Modify candidate", 2, cand_upd_validate, cand_upd_pre,
                   lambda db, p: f"Modify candidate #{p['candidate_id']} -> '{p['name']}'"
                                 f"{'' if p['is_active'] else ' (hidden from ballot)'}", cand_upd_exec))


def cand_del_validate(db, raw):
    cid = as_int(raw.get("candidate_id"), "Candidate")
    _candidate(db, cid)
    return {"candidate_id": cid}


def cand_del_pre(db, p):
    _need_setup(db)
    _candidate(db, p["candidate_id"])


def cand_del_exec(db, p, ctx):
    cur = _candidate(db, p["candidate_id"])
    _need_setup(db)
    db.execute("DELETE FROM candidates WHERE id=?", (p["candidate_id"],))
    return "CANDIDATE_DELETED", cur["name"], {}


register(Operation("candidate.delete", "Delete candidate", 2, cand_del_validate, cand_del_pre,
                   lambda db, p: f"Delete candidate '{_candidate(db, p['candidate_id'])['name']}' "
                                 f"({_wname(db, _candidate(db, p['candidate_id'])['ward_id'])})", cand_del_exec))


# ---------------------------------------------------------------- voters
def voter_add_validate(db, raw):
    name = clean_text(raw.get("full_name"), "Full name", 2, 80, NAME_RE)
    ward = _ward(db, raw)
    code = str(raw.get("voter_code", "") or "").strip().upper()
    if code:
        clean_text(code, "Voter ID", 3, 16, r"[A-Z0-9-]+")
    return {"full_name": name, "ward_id": ward["id"], "voter_code": code, "is_eligible": raw.get("is_eligible") is not False}


def voter_add_pre(db, p):
    if p["voter_code"] and db.execute("SELECT 1 FROM voters WHERE voter_code=?", (p["voter_code"],)).fetchone():
        raise ApiError("DUPLICATE", f"Voter ID {p['voter_code']} already exists.", 409)


def voter_add_exec(db, p, ctx):
    voter_add_pre(db, p)
    code = p["voter_code"]
    if not code:
        n = db.execute("SELECT COALESCE(MAX(id),0) m FROM voters").fetchone()["m"] + 1
        while db.execute("SELECT 1 FROM voters WHERE voter_code=?", (f"EVM{n:04d}",)).fetchone():
            n += 1
        code = f"EVM{n:04d}"
    cur = db.execute("INSERT INTO voters(voter_code, full_name, ward, ward_id, is_eligible) VALUES (?,?,?,?,?)",
                     (code, p["full_name"], _wname(db, p["ward_id"]), p["ward_id"], int(p["is_eligible"])))
    return "VOTER_ADDED", code, {"voter_id": cur.lastrowid, "voter_code": code}


register(Operation("voter.add", "Add voter", 2, voter_add_validate, voter_add_pre,
                   lambda db, p: f"Register voter '{p['full_name']}' in {_wname(db, p['ward_id'])}"
                                 f"{'' if p['is_eligible'] else ' (not eligible)'}", voter_add_exec))


def voter_upd_validate(db, raw):
    vid = as_int(raw.get("voter_id"), "Voter")
    cur = _voter(db, vid)
    ward = _ward(db, raw, required=False) if (raw.get("ward_id") not in (None, "") or str(raw.get("ward", "") or "").strip()) else None
    return {"voter_id": vid,
            "full_name": clean_text(raw.get("full_name", cur["full_name"]), "Full name", 2, 80, NAME_RE),
            "ward_id": ward["id"] if ward else cur["ward_id"],
            "is_eligible": bool(raw.get("is_eligible", cur["is_eligible"])),
            "is_active": bool(raw.get("is_active", cur["is_active"]))}


def _ward_change_ok(db, cur, new_ward):
    if new_ward != cur["ward_id"] and cur["ward_id"] is not None:
        if cur["has_voted"] or election(db)["status"] != "setup":
            raise ApiError("WARD_LOCKED", "A voter's registered ward is permanent once voting has opened.", 409)


def voter_upd_pre(db, p):
    _ward_change_ok(db, _voter(db, p["voter_id"]), p["ward_id"])


def voter_upd_exec(db, p, ctx):
    cur = _voter(db, p["voter_id"])
    _ward_change_ok(db, cur, p["ward_id"])
    db.execute("UPDATE voters SET full_name=?, ward_id=?, ward=?, is_eligible=?, is_active=? WHERE id=?",
               (p["full_name"], p["ward_id"], _wname(db, p["ward_id"]) if p["ward_id"] else cur["ward"],
                int(p["is_eligible"]), int(p["is_active"]), p["voter_id"]))
    return "VOTER_UPDATED", cur["voter_code"], {"voter_id": p["voter_id"]}


def voter_upd_desc(db, p):
    cur = _voter(db, p["voter_id"])
    bits = []
    if p["full_name"] != cur["full_name"]:
        bits.append(f"name -> '{p['full_name']}'")
    if p["ward_id"] != cur["ward_id"]:
        bits.append(f"ward -> {_wname(db, p['ward_id'])}")
    if p["is_eligible"] != bool(cur["is_eligible"]):
        bits.append("eligible" if p["is_eligible"] else "NOT eligible")
    if p["is_active"] != bool(cur["is_active"]):
        bits.append("re-activate" if p["is_active"] else "deactivate")
    return f"Modify voter {cur['voter_code']}: " + (", ".join(bits) or "no visible change")


register(Operation("voter.update", "Modify voter", 2, voter_upd_validate, voter_upd_pre, voter_upd_desc, voter_upd_exec))


# -------------------------------------------------------------- biometrics
def bio_validate(db, raw):
    vid = as_int(raw.get("voter_id"), "Voter")
    _voter(db, vid)
    return {"voter_id": vid}


def bio_pre(db, p):
    v = _voter(db, p["voter_id"])
    has_face = db.execute("SELECT 1 FROM face_references WHERE voter_id=?", (p["voter_id"],)).fetchone()
    if not has_face and v["fingerprint_template_id"] is None:
        raise ApiError("NOT_ENROLLED", "This voter has no biometrics enrolled.", 409)
    if v["has_voted"]:
        raise ApiError("ALREADY_VOTED", "This voter has already voted; their biometrics cannot be reset.", 409)


def bio_exec(db, p, ctx):
    from database import transaction
    v = _voter(db, p["voter_id"])
    tid = v["fingerprint_template_id"]
    if tid is not None:
        bridge = current_app.bridge
        good, msg = bridge.sensor_ready(fresh=True)
        if not good:
            raise ApiError("HARDWARE_UNAVAILABLE", msg, 503)
        job = bridge.submit(f"DELETE {tid}", owner="admin", wait=True)
        if job.status != "done" or not (job.result or {}).get("ok"):
            raise ApiError("HARDWARE_ERROR", job.error or "The sensor could not delete the template.", 502)
    with transaction(db):
        db.execute("DELETE FROM face_references WHERE voter_id=?", (p["voter_id"],))
        db.execute("UPDATE voters SET fingerprint_template_id=NULL WHERE id=?", (p["voter_id"],))
    return "BIOMETRICS_RESET", v["voter_code"], {"voter_id": p["voter_id"]}


register(Operation("voter.biometric_reset", "Reset voter biometrics", 2, bio_validate, bio_pre,
                   lambda db, p: f"Delete the enrolled face and fingerprint of voter {_voter(db, p['voter_id'])['voter_code']} "
                                 "so they can be enrolled again", bio_exec, kind="hardware"))


# ------------------------------------------------------------- election
def _ready_checks(db):
    if db.execute("SELECT COUNT(*) c FROM candidates WHERE is_active=1").fetchone()["c"] < 2:
        raise ApiError("NOT_READY", "Add at least 2 candidates before opening the election.", 409)
    short = db.execute(
        "SELECT w.name FROM wards w WHERE EXISTS (SELECT 1 FROM voters v WHERE v.ward_id=w.id AND v.is_active=1 AND v.is_eligible=1) "
        "AND (SELECT COUNT(*) FROM candidates c WHERE c.ward_id=w.id AND c.is_active=1) < 2 ORDER BY w.ward_number").fetchall()
    if short:
        raise ApiError("NOT_READY", "These wards have voters but fewer than 2 candidates: " + ", ".join(r["name"] for r in short) + ".", 409)
    ready = db.execute("SELECT COUNT(*) c FROM voters v JOIN face_references f ON f.voter_id=v.id "
                       "WHERE v.is_active=1 AND v.is_eligible=1 AND v.ward_id IS NOT NULL "
                       "AND v.fingerprint_template_id IS NOT NULL").fetchone()["c"]
    if ready < 1:
        raise ApiError("NOT_READY", "Enrol at least one eligible voter (ward, face and fingerprint) first.", 409)


def el_open_pre(db, p):
    if election(db)["status"] != "setup":
        raise ApiError("BAD_STATE", "Only an election in setup can be opened.", 409)
    _ready_checks(db)


def el_open_exec(db, p, ctx):
    el_open_pre(db, p)
    db.execute("UPDATE election SET status='open', updated_at=datetime('now') WHERE id=1")
    return "ELECTION_OPEN", "", {}


register(Operation("election.open", "Start election", 2, lambda db, r: {}, el_open_pre,
                   lambda db, p: "Open voting in all wards", el_open_exec))


def el_close_pre(db, p):
    if election(db)["status"] != "open":
        raise ApiError("BAD_STATE", "Only an open election can be closed.", 409)


def el_close_exec(db, p, ctx):
    el_close_pre(db, p)
    db.execute("UPDATE election SET status='closed', updated_at=datetime('now') WHERE id=1")
    db.execute("UPDATE vote_sessions SET status='cancelled' WHERE status IN ('verifying','authorized')")
    return "ELECTION_CLOSE", "", {}


register(Operation("election.close", "End election", 2, lambda db, r: {}, el_close_pre,
                   lambda db, p: "Close voting and publish results", el_close_exec))


def el_reset_validate(db, raw):
    if raw.get("confirm") != "RESET":
        raise ApiError("VALIDATION", "Type RESET to confirm.", 422)
    return {"confirm": "RESET"}


def el_reset_exec(db, p, ctx):
    db.execute("DELETE FROM ballots")
    db.execute("DELETE FROM vote_sessions")
    db.execute("DELETE FROM voter_participation")
    db.execute("UPDATE voters SET has_voted=0")
    db.execute("UPDATE election SET status='setup', live_results=0, updated_at=datetime('now') WHERE id=1")
    return "ELECTION_RESET", "", {}


register(Operation("election.reset", "Reset election data", 3, el_reset_validate, lambda db, p: None,
                   lambda db, p: "RESET the election: delete ALL ballots and voting records, every voter may vote again",
                   el_reset_exec))


def el_settings_validate(db, raw):
    el = election(db)
    return {"name": clean_text(raw.get("name", el["name"]), "Election name", 3, 80, r"[\w .,'()&\-]+"),
            "live_results": bool(raw.get("live_results", el["live_results"]))}


def el_settings_exec(db, p, ctx):
    db.execute("UPDATE election SET name=?, live_results=?, updated_at=datetime('now') WHERE id=1",
               (p["name"], int(p["live_results"])))
    return "ELECTION_SETTINGS", p["name"], {}


register(Operation("election.settings", "Change election settings", 2, el_settings_validate, lambda db, p: None,
                   lambda db, p: f"Set election name '{p['name']}', live results {'ON' if p['live_results'] else 'OFF'}",
                   el_settings_exec))


# ------------------------------------------------------------ system settings
def serial_validate(db, raw):
    port = str(raw.get("port", "")).strip()
    if (port and not (port.upper().startswith("COM") or port.startswith("/dev/"))) or len(port) > 40:
        raise ApiError("VALIDATION", "Port should look like COM3.", 422)
    return {"port": port}


def serial_exec(db, p, ctx):
    current_app.bridge.reconnect(p["port"])
    try:
        current_app.config["SETTINGS_FILE"].write_text(json.dumps({"serial_port": p["port"]}))
    except OSError:
        pass
    return "SERIAL_PORT_SET", p["port"] or "auto", {}


register(Operation("system.serial_port", "Change Arduino serial port", 2, serial_validate, lambda db, p: None,
                   lambda db, p: f"Use serial port '{p['port'] or 'auto-detect'}'", serial_exec))


def erase_validate(db, raw):
    if raw.get("confirm") != "ERASE":
        raise ApiError("VALIDATION", "Type ERASE to confirm.", 422)
    return {"confirm": "ERASE"}


def erase_exec(db, p, ctx):
    from database import transaction
    bridge = current_app.bridge
    good, msg = bridge.sensor_ready(fresh=True)
    if not good:
        raise ApiError("HARDWARE_UNAVAILABLE", msg, 503)
    job = bridge.submit("EMPTY", owner="admin", wait=True)
    if job.status != "done" or not (job.result or {}).get("ok"):
        raise ApiError("HARDWARE_ERROR", job.error or "The sensor could not be erased.", 502)
    with transaction(db):
        db.execute("UPDATE voters SET fingerprint_template_id=NULL")
    return "SENSOR_ERASED", "all templates", {}


register(Operation("system.erase_sensor", "Erase fingerprint sensor", 2, erase_validate, lambda db, p: None,
                   lambda db, p: "ERASE every fingerprint stored in the R307S sensor", erase_exec, kind="hardware"))
