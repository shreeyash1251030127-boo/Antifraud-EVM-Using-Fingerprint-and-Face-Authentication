-- Smart EVM v2 schema (generated from a freshly migrated database; do not edit by hand).
-- Source of truth: backend/database.py (v0 base) + backend/migrations/m001*, m002*.

CREATE TABLE admin_sessions(
  sid TEXT PRIMARY KEY,
  admin_id INTEGER NOT NULL REFERENCES admins(id) ON DELETE CASCADE,
  created_at INTEGER NOT NULL,
  last_seen INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  revoked_at INTEGER,
  ip TEXT NOT NULL DEFAULT ''
);

CREATE TABLE admins(
  id INTEGER PRIMARY KEY,
  username TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
, display_name TEXT NOT NULL DEFAULT '', is_active INTEGER NOT NULL DEFAULT 1, last_login_at TEXT);

CREATE TABLE approval_requests(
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

CREATE TABLE approval_votes(
  id INTEGER PRIMARY KEY,
  request_id INTEGER NOT NULL REFERENCES approval_requests(id),
  admin_id INTEGER NOT NULL REFERENCES admins(id),
  decision TEXT NOT NULL CHECK(decision IN ('approve','reject')),
  reason TEXT NOT NULL DEFAULT '',
  session_ref TEXT NOT NULL DEFAULT '',
  at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE(request_id, admin_id)
);

CREATE TABLE audit_logs(
  id INTEGER PRIMARY KEY,
  at TEXT NOT NULL DEFAULT (datetime('now')),
  actor TEXT NOT NULL,
  action TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT ''
, admin_id INTEGER, request_id INTEGER, approval_status TEXT, approver_ids TEXT, reason TEXT, prev_hash TEXT, entry_hash TEXT);

CREATE TABLE ballots(
  ballot_id TEXT PRIMARY KEY,
  candidate_id INTEGER NOT NULL REFERENCES candidates(id)
) WITHOUT ROWID;

CREATE TABLE "candidates"(
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, party TEXT NOT NULL DEFAULT '',
            symbol TEXT NOT NULL DEFAULT '', color TEXT NOT NULL DEFAULT '#1B3463',
            is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1)),
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            ward_id INTEGER NOT NULL REFERENCES wards(id),
            UNIQUE(ward_id, name));

CREATE TABLE election(
  id INTEGER PRIMARY KEY CHECK(id = 1),
  name TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'setup' CHECK(status IN ('setup','open','closed')),
  live_results INTEGER NOT NULL DEFAULT 0 CHECK(live_results IN (0,1)),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE face_references(
  voter_id INTEGER PRIMARY KEY REFERENCES voters(id) ON DELETE CASCADE,
  embedding_enc BLOB NOT NULL,
  samples INTEGER NOT NULL,
  method TEXT NOT NULL,
  enrolled_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE hardware_events(
  id INTEGER PRIMARY KEY,
  event_id TEXT NOT NULL,
  event_type TEXT NOT NULL,
  fingerprint_id INTEGER,
  status TEXT NOT NULL DEFAULT '',
  elapsed_seconds REAL NOT NULL DEFAULT 0,
  recorded_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE polling_stations(
  id INTEGER PRIMARY KEY,
  station_code TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  ward_id INTEGER NOT NULL REFERENCES wards(id),
  is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1)),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL DEFAULT (datetime('now')));

CREATE TABLE vote_sessions(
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
, polling_station_id INTEGER REFERENCES polling_stations(id));

CREATE TABLE voter_participation(voter_id INTEGER PRIMARY KEY REFERENCES voters(id), polling_station_id INTEGER REFERENCES polling_stations(id), voted_at TEXT);

CREATE TABLE voters(
  id INTEGER PRIMARY KEY,
  voter_code TEXT NOT NULL UNIQUE,
  full_name TEXT NOT NULL,
  ward TEXT NOT NULL DEFAULT '',
  is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1)),
  is_eligible INTEGER NOT NULL DEFAULT 1 CHECK(is_eligible IN (0,1)),
  has_voted INTEGER NOT NULL DEFAULT 0 CHECK(has_voted IN (0,1)),
  fingerprint_template_id INTEGER UNIQUE CHECK(fingerprint_template_id BETWEEN 1 AND 1000),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
, ward_id INTEGER REFERENCES wards(id));

