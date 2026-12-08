"""Patient creation, editing, listing and caretaker access restrictions."""

import pytest

from app.models.audit_log import AuditLog
from app.models.patient import Patient
from app.models.patient_membership import PatientMembership
from tests.conftest import patient_payload

FAKE_ID = "65f0000000000000000000aa"


async def test_caretaker_creates_patient(client, account):
    ct = await account("caretaker")
    r = await client.post("/api/patients", json=patient_payload(full_name="  Radha   Krishnan "), headers=ct.headers)
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["full_name"] == "Radha Krishnan"
    assert p["date_of_birth"] == "1952-04-10"
    assert p["age"] >= 70
    assert p["timezone"] == "Asia/Kolkata"
    assert p["emergency_contact"]["name"] == "Vijay Krishnan"
    assert p["has_linked_account"] is False
    assert p["my_access"]["role"] == "caretaker"
    assert p["my_access"]["can_manage"] is True

    # Associated with the creating caretaker through an active managing membership
    patient = await Patient.get(p["id"])
    assert str(patient.created_by) == ct.id
    m = await PatientMembership.find_one(PatientMembership.patient_id == patient.id)
    assert str(m.user_id) == ct.id and m.status.value == "active" and m.permissions.manage
    assert await AuditLog.find_one(AuditLog.action == "patient.created", AuditLog.target_id == patient.id)


@pytest.mark.parametrize(
    "overrides, field",
    [
        ({"date_of_birth": "2999-01-01"}, "date_of_birth"),
        ({"date_of_birth": "1850-01-01"}, "date_of_birth"),
        ({"date_of_birth": "not-a-date"}, "date_of_birth"),
        ({"timezone": "Mars/Olympus"}, "timezone"),
        ({"phone": "call me"}, "phone"),
        ({"full_name": "   "}, "full_name"),
        ({"full_name": "x" * 101}, "full_name"),
        ({"emergency_contact": {"name": "A", "phone": "nope"}}, "emergency_contact.phone"),
    ],
)
async def test_patient_validation(client, account, overrides, field):
    ct = await account("caretaker")
    r = await client.post("/api/patients", json=patient_payload(**overrides), headers=ct.headers)
    assert r.status_code == 422
    assert field in {d["field"] for d in r.json()["error"]["details"]}


@pytest.mark.parametrize("forbidden", ["user_id", "created_by", "config_version"])
async def test_cannot_set_protected_fields(client, account, forbidden):
    ct = await account("caretaker")
    r = await client.post("/api/patients", json=patient_payload(**{forbidden: FAKE_ID}), headers=ct.headers)
    assert r.status_code == 422


@pytest.mark.parametrize("role", ["guardian", "patient"])
async def test_only_caretakers_create_patients(client, account, role):
    other = await account(role)
    r = await client.post("/api/patients", json=patient_payload(), headers=other.headers)
    assert r.status_code == 403


async def test_requires_authentication(client):
    assert (await client.get("/api/patients")).status_code == 401
    assert (await client.post("/api/patients", json=patient_payload())).status_code == 401
    assert (await client.get(f"/api/patients/{FAKE_ID}")).status_code == 401


async def test_duplicate_patient_blocked_per_caretaker(client, account, make_patient):
    ct, other = await account("caretaker"), await account("caretaker")
    await make_patient(ct)
    r = await client.post("/api/patients", json=patient_payload(full_name="radha KRISHNAN"), headers=ct.headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "duplicate_patient"
    # Same name, different DOB is fine; another caretaker may also create one
    await make_patient(ct, date_of_birth="1960-01-01")
    await make_patient(other)


async def test_caretaker_lists_only_own_patients(client, account, make_patient):
    a, b = await account("caretaker"), await account("caretaker")
    await make_patient(a, full_name="Zara Ali")
    await make_patient(a, full_name="Anil Kumar")
    await make_patient(b, full_name="Meena Iyer")
    r = await client.get("/api/patients", headers=a.headers)
    names = [p["full_name"] for p in r.json()]
    assert names == ["Anil Kumar", "Zara Ali"]  # multiple patients, sorted
    assert r.json()[0]["care_team"] == {"guardians": 0, "pending_invitations": 0}
    assert [p["full_name"] for p in (await client.get("/api/patients", headers=b.headers)).json()] == ["Meena Iyer"]


async def test_other_caretaker_cannot_view_or_edit(client, account, make_patient):
    owner, intruder = await account("caretaker"), await account("caretaker")
    p = await make_patient(owner)
    r = await client.get(f"/api/patients/{p['id']}", headers=intruder.headers)
    assert r.status_code == 403
    r = await client.patch(f"/api/patients/{p['id']}", json={"full_name": "Hacked"}, headers=intruder.headers)
    assert r.status_code == 403
    assert (await Patient.get(p["id"])).full_name == "Radha Krishnan"


async def test_missing_and_forbidden_patient_look_identical(client, account, make_patient):
    owner, intruder = await account("caretaker"), await account("caretaker")
    p = await make_patient(owner)
    forbidden = await client.get(f"/api/patients/{p['id']}", headers=intruder.headers)
    missing = await client.get(f"/api/patients/{FAKE_ID}", headers=intruder.headers)
    assert forbidden.status_code == missing.status_code == 403
    assert forbidden.json() == missing.json()


async def test_malformed_patient_id_rejected(client, account):
    ct = await account("caretaker")
    for bad in ["123", "not-an-id", "$where"]:
        r = await client.get(f"/api/patients/{bad}", headers=ct.headers)
        assert r.status_code == 422


async def test_caretaker_updates_patient_with_audit(client, account, make_patient):
    ct = await account("caretaker")
    p = await make_patient(ct)
    r = await client.patch(
        f"/api/patients/{p['id']}",
        json={"preferred_name": "Radha Amma", "phone": None, "timezone": "Asia/Dubai"},
        headers=ct.headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["preferred_name"] == "Radha Amma"
    assert body["phone"] is None  # cleared
    assert body["address"] == "12 Gandhi Road, Chennai"  # untouched
    stored = await Patient.get(p["id"])
    assert stored.config_version == 2  # timezone is device-relevant
    log = await AuditLog.find_one(AuditLog.action == "patient.updated", AuditLog.target_id == stored.id)
    assert log.before == {"preferred_name": None, "phone": "+91 98400 11223", "timezone": "Asia/Kolkata"}
    assert log.after == {"preferred_name": "Radha Amma", "phone": None, "timezone": "Asia/Dubai"}


async def test_update_validation(client, account, make_patient):
    ct = await account("caretaker")
    p = await make_patient(ct)
    url = f"/api/patients/{p['id']}"
    assert (await client.patch(url, json={"full_name": None}, headers=ct.headers)).status_code == 422
    assert (await client.patch(url, json={"date_of_birth": "2999-01-01"}, headers=ct.headers)).status_code == 422
    assert (await client.patch(url, json={"user_id": FAKE_ID}, headers=ct.headers)).status_code == 422
    other = await make_patient(ct, full_name="Anil Kumar")
    r = await client.patch(f"/api/patients/{other['id']}", json={"full_name": "Radha Krishnan"}, headers=ct.headers)
    assert r.status_code == 409


async def test_patient_role_cannot_list_others(client, account, make_patient):
    ct, pt = await account("caretaker"), await account("patient")
    p = await make_patient(ct)
    assert (await client.get("/api/patients", headers=pt.headers)).json() == []
    assert (await client.get(f"/api/patients/{p['id']}", headers=pt.headers)).status_code == 403
