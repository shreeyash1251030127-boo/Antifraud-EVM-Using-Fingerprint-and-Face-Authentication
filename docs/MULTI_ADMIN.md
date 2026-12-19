# Multi-admin 2-of-3 approval

## Accounts and sessions
Three accounts `admin1..3` (hashed passwords, never stored raw). Each login creates a **server-side session row**; a newer login for the same admin revokes the older one; logout revokes server-side; idle sessions end after `ADMIN_IDLE_TIMEOUT` (900 s). A copied cookie is useless after logout/expiry because the server checks the session row on every request. Three admins can be signed in at once from different browsers.

## Which operations need what
| Operation | Approvals |
|---|---|
| Start election (`election.open`), End election (`election.close`) | 2 of 3 |
| Add / modify / delete candidate | 2 of 3 |
| Add / modify (incl. deactivate) voter record | 2 of 3 |
| Reset a voter's biometrics (face + fingerprint together) | 2 of 3 |
| Change election settings, change serial port, erase the sensor | 2 of 3 |
| **Reset election data** | **3 of 3** |

Enrolling a voter's first face/fingerprint stays a direct admin action (it is a creation, not a modification) but is **locked afterwards** (`BIOMETRIC_LOCKED`); changing it needs the reset request.

## Rules
* The requester's request counts as approval #1. Another admin must approve next; **the same admin can never approve twice** (database `UNIQUE(request_id, admin_id)`).
* **One rejection by another admin vetoes** the request (reason recorded). The requester may withdraw their own pending request.
* Requests expire after `APPROVAL_TTL` (1800 s) and can no longer be approved.
* The gated REST endpoints (`POST/PUT/DELETE` on voters/candidates, `/election/state`, …) **do not act**; they create a request and return **HTTP 202** `{"pending_approval": …}`.
* Execution is exactly-once: state machine `pending → executing → executed | failed` enforced by database triggers (including "quorum reached, not expired, not rejected"). Two admins approving at the same moment produce one execution. The stored payload is hashed and re-checked at execution, and pre-conditions are re-validated then (e.g. an approved "add candidate" fails if voting has meanwhile opened).
* Hardware operations run outside the DB transaction (claim → run → record result).

## Audit log
`audit_logs` is hash-chained (`prev_hash`/`entry_hash`) and **append-only via triggers** (UPDATE/DELETE are rejected by SQLite). Columns include admin id, operation, approval status, approver ids, request id, reason, time. `GET /api/audit/verify` recomputes the chain and reports the first broken row. There is no edit or delete endpoint in the admin UI/API. (Someone with file access can still replace the whole DB file — the chain detects tampering with *rows*, not deletion of the file.)

## Pages
`approvals.html` (admin count/status, pending/approved/rejected/expired/failed, history, requester, approvers, description, time; Request approval / Approve / Reject / View details) and `audit.html`.
