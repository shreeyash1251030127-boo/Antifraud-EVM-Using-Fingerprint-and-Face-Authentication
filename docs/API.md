# REST API

JSON in/out. Every response has `"ok": true|false`; errors add `"error"` (code) and `"message"`.
All `POST/PUT/DELETE` need header `X-CSRF-Token` (value from `GET /api/auth/me`). Admin routes need a signed-in session.

| Method & path | Who | Purpose |
|---|---|---|
| GET `/api/auth/me` | anyone | session info + CSRF token |
| POST `/api/auth/login` · `/logout` · `/change-password` | admin | authentication |
| GET `/api/hardware/status` | anyone | arduino / sensor / face engine booleans |
| GET `/api/dashboard/stats` | admin | all dashboard numbers |
| GET `/api/system/status` | admin | diagnostics, ports, integrity check |
| POST `/api/system/serial` · `/backup` | admin | choose COM port · back up database |
| GET `/api/system/events` | admin | hardware events + audit log |
| GET/POST `/api/voters`, GET/PUT/DELETE `/api/voters/<id>` | admin | voter management (DELETE = deactivate) |
| GET `/api/candidates` (public, active only) · POST · PUT/DELETE `/api/candidates/<id>` | admin writes | only while election is in *setup* |
| POST `/api/face/enroll` · DELETE `/api/face/<voter_id>` | admin | 2–5 frames → encrypted embedding |
| POST `/api/face/verify` | kiosk (flow token) | one frame vs the voter's reference |
| POST `/api/fingerprint/enroll` → `{job_id}` · DELETE `/api/fingerprint/<voter_id>` · POST `/erase-all` | admin | real ENROLL / DELETE / EMPTY on the sensor |
| POST `/api/fingerprint/verify` → `{job_id}` | kiosk | real VERIFY on the sensor |
| GET `/api/fingerprint/job/<job_id>[?flow=]` | admin / kiosk | poll live progress and outcome |
| GET `/api/election/status` | anyone | name, state |
| POST `/api/election/state` | admin | `open`, `close`, `reset` (confirm "RESET"), `settings` |
| POST `/api/election/begin` | kiosk | voter ID → flow token (checks eligibility) |
| POST `/api/election/authorize-voter` | kiosk | only if face **and** fingerprint verified server-side |
| GET `/api/election/ballot?flow=` | kiosk | candidates (authorised sessions only) |
| POST `/api/election/cast-vote` | kiosk | atomic one-ballot-per-voter transaction |
| POST `/api/election/cancel` | kiosk | abandon a session |
| GET `/api/results` | anyone | only when closed (or live results enabled) |
| GET `/api/logs/export` | admin | download all hardware events (received live over USB) as CSV |

## v2 additions
**Approvals.** Gated operations (voter/candidate writes, `POST /api/election/state`, `POST /api/system/serial`, biometric DELETE, `/fingerprint/erase-all`) no longer act directly: they return **HTTP 202** `{"ok":true,"pending_approval":true,"request":{…}}`.

| Method & path | Who | Purpose |
|---|---|---|
| GET `/api/approvals/summary` | admin | admins, counts, operation levels, TTL |
| GET `/api/approvals[?status=]` · GET `/api/approvals/<id>` | admin | list / details with votes and audit trail |
| POST `/api/approvals` | admin | explicit request `{operation, payload}` |
| POST `/api/approvals/<id>/approve` · `/reject {reason}` · `/cancel` | admin | decide (not your own twice) / veto / withdraw |
| GET `/api/audit` · `/api/audit/verify` | admin | audit rows; hash-chain check |
| GET `/api/stations` · `/api/wards` | kiosk / admin | active stations; ward statistics |
| POST `/api/election/begin {voter_code, station_id}` | kiosk | masked name, flow token |
| POST `/api/election/authorize-voter` | kiosk | adds `inter_ward`, `registered_ward`, `station` |
| GET `/api/election/ballot?flow=` | kiosk | candidates of the voter's registered ward only |
| POST `/api/election/cast-vote` | kiosk | adds `counted_for_ward`, `cast_at_station`, `inter_ward` |

New error codes: `DUPLICATE_REQUEST`, `ALREADY_APPROVED`, `OWN_REQUEST`, `NOT_PENDING`, `REQUEST_EXPIRED`, `TAMPERED`, `STATION_REQUIRED`, `STATION_UNAUTHORIZED`, `NO_WARD`, `VOTER_IN_PROGRESS`, `BIOMETRIC_LOCKED`, `WARD_LOCKED`, `INVALID_CANDIDATE`, and HTTP 503 `CENTRAL_DB_UNAVAILABLE`.
