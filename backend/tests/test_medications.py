"""Phase 3: medications and schedules (CRUD, validation, roles, cross-patient, audit)."""

import pytest

from app.models.audit_log import AuditLog
from app.models.dose import DoseRecord
from app.models.patient import Patient
from tests.phase3_helpers import add_med, add_schedule, care, make_dose, med_payload  # noqa: F401


# ---------------------------------------------------------------- medications


async def test_create_and_list_medication(client, care, add_med):
    med = await add_med(care.ct, care.pid)
    assert med["name"] == "Metformin" and med["strength"] == "500 mg"
    assert med["dose_text"] == "1 tablet" and med["route"] == "oral"
    assert med["status"] == "active" and med["source"] == "manual"
    assert med["end_date"] is None and med["schedules"] == []

    listed = (await client.get(f"/api/patients/{care.pid}/medications", headers=care.ct.headers)).json()
    assert [m["id"] for m in listed] == [med["id"]]
    log = await AuditLog.find_one(AuditLog.action == "medication.created")
    assert log is not None and str(log.target_id) == med["id"]
    p = await Patient.get(care.pid)
    assert p.config_version == 2  # device config changed


async def test_medication_fields_are_not_invented(care, add_med):
    """Optional fields stay empty; the app never fills in instructions or strength."""
    med = await add_med(care.ct, care.pid, strength=None, instructions=None, notes=None)
    assert med["strength"] is None and med["instructions"] is None and med["notes"] is None


@pytest.mark.parametrize(
    "overrides, fragment",
    [
        ({"name": "   "}, "name"),
        ({"dose_amount": 0}, "greater than 0"),
        ({"dose_amount": -1}, "greater than 0"),
        ({"dose_amount": 1.2345}, "decimal"),
        ({"form": "magic"}, "form"),
        ({"route": "teleport"}, "route"),
        ({"dose_unit": "spoonful"}, "dose_unit"),
        ({"start_date": "2026-05-10", "end_date": "2026-05-01"}, "before the start date"),
        ({"start_date": "1990-01-01"}, "between 2000 and 2100"),
        ({"dosage_recommendation": "auto"}, "dosage_recommendation"),
    ],
)
async def test_medication_validation(client, care, overrides, fragment):
    r = await client.post(f"/api/patients/{care.pid}/medications", json=med_payload(**overrides),
                          headers=care.ct.headers)
    assert r.status_code == 422, r.text
    assert fragment.lower() in r.text.lower()


async def test_missing_required_fields(client, care):
    data = med_payload()
    for f in ("name", "form", "dose_amount", "dose_unit", "route", "start_date"):
        payload = {k: v for k, v in data.items() if k != f}
        r = await client.post(f"/api/patients/{care.pid}/medications", json=payload, headers=care.ct.headers)
        assert r.status_code == 422, f


async def test_duplicate_active_medication_rejected(care, add_med):
    await add_med(care.ct, care.pid)
    body = await add_med(care.ct, care.pid, expect=409, name="metformin")
    assert body["error"]["code"] == "duplicate_medication"
    await add_med(care.ct, care.pid, strength="1000 mg")  # different strength is fine


