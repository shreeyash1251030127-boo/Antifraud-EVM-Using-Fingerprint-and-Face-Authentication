# Test plan

**Part A — simulated software tests (already automated).** `python -m unittest tests.test_api tests.test_multi_admin tests.test_inter_ward tests.test_migration` runs 63 tests (22 regression + 19 multi-admin + 19 inter-ward + 3 migration); `python tests/e2e_browser.py` drives Chromium. The regression table below (22) is the original suite re-run on the approval model; the new suites are listed after it. The first suite runs 22 tests against the real Flask code and database using a *fake Arduino* and a *fake face matcher*. They prove the server rules; they do **not** prove the R307S, the real Arduino sketch, camera or OpenCV models work.
Result when this package was built: **22/22, 19/19, 19/19, 3/3 passed; browser run 0 problems.**

**Part B — physical hardware and browser tests.** These have **not been run by the author**. Fill the last column yourself during your demonstration.

## A. Simulated (automated)
| # | Scenario | Expected | Test |
|---|---|---|---|
| A1 | Admin login, protected routes, CSRF | 401 without login; 403 without token | test_01 |
| A2 | 5 wrong passwords | 6th attempt → 429 locked | test_02 |
| A3 | Voter validation, duplicate ID | 422 / 409 | test_03 |
| A4 | Full vote, duplicate vote, ballot secrecy, results rules | one ballot; table has no voter column; audit has no candidate; results hidden until close | test_04 |
| A5 | Other person's finger / unknown finger | outcome `mismatch` / `unknown` | test_05 |
| A6 | Face mismatch, no face, 3 attempts | `FACE_MISMATCH`, `NO_FACE`, `TOO_MANY_ATTEMPTS` | test_06 |
| A7 | Authorise or vote without both checks | 403 / 401 | test_07 |
| A8 | Election closed / candidates locked after opening | `ELECTION_CLOSED`, `ELECTION_LOCKED` | test_08 |
| A9 | Sensor missing → verify & enrol | 503 `HARDWARE_UNAVAILABLE`, no authorisation | test_09 |
| A10 | Arduino disconnected | 503, status shows disconnected | test_10 |
| A11 | USB events: bad lines, repeated ids, export | valid events stored, malformed skipped, nothing dropped | test_11 |
| A12 | Live events stored; SD endpoints gone | events appear in the table; no SD fields in any response | test_12 |
| A13 | Server restart | data persists | test_13 |
| A14 | 6 simultaneous vote requests | exactly one succeeds | test_14 |
| A15 | Face embedding at rest; reset needs "RESET" | Fernet token stored | test_15 |
| A16 | Fingerprint delete, sensor erase, face delete | templates removed on sensor and in DB | test_16 |
| A17 | Sensor fault during verify | voter attempts are not used up | test_17 |
| A18 | Three wrong fingers | 4th attempt → `TOO_MANY_ATTEMPTS`, no authorisation | test_18 |
| A19 | Two enrolments at once | never share a sensor slot | test_19 |
| A20 | Election settings, candidate/voter edit, backup, password, audit log | all succeed and are audited | test_20 |
| A21 | Database from an older version | migrated, nothing lost | test_21 |
| A22 | Non-ASCII CSRF header | clean 403, no crash | test_22 |

## B. Physical (you run these)
| # | Scenario | Steps | Expected | Pass? |
|---|---|---|---|---|
| B1 | Sensor initialisation | Upload firmware, send `STATUS` | `"sensor":true` | |
| B2 | Fingerprint enrolment | Enrol screen → follow prompts | success, template ID shown | |
| B3 | Fingerprint match | Kiosk → touch enrolled finger | "Fingerprint verified" | |
| B4 | Unknown fingerprint | Touch a different person's finger | "not recognised" | |
| B5 | Other voter's finger | Enrol A and B; verify A's ID with B's finger | "does not belong to the selected voter" | |
| B6 | Arduino unplugged | Unplug USB during idle | Dashboard shows disconnected within ~10 s; kiosk refuses | |
| B7 | USB reconnect | Replug | Auto-reconnect within ~10 s | |
| B8 | Sensor wire removed | Power off, remove a data wire, power on | Sensor "not detected"; no voting | |
| B9 | Live hardware events | Enrol and verify a finger | matching rows appear in Settings → Hardware → Hardware events | |
| B10 | Events survive restart | Restart the server | the same events are still listed | |
| B11 | Camera permission denied | Block camera in browser | Clear message, no voting | |
| B12 | Face match | Enrol, then verify same person | verified | |
| B13 | Face mismatch | Verify with a different person | "does not match" | |
| B14 | Photo attack (limitation) | Show a phone photo | **may pass** — no liveness detection; record the result honestly | |
| B15 | Full demo | Enrol → open → vote → close → results | counts correct | |

## A2. Multi-admin (tests/test_multi_admin.py)
Create by admin1 counts as 1/3 · same admin cannot approve twice · different admin approves → executed · reject → nothing executes · expiry · 3-of-3 reset (2 approvals do nothing) · simultaneous approvals execute once · session replay after logout / idle expiry · gated endpoints only create requests · audit append-only + tamper detection · DB-level refusals · biometric reset gating · hardware failure recorded as `failed` · duplicate pending request refused.

## A3. Inter-ward (tests/test_inter_ward.py)
Same-ward vote · inter-ward vote counted for registered ward · only registered-ward candidates shown · no second vote at another station · invalid/inactive station · station deactivated mid-session · central DB down → 503, nothing recorded, recovers with one vote · ward cannot be changed after voting · no voter→candidate link in schema or audit · masked name before biometrics · voter without ward · same candidate name in two wards · per-ward results and integrity.

## A4. Migration (tests/test_migration.py)
Legacy v1 database upgraded without data loss, old admin password still works, idempotent, fresh DB gets 4 wards/stations.

## A5. Browser (tests/e2e_browser.py)
Two admins signed in in parallel, 4 candidate requests invisible until approved, voter registered by approval, enrolment, election opened by approval, inter-ward vote at PS-W3 with Ward 1 ballot, double vote blocked, results per ward. Screenshots in `tests/shots/`.
