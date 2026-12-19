/*
 * Smart EVM - Arduino Uno firmware (educational prototype)  v1.0
 *
 * Hardware : Arduino Uno + R307S optical fingerprint sensor (USB link to the PC)
 * Library  : "Adafruit Fingerprint Sensor Library" (Library Manager). The R307S speaks
 *            the same packet protocol (default 57600 baud) - confirm with the STATUS command.
 *
 * Wiring (see docs/HARDWARE_WIRING.md - verify the sensor connector BEFORE powering):
 *   Sensor TXD  -> D2   (SoftwareSerial RX)
 *   Sensor RXD  <- D3   (SoftwareSerial TX, use a 1k/2k divider: sensor is 3.3 V logic)
 *   The USB cable uses the Uno's hardware serial (D0/D1) for the PC link, so D0/D1 stay FREE
 *   of wires. That is why the sensor is on SoftwareSerial D2/D3.
 *
 * PC link  : 115200 baud, newline-terminated.  See docs/SERIAL_PROTOCOL.md.
 *   PC -> Uno :  PING | STATUS | ENROLL <id> | VERIFY | DELETE <id> | EMPTY | CANCEL
 *   Uno -> PC :  one JSON object per line, always with a "type" field.
 *
 * Events   : every hardware event is sent straight to the PC as a {"type":"log",...} line
 *            and stored by the Flask backend in SQLite. Nothing is stored on the Arduino
 *            (events produced while the USB link is down are not recorded).
 *            There is no real-time clock: elapsed_seconds counts from power-up, and
 *            event_id = B<boot number>-<sequence>, so IDs stay unique across restarts.
 *            Candidate choices are NEVER sent to or stored by this firmware.
 */
#include <SoftwareSerial.h>
#include <Adafruit_Fingerprint.h>
#include <EEPROM.h>

#define FW_VERSION        "1.0"
#define PC_BAUD           115200
#define SENSOR_BAUD       57600
#define MAX_TEMPLATE_ID   127            // fingerFastSearch() scans 0..162; we stay below
#define VERIFY_WAIT_MS    15000UL
#define ENROLL_WAIT_MS    20000UL
#define LIFT_WAIT_MS      10000UL

SoftwareSerial sensorSerial(2, 3);       // RX, TX
Adafruit_Fingerprint finger(&sensorSerial);

bool sensorOk = false;
uint16_t bootNo = 0;
uint16_t eventSeq = 0;
char cmdBuf[24];
uint8_t cmdLen = 0;
char lastEventId[14] = "";

// ---------------------------------------------------------------- JSON helpers
// Everything is printed straight to Serial - no String objects, so no heap use.
void jsonStart(const __FlashStringHelper *type) {
  Serial.print(F("{\"type\":\""));
  Serial.print(type);
  Serial.print('"');
}
void jsonEnd() { Serial.println('}'); }

void sendProgress(const __FlashStringHelper *step) {
  jsonStart(F("progress"));
  Serial.print(F(",\"step\":\""));
  Serial.print(step);
  Serial.print('"');
  jsonEnd();
}

void sendError(const __FlashStringHelper *msg) {
  jsonStart(F("error"));
  Serial.print(F(",\"msg\":\""));
  Serial.print(msg);
  Serial.print('"');
  jsonEnd();
}

// ---------------------------------------------------------------- event logging
void makeEventId() {
  eventSeq++;
  snprintf(lastEventId, sizeof(lastEventId), "B%03u-%04u", bootNo, eventSeq);
}

// Sends one event line to the PC. fid < 0 means "not applicable" (JSON null).
void logEvent(const __FlashStringHelper *type, int fid, const char *status) {
  makeEventId();
  unsigned long sec = millis() / 1000UL;
  jsonStart(F("log"));
  Serial.print(F(",\"event_id\":\""));   Serial.print(lastEventId);
  Serial.print(F("\",\"event_type\":\"")); Serial.print(type);
  Serial.print(F("\",\"fingerprint_id\":"));
  if (fid >= 0) Serial.print(fid); else Serial.print(F("null"));
  Serial.print(F(",\"status\":\""));     Serial.print(status);
  Serial.print(F("\",\"elapsed_seconds\":")); Serial.print(sec);
  jsonEnd();
}

// ---------------------------------------------------------------------- sensor
bool sensorInit() {
  sensorSerial.begin(SENSOR_BAUD);
  delay(50);
  sensorOk = finger.verifyPassword();
  if (sensorOk) finger.getTemplateCount();
  return sensorOk;
}

bool ensureSensor() {
  if (!sensorOk) sensorInit();
  return sensorOk;
}

// Reads a command typed by the PC while a long operation is running.
bool pollCancel() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n') {
      cmdBuf[cmdLen] = 0;
      cmdLen = 0;
      if (strcmp(cmdBuf, "CANCEL") == 0) return true;
    } else if (c != '\r' && cmdLen < sizeof(cmdBuf) - 1) {
      cmdBuf[cmdLen++] = c;
    }
  }
  return false;
}

#define ST_TIMEOUT   0xF0
#define ST_CANCELLED 0xF1

