# Inter-ward voting

## Model
`wards` (4 seeded) · `polling_stations` (PS-W1..PS-W4, each located in a ward, can be deactivated) · `voters.ward_id` (registered ward — **permanent**; a trigger refuses changes once voting has opened/anyone has voted) · `candidates.ward_id` (a candidate belongs to exactly one ward; the same name may exist in two wards) · `voter_participation(voter_id PK, polling_station_id, voted_at)` · `ballots(candidate_id)` unchanged.

## Workflow (all enforced by the server)
1. Kiosk: choose the polling station (`GET /api/stations`).
2. Voter ID → `POST /election/begin {voter_code, station_id}`. The reply contains only a **masked name** (e.g. `T** V****`) — no ward, no full name, before the biometrics succeed.
3. Face, then fingerprint (unchanged checks).
4. `authorize-voter` re-reads the **central** database: eligible, active, has ward, not voted, station active, no other live session (`VOTER_IN_PROGRESS`). It then reports same-ward or inter-ward.
5. The ballot lists **only candidates of the voter's registered ward**, derived server-side from the session — the client cannot ask for another ward.
6. `cast-vote`, in one `BEGIN IMMEDIATE` transaction: re-check not voted, ward of the chosen candidate = registered ward, insert ballot, insert participation (PK = voter ⇒ a second vote at any station fails), mark voted, consume the session.
7. If the central database cannot be reached/locked the API answers **503 `CENTRAL_DB_UNAVAILABLE`** and no vote is recorded or allowed (never silently proceeds).

## Privacy design and its limits
* No table maps voter → candidate. The audit log records *who voted where*, never *what*.
* The ballot row has no timestamp, station or voter. Ward results are derived from `candidate.ward_id`.
* **Limits:** `voter_participation.voted_at` plus SQLite row ordering could let an attacker with raw DB access correlate the n-th participation with the n-th ballot; ballot IDs are random to reduce that but this is not a cryptographic guarantee. A ward with 1–2 voters reveals its single vote through the count. Inter-ward voters are, by construction, known to have voted at a foreign station. Use a verifiable e-voting design (blind signatures, mixnets) for anything real.
* A single sensor means a single central template store: see README "Limitations".

## Demo data
`python backend/manage.py seed-demo`: per ward 2 named candidates + NOTA (`Anil Kumar (W1)`, `NOTA (Ward 1)`, …) and voters `W1V001, W1V002 … W4V001, W4V002` (no biometrics until enrolled). Demo data is only created by this explicit command, never by migrations.
