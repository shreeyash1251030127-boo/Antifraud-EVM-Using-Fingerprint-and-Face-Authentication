"""Export of the hardware event log (events received live from the Arduino over USB)."""
import csv
import io

EXPORT_HEADER = ["event_id", "event_type", "fingerprint_id", "status", "elapsed_seconds", "recorded_at"]


def export_events(db):
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(EXPORT_HEADER)
    for r in db.execute("SELECT event_id,event_type,fingerprint_id,status,elapsed_seconds,recorded_at "
                        "FROM hardware_events ORDER BY id"):
        w.writerow([r["event_id"], r["event_type"], "" if r["fingerprint_id"] is None else r["fingerprint_id"],
                    r["status"], r["elapsed_seconds"], r["recorded_at"]])
    return out.getvalue()
