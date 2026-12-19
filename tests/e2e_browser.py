"""Optional real-browser test (v2: three administrators, approvals, polling stations, inter-ward voting).
Optional real-browser test (needs: pip install playwright && playwright install chromium).
Runs the real Flask server with a fake Arduino and fake face engine, then drives every page in Chromium.
Run:  python tests/e2e_browser.py   (screenshots are written to tests/shots/)"""
import sys, os, threading, time, tempfile, json
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "backend")); sys.path.insert(0, ROOT)
import numpy as np
from tests.harness import FakeArduino
from app import create_app
from playwright.sync_api import sync_playwright

class AnyFace:   # stands in for OpenCV: every camera frame is "the same person"
    threshold = 0.363
    def __init__(self):
        from face_verification import FaceService
        from cryptography.fernet import Fernet
        from pathlib import Path
        self._r = FaceService(Path("."), Fernet.generate_key())
    def status(self): return {"ready": True, "message": "Ready", "models_present": True, "opencv": "fake", "threshold": .363, "method": "fake"}
    def decode_image(self, u): assert u.startswith("data:image/"), u[:30]; return u
    def embed(self, img):
        v = np.random.default_rng(7).normal(size=128).astype(np.float32); return v / np.linalg.norm(v)
    similarity = staticmethod(lambda a, b: float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b))))
    average = lambda self, vs: self._r.average(vs)
    seal = lambda self, v: self._r.seal(v)
    unseal = lambda self, b: self._r.unseal(b)

tmp = tempfile.mkdtemp()
app = create_app({"DATA_DIR": tmp, "TESTING": True})
app.face = AnyFace(); fake = FakeArduino(); app.bridge._open_serial = lambda p: fake
app.bridge.configured_port = "COM_FAKE"; app.bridge._try_connect()
threading.Thread(target=lambda: app.run(host="127.0.0.1", port=5066, threaded=True), daemon=True).start(); time.sleep(1.5)
B = "http://127.0.0.1:5066/"
problems, steps = [], []
def ok(msg): steps.append(msg); print("  ok  ", msg)

os.makedirs(os.path.join(os.path.dirname(os.path.abspath(__file__)), "shots"), exist_ok=True)
os.chdir(os.path.dirname(os.path.abspath(__file__)))

def watch(pg, name):
    pg.on("pageerror", lambda e: problems.append(f"PAGEERROR {name} {pg.url}: {e}"))
    pg.on("console", lambda m: m.type == "error" and "status of 4" not in m.text and problems.append(f"CONSOLE {name} {pg.url}: {m.text}"))
    pg.on("requestfailed", lambda r: problems.append(f"REQFAILED {name} {r.url}"))

def login(pg, user, pw):
    pg.goto(B + "login.html"); pg.fill("#u", user); pg.fill("#p", pw); pg.click("button[type=submit]")
    pg.wait_for_url("**/dashboard.html"); pg.wait_for_selector("#tiles .stat")

def approve_pending(pg, expect):
    """Second administrator approves every pending request through the real Approvals page."""
    pg.goto(B + "approvals.html"); done = 0
    for _ in range(expect):
        pg.wait_for_selector("[data-ok]", timeout=8000); pg.click("[data-ok] >> nth=0")
        pg.click("dialog[open] .actions .btn.primary, dialog[open] .actions .btn.danger"); pg.wait_for_selector(".toast"); time.sleep(.5); done += 1
        pg.goto(B + "approvals.html")
    return done

