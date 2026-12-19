# Serial protocol (Arduino Uno ⇄ Python bridge)

* USB serial, **115200 baud**, 8N1, every message ends with `\n`.
* PC → Arduino: plain text commands. Arduino → PC: **one JSON object per line** with a `"type"` field.
* Only the bridge (`backend/serial_bridge.py`) opens the port; it runs one command at a time.

## Commands
| Command | Meaning | Final reply type |
|---|---|---|
| `PING` | is the firmware alive | `pong` |
| `STATUS` | sensor / template count | `status` |
| `ENROLL <id>` | enrol a finger as template 1..127 (two scans) | `enroll_result` |
| `VERIFY` | wait for a finger and search the sensor | `fingerprint_result` |
| `DELETE <id>` | delete one template | `delete_result` |
| `EMPTY` | delete all templates | `empty_result` |
| `CANCEL` | abort a running ENROLL/VERIFY | (reply of the aborted command) |

## Arduino messages
```
{"type":"boot","fw":"1.0","boot":3}
{"type":"pong"}
{"type":"status","fw":"1.0","sensor":true,"templates":2,"uptime_s":81}
{"type":"progress","step":"place_finger"}        steps: place_finger, scanning, remove_finger, place_again, storing, matching
{"type":"enroll_result","template_id":12,"ok":true,"error":"","event_id":"B003-0007"}
{"type":"fingerprint_result","template_id":12,"verified":true,"confidence":143,"reason":"match","event_id":"B003-0009"}
{"type":"delete_result","template_id":12,"ok":true}
{"type":"log","event_id":"B003-0009","event_type":"VERIFY_MATCH","fingerprint_id":12,"status":"match","elapsed_seconds":512}
{"type":"error","msg":"unknown command"}
```
* `error` codes in `enroll_result`: `timeout, cancelled, mismatch, bad_image, duplicate_finger, storage, sensor, sensor_not_found, bad_id`.
* `reason` in `fingerprint_result`: `match, no_match, timeout, cancelled, bad_image, sensor_error, sensor_not_found`.
* `log` lines are the hardware event log. The Flask backend stores every valid `log` line in the `hardware_events` table of the SQLite database as it arrives. The Arduino keeps no copy, so events produced while the USB link is down are not recorded.

## Event ids and timing
* `event_id` = `B<boot number>-<sequence>`; the boot number is kept in EEPROM so ids stay unique after restarts. The database does not rely on this: a repeated id is stored as a separate row, never discarded.
* `elapsed_seconds` counts from power-up (there is no RTC). It is **not** a calendar time; the database adds its own `recorded_at` time when the line arrives.
* Candidate choices never appear in this protocol.
