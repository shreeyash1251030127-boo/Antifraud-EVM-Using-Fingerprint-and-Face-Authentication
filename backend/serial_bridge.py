"""USB serial bridge between Flask and the Arduino Uno.

Protocol (newline-terminated, 115200 baud) is documented in docs/SERIAL_PROTOCOL.md.
PC -> Arduino : PING | STATUS | ENROLL <id> | VERIFY | DELETE <id> | EMPTY | CANCEL
Arduino -> PC : one JSON object per line, always with a "type" field.

Only this module touches the COM port. Commands run one at a time (a lock),
each as a Job that the web layer can poll for live progress.
"""
import json
import logging
import threading
import time
import uuid

log = logging.getLogger("evm.serial")

FINAL_TYPE = {
    "PING": "pong", "STATUS": "status", "ENROLL": "enroll_result",
    "VERIFY": "fingerprint_result", "DELETE": "delete_result", "EMPTY": "empty_result",
}
TIMEOUT = {"PING": 3, "STATUS": 4, "ENROLL": 80, "VERIFY": 25, "DELETE": 6, "EMPTY": 10}
USB_HINTS = ("arduino", "ch340", "usb-serial", "usb serial", "usb2.0-serial", "ftdi")
USB_VIDS = {0x2341, 0x2A03, 0x1A86, 0x0403}


class Job:
    def __init__(self, command, owner="", meta=None, on_complete=None):
        self.id = uuid.uuid4().hex[:16]
        self.command = command
        self.cmd = command.split()[0]
        self.owner = owner
        self.meta = meta or {}
        self.on_complete = on_complete
        self.status = "queued"      # queued | running | done | failed | timeout
        self.steps = []             # progress step names, in order
        self.result = None          # final JSON from the Arduino
        self.error = ""
        self.outcome = ""           # set by on_complete callbacks
        self.message = ""
        self.created = time.time()
        self._got_final = threading.Event()
        self.finished_flag = False

    @property
    def finished(self):
        return self.finished_flag

    def to_dict(self):
        return {
            "job_id": self.id, "command": self.cmd, "status": self.status,
            "finished": self.finished, "step": self.steps[-1] if self.steps else "",
            "steps": self.steps, "outcome": self.outcome, "message": self.message or self.error,
            "template_id": self.meta.get("template_id"),
        }


