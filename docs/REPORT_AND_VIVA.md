# Smart EVM — project report notes and viva questions
*Only features that exist in this package are described. Nothing here has been hardware-tested by the author.*

## Abstract
Smart EVM is an educational prototype of an electronic voting machine. A voter is identified by a face check (laptop camera + OpenCV) and a fingerprint check (R307S sensor on an Arduino Uno). A Flask server decides whether the voter may vote, stores one anonymous ballot, and shows results. Every hardware event the Arduino produces is sent over USB and stored in the database as a technical event log.

## Introduction and problem statement
Manual voting can suffer from impersonation and duplicate voting. Biometric checks make impersonation harder. The project shows how two biometric factors, a database and a user interface can work together in one small system.

## Objectives
* Verify identity with face and fingerprint before voting.
* Allow exactly one ballot per eligible voter.
* Keep voter identity separate from the vote.
* Provide an admin console, results and logs.
* Be easy to run on a Windows laptop.

## Existing and proposed system
*Existing:* paper lists, ink marks, or standalone EVMs. *Proposed:* a laptop-based prototype with two biometric checks and a software audit trail. It is not tamper-proof and is not certified.

## Scope and limits
Synthetic test voters only; single laptop; no liveness detection; not for official elections; real use would need independent security review, legal approval, accessibility review and election audit procedures.

## Requirements
**Hardware:** Arduino Uno, R307S fingerprint sensor, jumper wires, USB cable, Windows laptop with camera (and a 1 kΩ + 2 kΩ resistor for the sensor RX line). **Software:** Python 3.10+, Flask, OpenCV (YuNet + SFace models), PySerial, cryptography, SQLite, Arduino IDE with the Adafruit Fingerprint library, a modern browser.

## Architecture
```
Face:        Laptop camera → browser (getUserMedia) → one JPEG frame → Flask → OpenCV compare
Fingerprint: R307S → Arduino Uno → USB serial → Python serial bridge → Flask → website
Vote:        Website → Flask → eligibility checks → one anonymous ballot → results
Logging:     Arduino → USB serial → serial bridge → hardware_events table (SQLite)
```
Block diagram: *Voter → Browser → Flask (+SQLite) ⇄ Serial bridge ⇄ Arduino ⇄ R307S*.

## Voting algorithm (flowchart in words)
1. Enter voter ID → server checks election open, voter active, eligible, not voted, enrolled → creates a session token.
2. Browser sends a frame → server computes face embedding → cosine similarity ≥ 0.363 with stored embedding? If no, count an attempt (max 3).
3. Server sends `VERIFY` to the Arduino → sensor returns matched template ID → equals this voter's ID? If no, count an attempt.
4. Both true → session becomes *authorised* (3-minute window).
5. Voter picks a candidate → one database transaction: mark voter as voted (only if still not voted), mark session used, insert ballot → commit.

## Database (SQLite)
`admins` · `voters` (voter_code, name, ward, eligibility, has_voted, fingerprint_template_id) · `face_references` (voter_id → encrypted embedding) · `candidates` · `election` (one row: status) · `vote_sessions` (temporary verification state, links to voter) · `ballots` (ballot_id, candidate_id **only**) · `hardware_events` (live USB events) · `audit_logs`.
Relationships: face_references→voters (1:1); vote_sessions→voters (many:1); ballots→candidates (many:1). **No link exists from ballots to voters or sessions**, and ballots carry no timestamp.

## Modules
Admin console (dashboard, voters, candidates, enrolment, election control, diagnostics, hardware events, backup) · Kiosk (home, verification, ballot, results) · Face service · Serial bridge · Arduino firmware · event logger.

## Testing
See `TEST_PLAN.md`: 15 simulated tests passed; the physical tests are for you to run.

## Advantages
Two-factor biometric check; server-enforced single vote; separation of identity and ballot; clear diagnostics; offline-capable; low cost.

## Limitations
No liveness detection (a photo may fool the face check); optical sensor can be fooled by good fingerprint copies; the admin who controls the laptop and database is trusted; single point of failure; no formal security audit; SoftwareSerial at 57600 baud can be fragile; face accuracy depends on lighting.

## Security and privacy
Password hashing (Werkzeug), signed sessions, CSRF tokens, login lockout, server-side checks for every step, validated event lines from the Arduino, encrypted face embeddings (Fernet), no stored camera pictures, fingerprint templates stay inside the sensor, ballots anonymous, audit log records who voted but not what, database backup.

