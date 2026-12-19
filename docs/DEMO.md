# Demo procedures

Prepare: `seed_demo.bat` (or `python backend/manage.py seed-demo`), start the app. Open **two browser profiles** (or `http://localhost:5000` and `http://127.0.0.1:5000`) so two admins can be signed in together.

## DEMO 1 — multi-admin approval
1. Browser A: sign in `admin1`. Browser B: sign in `admin2`. (Optionally a third for `admin3`.)
2. A → Candidates → Add candidate (Ward 2) → message "Request sent". The candidate is **not** listed yet (HTTP 202 pending).
3. A → Approvals: request is `Pending 1/2`; the **Approve** button is absent for A (cannot approve own request twice).
4. B → Approvals → Approve → request becomes *Approved & executed*; A's Candidates page now lists it.
5. Rejection: A requests another candidate; B clicks Reject with a reason → status *Rejected*, nothing created.
6. Start election: A requests, B approves. Reset election data: A requests, B approves → still *Pending 2/3*; only after admin3 also approves does it execute.
7. Audit log page: every request/approval/rejection/execution with admins, approvers and reasons; no edit control exists.

## DEMO 2 — inter-ward voting
1. Enrol a Ward 1 voter's face and fingerprint (Biometric enrolment) while the election is in setup.
2. Open the election (2 admins).
3. Kiosk → choose station **PS-W3** → enter the Ward 1 voter ID.
4. Face + fingerprint → "Inter-ward voting" screen: registered Ward 1, station PS-W3, candidates Ward 1, vote counts for Ward 1.
5. The ballot shows **Ward 1 candidates only**. Vote.
6. Try the same voter again at **PS-W1** → "Already voted".
7. Close the election (2 admins) → Results: the vote is under Ward 1; Wards & stations page shows 1 inter-ward vote at PS-W3.
