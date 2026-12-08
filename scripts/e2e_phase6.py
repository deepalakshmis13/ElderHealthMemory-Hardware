"""End-to-end check of Phase 6 against a RUNNING backend (default http://127.0.0.1:8000)
with its background job enabled (it runs every DOSE_JOB_INTERVAL_SECONDS, default 60 s).

1. Four overdue doses are inserted for a throw-away patient; the server's own job marks them
   missed and raises: 4 missed-dose alerts, one low-adherence alert and one wellbeing prompt.
2. Guardian sees only what its permissions allow; patient account sees no alerts.
3. Patient asks for help: urgent, first in the caretaker's list; cannot be dismissed;
   resolving it marks the wellbeing prompt reviewed.
4. Read / acknowledge / dismiss / read-all and the unread counts.
5. A simulated device stops reporting: one "device offline" alert; when it reports again the
   job resolves it automatically.
6. Private journal text never appears in any alert.

Uses throw-away e2e-* accounts and deletes ONLY what it created. Takes 2-4 minutes.
Run from the repo root:  backend\\.venv\\Scripts\\python scripts\\e2e_phase6.py
"""

import os
import secrets
import shutil
import sys
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from bson import ObjectId
from pymongo import MongoClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "simulator"))
from ehm_sim.device import SimDevice  # noqa: E402

SERVER = os.environ.get("EHM_SERVER", "http://127.0.0.1:8000")
API = SERVER + "/api"
MONGO = os.environ.get("EHM_MONGO", "mongodb://127.0.0.1:27017")
DB = os.environ.get("EHM_DB", "elder_health_memory")
STORAGE = ROOT / "backend" / "storage"
WAIT_S = int(os.environ.get("EHM_JOB_WAIT", "150"))
SECRET = "e2e private worry about the house"


def check(cond: bool, label: str) -> None:
    print(("PASS " if cond else "FAIL ") + label, flush=True)
    if not cond:
        raise SystemExit(1)


def register(c: httpx.Client, kind: str) -> tuple[str, dict]:
    email = f"e2e-{kind}-{secrets.token_hex(4)}@example.com"
    r = c.post(f"{API}/auth/register", json={"name": f"E2E {kind}", "email": email, "password": "E2e-Str0ngPassw0rd",
                                             "account_type": kind})
    r.raise_for_status()
    return email, {"Authorization": f"Bearer {r.json()['access_token']}"}


def wait_for(fn, label: str):
    print(f"     waiting for the server's background job: {label} ...", flush=True)
    end = time.time() + WAIT_S
    while time.time() < end:
        try:
            v = fn()
        except httpx.TransportError as exc:  # e.g. the dev server reloading; try again
            print(f"     (connection problem: {exc}; retrying)", flush=True)
            v = None
        if v:
            return v
        time.sleep(5)
    return None