class SerialBridge:
    def __init__(self, port="", baud=115200, event_sink=None):
        self.configured_port = port or ""
        self.baud = baud
        self.event_sink = event_sink
        self._ser = None
        self._state_lock = threading.RLock()
        self._cmd_lock = threading.Lock()
        self._current = None
        self._jobs = {}
        self._jobs_lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = None
        self._status_fail = 0
        self.state = {
            "connected": False, "port": "", "firmware": "", "sensor_ok": False,
            "templates": 0, "uptime_s": 0, "last_message_at": 0.0,
            "last_error": "Not started", "reconnects": 0, "boot_count": 0,
        }

    # ------------------------------------------------------------ lifecycle
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._manager, name="serial-manager", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._wake.set()
        self._close("stopped")

    def reconnect(self, port=None):
        if port is not None:
            self.configured_port = port.strip()
        self._close("Reconnecting...")
        self._wake.set()

    # --------------------------------------------------------------- helpers
    def _open_serial(self, port):
        try:
            import serial
        except ImportError as exc:
            raise RuntimeError("pyserial is not installed (pip install pyserial).") from exc
        return serial.Serial(port, self.baud, timeout=0.5, write_timeout=2)

    def list_ports(self):
        try:
            from serial.tools import list_ports
        except ImportError:
            return []
        out = []
        for p in list_ports.comports():
            text = f"{p.description} {p.manufacturer or ''}".lower()
            likely = any(h in text for h in USB_HINTS) or (p.vid in USB_VIDS)
            out.append({"device": p.device, "description": p.description, "likely_arduino": bool(likely)})
        return out

    def _pick_port(self):
        if self.configured_port:
            return self.configured_port
        likely = [p["device"] for p in self.list_ports() if p["likely_arduino"]]
        return likely[0] if likely else ""

    def _set_error(self, msg):
        with self._state_lock:
            self.state["last_error"] = msg
            self.state["connected"] = False

    def _close(self, reason):
        with self._state_lock:
            ser, self._ser = self._ser, None
            self.state.update(connected=False, sensor_ok=False, last_error=reason)
        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass
        job = self._current
        if job is not None and not job._got_final.is_set():
            job.error = "Arduino disconnected: " + reason
            job._got_final.set()

    # --------------------------------------------------------------- manager
    def _manager(self):
        while not self._stop.is_set():
            try:
                if self._ser is None:
                    self._try_connect()
                    self._wake.wait(3.0)
                    self._wake.clear()
                else:
                    self._wake.wait(8.0)
                    self._wake.clear()
                    if self._ser is not None and not self._stop.is_set():
                        self._keepalive()
            except Exception as exc:  # never let the manager die
                log.exception("serial manager error")
                self._set_error(f"Bridge error: {exc}")
                time.sleep(2)

    def _try_connect(self):
        port = self._pick_port()
        if not port:
            self._set_error("No Arduino found. Plug in the USB cable, or pick a port in Settings.")
            return
        try:
            ser = self._open_serial(port)
        except Exception as exc:
            self._set_error(f"Cannot open {port}: {exc}")
            return
        with self._state_lock:
            self._ser = ser
            self.state["port"] = port
        threading.Thread(target=self._reader, args=(ser,), name="serial-reader", daemon=True).start()
        time.sleep(2.2)  # the Uno resets when the port opens
        for _ in range(3):
            job = self.submit("PING", owner="system", wait=True)
            if job.status == "done":
                break
        else:
            self._close(f"{port} opened but the Arduino did not answer. Is smart_evm.ino uploaded?")
            return
        with self._state_lock:
            self.state["connected"] = True
            self.state["reconnects"] += 1
            self.state["last_error"] = ""
        self.refresh_status()

    def _keepalive(self):
        if self._cmd_lock.locked():
            return
        job = self.refresh_status()
        if job.status != "done":
            self._status_fail += 1
            if self._status_fail >= 2:
                self._status_fail = 0
                self._close("Arduino stopped responding.")
        else:
            self._status_fail = 0

    # ---------------------------------------------------------------- reader
    def _reader(self, ser):
        while not self._stop.is_set() and ser is self._ser:
            try:
                raw = ser.readline()
            except Exception as exc:
                if ser is self._ser:
                    self._close(f"Serial connection lost ({exc.__class__.__name__}).")
                    self._wake.set()
                return
            if not raw:
                continue
            try:
                msg = json.loads(raw.decode("utf-8", "replace").strip())
            except ValueError:
                continue
            if isinstance(msg, dict) and "type" in msg:
                self._dispatch(msg)

    def _dispatch(self, msg):
        kind = msg.get("type")
        with self._state_lock:
            self.state["last_message_at"] = time.time()
        if kind == "boot":
            with self._state_lock:
                self.state.update(firmware=str(msg.get("fw", "")), boot_count=int(msg.get("boot", 0) or 0))
            job = self._current
            if job is not None and job.cmd != "PING":
                job.error = "The Arduino restarted during the operation."
                job._got_final.set()
            return
        if kind == "log":
            if self.event_sink:
                try:
                    self.event_sink(msg)
                except Exception:
                    log.exception("event sink failed")
            return
        if kind == "status":
            with self._state_lock:
                self.state.update(
                    sensor_ok=bool(msg.get("sensor")),
                    templates=int(msg.get("templates", 0) or 0), uptime_s=int(msg.get("uptime_s", 0) or 0),
                    firmware=str(msg.get("fw", self.state["firmware"])),
                )
        job = self._current
        if job is None:
            return
        if kind == "progress":
            job.steps.append(str(msg.get("step", "")))
        elif kind == "error":
            job.error = str(msg.get("msg", "Arduino reported an error."))
            job._got_final.set()
        elif kind == FINAL_TYPE.get(job.cmd):
            job.result = msg
            job._got_final.set()

    # -------------------------------------------------------------- commands
    def submit(self, command, owner="", meta=None, on_complete=None, wait=False):
        job = Job(command, owner, meta, on_complete)
        with self._jobs_lock:
            self._jobs[job.id] = job
            if len(self._jobs) > 60:
                for old in sorted(self._jobs.values(), key=lambda j: j.created)[:20]:
                    if old.finished:
                        self._jobs.pop(old.id, None)
        t = threading.Thread(target=self._execute, args=(job,), name="serial-job", daemon=True)
        t.start()
        if wait:
            t.join()
        return job

    def get_job(self, job_id):
        with self._jobs_lock:
            return self._jobs.get(job_id)

    def _execute(self, job):
        final = "failed"
        with self._cmd_lock:
            ser = self._ser
            if ser is None:
                job.error = "The Arduino is not connected."
            else:
                self._current = job
                job.status = "running"
                try:
                    ser.write((job.command + "\n").encode("ascii"))
                    ser.flush()
                    got = job._got_final.wait(TIMEOUT.get(job.cmd, 10))
                    if got and job.result is not None:
                        final = "done"
                    elif not got:
                        final, job.error = "timeout", "The Arduino did not answer in time."
                        if job.cmd in ("ENROLL", "VERIFY"):
                            # Ask the Arduino to abort, then wait for its (late) reply so it
                            # cannot be mistaken for the answer to the next command.
                            job._got_final.clear()
                            try:
                                ser.write(b"CANCEL\n")
                                ser.flush()
                                job._got_final.wait(4)
                            except Exception:
                                pass
                except Exception as exc:
                    job.error = f"Serial write failed: {exc}"
                    self._close(str(exc))
                finally:
                    self._current = None
        # The status only becomes final after the callback has saved its result,
        # so a polling browser never sees "finished" with an empty outcome.
        job.status = final
        if job.on_complete:
            try:
                job.on_complete(job)
            except Exception:
                log.exception("job callback failed")
                job.outcome, job.message = "error", "Internal error while saving the result."
        job.finished_flag = True

    def refresh_status(self):
        return self.submit("STATUS", owner="system", wait=True)

    def busy(self):
        return self._cmd_lock.locked()

    def snapshot(self):
        with self._state_lock:
            s = dict(self.state)
        age = time.time() - s["last_message_at"] if s["last_message_at"] else None
        s["seconds_since_message"] = round(age, 1) if age is not None else None
        s["connected"] = bool(s["connected"] and self._ser is not None)
        s["configured_port"] = self.configured_port
        s["busy"] = self.busy()
        return s

    def sensor_ready(self, fresh=True):
        """Return (ok, message). With fresh=True a live STATUS is requested first."""
        if self._ser is None or not self.snapshot()["connected"]:
            return False, "Arduino is not connected. Check the USB cable and COM port."
        if fresh:
            if self.busy():
                return False, "The sensor is busy with another operation. Try again in a moment."
            job = self.refresh_status()
            if job.status != "done":
                return False, job.error or "The Arduino did not answer."
        if not self.snapshot()["sensor_ok"]:
            return False, "Fingerprint sensor not detected. Check the 4 sensor wires (VCC, GND, TX, RX)."
        return True, ""
