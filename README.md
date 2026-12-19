# Antifraud-EVM-Using-Fingerprint-and-Face-Authentication
Its only for Adapics hackthon , EDI + improved suggestions (Multi Admin , Inter Ward Voting , Love face detection )
# Smart EVM v2 — dual-biometric voting prototype with multi-admin approval and inter-ward voting

An **educational prototype** (synthetic voters only; not certified, not for official elections).
Laptop camera → face match (OpenCV) · R307S fingerprint → Arduino Uno → USB → Flask · anonymous ballots.

**v2 adds two features to the existing project (nothing was rebuilt):**
1. **Multi-admin 2-of-3 approval** — three administrators; sensitive operations execute only after a *different* admin approves (reset election data needs all 3). Full audit log.
2. **Inter-ward voting** — 4 wards, one polling station each. A Ward 1 voter may vote at the Ward 3 station, sees **Ward 1** candidates, and the vote counts for **Ward 1**. One vote in total, across all stations.

Details: `docs/MULTI_ADMIN.md`, `docs/INTER_WARD.md`, `docs/DEMO.md`, `docs/TEST_PLAN.md`, `docs/CHANGES.md`, `docs/schema.sql`, `docs/API.md`.

## Existing architecture (unchanged in spirit)
Flask + SQLite (`backend/`), vanilla-JS pages (`frontend/`, served by Flask), Arduino Uno + R307S over USB serial (`backend/serial_bridge.py` is the only code that opens the port), OpenCV YuNet/SFace face matching with Fernet-encrypted embeddings (`face_verification.py`). Voting uses a server-side session token: voter ID → face → fingerprint → authorised → one atomic ballot insert. The ballot table holds only a candidate ID — no voter link. **The Arduino firmware and serial protocol are unchanged.**

## Install and run (Windows, as before)
1. Wire the hardware — read `docs/HARDWARE_WIRING.md` first. Upload `arduino/smart_evm/smart_evm.ino` (see `docs/INSTALL_WINDOWS.md`).
2. Double-click `run.bat` (creates the virtual environment, installs `backend/requirements.txt`, **migrates the database automatically**, opens `http://localhost:5000`).
3. Optional demo data: double-click `seed_demo.bat` (synthetic candidates for all four wards + 8 voters).

Any OS: `cd backend && python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt && python app.py`

### Demo administrators (change before any real use)
| Username | Password |
|---|---|
| `admin1` | `Admin1@12345` |
| `admin2` | `Admin2@12345` |
| `admin3` | `Admin3@12345` |

Set your own in `backend/.env` (`ADMIN1_PASSWORD` … — see `.env.example`). If you upgrade a v1 database, the old `admin` account becomes `admin1` and **keeps its old password**.

### Upgrading an existing database
Just start the app, or run `python backend/migrate.py [path-to-evm.db]` (`--status` lists applied migrations). Before migrating a database that contains data, a copy is saved to `data/backups/pre_upgrade_*.db`. Migrations are additive and run in one transaction; no row is deleted. Legacy candidates are assigned to Ward 1; legacy voters' free-text ward is mapped where it clearly means Ward 1–4, otherwise the voter has *no ward* and cannot vote until an admin sets one (approval needed).

## Honest status
Automated tests **written and run in this environment (simulated hardware)**:
| Suite | Result |
|---|---|
| `tests/test_api.py` — original regression (22) | 22/22 passed |
| `tests/test_multi_admin.py` (19) | 19/19 passed |
| `tests/test_inter_ward.py` (19) | 19/19 passed |
| `tests/test_migration.py` (3) | 3/3 passed |
| `tests/e2e_browser.py` — real Chromium + real Flask server, 13 steps incl. two admins at once and an inter-ward vote | 0 problems |

Run: `cd smart-evm && for m in test_api test_multi_admin test_inter_ward test_migration; do python -m unittest tests.$m; done` · browser test: `python tests/e2e_browser.py` (needs `pip install playwright && playwright install chromium`).

**NOT tested (cannot be tested here):** the physical R307S and real Arduino, a real camera and the real OpenCV models (the tests use a fake sensor and a fake face matcher), Windows `run.bat`, and more than one physical polling-station device. Run `docs/TEST_PLAN.md` part B yourself. Face matching has no liveness detection.

## Limitations you should know
* **Stations are logical.** One R307S holds the fingerprint templates, attached to the one server laptop. A real multi-device deployment would need template sync/distribution; that is not built. The station is chosen on the kiosk and sent to the server; the server checks it exists and is active, but cannot prove which physical device sent it.
* **Ballot secrecy is design-level, not cryptographic.** The ballot table has no voter, time or station. `voter_participation` records who voted and where, with no candidate link. Anyone with raw database access can still correlate by timing/ordering, and per-ward counts can reveal a vote in a ward with very few voters. Details: `docs/INTER_WARD.md`.
* **CLI tools bypass approval.** `manage.py`, `migrate.py` and direct file access act on the database file itself; physical access to the machine is outside the model.
* Hardware-touching approvals (biometric reset, sensor erase) run when the final approval arrives; if the sensor is offline then, the request ends as `failed` and must be re-requested.
* Demo with two admins at once needs two browser profiles, or `localhost:5000` and `127.0.0.1:5000` (cookies are per host).