def main() -> None:
    db = MongoClient(MONGO)[DB]
    emails, pids, device_ids = [], [], []
    state = Path(tempfile.mkdtemp(prefix="ehm-e2e6-"))
    try:
        with httpx.Client(timeout=60) as c:
            ct_email, ct = register(c, "caretaker")
            g_email, g = register(c, "guardian")
            me_email, me = register(c, "patient")
            emails += [ct_email, g_email, me_email]
            pid = c.post(f"{API}/patients", headers=ct, json={"full_name": "E2E Alerts Patient",
                                                             "date_of_birth": "1950-01-01"}).json()["id"]
            pids.append(pid)
            perms = {"view_medications": False, "view_adherence": True, "view_mood": False, "view_journal": True,
                     "record_voice": False, "receive_alerts": True}
            for email, hdr, role in ((g_email, g, "guardian"), (me_email, me, "self")):
                body = {"email": email, "role": role} | ({"permissions": perms} if role == "guardian" else {})
                inv = c.post(f"{API}/patients/{pid}/invitations", headers=ct, json=body)
                c.post(f"{API}/invitations/accept", headers=hdr, json={"token": inv.json()["invite_token"]}).raise_for_status()
            med = c.post(f"{API}/patients/{pid}/medications", headers=ct, json={
                "name": "Amlodipine", "strength": "5 mg", "form": "tablet", "dose_amount": 1, "dose_unit": "tablet",
                "route": "oral", "start_date": "2026-01-01"}).json()
            sch = c.post(f"{API}/patients/{pid}/schedules", headers=ct, json={
                "medication_id": med["id"], "times": ["03:00"], "days_of_week": list(range(7)),
                "start_date": "2026-01-01"}).json()
            c.post(f"{API}/patients/{pid}/wellbeing/journal", headers=me, data={"text": SECRET, "visibility": "private"})

            # 1. four overdue doses (as if nobody answered the reminders)
            now = datetime.now(UTC)
            for i in range(4):
                at = (now - timedelta(hours=3 + i)).replace(second=0, microsecond=0)
                local = at.astimezone(ZoneInfo("Asia/Kolkata"))
                db.dose_records.insert_one({
                    "dose_key": f"{sch['id']}|{local.date()}|{local:%H:%M}|e2e{i}", "patient_id": ObjectId(pid),
                    "schedule_id": ObjectId(sch["id"]), "medication_id": ObjectId(med["id"]),
                    "local_date": datetime(local.year, local.month, local.day), "local_time": f"{local:%H:%M}",
                    "timezone": "Asia/Kolkata", "scheduled_at": at, "missed_after": at + timedelta(minutes=60),
                    "medication_name": "Amlodipine", "medication_strength": "5 mg", "dose_text": "1 tablet",
                    "instructions": None, "status": "scheduled", "status_at": at, "snooze_count": 0,
                    "snoozed_until": None, "resolved_at": None, "created_at": at,
                })

            def ct_types():
                return sorted(a["type"] for a in c.get(f"{API}/alerts", headers=ct).json())

            got = wait_for(lambda: (lambda t: t if t.count("missed_dose") == 4 and "low_adherence" in t
                                    and "wellbeing" in t else None)(ct_types()),
                           "missed doses, low adherence, wellbeing prompt")
            check(got is not None, f"job raised 4 missed-dose + 1 low-adherence + 1 wellbeing alert ({got})")
            check(ct_types().count("low_adherence") == 1, "no duplicate low-adherence alert on later job runs")
            ga = c.get(f"{API}/alerts", headers=g).json()
            check(sorted(a["type"] for a in ga) == ["low_adherence"] + ["missed_dose"] * 4,
                  "guardian (receive_alerts, view_adherence, no view_mood) sees doses + adherence, no wellbeing")
            check(all("Amlodipine" not in a["message"] for a in ga), "guardian without view_medications: no medicine name")
            check(c.get(f"{API}/alerts", headers=me).json() == [], "patient account gets no alerts")

            # 3. help request
            c.post(f"{API}/patients/{pid}/wellbeing/help", headers=me, json={"note": "Feeling lonely"}).raise_for_status()
            rows = c.get(f"{API}/alerts", headers=ct).json()
            h = rows[0]
            check(h["type"] == "help_request" and h["severity"] == "urgent" and "Feeling lonely" in h["message"],
                  "help request is urgent and first in the caretaker's list")
            check(c.get(f"{API}/alerts/summary", headers=ct).json()["urgent_active"] == 1, "summary counts 1 urgent")
            check(all(a["type"] != "help_request" for a in c.get(f"{API}/alerts", headers=g).json()),
                  "guardian without view_mood does not get the help request")
            check(c.post(f"{API}/alerts/{h['id']}/dismiss", headers=ct, json={}).status_code == 409, "help request cannot be dismissed")
            check(c.post(f"{API}/alerts/{h['id']}/acknowledge", headers=g).status_code in (403, 404), "guardian cannot acknowledge")
            check(c.post(f"{API}/alerts/{h['id']}/acknowledge", headers=ct).status_code == 204, "caretaker acknowledges")
            check(c.post(f"{API}/alerts/{h['id']}/resolve", headers=ct, json={"note": "Called her"}).status_code == 204,
                  "caretaker resolves with a note")
            flags = c.get(f"{API}/patients/{pid}/wellbeing/overview", headers=ct).json()["flags"]
            check(next(f for f in flags if f["rule_id"] == "HELP")["status"] == "reviewed", "the wellbeing prompt is marked reviewed too")

            # 4. read / dismiss / counts
            missed = [a for a in c.get(f"{API}/alerts", headers=ct).json() if a["type"] == "missed_dose"]
            check(c.post(f"{API}/alerts/{missed[0]['id']}/dismiss", headers=ct, json={"note": "Test"}).status_code == 204,
                  "caretaker dismisses one missed-dose alert")
            c.post(f"{API}/alerts/read-all", headers=ct).raise_for_status()
            check(c.get(f"{API}/alerts/summary", headers=ct).json()["unread"] == 0, "caretaker: 0 unread after 'mark all read'")
            check(c.get(f"{API}/alerts/summary", headers=g).json()["unread"] == 4, "guardian unread count is separate (3 missed + 1 adherence; the dismissed one is gone)")
            check(len(c.get(f"{API}/alerts?status=closed", headers=ct).json()) == 2, "resolved + dismissed in the closed list")

            # 5. device offline -> auto-resolved
            out: list[str] = []
            dev = SimDevice(SERVER, f"E2E-ALERT-{secrets.token_hex(3)}", state, poll_seconds=3600, say=out.append)
            code = dev.register()
            c.post(f"{API}/patients/{pid}/devices/pair", headers=ct, json={"pairing_code": code, "label": "E2E room"}).raise_for_status()
            check(dev.poll_claim(), "simulated device paired")
            device_ids.append(dev.device_id)
            dev.sync()
            db.devices.update_one({"_id": ObjectId(dev.device_id)}, {"$set": {"last_seen_at": datetime.now(UTC) - timedelta(hours=1)}})
            got = wait_for(lambda: "device_offline" in ct_types(), "device offline alert")
            check(bool(got) and ct_types().count("device_offline") == 1, "one 'device offline' alert")
            check(all(a["type"] != "device_offline" for a in c.get(f"{API}/alerts", headers=g).json()),
                  "guardian does not get device alerts")
            dev.sync()  # the device reports again
            got = wait_for(lambda: "device_offline" not in ct_types(), "automatic resolution")
            closed = [a for a in c.get(f"{API}/alerts?status=closed", headers=ct).json() if a["type"] == "device_offline"]
            check(bool(got) and closed and closed[0]["resolved_automatically"], "resolved automatically when the device is back")

            # 6. privacy + audit
            for hdr in (ct, g):
                check(SECRET not in c.get(f"{API}/alerts?status=all", headers=hdr).text, "private journal text never in alerts")
            actions = {a["action"] for a in db.audit_logs.find({"patient_id": ObjectId(pid), "target_type": "alert"})}
            check({"alert.acknowledged", "alert.resolved", "alert.dismissed"} <= actions, "alert actions are audited")
            print("ALL PASSED")
    finally:
        cleanup(db, emails, pids, device_ids)
        shutil.rmtree(state, ignore_errors=True)


