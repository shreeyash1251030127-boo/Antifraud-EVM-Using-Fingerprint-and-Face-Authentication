# What changed in v2

Original project kept untouched as a backup (the ZIP you supplied). Arduino firmware (`arduino/`) and `serial_bridge.py`, `face_verification.py`, `services/csv_service.py` are **unchanged**.

## New files
* backend: `migrate.py`, `migrations/{__init__,m001_multi_admin,m002_inter_ward}.py`, `services/approvals.py`, `services/operations.py`, `routes/approvals.py`
* frontend: `approvals.html`, `audit.html`, `wards.html`, `js/{approvals,audit,wards}.js`
* tests: `harness.py`, `test_multi_admin.py`, `test_inter_ward.py`, `test_migration.py`, `fixtures/legacy_v1_schema.sql`
* docs: `MULTI_ADMIN.md`, `INTER_WARD.md`, `DEMO.md`, `CHANGES.md`, `schema.sql`

## Modified files
* backend: `app.py` (admin bootstrap, approvals blueprint, 503 handler), `config.py`, `database.py` (migrations on init, backup), `security.py` (server-side sessions, hash-chained audit), `manage.py` (ward demo data), `routes/{auth,voters,candidates,biometric,election,system}.py`, `services/flow.py`
* frontend: all admin pages (navigation), `candidates`, `voters`, `settings`, `biometric`, `dashboard`, `results`, kiosk `index`, `verification`, `voting`; `css/theme.css`, `js/common.js`
* tests: `test_api.py` (regression suite moved onto the approval model, same 22 scenarios), `e2e_browser.py`
* docs: `README.md`, `API.md`, `TEST_PLAN.md`, `INSTALL_WINDOWS.md`; `.env.example`

## Behaviour changes you should know about
* The single admin becomes `admin1` (same password hash). Two new admins are created.
* Gated writes return **202** and need approval; scripts that expected immediate 200/201 must handle this.
* `GET /api/candidates` is now admin-only; kiosks get candidates through `/api/election/ballot`.
* `/api/election/begin` requires `station_id` and returns a masked name.
* Biometric enrolment can no longer overwrite an existing enrolment (reset requires approval).