async def test_edit_medication(client, care, add_med):
    med = await add_med(care.ct, care.pid)
    r = await client.patch(f"/api/patients/{care.pid}/medications/{med['id']}",
                           json={"dose_amount": 2, "instructions": None, "notes": "Check sugar weekly"},
                           headers=care.ct.headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["dose_amount"] == 2 and body["dose_text"] == "2 tablets"
    assert body["instructions"] is None and body["notes"] == "Check sugar weekly"
    log = await AuditLog.find_one(AuditLog.action == "medication.updated")
    assert log.before["dose_amount"] == 1 and log.after["dose_amount"] == 2

    for bad in ({"name": None}, {"dose_amount": None}, {"end_date": "2025-12-01"}):
        r = await client.patch(f"/api/patients/{care.pid}/medications/{med['id']}", json=bad, headers=care.ct.headers)
        assert r.status_code == 422, bad


async def test_discontinue_keeps_record_and_history(client, care, add_med, add_schedule):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"])
    past = await make_dose(sch["id"], minutes_from_now=-30)
    r = await client.post(f"/api/patients/{care.pid}/doses/{past.id}/events", json={"type": "taken"},
                          headers=care.ct.headers)
    assert r.status_code == 201, r.text
    future_before = await DoseRecord.find(DoseRecord.schedule_id == past.schedule_id).count()
    assert future_before > 1  # generated future doses exist

    r = await client.post(f"/api/patients/{care.pid}/medications/{med['id']}/discontinue",
                          json={"reason": "Doctor stopped it"}, headers=care.ct.headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "discontinued" and body["discontinued_reason"] == "Doctor stopped it"

    # The medication is still listed (not deleted), under the discontinued filter
    act = (await client.get(f"/api/patients/{care.pid}/medications?status=active", headers=care.ct.headers)).json()
    disc = (await client.get(f"/api/patients/{care.pid}/medications?status=discontinued",
                             headers=care.ct.headers)).json()
    assert act == [] and [m["id"] for m in disc] == [med["id"]]
    # History kept; only untouched future doses removed
    remaining = await DoseRecord.find(DoseRecord.schedule_id == past.schedule_id).to_list()
    assert [d.id for d in remaining] == [past.id] and remaining[0].status.value == "taken"
    doses = (await client.get(f"/api/patients/{care.pid}/doses?from={past.local_date}&to={past.local_date}",
                              headers=care.ct.headers)).json()["doses"]
    assert past.dose_key in [d["dose_key"] for d in doses]

    # Discontinued medications cannot be edited, re-discontinued or scheduled
    r = await client.patch(f"/api/patients/{care.pid}/medications/{med['id']}", json={"dose_amount": 2},
                           headers=care.ct.headers)
    assert r.status_code == 409
    r = await client.post(f"/api/patients/{care.pid}/medications/{med['id']}/discontinue", json={},
                          headers=care.ct.headers)
    assert r.status_code == 409
    await add_schedule(care.ct, care.pid, med["id"], expect=409)
    r = await client.patch(f"/api/patients/{care.pid}/schedules/{sch['id']}", json={"times": ["09:00"]},
                           headers=care.ct.headers)
    assert r.status_code == 409
    assert await AuditLog.find_one(AuditLog.action == "medication.discontinued") is not None
    # After discontinuation, a new active medication with the same name may be added
    await add_med(care.ct, care.pid)


# ---------------------------------------------------------------- schedules


async def test_schedule_multiple_times_sorted(care, add_med, add_schedule):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"], times=["21:00", "08:00", " 14:30"],
                             days_of_week=[4, 0, 2])
    assert sch["times"] == ["08:00", "14:30", "21:00"]
    assert sch["days_of_week"] == [0, 2, 4] and sch["days_text"] == "Mon, Wed, Fri"
    assert sch["status"] == "active" and sch["timezone"] == "Asia/Kolkata" and sch["grace_minutes"] == 60
    assert await AuditLog.find_one(AuditLog.action == "schedule.created") is not None


@pytest.mark.parametrize(
    "overrides, fragment",
    [
        ({"times": []}, "between 1 and"),
        ({"times": ["7:00"]}, "not a valid time"),
        ({"times": ["24:00"]}, "not a valid time"),
        ({"times": ["08:60"]}, "not a valid time"),
        ({"times": ["8am"]}, "not a valid time"),
        ({"times": ["08:00", "08:00"]}, "listed twice"),
        ({"days_of_week": []}, "at least one day"),
        ({"days_of_week": [7]}, "0 (monday)"),
        ({"days_of_week": [1, 1]}, "listed twice"),
        ({"start_date": "2026-03-10", "end_date": "2026-03-01"}, "before the start date"),
        ({"grace_minutes": 5}, "grace_minutes"),
        ({"start_date": "2025-06-01"}, "medication's start date"),
    ],
)
async def test_schedule_validation(care, add_med, add_schedule, overrides, fragment):
    med = await add_med(care.ct, care.pid)
    body = await add_schedule(care.ct, care.pid, med["id"], expect=422, **overrides)
    assert fragment.lower() in str(body).lower()


async def test_schedule_must_fit_medication_end_date(care, add_med, add_schedule):
    med = await add_med(care.ct, care.pid, end_date="2027-01-31")
    body = await add_schedule(care.ct, care.pid, med["id"], expect=422)  # open-ended schedule
    assert "end date" in str(body).lower()
    await add_schedule(care.ct, care.pid, med["id"], end_date="2027-01-31")


async def test_overlapping_duplicate_dose_time_rejected(care, add_med, add_schedule):
    med = await add_med(care.ct, care.pid)
    await add_schedule(care.ct, care.pid, med["id"], times=["08:00", "20:00"], days_of_week=[0, 1, 2])
    body = await add_schedule(care.ct, care.pid, med["id"], times=["20:00"], days_of_week=[2, 3], expect=409)
    assert body["error"]["code"] == "duplicate_dose_time"
    # Different days or different times are fine
    await add_schedule(care.ct, care.pid, med["id"], times=["20:00"], days_of_week=[5, 6])
    await add_schedule(care.ct, care.pid, med["id"], times=["13:00"], days_of_week=[0])


async def test_pause_resume_edit_schedule(client, care, add_med, add_schedule):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"])
    url = f"/api/patients/{care.pid}/schedules/{sch['id']}"
    future = lambda: DoseRecord.find(DoseRecord.schedule_id == __import__("beanie").PydanticObjectId(sch["id"])).count()  # noqa: E731
    assert await future() >= 1

    r = await client.patch(url, json={"status": "paused"}, headers=care.ct.headers)
    assert r.status_code == 200 and r.json()["status"] == "paused"
    assert await future() == 0  # untouched future doses removed while paused
    assert await AuditLog.find_one(AuditLog.action == "schedule.paused") is not None

    r = await client.patch(url, json={"status": "active", "times": ["09:00", "21:00"]}, headers=care.ct.headers)
    assert r.status_code == 200 and r.json()["times"] == ["09:00", "21:00"]
    times = {d.local_time for d in await DoseRecord.find(
        DoseRecord.schedule_id == __import__("beanie").PydanticObjectId(sch["id"])).to_list()}
    assert times and times <= {"09:00", "21:00"}

    for bad in ({"times": None}, {"days_of_week": []}, {"status": "deleted"}, {"medication_id": med["id"]}):
        r = await client.patch(url, json=bad, headers=care.ct.headers)
        assert r.status_code == 422, bad


# ---------------------------------------------------------------- roles & access


async def test_guardian_reads_but_cannot_manage(client, care, add_med, add_schedule):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"])
    g = care.guardian.headers
    assert (await client.get(f"/api/patients/{care.pid}/medications", headers=g)).status_code == 200
    assert (await client.get(f"/api/patients/{care.pid}/schedules", headers=g)).status_code == 200

    calls = [
        ("post", f"/api/patients/{care.pid}/medications", med_payload(name="Aspirin")),
        ("patch", f"/api/patients/{care.pid}/medications/{med['id']}", {"dose_amount": 3}),
        ("post", f"/api/patients/{care.pid}/medications/{med['id']}/discontinue", {}),
        ("post", f"/api/patients/{care.pid}/schedules",
         {"medication_id": med["id"], "times": ["10:00"], "days_of_week": [0], "start_date": "2026-01-01"}),
        ("patch", f"/api/patients/{care.pid}/schedules/{sch['id']}", {"status": "paused"}),
    ]
    for who in (care.guardian, care.me):
        for method, url, body in calls:
            r = await getattr(client, method)(url, json=body, headers=who.headers)
            assert r.status_code == 403, (method, url, r.text)


async def test_guardian_without_view_medications(client, care, add_med):
    await add_med(care.ct, care.pid)
    members = (await client.get(f"/api/patients/{care.pid}/members", headers=care.ct.headers)).json()
    gm = next(m for m in members if m["role"] == "guardian")
    r = await client.patch(f"/api/patients/{care.pid}/members/{gm['user_id']}",
                           json={"permissions": {"view_medications": False, "view_adherence": False}},
                           headers=care.ct.headers)
    assert r.status_code == 200, r.text
    for path in ("medications", "schedules", "doses"):
        r = await client.get(f"/api/patients/{care.pid}/{path}", headers=care.guardian.headers)
        assert r.status_code == 403, path


async def test_patient_reads_own_medications(client, care, add_med, add_schedule):
    med = await add_med(care.ct, care.pid)
    await add_schedule(care.ct, care.pid, med["id"])
    meds = (await client.get(f"/api/patients/{care.pid}/medications", headers=care.me.headers)).json()
    assert meds[0]["name"] == "Metformin" and len(meds[0]["schedules"]) == 1


async def test_cross_patient_access_blocked(client, account, make_patient, care, add_med, add_schedule):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"])
    other_ct = await account("caretaker")
    other = await make_patient(other_ct, full_name="Other Person")
    oid = other["id"]

    # Another caretaker cannot see or touch this patient
    for url in (f"/api/patients/{care.pid}/medications", f"/api/patients/{care.pid}/schedules",
                f"/api/patients/{care.pid}/doses"):
        assert (await client.get(url, headers=other_ct.headers)).status_code == 403
    # ...nor address this patient's records through their own patient (IDOR)
    r = await client.get(f"/api/patients/{oid}/medications/{med['id']}", headers=other_ct.headers)
    assert r.status_code == 404
    r = await client.patch(f"/api/patients/{oid}/medications/{med['id']}", json={"dose_amount": 9},
                           headers=other_ct.headers)
    assert r.status_code == 404
    r = await client.patch(f"/api/patients/{oid}/schedules/{sch['id']}", json={"status": "paused"},
                           headers=other_ct.headers)
    assert r.status_code == 404
    r = await client.post(f"/api/patients/{oid}/schedules",
                          json={"medication_id": med["id"], "times": ["10:00"], "days_of_week": [0],
                                "start_date": "2026-01-01"}, headers=other_ct.headers)
    assert r.status_code == 404
    # Even this patient's own caretaker cannot mix patients
    other2 = await make_patient(care.ct, full_name="Second Patient")
    r = await client.post(f"/api/patients/{other2['id']}/medications/{med['id']}/discontinue", json={},
                          headers=care.ct.headers)
    assert r.status_code == 404
    # The guardian of this patient sees nothing of other patients
    assert (await client.get(f"/api/patients/{oid}/medications", headers=care.guardian.headers)).status_code == 403


async def test_unauthenticated_and_malformed_ids(client, care):
    assert (await client.get(f"/api/patients/{care.pid}/medications")).status_code == 401
    r = await client.get(f"/api/patients/{care.pid}/medications/not-an-id", headers=care.ct.headers)
    assert r.status_code == 422