def cleanup(db, emails: list[str], patient_ids: list[str], device_ids: list[str]) -> None:
    users = [u["_id"] for u in db.users.find({"email": {"$in": [e for e in emails if e.startswith("e2e-")]}})]
    pids = [ObjectId(p) for p in patient_ids]
    dids = [ObjectId(d) for d in device_ids if d]
    db.device_events.delete_many({"device_id": {"$in": dids}})
    for coll in ("medications", "schedules", "dose_records", "adherence_events", "alerts", "invitations",
                 "patient_memberships", "mood_checkins", "journal_entries", "wellbeing_activities", "wellbeing_flags",
                 "voice_recordings", "audit_logs", "devices"):
        db[coll].delete_many({"patient_id": {"$in": pids}})
    db.devices.delete_many({"_id": {"$in": dids}})
    db.patients.delete_many({"_id": {"$in": pids}})
    db.patient_memberships.delete_many({"user_id": {"$in": users}})
    db.auth_sessions.delete_many({"user_id": {"$in": users}})
    db.audit_logs.delete_many({"actor_id": {"$in": users}})
    db.users.delete_many({"_id": {"$in": users}})
    for p in patient_ids:
        shutil.rmtree(STORAGE / "patients" / p, ignore_errors=True)
    print(f"cleaned up {len(users)} e2e users, {len(pids)} e2e patients, {len(dids)} e2e devices")


if __name__ == "__main__":
    sys.exit(main())
