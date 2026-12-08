"""Shared helpers for Phase 3 tests (medications, schedules, doses)."""

from datetime import timedelta

import pytest
from beanie import PydanticObjectId

from app.core.time import utcnow
from app.models.dose import DoseRecord
from app.models.schedule import Schedule


def med_payload(**overrides):
    data = {
        "name": "Metformin",
        "strength": "500 mg",
        "form": "tablet",
        "dose_amount": 1,
        "dose_unit": "tablet",
        "route": "oral",
        "instructions": "After breakfast",
        "start_date": "2026-01-01",
    }
    data.update(overrides)
    return data


@pytest.fixture
async def care(client, account, make_patient):
    """Caretaker + patient + guardian (default permissions) + linked patient account.
    Returns a namespace with .ct, .guardian, .me (patient account), .pid, .patient."""
    ct = await account("caretaker")
    guardian = await account("guardian")
    me = await account("patient")
    patient = await make_patient(ct)
    pid = patient["id"]
    for acc, role in ((guardian, "guardian"), (me, "self")):
        r = await client.post(f"/api/patients/{pid}/invitations",
                              json={"email": acc.email, "role": role}, headers=ct.headers)
        assert r.status_code == 201, r.text
        r = await client.post("/api/invitations/accept", json={"token": r.json()["invite_token"]}, headers=acc.headers)
        assert r.status_code == 200, r.text

    class Care:
        pass

    c = Care()
    c.ct, c.guardian, c.me, c.pid, c.patient = ct, guardian, me, pid, patient
    return c


@pytest.fixture
def add_med(client):
    async def _add(ct, pid, expect=201, **overrides):
        r = await client.post(f"/api/patients/{pid}/medications", json=med_payload(**overrides), headers=ct.headers)
        assert r.status_code == expect, r.text
        return r.json()

    return _add


@pytest.fixture
def add_schedule(client):
    async def _add(ct, pid, med_id, expect=201, **overrides):
        data = {"medication_id": med_id, "times": ["08:00"], "days_of_week": list(range(7)),
                "start_date": "2026-01-01"}
        data.update(overrides)
        r = await client.post(f"/api/patients/{pid}/schedules", json=data, headers=ct.headers)
        assert r.status_code == expect, r.text
        return r.json()

    return _add


async def make_dose(schedule_id: str, minutes_from_now: int = -10, grace: int = 60) -> DoseRecord:
    """Insert one planned dose at a time relative to now (deterministic for API tests)."""
    s = await Schedule.get(PydanticObjectId(schedule_id))
    at = (utcnow() + timedelta(minutes=minutes_from_now)).replace(second=0, microsecond=0)
    local = at.astimezone(__import__("zoneinfo").ZoneInfo("Asia/Kolkata"))
    dose = DoseRecord(
        dose_key=f"{s.id}|{local.date().isoformat()}|{local:%H:%M}|t{minutes_from_now}",
        patient_id=s.patient_id, schedule_id=s.id, medication_id=s.medication_id,
        local_date=local.date(), local_time=f"{local:%H:%M}", timezone="Asia/Kolkata",
        scheduled_at=at, missed_after=at + timedelta(minutes=grace),
        medication_name="Metformin", medication_strength="500 mg", dose_text="1 tablet",
        instructions="After breakfast",
    )
    await dose.insert()
    return dose
