# Windows installation (beginner guide)

## Quick way
1. Install **Python 3.10 or newer** from python.org. On the first screen tick **"Add python.exe to PATH"**.
2. Install **Arduino IDE 2.x** from arduino.cc.
3. Wire the hardware (see `HARDWARE_WIRING.md`) and upload the firmware (steps below).
4. Close the Arduino Serial Monitor. Double-click **`run.bat`**. The first run installs packages (internet needed) and downloads the two face models, then your browser opens `http://localhost:5000`.
5. Sign in with `admin1` / `Admin1@12345` (also `admin2` / `Admin2@12345`, `admin3` / `Admin3@12345`) and change the passwords in **Election & system → Security & backup**. The database is migrated automatically on start; an older database is backed up to `data/backups/` first.

Always use **http://localhost:5000** (not the laptop's network address) — browsers only allow the camera on localhost or HTTPS.

## Upload the Arduino firmware
1. Plug the Uno into USB. In Arduino IDE choose **Tools → Board → Arduino Uno** and **Tools → Port →** the Uno (e.g. COM3). Device Manager → *Ports (COM & LPT)* shows the number too.
2. **Sketch → Include Library → Manage Libraries…** search **"Adafruit Fingerprint Sensor Library"** and click Install (accept dependencies). EEPROM and SoftwareSerial are built in.
3. Open `arduino/smart_evm/smart_evm.ino`, click **Upload**. Check the compile output: if it warns about low dynamic memory (over ~75 %), tell your guide.
4. Open Serial Monitor at 115200, type `STATUS` + Enter. You should see `"sensor":true`. **Close the Serial Monitor afterwards.**

## Manual way (PowerShell)
```powershell
cd smart-evm\backend
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1          # if blocked: Set-ExecutionPolicy -Scope Process Bypass
pip install -r requirements.txt
copy .env.example .env                # edit SERIAL_PORT=COM3 if auto-detect fails
python download_models.py             # face models (once, needs internet)
python manage.py init-db
python manage.py seed-demo            # optional: synthetic candidates + 4 test voters
python app.py                         # then open http://localhost:5000
```

## First demonstration run
1. **Candidates** – add at least two (or run `seed_demo.bat`).
2. **Voters** – add a synthetic voter.
3. **Biometric enrolment** – pick the voter → *Start camera* → *Capture and enrol*; then *Enrol fingerprint* and follow the on-screen steps.
4. **Election & system → Open voting**.
5. Open the home page → *Start voting* → enter voter ID → face → fingerprint → choose candidate → confirm.
6. **Close voting**, then open **Results**.
7. Open **Election & system → Hardware**: the **Hardware events** table lists every event the Arduino sent over USB (use *Export all events* for a CSV copy).

## Common problems
| Problem | Fix |
|---|---|
| `python` / `py` not recognised | Reinstall Python with *Add to PATH* ticked, reopen the window. |
| `pip` not recognised | Use `python -m pip install -r requirements.txt` inside the activated venv. |
| Upload fails ("access denied", "not in sync") | Wrong port or board; unplug D0/D1 wires; close Serial Monitor and Smart EVM; try another cable/USB port. |
| Wrong COM port | Settings → Hardware → choose the port marked *likely Arduino*, or set `SERIAL_PORT` in `.env`. |
| "Port already in use / Access denied" | Another program has the COM port: Serial Monitor, a second Smart EVM window, or the IDE uploading. Close it, then *Save and reconnect*. |
| Sensor not detected | Power off; recheck 4 wires and the pin-1 orientation; keep wires short. |
| Camera permission denied | Click the camera icon in the address bar → Allow → reload. Windows Settings → Privacy → Camera must allow desktop apps/browser. |
| Camera unavailable | Close Zoom/Teams/Camera app; only one program can use it. |
| Face verification fails repeatedly | More front light, no backlight, face fills the oval, remove glasses glare; re-enrol in similar light. |
| "Face models missing" | Run `python download_models.py` (internet), or download the two `.onnx` files manually into `data\models`. |
| "Cannot reach the server" | The black console window was closed; run `run.bat` again. |
| "database is locked" | Close other programs using `data\evm.db`; restart the server. |