// Wait for a finger image. Returns FINGERPRINT_OK, ST_TIMEOUT, ST_CANCELLED or a sensor code.
uint8_t waitForImage(unsigned long limit) {
  unsigned long start = millis();
  uint8_t errors = 0;
  while (millis() - start < limit) {
    if (pollCancel()) return ST_CANCELLED;
    uint8_t p = finger.getImage();
    if (p == FINGERPRINT_OK) return p;
    if (p == FINGERPRINT_NOFINGER) { errors = 0; }
    else if (p == FINGERPRINT_PACKETRECIEVEERR || p == FINGERPRINT_IMAGEFAIL) {
      if (++errors > 25) return p;   // sensor stopped answering
    }
    delay(60);
  }
  return ST_TIMEOUT;
}

bool waitForLift(unsigned long limit) {
  unsigned long start = millis();
  while (millis() - start < limit) {
    if (pollCancel()) return false;
    if (finger.getImage() == FINGERPRINT_NOFINGER) return true;
    delay(80);
  }
  return false;
}

// -------------------------------------------------------------------- commands
void cmdPing() {
  jsonStart(F("pong"));
  jsonEnd();
}

void cmdStatus() {
  sensorOk = finger.verifyPassword();
  if (sensorOk) finger.getTemplateCount();
  jsonStart(F("status"));
  Serial.print(F(",\"fw\":\"" FW_VERSION "\""));
  Serial.print(F(",\"sensor\":")); Serial.print(sensorOk ? F("true") : F("false"));
  Serial.print(F(",\"templates\":")); Serial.print(sensorOk ? finger.templateCount : 0);
  Serial.print(F(",\"uptime_s\":")); Serial.print(millis() / 1000UL);
  jsonEnd();
}

void enrollResult(int id, bool ok, const __FlashStringHelper *err) {
  jsonStart(F("enroll_result"));
  Serial.print(F(",\"template_id\":")); Serial.print(id);
  Serial.print(F(",\"ok\":"));          Serial.print(ok ? F("true") : F("false"));
  Serial.print(F(",\"error\":\""));     Serial.print(err);
  Serial.print(F("\",\"event_id\":\"")); Serial.print(lastEventId);
  Serial.print('"');
  jsonEnd();
}

void enrollFail(int id, const __FlashStringHelper *code, const char *status) {
  logEvent(F("ENROLL_FAIL"), id, status);
  enrollResult(id, false, code);
}

void cmdEnroll(int id) {
  if (id < 1 || id > MAX_TEMPLATE_ID) { logEvent(F("ENROLL_FAIL"), -1, "bad_id"); enrollResult(id, false, F("bad_id")); return; }
  if (!ensureSensor()) { logEvent(F("SENSOR_ERROR"), id, "not_found"); enrollResult(id, false, F("sensor_not_found")); return; }

  sendProgress(F("place_finger"));
  uint8_t p = waitForImage(ENROLL_WAIT_MS);
  if (p == ST_TIMEOUT)   { enrollFail(id, F("timeout"), "timeout"); return; }
  if (p == ST_CANCELLED) { enrollFail(id, F("cancelled"), "cancelled"); return; }
  if (p != FINGERPRINT_OK) { enrollFail(id, F("sensor"), "sensor_error"); return; }
  sendProgress(F("scanning"));
  if (finger.image2Tz(1) != FINGERPRINT_OK) { enrollFail(id, F("bad_image"), "bad_image"); return; }

  // Refuse a finger that is already stored under a different ID.
  if (finger.fingerFastSearch() == FINGERPRINT_OK && finger.fingerID != id) {
    enrollFail(id, F("duplicate_finger"), "duplicate"); return;
  }

  sendProgress(F("remove_finger"));
  if (!waitForLift(LIFT_WAIT_MS)) { enrollFail(id, F("timeout"), "timeout"); return; }

  sendProgress(F("place_again"));
  p = waitForImage(ENROLL_WAIT_MS);
  if (p == ST_TIMEOUT)   { enrollFail(id, F("timeout"), "timeout"); return; }
  if (p == ST_CANCELLED) { enrollFail(id, F("cancelled"), "cancelled"); return; }
  if (p != FINGERPRINT_OK) { enrollFail(id, F("sensor"), "sensor_error"); return; }
  sendProgress(F("scanning"));
  if (finger.image2Tz(2) != FINGERPRINT_OK) { enrollFail(id, F("bad_image"), "bad_image"); return; }

  sendProgress(F("storing"));
  p = finger.createModel();
  if (p == FINGERPRINT_ENROLLMISMATCH) { enrollFail(id, F("mismatch"), "mismatch"); return; }
  if (p != FINGERPRINT_OK)             { enrollFail(id, F("sensor"), "sensor_error"); return; }
  if (finger.storeModel(id) != FINGERPRINT_OK) { enrollFail(id, F("storage"), "storage"); return; }

  finger.getTemplateCount();
  logEvent(F("ENROLL_OK"), id, "OK");
  enrollResult(id, true, F(""));
}

