"""End-to-end check of Phase 8 against a RUNNING backend (default http://127.0.0.1:8000).

Patient checks in, writes a shared entry and a private voice entry, asks for help;
caretaker sees the trend, the shared entry only and the urgent prompt, and reviews it;
guardian (view_mood only) sees moods without notes and no prompts, and cannot read the journal.

Uses throw-away e2e-* accounts and deletes ONLY what it created.
Run from the repo root:  backend\\.venv\\Scripts\\python scripts\\e2e_phase8.py
"""

import io
import math
import os
import secrets
import shutil
import struct
import sys
import wave
from pathlib import Path

import httpx
from pymongo import MongoClient

ROOT = Path(__file__).resolve().parent.parent
SERVER = os.environ.get("EHM_SERVER", "http://127.0.0.1:8000")
API = SERVER + "/api"
MONGO = os.environ.get("EHM_MONGO", "mongodb://127.0.0.1:27017")
DB = os.environ.get("EHM_DB", "elder_health_memory")
STORAGE = ROOT / "backend" / "storage"


def check(cond: bool, label: str) -> None:
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        raise SystemExit(1)


def wav(seconds=20.0, rate=16000) -> bytes:
    n = int(seconds * rate)
    tone = b"".join(struct.pack("<h", int(6000 * math.sin(2 * math.pi * 200 * i / rate))) for i in range(n))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(tone)
    return buf.getvalue()


def register(c: httpx.Client, kind: str) -> tuple[str, dict]:
    email = f"e2e-{kind}-{secrets.token_hex(4)}@example.com"
    r = c.post(f"{API}/auth/register", json={"name": f"E2E {kind}", "email": email, "password": "E2e-Str0ngPassw0rd",
                                             "account_type": kind})
    r.raise_for_status()
    return email, {"Authorization": f"Bearer {r.json()['access_token']}"}


def main() -> None:
    emails, pids = [], []
    try:
        with httpx.Client(timeout=60) as c:
            ct_email, ct = register(c, "caretaker")
            g_email, g = register(c, "guardian")
            me_email, me = register(c, "patient")
            emails += [ct_email, g_email, me_email]
            pid = c.post(f"{API}/patients", headers=ct, json={"full_name": "E2E Wellbeing Patient",
                                                             "date_of_birth": "1950-01-01"}).json()["id"]
            pids.append(pid)
            perms = {"view_medications": True, "view_adherence": True, "view_mood": True, "view_journal": False,
                     "record_voice": False, "receive_alerts": True}
            for email, hdr, role in ((g_email, g, "guardian"), (me_email, me, "self")):
                body = {"email": email, "role": role}
                if role == "guardian":
                    body["permissions"] = perms
                inv = c.post(f"{API}/patients/{pid}/invitations", headers=ct, json=body)
                c.post(f"{API}/invitations/accept", headers=hdr, json={"token": inv.json()["invite_token"]}).raise_for_status()
            w = f"{API}/patients/{pid}/wellbeing"

            t = c.get(f"{w}/today", headers=me).json()
            check(bool(t["message"]) and t["mood_today"] is None, "patient sees today's kind message")
            r = c.post(f"{w}/moods", headers=me, json={"mood": 2, "note": "Knee hurts"})
            check(r.status_code == 200 and bool(r.json()["reply"]), "patient checks in (low) and gets a kind reply")
            check(c.post(f"{w}/moods", headers=ct, json={"mood": 5}).status_code == 403, "caretaker cannot check in for the patient")
            r = c.post(f"{w}/journal", headers=me, data={"text": "Missing my sister", "visibility": "caretaker"})
            check(r.status_code == 201, "patient writes a journal entry shared with the caretaker")
            r = c.post(f"{w}/journal", headers=me, data={"text": "", "visibility": "private"},
                       files={"file": ("j.wav", wav(), "audio/wav")})
            check(r.status_code == 201 and r.json()["has_audio"], f"patient saves a private voice entry ({r.json().get('audio_duration_s')} s)")
            private_id = r.json()["id"]
            check(c.post(f"{w}/activities", headers=me, json={"type": "breathing", "duration_s": 60}).status_code == 201,
                  "breathing exercise recorded")
            check(c.post(f"{w}/help", headers=me, json={"note": "Feeling lonely"}).status_code == 200, "patient asks for help")

            o = c.get(f"{w}/overview", headers=ct).json()
            check(o["days"][-1]["mood"] == 2 and o["breathing_7d"] == 1, "caretaker sees the 14-day trend and activity")
            check([f["rule_id"] for f in o["flags"]] == ["HELP"] and o["flags"][0]["severity"] == "urgent",
                  "caretaker sees one urgent 'asked to talk' prompt")
            entries = c.get(f"{w}/journal", headers=ct).json()
            check([e["text"] for e in entries] == ["Missing my sister"], "caretaker sees the shared entry, not the private one")
            check(c.get(f"{w}/journal/{private_id}/audio", headers=ct).status_code == 404, "private voice entry is not reachable")
            check(c.get(f"{w}/moods", headers=ct).json()[0]["note"] == "Knee hurts", "caretaker sees the check-in note")
            r = c.post(f"{w}/flags/{o['flags'][0]['id']}/review", headers=ct, json={"note": "Called her"})
            check(r.status_code == 200 and r.json()["status"] == "reviewed", "caretaker marks the prompt reviewed")

            go = c.get(f"{w}/overview", headers=g).json()
            check(go["flags"] == [] and go["flags_visible"] is False, "guardian sees no concern prompts")
            check(c.get(f"{w}/moods", headers=g).json()[0]["note"] is None, "guardian sees the mood but not the note")
            check(c.get(f"{w}/journal", headers=g).status_code == 403, "guardian without view_journal cannot read the journal")
            check(c.delete(f"{w}/journal/{private_id}", headers=me).status_code == 204, "patient deletes own entry")
            print("ALL PASSED")
    finally:
        cleanup(emails, pids)


def cleanup(emails: list[str], patient_ids: list[str]) -> None:
    from bson import ObjectId

    db = MongoClient(MONGO)[DB]
    users = [u["_id"] for u in db.users.find({"email": {"$in": [e for e in emails if e.startswith("e2e-")]}})]
    pids = [ObjectId(p) for p in patient_ids]
    for coll in ("medications", "schedules", "dose_records", "adherence_events", "alerts", "invitations",
                 "patient_memberships", "mood_checkins", "journal_entries", "wellbeing_activities", "wellbeing_flags",
                 "voice_recordings", "audit_logs", "devices"):
        db[coll].delete_many({"patient_id": {"$in": pids}})
    db.patients.delete_many({"_id": {"$in": pids}})
    db.patient_memberships.delete_many({"user_id": {"$in": users}})
    db.auth_sessions.delete_many({"user_id": {"$in": users}})
    db.audit_logs.delete_many({"actor_id": {"$in": users}})
    db.users.delete_many({"_id": {"$in": users}})
    for p in patient_ids:
        shutil.rmtree(STORAGE / "patients" / p, ignore_errors=True)
    print(f"cleaned up {len(users)} e2e users, {len(pids)} e2e patients")


if __name__ == "__main__":
    sys.exit(main())
