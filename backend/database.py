"""SQLite access (standard library). Explicit transactions keep voting atomic."""
import datetime
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from flask import current_app, g

# SCHEMA is the ORIGINAL (version 0) schema, kept byte-for-byte so that a brand-new database and an
# upgraded old database follow exactly the same path: base tables, then migrations/ (see migrations/).
SCHEMA = """
CREATE TABLE IF NOT EXISTS admins(
  id INTEGER PRIMARY KEY,
  username TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS voters(
  id INTEGER PRIMARY KEY,
  voter_code TEXT NOT NULL UNIQUE,
  full_name TEXT NOT NULL,
  ward TEXT NOT NULL DEFAULT '',
  is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1)),
  is_eligible INTEGER NOT NULL DEFAULT 1 CHECK(is_eligible IN (0,1)),
  has_voted INTEGER NOT NULL DEFAULT 0 CHECK(has_voted IN (0,1)),
  fingerprint_template_id INTEGER UNIQUE CHECK(fingerprint_template_id BETWEEN 1 AND 1000),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS face_references(
  voter_id INTEGER PRIMARY KEY REFERENCES voters(id) ON DELETE CASCADE,
  embedding_enc BLOB NOT NULL,
  samples INTEGER NOT NULL,
  method TEXT NOT NULL,
  enrolled_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS candidates(
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  party TEXT NOT NULL DEFAULT '',
  symbol TEXT NOT NULL DEFAULT '',
  color TEXT NOT NULL DEFAULT '#1B3463',
  is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1)),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS election(
  id INTEGER PRIMARY KEY CHECK(id = 1),
  name TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'setup' CHECK(status IN ('setup','open','closed')),
  live_results INTEGER NOT NULL DEFAULT 0 CHECK(live_results IN (0,1)),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS vote_sessions(
  token TEXT PRIMARY KEY,
  voter_id INTEGER NOT NULL REFERENCES voters(id),
  face_ok INTEGER NOT NULL DEFAULT 0,
  fp_ok INTEGER NOT NULL DEFAULT 0,
  face_attempts INTEGER NOT NULL DEFAULT 0,
  fp_attempts INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'verifying'
    CHECK(status IN ('verifying','authorized','used','expired','cancelled')),
  created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL
);
-- Ballots hold NO voter reference and NO timestamp. WITHOUT ROWID plus random
-- ids means the storage order does not reveal the casting order.
CREATE TABLE IF NOT EXISTS ballots(
  ballot_id TEXT PRIMARY KEY,
  candidate_id INTEGER NOT NULL REFERENCES candidates(id)
) WITHOUT ROWID;
-- Events arrive live over USB serial from the Arduino. event_id is NOT unique:
-- it restarts if the Arduino EEPROM boot counter is ever reset, and a repeated
-- id must never cause a real hardware event to be dropped.
CREATE TABLE IF NOT EXISTS hardware_events(
  id INTEGER PRIMARY KEY,
  event_id TEXT NOT NULL,
  event_type TEXT NOT NULL,
  fingerprint_id INTEGER,
  status TEXT NOT NULL DEFAULT '',
  elapsed_seconds REAL NOT NULL DEFAULT 0,
  recorded_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS audit_logs(
  id INTEGER PRIMARY KEY,
  at TEXT NOT NULL DEFAULT (datetime('now')),
  actor TEXT NOT NULL,
  action TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_sessions_voter ON vote_sessions(voter_id, status);
"""


def connect(path):
    conn = sqlite3.connect(str(path), timeout=20, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=20000")
    return conn


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DB_PATH"])
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@contextmanager
def transaction(db):
    """BEGIN IMMEDIATE takes the write lock first, so two requests can never
    pass the has_voted check at the same time."""
    db.execute("BEGIN IMMEDIATE")
    try:
        yield db
    except BaseException:
        db.execute("ROLLBACK")
        raise
    else:
        db.execute("COMMIT")


def _migrate(conn):
    """Bring a database created by an older version up to the current schema
    (the SD-card import feature has been removed)."""
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='hardware_events'").fetchone()
    if row and ("sd_import" in row[0] or "event_id TEXT NOT NULL UNIQUE" in row[0] or "source" in row[0]):
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("ALTER TABLE hardware_events RENAME TO hardware_events_old")
            conn.execute(
                "CREATE TABLE hardware_events(id INTEGER PRIMARY KEY, event_id TEXT NOT NULL, event_type TEXT NOT NULL, "
                "fingerprint_id INTEGER, status TEXT NOT NULL DEFAULT '', elapsed_seconds REAL NOT NULL DEFAULT 0, "
                "recorded_at TEXT NOT NULL DEFAULT (datetime('now')))")
            conn.execute(
                "INSERT INTO hardware_events(id,event_id,event_type,fingerprint_id,status,elapsed_seconds,recorded_at) "
                "SELECT id,event_id,event_type,fingerprint_id,status,elapsed_seconds,recorded_at FROM hardware_events_old")
            conn.execute("DROP TABLE hardware_events_old")
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    conn.execute("DROP TABLE IF EXISTS sd_imports")


def transaction_if_needed(db):
    """Join the caller's transaction if one is open, otherwise start one (BEGIN IMMEDIATE)."""
    if db.in_transaction:
        return _nullcontext(db)
    return transaction(db)


@contextmanager
def _nullcontext(x):
    yield x


def init_db(path, log=lambda m: None):
    """Create/upgrade the database. An existing database with data is backed up
    (data/backups/pre_upgrade_*.db) BEFORE any migration touches it."""
    import migrations
    path = Path(path)
    existed = path.exists() and path.stat().st_size > 0
    conn = connect(path)
    try:
        conn.executescript(SCHEMA)
        _migrate(conn)
        todo = migrations.pending(conn)
        if todo and existed and conn.execute("SELECT COUNT(*) FROM voters").fetchone()[0] + \
                conn.execute("SELECT COUNT(*) FROM admins").fetchone()[0] > 0:
            bdir = path.parent / "backups"
            bdir.mkdir(parents=True, exist_ok=True)
            dst = bdir / f"pre_upgrade_{datetime.datetime.now():%Y%m%d_%H%M%S}.db"
            out = sqlite3.connect(str(dst))
            try:
                conn.backup(out)
            finally:
                out.close()
            log(f"backup of the existing database written to {dst}")
        migrations.run(conn, log)
        conn.execute(
            "INSERT OR IGNORE INTO election(id, name, status) "
            "VALUES (1, 'Demonstration Election (Test Data)', 'setup')"
        )
    finally:
        conn.close()


def backup_db(src_path, dst_dir):
    dst = dst_dir / f"evm_{datetime.datetime.now():%Y%m%d_%H%M%S}.db"
    src = sqlite3.connect(str(src_path))
    out = sqlite3.connect(str(dst))
    try:
        src.backup(out)
    finally:
        out.close()
        src.close()
    return dst
