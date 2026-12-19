"""Versioned, NON-destructive schema migrations.

Every migration is idempotent (checks before it changes anything), runs inside one
transaction, and is recorded in `schema_migrations`.  Nothing is ever dropped
without first copying its rows into the replacement table.

Run automatically at application start, or manually:  python migrate.py
"""
import importlib
import sqlite3

MODULES = ["m001_multi_admin", "m002_inter_ward"]


def run_sql(conn, script):
    """Execute a multi-statement script statement by statement.
    (executescript() would COMMIT our open transaction, and triggers contain ';'.)"""
    buf = ""
    for line in script.splitlines():
        if not line.strip() or line.strip().startswith("--"):
            continue
        buf += line + "\n"
        if sqlite3.complete_statement(buf):
            conn.execute(buf)
            buf = ""
    if buf.strip():
        raise ValueError("Incomplete SQL statement: " + buf[:80])


def has_column(conn, table, column):
    return any(r[1] == column for r in conn.execute(f"PRAGMA table_info({table})"))


def has_table(conn, table):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def _ensure(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations("
                 "version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL DEFAULT (datetime('now')))")


def pending(conn):
    _ensure(conn)
    done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
    mods = [importlib.import_module(f"migrations.{m}") for m in MODULES]
    return [m for m in mods if m.VERSION not in done]


def run(conn, log=lambda msg: None):
    """Apply every pending migration. Returns the list of names applied."""
    applied = []
    for mod in pending(conn):
        conn.execute("PRAGMA foreign_keys=OFF")        # needed for table rebuilds; must be outside a transaction
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                notes = mod.upgrade(conn) or []
                bad = conn.execute("PRAGMA foreign_key_check").fetchall()
                if bad:
                    raise RuntimeError(f"Foreign-key check failed after {mod.NAME}: {[tuple(b) for b in bad][:3]}")
                conn.execute("INSERT INTO schema_migrations(version, name) VALUES (?,?)", (mod.VERSION, mod.NAME))
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        finally:
            conn.execute("PRAGMA foreign_keys=ON")
        log(f"applied migration {mod.VERSION}: {mod.NAME}")
        for n in notes:
            log("   - " + n)
        applied.append(mod.NAME)
    return applied
