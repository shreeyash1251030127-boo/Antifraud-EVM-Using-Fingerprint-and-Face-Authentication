"""Migration 2 - wards, polling stations, ward-wise candidates, voter participation.

  wards, polling_stations           NEW (Wards 1-4 and one polling station each are seeded)
  voters          + ward_id         back-filled from the old free-text `ward` column
  candidates      REBUILT with ward_id and UNIQUE(ward_id, name)  (rows and ids are copied 1:1)
  voter_participation  NEW          WHO voted and WHERE - never WHAT. Separate from `ballots`.
  vote_sessions   + polling_station_id
  ballots         UNCHANGED         (still no voter id, no timestamp; ward comes from candidate.ward_id)
"""
import re

from . import has_column, has_table, run_sql

VERSION = 2
NAME = "inter_ward_voting"

SQL = """
CREATE TABLE IF NOT EXISTS wards(
  id INTEGER PRIMARY KEY,
  ward_number INTEGER NOT NULL UNIQUE CHECK(ward_number > 0),
  name TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS polling_stations(
  id INTEGER PRIMARY KEY,
  station_code TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  ward_id INTEGER NOT NULL REFERENCES wards(id),
  is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1)),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_stations_ward ON polling_stations(ward_id);

-- Participation record: a voter's turnout, deliberately WITHOUT any ballot or candidate reference.
-- PRIMARY KEY(voter_id) is the second, database-level guard against double voting.
CREATE TABLE IF NOT EXISTS voter_participation(
  voter_id INTEGER PRIMARY KEY REFERENCES voters(id),
  polling_station_id INTEGER REFERENCES polling_stations(id),
  voted_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_participation_station ON voter_participation(polling_station_id);

CREATE TRIGGER IF NOT EXISTS trg_participation_needs_ward BEFORE INSERT ON voter_participation
WHEN (SELECT ward_id FROM voters WHERE id = NEW.voter_id) IS NULL
BEGIN SELECT RAISE(ABORT, 'voter has no registered ward'); END;

CREATE TRIGGER IF NOT EXISTS trg_participation_active_station BEFORE INSERT ON voter_participation
WHEN NEW.polling_station_id IS NOT NULL AND
  (SELECT is_active FROM polling_stations WHERE id = NEW.polling_station_id) = 0
BEGIN SELECT RAISE(ABORT, 'polling station is not authorised'); END;

-- A registered ward is permanent once voting opens (or after the voter has voted).
CREATE TRIGGER IF NOT EXISTS trg_voter_ward_locked BEFORE UPDATE OF ward_id ON voters
WHEN OLD.ward_id IS NOT NULL AND NEW.ward_id IS NOT OLD.ward_id
  AND (OLD.has_voted = 1 OR (SELECT status FROM election WHERE id = 1) <> 'setup')
BEGIN SELECT RAISE(ABORT, 'registered ward is locked'); END;

CREATE INDEX IF NOT EXISTS idx_voters_ward ON voters(ward_id);
CREATE INDEX IF NOT EXISTS idx_candidates_ward ON candidates(ward_id, is_active);
CREATE INDEX IF NOT EXISTS idx_sessions_station ON vote_sessions(polling_station_id);
"""


def _match_ward(text, wards):
    """Map the old free-text ward ('Ward 2', 'ward2', '2') to a ward id, or None."""
    t = (text or "").strip().lower()
    if not t:
        return None
    for w in wards:
        if t == w["name"].lower():
            return w["id"]
    m = re.fullmatch(r"(?:ward\s*)?(\d+)", t)
    if m:
        for w in wards:
            if w["ward_number"] == int(m.group(1)):
                return w["id"]
    return None


def upgrade(conn):
    notes = []
    # wards / stations first (the later steps reference them)
    run_sql(conn, SQL.split("-- Participation record")[0])
    for n in (1, 2, 3, 4):
        conn.execute("INSERT OR IGNORE INTO wards(ward_number, name) VALUES (?,?)", (n, f"Ward {n}"))
        wid = conn.execute("SELECT id FROM wards WHERE ward_number=?", (n,)).fetchone()[0]
        conn.execute("INSERT OR IGNORE INTO polling_stations(station_code, name, ward_id) VALUES (?,?,?)",
                     (f"PS-W{n}", f"Polling Station - Ward {n}", wid))
    wards = [dict(id=r[0], ward_number=r[1], name=r[2]) for r in conn.execute("SELECT id, ward_number, name FROM wards")]

    # voters.ward_id
    if not has_column(conn, "voters", "ward_id"):
        conn.execute("ALTER TABLE voters ADD COLUMN ward_id INTEGER REFERENCES wards(id)")
    unmapped = 0
    for vid, text in conn.execute("SELECT id, ward FROM voters WHERE ward_id IS NULL").fetchall():
        wid = _match_ward(text, wards)
        if wid is None:
            unmapped += 1
        else:
            name = next(w["name"] for w in wards if w["id"] == wid)
            conn.execute("UPDATE voters SET ward_id=?, ward=? WHERE id=?", (wid, name, vid))
    if unmapped:
        notes.append(f"{unmapped} voter(s) had a missing/unknown ward text and have NO registered ward yet - "
                     "assign one in Voters (needs 2 approvals); they cannot vote until then")

    # candidates: rebuild so the same name may exist in different wards (e.g. NOTA)
    if not has_column(conn, "candidates", "ward_id"):
        default_ward = wards[0]["id"]
        conn.execute("""CREATE TABLE candidates_new(
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, party TEXT NOT NULL DEFAULT '',
            symbol TEXT NOT NULL DEFAULT '', color TEXT NOT NULL DEFAULT '#1B3463',
            is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1)),
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            ward_id INTEGER NOT NULL REFERENCES wards(id),
            UNIQUE(ward_id, name))""")
        conn.execute("INSERT INTO candidates_new(id,name,party,symbol,color,is_active,created_at,ward_id) "
                     "SELECT id,name,party,symbol,color,is_active,created_at,? FROM candidates", (default_ward,))
        moved = conn.execute("SELECT COUNT(*) FROM candidates_new").fetchone()[0]
        conn.execute("DROP TABLE candidates")
        conn.execute("ALTER TABLE candidates_new RENAME TO candidates")
        if moved:
            notes.append(f"{moved} existing candidate(s) were election-wide; they are now assigned to {wards[0]['name']}")

    # vote_sessions.polling_station_id
    if not has_column(conn, "vote_sessions", "polling_station_id"):
        conn.execute("ALTER TABLE vote_sessions ADD COLUMN polling_station_id INTEGER REFERENCES polling_stations(id)")

    # participation table + triggers + indexes
    run_sql(conn, "CREATE TABLE IF NOT EXISTS voter_participation(voter_id INTEGER PRIMARY KEY REFERENCES voters(id), "
                  "polling_station_id INTEGER REFERENCES polling_stations(id), voted_at TEXT);")
    legacy = conn.execute("INSERT OR IGNORE INTO voter_participation(voter_id, polling_station_id, voted_at) "
                          "SELECT id, NULL, NULL FROM voters WHERE has_voted=1").rowcount
    if legacy:
        notes.append(f"{legacy} earlier vote(s) recorded as participation with station 'unknown (pre-upgrade)'")
    run_sql(conn, _tail_sql())
    return notes


def _tail_sql():
    """Index + trigger statements that must come after the tables exist."""
    return SQL[SQL.index("CREATE INDEX IF NOT EXISTS idx_participation_station"):]
