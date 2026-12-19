"""Smart EVM - Flask application (educational prototype)."""
import atexit
import logging
import secrets
import sqlite3

from flask import Flask, jsonify, request, send_from_directory, session
from werkzeug.exceptions import HTTPException
from werkzeug.security import generate_password_hash

import database
from config import load_config
from face_verification import FaceService
from security import ApiError, ensure_csrf
from serial_bridge import SerialBridge


def create_app(overrides=None):
    cfg = load_config(overrides)
    app = Flask(__name__, static_folder=str(cfg["ROOT"] / "frontend"), static_url_path="")
    app.config.update(cfg)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

    database.init_db(cfg["DB_PATH"], logging.getLogger("evm.db").warning)
    _bootstrap_admins(app)
    app.teardown_appcontext(database.close_db)

    app.face = FaceService(cfg["MODEL_DIR"], cfg["FACE_KEY"], cfg["FACE_THRESHOLD"])
    from routes.system import event_sink_factory
    saved_port = _load_saved_port(cfg)
    app.bridge = SerialBridge(saved_port or cfg["SERIAL_PORT"], cfg["SERIAL_BAUD"], event_sink_factory(cfg["DB_PATH"]))

    from routes import approvals, auth, biometric, candidates, election, system, voters
    import services.operations  # noqa: F401  (registers the sensitive operations)
    for module in (auth, voters, candidates, biometric, election, system, approvals):
        app.register_blueprint(module.bp)

    @app.before_request
    def csrf_guard():
        if request.path.startswith("/api/") and request.method in ("POST", "PUT", "PATCH", "DELETE"):
            sent, real = request.headers.get("X-CSRF-Token", ""), session.get("csrf", "")
            if not real or not secrets.compare_digest(sent.encode("utf-8"), real.encode("utf-8")):
                raise ApiError("CSRF", "Security token missing or expired. Reload the page.", 403)

    @app.after_request
    def headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Permissions-Policy"] = "camera=(self), microphone=()"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; media-src 'self' blob:; frame-ancestors 'none'")
        if request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.errorhandler(ApiError)
    def api_error(e):
        resp = jsonify({"ok": False, "error": e.code, "message": e.message, **e.extra})
        resp.status_code = e.status
        return resp

    @app.errorhandler(HTTPException)
    def http_error(e):
        if request.path.startswith("/api/"):
            msg = {404: "Not found.", 405: "Method not allowed.", 413: "Upload is too large."}.get(e.code, e.description)
            resp = jsonify({"ok": False, "error": e.name.upper().replace(" ", "_"), "message": msg})
            resp.status_code = e.code
            return resp
        return e

    @app.errorhandler(sqlite3.OperationalError)
    def central_db_down(e):
        # Never fall back to cached/outdated voter data: if the central database cannot be used, voting stops.
        app.logger.error("Central database unavailable: %s", e)
        if request.path.startswith("/api/"):
            resp = jsonify({"ok": False, "error": "CENTRAL_DB_UNAVAILABLE",
                            "message": "The central voter database is not available. Voting is suspended at this station. "
                                       "Please call the election officer."})
            resp.status_code = 503
            return resp
        raise e

    @app.errorhandler(Exception)
    def crash(e):
        app.logger.exception("Unhandled error")
        if request.path.startswith("/api/"):
            resp = jsonify({"ok": False, "error": "SERVER_ERROR", "message": "Something went wrong on the server. See the console window."})
            resp.status_code = 500
            return resp
        raise e

    @app.get("/")
    def home():
        return send_from_directory(app.static_folder, "index.html")

    if not cfg["TESTING"]:
        app.bridge.start()
        atexit.register(app.bridge.stop)   # release the COM port on shutdown
    return app


def _bootstrap_admins(app):
    """Make sure the three administrator accounts exist (admin1, admin2, admin3).
    An upgraded project's old single account (ADMIN_USERNAME, default 'admin') is renamed to admin1 -
    same id, same password hash, so its history and password are kept."""
    log = logging.getLogger("evm")
    conn = database.connect(app.config["DB_PATH"])
    try:
        legacy = app.config["ADMIN_USERNAME"]
        row = conn.execute("SELECT id FROM admins WHERE username=?", (legacy,)).fetchone()
        if row and legacy != "admin1" and not conn.execute("SELECT 1 FROM admins WHERE username='admin1'").fetchone():
            conn.execute("UPDATE admins SET username='admin1' WHERE id=?", (row["id"],))
            log.warning("Upgrade: administrator '%s' was renamed to 'admin1' (password unchanged).", legacy)
        for n in (1, 2, 3):
            name = f"admin{n}"
            have = conn.execute("SELECT id FROM admins WHERE username=?", (name,)).fetchone()
            if not have:
                conn.execute("INSERT INTO admins(username, password_hash, display_name) VALUES (?,?,?)",
                             (name, generate_password_hash(app.config["ADMIN_PASSWORDS"][n]), f"Admin {n}"))
                log.warning("Administrator '%s' created. Change its password in Election & system -> Security.", name)
            conn.execute("UPDATE admins SET display_name=? WHERE username=? AND display_name=''", (f"Admin {n}", name))
    finally:
        conn.close()


def _load_saved_port(cfg):
    import json
    try:
        return json.loads(cfg["SETTINGS_FILE"].read_text()).get("serial_port", "")
    except (OSError, ValueError):
        return ""


if __name__ == "__main__":
    application = create_app()
    host, port = application.config["HOST"], application.config["PORT"]
    print(f"\n  Smart EVM is running ->  http://localhost:{port}\n  (keep this window open; press Ctrl+C to stop)\n")
    from waitress import serve
    serve(application, host=host, port=port, threads=8)
