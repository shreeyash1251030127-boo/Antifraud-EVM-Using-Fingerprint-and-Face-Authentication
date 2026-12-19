"""Migration 1 - multi-administrator authentication, approvals and secure audit log.

Changes (all additive; no rows are removed or rewritten):
  admins          + display_name, is_active, last_login_at
  admin_sessions  NEW  server-side session register (one live session per admin, revocable)
  approval_requests / approval_votes  NEW  2-of-3 / 3-of-3 workflow with DB-enforced state machine
  audit_logs      + admin_id, request_id, approval_status, approver_ids, reason, prev_hash, entry_hash
                  + triggers that make the table append-only
"""
from . import has_column, run_sql

VERSION = 1
NAME = "multi_admin_approvals_audit"

SQL = """
CREATE TABLE IF NOT EXISTS admin_sessions(
  sid TEXT PRIMARY KEY,
  admin_id INTEGER NOT NULL REFERENCES admins(id) ON DELETE CASCADE,
  created_at INTEGER NOT NULL,
  last_seen INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  revoked_at INTEGER,
  ip TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_admin_sessions_admin ON admin_sessions(admin_id, revoked_at);

CREATE TABLE IF NOT EXISTS approval_requests(
  id INTEGER PRIMARY KEY,
  op_type TEXT NOT NULL,
  description TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  payload_hash TEXT NOT NULL,
  required_approvals INTEGER NOT NULL CHECK(required_approvals BETWEEN 2 AND 3),
  status TEXT NOT NULL DEFAULT 'pending'
    CHECK(status IN ('pending','executing','executed','failed','rejected','expired','cancelled')),
  requested_by INTEGER NOT NULL REFERENCES admins(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  expires_at INTEGER NOT NULL,
  decided_at TEXT,
  executed_at TEXT,
  rejection_reason TEXT,
  result_json TEXT,
  error TEXT
);
CREATE INDEX IF NOT EXISTS idx_approval_status ON approval_requests(status, expires_at);
CREATE INDEX IF NOT EXISTS idx_approval_requester ON approval_requests(requested_by);

-- One row per administrator decision. UNIQUE(request_id, admin_id) is the database-level
-- guarantee that the same administrator can never approve the same request twice.
CREATE TABLE IF NOT EXISTS approval_votes(
  id INTEGER PRIMARY KEY,
  request_id INTEGER NOT NULL REFERENCES approval_requests(id),
  admin_id INTEGER NOT NULL REFERENCES admins(id),
  decision TEXT NOT NULL CHECK(decision IN ('approve','reject')),
  reason TEXT NOT NULL DEFAULT '',
  session_ref TEXT NOT NULL DEFAULT '',
  at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE(request_id, admin_id)
);
CREATE INDEX IF NOT EXISTS idx_approval_votes_admin ON approval_votes(admin_id);

CREATE TRIGGER IF NOT EXISTS trg_votes_only_while_pending BEFORE INSERT ON approval_votes
WHEN (SELECT status FROM approval_requests WHERE id = NEW.request_id) <> 'pending'
BEGIN SELECT RAISE(ABORT, 'request is no longer pending'); END;

CREATE TRIGGER IF NOT EXISTS trg_votes_immutable_u BEFORE UPDATE ON approval_votes
BEGIN SELECT RAISE(ABORT, 'approval votes cannot be changed'); END;

CREATE TRIGGER IF NOT EXISTS trg_votes_immutable_d BEFORE DELETE ON approval_votes
BEGIN SELECT RAISE(ABORT, 'approval votes cannot be deleted'); END;

CREATE TRIGGER IF NOT EXISTS trg_requests_immutable_core BEFORE UPDATE OF op_type, payload_json, payload_hash,
  required_approvals, requested_by ON approval_requests
BEGIN SELECT RAISE(ABORT, 'approval request content cannot be changed'); END;

CREATE TRIGGER IF NOT EXISTS trg_requests_no_delete BEFORE DELETE ON approval_requests
BEGIN SELECT RAISE(ABORT, 'approval requests cannot be deleted'); END;

-- State machine: pending -> executing -> executed|failed ; pending -> rejected|expired|cancelled.
CREATE TRIGGER IF NOT EXISTS trg_requests_terminal BEFORE UPDATE OF status ON approval_requests
WHEN OLD.status IN ('executed','failed','rejected','expired','cancelled') AND NEW.status <> OLD.status
BEGIN SELECT RAISE(ABORT, 'request already finished'); END;

CREATE TRIGGER IF NOT EXISTS trg_requests_exec_from_pending BEFORE UPDATE OF status ON approval_requests
WHEN NEW.status = 'executing' AND OLD.status <> 'pending'
BEGIN SELECT RAISE(ABORT, 'only a pending request can start executing'); END;

CREATE TRIGGER IF NOT EXISTS trg_requests_finish_from_exec BEFORE UPDATE OF status ON approval_requests
WHEN NEW.status IN ('executed','failed') AND OLD.status <> 'executing'
BEGIN SELECT RAISE(ABORT, 'request was not executing'); END;

-- The database itself refuses to execute a request that lacks quorum or has expired.
CREATE TRIGGER IF NOT EXISTS trg_requests_quorum BEFORE UPDATE OF status ON approval_requests
WHEN NEW.status = 'executing' AND
  (SELECT COUNT(DISTINCT admin_id) FROM approval_votes WHERE request_id = NEW.id AND decision = 'approve')
  < NEW.required_approvals
BEGIN SELECT RAISE(ABORT, 'not enough distinct approvals'); END;

CREATE TRIGGER IF NOT EXISTS trg_requests_not_expired BEFORE UPDATE OF status ON approval_requests
WHEN NEW.status = 'executing' AND NEW.expires_at < CAST(strftime('%s','now') AS INTEGER)
BEGIN SELECT RAISE(ABORT, 'request has expired'); END;

CREATE TRIGGER IF NOT EXISTS trg_requests_no_rejected_exec BEFORE UPDATE OF status ON approval_requests
WHEN NEW.status = 'executing' AND
  EXISTS (SELECT 1 FROM approval_votes WHERE request_id = NEW.id AND decision = 'reject')
BEGIN SELECT RAISE(ABORT, 'request was rejected'); END;

-- Audit log: append-only at the database level.
CREATE TRIGGER IF NOT EXISTS trg_audit_no_update BEFORE UPDATE ON audit_logs
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;

CREATE TRIGGER IF NOT EXISTS trg_audit_no_delete BEFORE DELETE ON audit_logs
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;

CREATE INDEX IF NOT EXISTS idx_audit_request ON audit_logs(request_id);
CREATE INDEX IF NOT EXISTS idx_audit_action ON audit_logs(action);
"""


def upgrade(conn):
    notes = []
    for col, ddl in (("display_name", "TEXT NOT NULL DEFAULT ''"), ("is_active", "INTEGER NOT NULL DEFAULT 1"),
                     ("last_login_at", "TEXT")):
        if not has_column(conn, "admins", col):
            conn.execute(f"ALTER TABLE admins ADD COLUMN {col} {ddl}")
    for col, ddl in (("admin_id", "INTEGER"), ("request_id", "INTEGER"), ("approval_status", "TEXT"),
                     ("approver_ids", "TEXT"), ("reason", "TEXT"), ("prev_hash", "TEXT"), ("entry_hash", "TEXT")):
        if not has_column(conn, "audit_logs", col):
            conn.execute(f"ALTER TABLE audit_logs ADD COLUMN {col} {ddl}")
    run_sql(conn, SQL)
    n = conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0]
    if n:
        notes.append(f"{n} existing audit rows kept unchanged (marked as pre-upgrade: no hash)")
    return notes