CREATE TABLE wards(
  id INTEGER PRIMARY KEY,
  ward_number INTEGER NOT NULL UNIQUE CHECK(ward_number > 0),
  name TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX idx_admin_sessions_admin ON admin_sessions(admin_id, revoked_at);

CREATE INDEX idx_approval_requester ON approval_requests(requested_by);

CREATE INDEX idx_approval_status ON approval_requests(status, expires_at);

CREATE INDEX idx_approval_votes_admin ON approval_votes(admin_id);

CREATE INDEX idx_audit_action ON audit_logs(action);

CREATE INDEX idx_audit_request ON audit_logs(request_id);

CREATE INDEX idx_candidates_ward ON candidates(ward_id, is_active);

CREATE INDEX idx_participation_station ON voter_participation(polling_station_id);

CREATE INDEX idx_sessions_station ON vote_sessions(polling_station_id);

CREATE INDEX idx_sessions_voter ON vote_sessions(voter_id, status);

CREATE INDEX idx_stations_ward ON polling_stations(ward_id);

CREATE INDEX idx_voters_ward ON voters(ward_id);

CREATE TRIGGER trg_audit_no_delete BEFORE DELETE ON audit_logs
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;

CREATE TRIGGER trg_audit_no_update BEFORE UPDATE ON audit_logs
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;

CREATE TRIGGER trg_participation_active_station BEFORE INSERT ON voter_participation
WHEN NEW.polling_station_id IS NOT NULL AND
  (SELECT is_active FROM polling_stations WHERE id = NEW.polling_station_id) = 0
BEGIN SELECT RAISE(ABORT, 'polling station is not authorised'); END;

CREATE TRIGGER trg_participation_needs_ward BEFORE INSERT ON voter_participation
WHEN (SELECT ward_id FROM voters WHERE id = NEW.voter_id) IS NULL
BEGIN SELECT RAISE(ABORT, 'voter has no registered ward'); END;

CREATE TRIGGER trg_requests_exec_from_pending BEFORE UPDATE OF status ON approval_requests
WHEN NEW.status = 'executing' AND OLD.status <> 'pending'
BEGIN SELECT RAISE(ABORT, 'only a pending request can start executing'); END;

CREATE TRIGGER trg_requests_finish_from_exec BEFORE UPDATE OF status ON approval_requests
WHEN NEW.status IN ('executed','failed') AND OLD.status <> 'executing'
BEGIN SELECT RAISE(ABORT, 'request was not executing'); END;

CREATE TRIGGER trg_requests_immutable_core BEFORE UPDATE OF op_type, payload_json, payload_hash,
  required_approvals, requested_by ON approval_requests
BEGIN SELECT RAISE(ABORT, 'approval request content cannot be changed'); END;

CREATE TRIGGER trg_requests_no_delete BEFORE DELETE ON approval_requests
BEGIN SELECT RAISE(ABORT, 'approval requests cannot be deleted'); END;

CREATE TRIGGER trg_requests_no_rejected_exec BEFORE UPDATE OF status ON approval_requests
WHEN NEW.status = 'executing' AND
  EXISTS (SELECT 1 FROM approval_votes WHERE request_id = NEW.id AND decision = 'reject')
BEGIN SELECT RAISE(ABORT, 'request was rejected'); END;

CREATE TRIGGER trg_requests_not_expired BEFORE UPDATE OF status ON approval_requests
WHEN NEW.status = 'executing' AND NEW.expires_at < CAST(strftime('%s','now') AS INTEGER)
BEGIN SELECT RAISE(ABORT, 'request has expired'); END;

CREATE TRIGGER trg_requests_quorum BEFORE UPDATE OF status ON approval_requests
WHEN NEW.status = 'executing' AND
  (SELECT COUNT(DISTINCT admin_id) FROM approval_votes WHERE request_id = NEW.id AND decision = 'approve')
  < NEW.required_approvals
BEGIN SELECT RAISE(ABORT, 'not enough distinct approvals'); END;

CREATE TRIGGER trg_requests_terminal BEFORE UPDATE OF status ON approval_requests
WHEN OLD.status IN ('executed','failed','rejected','expired','cancelled') AND NEW.status <> OLD.status
BEGIN SELECT RAISE(ABORT, 'request already finished'); END;

CREATE TRIGGER trg_voter_ward_locked BEFORE UPDATE OF ward_id ON voters
WHEN OLD.ward_id IS NOT NULL AND NEW.ward_id IS NOT OLD.ward_id
  AND (OLD.has_voted = 1 OR (SELECT status FROM election WHERE id = 1) <> 'setup')
BEGIN SELECT RAISE(ABORT, 'registered ward is locked'); END;

CREATE TRIGGER trg_votes_immutable_d BEFORE DELETE ON approval_votes
BEGIN SELECT RAISE(ABORT, 'approval votes cannot be deleted'); END;

CREATE TRIGGER trg_votes_immutable_u BEFORE UPDATE ON approval_votes
BEGIN SELECT RAISE(ABORT, 'approval votes cannot be changed'); END;

CREATE TRIGGER trg_votes_only_while_pending BEFORE INSERT ON approval_votes
WHEN (SELECT status FROM approval_requests WHERE id = NEW.request_id) <> 'pending'
BEGIN SELECT RAISE(ABORT, 'request is no longer pending'); END;
