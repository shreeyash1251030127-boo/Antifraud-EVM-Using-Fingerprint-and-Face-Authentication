"""Small command-line helper.

  python manage.py init-db          create/upgrade the database (a backup is taken first if it has data)
  python manage.py create-admin <username>
  python manage.py seed-demo        synthetic candidates + voters for Wards 1-4 (no biometrics, nothing overwritten)

NOTE: this command line works directly on the database file, i.e. it is OUTSIDE the 2-of-3 approval
workflow (like any person with physical access to the files). Real changes go through the web app.
"""
import getpass
import sys

import database
from config import load_config
from werkzeug.security import generate_password_hash

# Demo data: separate, clearly synthetic records for ALL FOUR wards. INSERT OR IGNORE = never overwrites real data.
DEMO_CANDIDATES = {   # ward number -> (name, party, symbol, colour)
    1: [("Anil Kumar (W1)", "Green Alliance", "🌿", "#16845B"), ("Bela Shah (W1)", "Blue Front", "🔷", "#1B5FBF"),
        ("NOTA (Ward 1)", "", "✖", "#4A5A78")],
    2: [("Chitra Nair (W2)", "Green Alliance", "🌿", "#16845B"), ("Dev Malhotra (W2)", "Star Group", "⭐", "#C98A0B"),
        ("NOTA (Ward 2)", "", "✖", "#4A5A78")],
    3: [("Esha Verma (W3)", "Blue Front", "🔷", "#1B5FBF"), ("Farhan Ali (W3)", "Star Group", "⭐", "#C98A0B"),
        ("NOTA (Ward 3)", "", "✖", "#4A5A78")],
    4: [("Gita Menon (W4)", "Green Alliance", "🌿", "#16845B"), ("Hari Iyer (W4)", "Blue Front", "🔷", "#1B5FBF"),
        ("NOTA (Ward 4)", "", "✖", "#4A5A78")],
}
DEMO_VOTERS = [(f"W{w}V00{i}", f"Demo Voter W{w}-{i}", w) for w in (1, 2, 3, 4) for i in (1, 2)]


def main():
    cfg = load_config()
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    database.init_db(cfg["DB_PATH"])
    conn = database.connect(cfg["DB_PATH"])
    if cmd == "init-db":
        print("Database ready:", cfg["DB_PATH"])
    elif cmd == "create-admin" and len(sys.argv) > 2:
        pw = getpass.getpass("New password (8+ chars, letters and numbers): ")
        if len(pw) < 8 or not (any(c.isalpha() for c in pw) and any(c.isdigit() for c in pw)):
            sys.exit("Password needs at least 8 characters with letters and numbers.")
        conn.execute("INSERT INTO admins(username,password_hash,display_name) VALUES (?,?,?) ON CONFLICT(username) "
                     "DO UPDATE SET password_hash=excluded.password_hash", (sys.argv[2], generate_password_hash(pw), sys.argv[2]))
        print("Saved administrator", sys.argv[2])
    elif cmd == "seed-demo":
        wid = {r["ward_number"]: r["id"] for r in conn.execute("SELECT id, ward_number FROM wards")}
        for wn, items in DEMO_CANDIDATES.items():
            for n, p, sym, c in items:
                conn.execute("INSERT OR IGNORE INTO candidates(name,party,symbol,color,ward_id) VALUES (?,?,?,?,?)", (n, p, sym, c, wid[wn]))
        for code, name, wn in DEMO_VOTERS:
            conn.execute("INSERT OR IGNORE INTO voters(voter_code,full_name,ward,ward_id) VALUES (?,?,?,?)",
                         (code, name, f"Ward {wn}", wid[wn]))
        print("Added synthetic test candidates (3 per ward) and voters (2 per ward) for Wards 1-4 (no biometrics).")
        print("Enrol each voter's face and fingerprint in Biometric enrolment before opening the election.")
    else:
        print(__doc__)
    conn.close()


if __name__ == "__main__":
    main()
