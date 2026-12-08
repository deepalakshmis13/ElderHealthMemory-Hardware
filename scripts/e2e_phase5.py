"""End-to-end check of Phase 5 against a RUNNING backend (default http://127.0.0.1:8000),
using the Python device simulator as the reminder device.

Guardian records -> caretaker approves -> assigns to a medicine time -> simulated device
pairs, syncs, downloads + verifies the clip -> app shows "on device" -> Wi-Fi off + reboot
-> reminder plays the family clip from local storage (SIMULATED playback; no speaker).

Uses throw-away e2e-* accounts and deletes ONLY what it created.
Run from the repo root:  backend\\.venv\\Scripts\\python scripts\\e2e_phase5.py
"""

import io
import math
import os
import secrets
import shutil
import struct
import sys
import tempfile
import wave
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from pymongo import MongoClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "simulator"))
from ehm_sim.device import SimDevice  # noqa: E402

SERVER = os.environ.get("EHM_SERVER", "http://127.0.0.1:8000")
API = SERVER + "/api"
MONGO = os.environ.get("EHM_MONGO", "mongodb://127.0.0.1:27017")
DB = os.environ.get("EHM_DB", "elder_health_memory")
STORAGE = ROOT / "backend" / "storage"


def check(cond: bool, label: str) -> None:
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        raise SystemExit(1)


def wav(seconds=3.0, rate=44100) -> bytes:
    n = int(seconds * rate)
    pad = b"\x00\x00" * int(0.5 * rate)
    tone = b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 330 * i / rate))) for i in range(n))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pad + tone + pad)
    return buf.getvalue()


def register(c: httpx.Client, kind: str) -> tuple[str, dict]:
    email = f"e2e-{kind}-{secrets.token_hex(4)}@example.com"
    r = c.post(f"{API}/auth/register", json={"name": f"E2E {kind}", "email": email, "password": "E2e-Str0ngPassw0rd",
                                             "account_type": kind})
    r.raise_for_status()
    return email, {"Authorization": f"Bearer {r.json()['access_token']}"}


def main() -> None:
    emails, pids, device_ids = [], [], []
    state = Path(tempfile.mkdtemp(prefix="ehm-e2e5-"))
    try:
        with httpx.Client(timeout=60) as c:
            ct_email, ct = register(c, "caretaker")
            g_email, g = register(c, "guardian")
            emails += [ct_email, g_email]
            pid = c.post(f"{API}/patients", headers=ct, json={"full_name": "E2E Voice Patient",
                                                             "date_of_birth": "1950-01-01"}).json()["id"]
            pids.append(pid)
            inv = c.post(f"{API}/patients/{pid}/invitations", headers=ct, json={"email": g_email, "role": "guardian"})
            c.post(f"{API}/invitations/accept", headers=g, json={"token": inv.json()["invite_token"]}).raise_for_status()
            med = c.post(f"{API}/patients/{pid}/medications", headers=ct, json={
                "name": "Amlodipine", "strength": "5 mg", "form": "tablet", "dose_amount": 1, "dose_unit": "tablet",
                "route": "oral", "start_date": "2026-01-01"}).json()
            local = datetime.now(ZoneInfo("Asia/Kolkata"))
            sch = c.post(f"{API}/patients/{pid}/schedules", headers=ct, json={
                "medication_id": med["id"], "times": [(local + timedelta(minutes=5)).strftime("%H:%M")],
                "days_of_week": list(range(7)), "start_date": local.date().isoformat()}).json()

            vurl = f"{API}/patients/{pid}/voice-recordings"
            r = c.post(vurl, headers=g, data={"title": "From your son"}, files={"file": ("m.wav", wav(), "audio/wav")})
            check(r.status_code == 201 and r.json()["status"] == "pending_approval", "guardian recording waits for approval")
            vid = r.json()["id"]
            print(f"     converted: {r.json()['duration_s']} s, {r.json()['size_bytes']} bytes, {r.json()['device_format']}")
            sv = f"{API}/patients/{pid}/schedules/{sch['id']}/voice"
            check(c.put(sv, headers=ct, json={"recording_id": vid}).status_code == 409, "pending clip cannot be assigned")
            check(c.post(f"{vurl}/{vid}/approve", headers=g).status_code == 403, "guardian cannot approve")
            check(c.post(f"{vurl}/{vid}/approve", headers=ct).status_code == 200, "caretaker approves")
            check(c.put(sv, headers=ct, json={"recording_id": vid}).status_code == 200, "caretaker assigns clip to medicine time")

            out: list[str] = []
            dev = SimDevice(SERVER, f"E2E-VOICE-{secrets.token_hex(3)}", state, poll_seconds=3600, say=out.append)
            code = dev.register()
            r = c.post(f"{API}/patients/{pid}/devices/pair", headers=ct, json={"pairing_code": code, "label": "E2E"})
            check(r.status_code == 201 and dev.poll_claim(), "simulated device paired")
            device_ids.append(dev.device_id)
            report = dev.sync()
            check(report.get("audio_downloaded") == [vid], "device downloaded and verified the clip (size + SHA-256)")
            listed = c.get(vurl, headers=ct).json()
            check(listed[0]["on_device"] is True, "app shows the clip as stored on the device")

            dev.set_wifi(False)
            dev2 = SimDevice(SERVER, dev.uid, state, poll_seconds=3600, say=out.append)
            dev2.set_wifi(False)
            d = dev2.ring_next_due()
            check(d is not None and dev2.audio.log[-1] == ("play", f"voice:{vid}"),
                  "after reboot with Wi-Fi off, the reminder plays the family clip (simulated I2S)")
            print("     " + next(x for x in out if "voice:" in x).strip())
            print("ALL PASSED")
    finally:
        cleanup(emails, pids, device_ids)
        shutil.rmtree(state, ignore_errors=True)


def cleanup(emails: list[str], patient_ids: list[str], device_ids: list[str]) -> None:
    from bson import ObjectId

    db = MongoClient(MONGO)[DB]
    users = [u["_id"] for u in db.users.find({"email": {"$in": [e for e in emails if e.startswith("e2e-")]}})]
    pids = [ObjectId(p) for p in patient_ids]
    dids = [ObjectId(d) for d in device_ids if d]
    db.device_events.delete_many({"device_id": {"$in": dids}})
    for coll in ("medications", "schedules", "dose_records", "adherence_events", "alerts", "invitations",
                 "patient_memberships", "prescriptions", "prescription_extractions", "voice_recordings",
                 "audit_logs", "devices"):
        db[coll].delete_many({"patient_id": {"$in": pids}})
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
