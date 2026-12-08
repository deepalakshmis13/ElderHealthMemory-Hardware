"""End-to-end check of Phase 7 against a RUNNING backend (default http://127.0.0.1:8000).

Creates throw-away e2e-* accounts, uploads the synthetic demo prescription
(backend/tests/fixtures/ocr/demo_prescription.jpg), reads two medicine-name crops with
the CRNN, confirms one as a medication, discards the other, checks permissions, then
deletes ONLY the records and files it created (other users' data is never touched).

Run from the repo root:
    backend\\.venv\\Scripts\\python scripts\\e2e_phase7.py
"""

import os
import secrets
import shutil
import sys
from pathlib import Path

import httpx
from pymongo import MongoClient

API = os.environ.get("EHM_API", "http://127.0.0.1:8000/api")
MONGO = os.environ.get("EHM_MONGO", "mongodb://127.0.0.1:27017")
DB = os.environ.get("EHM_DB", "elder_health_memory")
ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "backend" / "tests" / "fixtures" / "ocr" / "demo_prescription.jpg"
STORAGE = ROOT / "backend" / "storage"
PASSWORD = "E2e-Str0ngPassw0rd"


def check(cond: bool, label: str) -> None:
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        raise SystemExit(1)


def register(c: httpx.Client, kind: str) -> tuple[str, dict]:
    email = f"e2e-{kind}-{secrets.token_hex(4)}@example.com"
    r = c.post(f"{API}/auth/register", json={"name": f"E2E {kind}", "email": email, "password": PASSWORD,
                                             "account_type": kind})
    r.raise_for_status()
    return email, {"Authorization": f"Bearer {r.json()['access_token']}"}


def main() -> None:
    emails: list[str] = []
    patient_ids: list[str] = []
    with httpx.Client(timeout=60) as c:
        try:
            ct_email, ct = register(c, "caretaker")
            g_email, g = register(c, "guardian")
            emails += [ct_email, g_email]
            r = c.post(f"{API}/patients", headers=ct, json={
                "full_name": "E2E Patient", "date_of_birth": "1950-01-01", "phone": "+91 98400 00000",
                "address": "Test", "emergency_contact": {"name": "X", "relationship": "Son", "phone": "+91 98400 00001"}})
            r.raise_for_status()
            pid = r.json()["id"]
            patient_ids.append(pid)
            inv = c.post(f"{API}/patients/{pid}/invitations", headers=ct, json={"email": g_email, "role": "guardian"})
            c.post(f"{API}/invitations/accept", headers=g, json={"token": inv.json()["invite_token"]}).raise_for_status()

            base = f"{API}/patients/{pid}/prescriptions"
            r = c.post(base, headers=ct, files={"file": ("demo.jpg", PAGE.read_bytes(), "image/jpeg")})
            check(r.status_code == 201, "caretaker uploads prescription image")
            rid = r.json()["id"]
            check(c.post(base, headers=g, files={"file": ("demo.jpg", PAGE.read_bytes(), "image/jpeg")}).status_code == 403,
                  "guardian cannot upload")
            img = c.get(f"{base}/{rid}/image", headers=ct)
            check(img.status_code == 200 and img.content == PAGE.read_bytes(), "image served back only with auth")
            check(c.get(f"{base}/{rid}/image").status_code == 401, "image refused without login")
            check(c.get(f"{base}/{rid}/image", headers=g).status_code == 403, "image refused to guardian")

            s1 = c.post(f"{base}/{rid}/extractions", headers=ct, json={"x": 40, "y": 150, "width": 380, "height": 380}).json()
            s2 = c.post(f"{base}/{rid}/extractions", headers=ct, json={"x": 470, "y": 150, "width": 380, "height": 380}).json()
            print(f"     suggestions: {s1['suggested_name']!r} (min conf {s1['confidence']}), "
                  f"{s2['suggested_name']!r} (min conf {s2['confidence']})")
            check(s1["suggested_name"] == "Neurolin" and s2["suggested_name"] == "Dexter", "CRNN reads the selected crops")
            meds = c.get(f"{API}/patients/{pid}/medications", headers=ct).json()
            check(meds == [], "no medication exists before confirmation")

            body = {
                "medication": {"name": "Neurolin", "strength": None, "form": "tablet", "dose_amount": 1,
                               "dose_unit": "tablet", "route": "oral", "instructions": "After food",
                               "start_date": "2026-12-07"},
                "schedule": {"times": ["09:00", "21:00"], "days_of_week": [0, 1, 2, 3, 4, 5, 6]},
                "total_doses": None,
                "confirmations": {k: True for k in ("name", "strength", "form", "dose", "frequency",
                                                    "instructions", "dates", "total_doses")},
            }
            partial = {**body, "confirmations": {**body["confirmations"], "dose": False}}
            check(c.post(f"{base}/{rid}/extractions/{s1['id']}/confirm", headers=ct, json=partial).status_code == 422,
                  "confirmation refused when one item is not ticked")
            r = c.post(f"{base}/{rid}/extractions/{s1['id']}/confirm", headers=ct, json=body)
            check(r.status_code == 201 and r.json()["medication"]["source"] == "prescription",
                  "confirmed medication created with source=prescription")
            check(c.post(f"{base}/{rid}/extractions/{s1['id']}/confirm", headers=ct, json=body).status_code == 409,
                  "second confirm refused (no duplicates)")
            check(c.post(f"{base}/{rid}/extractions/{s2['id']}/discard", headers=ct).status_code == 200,
                  "other suggestion discarded")
            meds = c.get(f"{API}/patients/{pid}/medications", headers=ct).json()
            check(len(meds) == 1 and meds[0]["schedules"][0]["times"] == ["09:00", "21:00"],
                  "exactly one medication with the caretaker's times")
            doses = c.get(f"{API}/patients/{pid}/doses/upcoming", headers=ct).json()
            check(len(doses) > 0, "planned doses generated for the confirmed schedule")
            print("ALL PASSED")
        finally:
            cleanup(emails, patient_ids)


def cleanup(emails: list[str], patient_ids: list[str]) -> None:
    from bson import ObjectId

    db = MongoClient(MONGO)[DB]
    users = [u["_id"] for u in db.users.find({"email": {"$in": [e for e in emails if e.startswith("e2e-")]}})]
    pids = [ObjectId(p) for p in patient_ids]
    for coll in ("medications", "schedules", "dose_records", "adherence_events", "alerts", "invitations",
                 "patient_memberships", "prescriptions", "prescription_extractions", "audit_logs", "devices"):
        db[coll].delete_many({"patient_id": {"$in": pids}})
    db.patients.delete_many({"_id": {"$in": pids}})
    db.patient_memberships.delete_many({"user_id": {"$in": users}})
    db.auth_sessions.delete_many({"user_id": {"$in": users}})
    db.audit_logs.delete_many({"actor_id": {"$in": users}})
    db.users.delete_many({"_id": {"$in": users}})
    for p in patient_ids:
        shutil.rmtree(STORAGE / "patients" / p, ignore_errors=True)
    print(f"cleaned up {len(users)} e2e users and {len(pids)} e2e patients")


if __name__ == "__main__":
    sys.exit(main())
