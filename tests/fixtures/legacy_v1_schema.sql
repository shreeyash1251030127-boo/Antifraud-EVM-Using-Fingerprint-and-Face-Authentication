-- The ORIGINAL (pre-upgrade) schema, copied from the uploaded project.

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