void verifyResult(bool verified, int id, int conf, const __FlashStringHelper *reason) {
  jsonStart(F("fingerprint_result"));
  Serial.print(F(",\"template_id\":")); Serial.print(id);
  Serial.print(F(",\"verified\":"));    Serial.print(verified ? F("true") : F("false"));
  Serial.print(F(",\"confidence\":"));  Serial.print(conf);
  Serial.print(F(",\"reason\":\""));    Serial.print(reason);
  Serial.print(F("\",\"event_id\":\"")); Serial.print(lastEventId);
  Serial.print('"');
  jsonEnd();
}

void cmdVerify() {
  if (!ensureSensor()) { logEvent(F("SENSOR_ERROR"), -1, "not_found"); verifyResult(false, 0, 0, F("sensor_not_found")); return; }
  sendProgress(F("place_finger"));
  uint8_t p = waitForImage(VERIFY_WAIT_MS);
  if (p == ST_TIMEOUT)   { logEvent(F("VERIFY_TIMEOUT"), -1, "timeout"); verifyResult(false, 0, 0, F("timeout")); return; }
  if (p == ST_CANCELLED) { logEvent(F("VERIFY_CANCELLED"), -1, "cancelled"); verifyResult(false, 0, 0, F("cancelled")); return; }
  if (p != FINGERPRINT_OK) { sensorOk = false; logEvent(F("SENSOR_ERROR"), -1, "sensor_error"); verifyResult(false, 0, 0, F("sensor_error")); return; }

  sendProgress(F("matching"));
  if (finger.image2Tz(1) != FINGERPRINT_OK) { logEvent(F("VERIFY_FAIL"), -1, "bad_image"); verifyResult(false, 0, 0, F("bad_image")); return; }
  p = finger.fingerFastSearch();
  if (p == FINGERPRINT_OK) {
    logEvent(F("VERIFY_MATCH"), finger.fingerID, "match");
    verifyResult(true, finger.fingerID, finger.confidence, F("match"));
  } else if (p == FINGERPRINT_NOTFOUND) {
    logEvent(F("VERIFY_NO_MATCH"), -1, "no_match");
    verifyResult(false, 0, 0, F("no_match"));
  } else {
    logEvent(F("SENSOR_ERROR"), -1, "sensor_error");
    verifyResult(false, 0, 0, F("sensor_error"));
  }
}

void cmdDelete(int id) {
  bool ok = false;
  if (id >= 1 && id <= MAX_TEMPLATE_ID && ensureSensor()) ok = (finger.deleteModel(id) == FINGERPRINT_OK);
  logEvent(F("DELETE"), id, ok ? "OK" : "FAIL");
  jsonStart(F("delete_result"));
  Serial.print(F(",\"template_id\":")); Serial.print(id);
  Serial.print(F(",\"ok\":")); Serial.print(ok ? F("true") : F("false"));
  jsonEnd();
}

void cmdEmpty() {
  bool ok = ensureSensor() && (finger.emptyDatabase() == FINGERPRINT_OK);
  logEvent(F("EMPTY_SENSOR"), -1, ok ? "OK" : "FAIL");
  jsonStart(F("empty_result"));
  Serial.print(F(",\"ok\":")); Serial.print(ok ? F("true") : F("false"));
  jsonEnd();
}

void handleLine() {
  cmdBuf[cmdLen] = 0;
  char local[24];
  strncpy(local, cmdBuf, sizeof(local));
  local[sizeof(local) - 1] = 0;
  cmdLen = 0;

  if (strcmp(local, "PING") == 0)          cmdPing();
  else if (strcmp(local, "STATUS") == 0)   cmdStatus();
  else if (strncmp(local, "ENROLL ", 7) == 0) cmdEnroll(atoi(local + 7));
  else if (strcmp(local, "VERIFY") == 0)   cmdVerify();
  else if (strncmp(local, "DELETE ", 7) == 0) cmdDelete(atoi(local + 7));
  else if (strcmp(local, "EMPTY") == 0)    cmdEmpty();
  else if (strcmp(local, "CANCEL") == 0)   { /* nothing running */ }
  else if (local[0] != 0) {
    logEvent(F("COMM_ERROR"), -1, "bad_command");
    sendError(F("unknown command"));
  }
}

// ----------------------------------------------------------------- setup / loop
void setup() {
  Serial.begin(PC_BAUD);
  EEPROM.get(0, bootNo);
  if (bootNo == 0xFFFF) bootNo = 0;          // fresh chip
  bootNo++;
  EEPROM.put(0, bootNo);

  sensorInit();

  jsonStart(F("boot"));
  Serial.print(F(",\"fw\":\"" FW_VERSION "\",\"boot\":")); Serial.print(bootNo);
  jsonEnd();

  logEvent(F("BOOT"), -1, "OK");
  logEvent(sensorOk ? F("SENSOR_INIT_OK") : F("SENSOR_INIT_FAIL"), -1, sensorOk ? "OK" : "FAIL");
}

void loop() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n') {
      handleLine();
    } else if (c != '\r') {
      if (cmdLen < sizeof(cmdBuf) - 1) cmdBuf[cmdLen++] = c;
      else cmdLen = 0;                        // overlong line: drop it
    }
  }
}