## Future scope
Liveness detection, tamper-evident ballot log (hash chain), voter-verifiable paper trail, RTC module for calendar time, encrypted database, multi-booth server, accessibility features, independent security review.

## Conclusion
The prototype shows how face and fingerprint verification, a transactional database and a simple interface can be combined into a working voting demonstration, while being honest about its limits.

## Viva questions and answers
1. **What is this project?** An educational electronic voting machine that checks face and fingerprint before allowing one anonymous vote.
2. **Is it suitable for real elections?** No. It is a prototype; real elections need security audits, legal approval and certification.
3. **Why two biometrics?** One factor can fail or be fooled; using both makes impersonation harder.
4. **How does face verification work?** YuNet finds the face, SFace converts it to 128 numbers, and cosine similarity compares it with the stored signature.
5. **What is cosine similarity?** A score of how similar two number lists are, from -1 to 1. Here ≥ 0.363 means "same person".
6. **Is face *detection* the same as *verification*?** No. Detection only finds a face; verification checks whose face it is.
7. **Do you have liveness detection?** No. A photo might pass. That is a stated limitation.
8. **Are camera pictures stored?** No. Frames are processed in memory; only an encrypted embedding is stored.
9. **How is the browser camera used?** With `navigator.mediaDevices.getUserMedia()` after permission; one frame is sent to Flask; tracks are stopped afterwards.
10. **Why not open the camera with OpenCV directly?** Two programs cannot use the same camera at once, and the browser already holds it.
11. **What does the fingerprint sensor do?** It scans, builds a template, stores it inside itself and searches it on request.
12. **Where are fingerprint templates stored?** Inside the R307S sensor, not in the database. The database stores only the template ID.
13. **Why SoftwareSerial for the sensor?** The Uno's single hardware serial port (D0/D1) is used by the USB link to the laptop.
14. **Why a voltage divider on the sensor RX?** The Uno outputs 5 V but the sensor logic is 3.3 V.
15. **Why must the Serial Monitor be closed?** Only one program can open a COM port at a time.
16. **What is the serial protocol?** Text commands (`VERIFY`, `ENROLL 5`…) from the PC and one JSON line per reply from the Arduino, at 115200 baud.
17. **What happens if the Arduino is unplugged?** The bridge marks it disconnected and retries; the kiosk refuses to continue, so nobody is authorised.
18. **Where is the event log stored?** The Arduino sends each event over USB as soon as it happens and Flask saves it in SQLite. The trade-off: events produced while the USB cable is unplugged are not recorded.
19. **Why elapsed seconds, not date/time?** There is no real-time clock; the Arduino can only count time since power-up.
20. **Could an event be lost because of a repeated id?** No. The database keeps every valid event as its own row, even if the Arduino repeats an `event_id` after its EEPROM counter is reset.
21. **How do you stop double voting?** A transaction updates `has_voted` only if it is still 0; the database write lock means only one request wins.
22. **How is ballot secrecy kept?** Ballots contain only a random ID and the candidate; no voter ID, session or timestamp; the audit log never records the choice.
23. **Can an admin still find who voted for whom?** Not from the stored data in this design, but a malicious admin with full control of the machine could modify the software — a limitation of any single-machine prototype.
24. **Why SQLite?** Simple, file-based, supports transactions — ideal for a prototype.
25. **How are passwords stored?** As salted hashes (Werkzeug), never in plain text.
26. **What is CSRF and how is it handled?** An attack that makes your browser send unwanted requests; every change request must carry a secret token tied to the session.
27. **What if the election is closed?** The server refuses to start sessions or accept ballots.
28. **How are face data protected?** Embeddings are encrypted with a Fernet key kept in the data folder.
29. **What are the main limitations?** No liveness, optical sensor can be spoofed, trusted admin, no certification, lighting sensitivity.
30. **How could you improve it?** Add liveness detection, a tamper-evident hash chain, an RTC, paper audit trail and independent security testing.


---
**v2 note:** this report describes the original single-admin design. Version 2 adds three administrators with 2-of-3 approval and inter-ward voting; see `docs/MULTI_ADMIN.md`, `docs/INTER_WARD.md` and `docs/CHANGES.md`. Viva answer 23 still holds: ballots hold no voter link, but `voter_participation` records who voted where.
