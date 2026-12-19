"""Upgrade an existing Smart EVM database to the multi-admin + inter-ward schema.

    python migrate.py                  upgrade data/evm.db   (safe to run again)
    python migrate.py path\\to\\evm.db   upgrade another file
    python migrate.py --status         show which migrations are applied

Nothing is deleted. If the database already contains data, a copy is saved first as
data/backups/pre_upgrade_<time>.db.  The web application runs the same upgrade automatically at start-up.
"""
import sys

import database
import migrations
from config import load_config


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    path = args[0] if args else load_config()["DB_PATH"]
    if "--status" in sys.argv:
        conn = database.connect(path)
        migrations._ensure(conn)
        done = {r[0]: r[1] for r in conn.execute("SELECT version, name FROM schema_migrations")}
        for m in migrations.MODULES:
            mod = __import__(f"migrations.{m}", fromlist=["x"])
            print(f"  {mod.VERSION}  {mod.NAME:35s} {'applied' if mod.VERSION in done else 'PENDING'}")
        return
    print("Database:", path)
    database.init_db(path, print)
    print("Done. Database is up to date.")


if __name__ == "__main__":
    main()