with sync_playwright() as p:
    br = p.chromium.launch(args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
    ctx = br.new_context(permissions=["camera"], viewport={"width": 1366, "height": 900})
    ctx2 = br.new_context(viewport={"width": 1366, "height": 900})          # separate cookies = independent admin session
    page, p2 = ctx.new_page(), ctx2.new_page(); watch(page, "admin1"); watch(p2, "admin2")

    # ---- kiosk home
    page.goto(B); page.wait_for_selector("#led-usb.ok")
    page.wait_for_selector("#home-station:not([hidden])")
    ok("home: " + page.inner_text("#home-station").replace("\n", " "))
    page.screenshot(path="shots/home.png")

    # ---- two administrators signed in at once
    login(page, "admin1", "Admin1@12345"); login(p2, "admin2", "Admin2@12345")
    page.wait_for_selector("#dash-approvals, .card"); ok("admin1 and admin2 signed in in parallel sessions")
    page.screenshot(path="shots/dashboard.png", full_page=True)

    # ---- candidates for Ward 1 and Ward 3 (each is a request that needs the 2nd admin)
    page.goto(B + "candidates.html"); page.wait_for_selector("#add-cand:not([disabled])")
    for ward, n in (("1", "Alpha One"), ("1", "Beta Two"), ("3", "Gamma Three"), ("3", "Delta Four")):
        page.click("#add-cand"); page.select_option("#c-ward", ward); page.fill("#c-name", n); page.fill("#c-party", "Test Party"); page.click("#cform button[type=submit]")
        page.wait_for_selector(".toast"); time.sleep(.4)
    assert page.locator("#cand-list h3").count() == 0, "candidates must NOT exist before approval"
    ok("candidates: 4 add-requests created; none exists before approval")
    approve_pending(p2, 4); page.goto(B + "candidates.html"); page.wait_for_selector("#cand-list h3:has-text('Gamma Three')")
    ok("candidates: admin2 approved 4 requests; candidates now listed")
    page.screenshot(path="shots/candidates.png")

    # ---- voter registered in Ward 1
    page.goto(B + "voters.html"); page.wait_for_selector("#add-voter")
    page.click("#add-voter"); page.fill("#f-name", "Test Voter"); page.select_option("#f-ward", "1"); page.click("#vform button[type=submit]"); page.wait_for_selector(".toast")
    approve_pending(p2, 1); page.goto(B + "voters.html"); page.wait_for_selector("#vbody td.code"); code = page.inner_text("#vbody td.code").strip()
    ok(f"voters: {code} registered in Ward 1 after approval")

    # ---- biometric enrolment (direct, then locked)
    page.goto(B + "biometric-registration.html"); page.wait_for_selector("#fp-hw dt")
    page.click("#cam-start"); page.wait_for_selector("#cam-capture:not([disabled])", timeout=8000)
    page.click("#cam-capture"); page.wait_for_selector("#face-msg .alert.ok", timeout=15000)
    page.wait_for_selector("#fp-enroll:not([disabled])"); page.click("#fp-enroll"); page.wait_for_selector("#fp-msg .alert.ok", timeout=15000)
    ok("face + fingerprint enrolled from the browser")

    # ---- approvals, wards, audit pages
    page.goto(B + "approvals.html"); page.wait_for_selector("#ap-tiles .stat"); page.click(".chip:has-text('History')") if page.locator(".chip:has-text('History')").count() else None
    time.sleep(.6); page.screenshot(path="shots/approvals.png", full_page=True)
    page.goto(B + "wards.html"); page.wait_for_selector(".ward-h, .card"); page.screenshot(path="shots/wards.png", full_page=True)
    page.goto(B + "audit.html"); page.wait_for_selector("table tbody tr"); page.screenshot(path="shots/audit.png", full_page=True)
    ok("approvals / wards / audit pages render")

    # ---- open the election (2-of-3)
    page.goto(B + "settings.html"); page.wait_for_selector("#el-open:not([disabled])"); page.click("#el-open"); page.click("dialog[open] .actions .btn.primary, dialog[open] .actions .btn.danger"); page.wait_for_selector(".toast")
    page.reload(); page.wait_for_selector("#el-pill .pill"); assert "open" not in page.inner_text("#el-pill").lower().replace("not open", ""), page.inner_text("#el-pill")
    approve_pending(p2, 1); page.goto(B + "settings.html"); page.wait_for_selector("#el-pill .pill.ok"); ok("election opened only after admin2 approved: " + page.inner_text("#el-pill"))

    # ---- kiosk: voter from Ward 1 votes at the Ward 3 station
    kp = ctx.new_page(); watch(kp, "kiosk")
    kp.goto(B + "verification.html"); kp.wait_for_selector(".station-btn")
    kp.screenshot(path="shots/kiosk_station.png")
    kp.click(".station-btn:has-text('PS-W3')"); kp.wait_for_selector("#vid"); kp.screenshot(path="shots/kiosk_id.png")
    kp.fill("#vid", code); kp.click("#id-form button")
    kp.wait_for_selector("#face-go:not([disabled])", timeout=10000)
    assert "Ward" not in kp.inner_text(".who-card"), "ward/full name shown before biometrics"
    ok("kiosk: masked name only before biometrics: " + kp.inner_text(".who-card").replace("\n", " "))
    kp.click("#face-go"); kp.wait_for_selector("#fp-go", timeout=10000)
    fake.next_match = 1; kp.click("#fp-go"); kp.wait_for_selector("#go-ballot", timeout=20000)
    assert "Inter-ward" in kp.inner_text(".stage"), kp.inner_text(".stage"); kp.screenshot(path="shots/kiosk_ward_check.png")
    kp.click("#go-ballot"); kp.wait_for_url("**/voting.html"); kp.wait_for_selector(".cand")
    names = [t.inner_text() for t in kp.locator(".cand .nm").all()]
    assert any("Alpha" in n for n in names) and not any("Gamma" in n for n in names), names
    ok("ballot shows ONLY Ward 1 candidates at the Ward 3 station: " + ", ".join(names)); kp.screenshot(path="shots/kiosk_ballot.png")
    kp.click(".cand >> nth=0"); kp.click("#review"); kp.screenshot(path="shots/kiosk_confirm.png"); kp.click("#cf-ok"); kp.wait_for_selector(".success", timeout=10000)
    ok("vote recorded: " + kp.inner_text(".success p").replace("\n", " ")); kp.screenshot(path="shots/kiosk_done.png")
    kp.goto(B + "verification.html"); kp.wait_for_selector("#vid"); kp.fill("#vid", code); kp.click("#id-form button"); kp.wait_for_selector("#id-err .alert")
    ok("double vote at another station blocked: " + kp.inner_text("#id-err").replace("\n", " "))

    # ---- close with approval, results per ward
    page.goto(B + "settings.html"); page.wait_for_selector("#el-close:not([disabled])"); page.click("#el-close"); page.click("dialog[open] .actions .btn.danger"); page.wait_for_selector(".toast")
    approve_pending(p2, 1)
    page.goto(B + "results.html"); page.wait_for_selector(".bar-row"); ok("results: " + page.inner_text("#res-card .alert strong")); page.screenshot(path="shots/results.png", full_page=True)
    page.goto(B + "dashboard.html"); page.wait_for_selector("#tiles .stat"); page.screenshot(path="shots/dashboard_end.png", full_page=True)
    page.set_viewport_size({"width": 390, "height": 800}); page.goto(B + "approvals.html"); page.wait_for_selector("#ap-tiles .stat"); page.screenshot(path="shots/approvals_mobile.png")
    br.close()

print("\nSTEPS:", len(steps)); print("PROBLEMS:", len(problems)); [print("  !!", x) for x in problems]
sys.exit(1 if problems else 0)
