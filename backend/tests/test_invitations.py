"""Guardian invitations, patient self-linking, acceptance rules and care-team access."""

import asyncio
import logging
from datetime import timedelta

import pytest

from app.core.security import hash_token
from app.core.time import utcnow
from app.models.audit_log import AuditLog
from app.models.invitation import Invitation
from app.models.patient import Patient
from app.models.patient_membership import PatientMembership


@pytest.fixture
def invite(client):
    async def _invite(caretaker, patient, email, role="guardian", expect=201, **extra):
        r = await client.post(
            f"/api/patients/{patient['id']}/invitations",
            json={"email": email, "role": role, **extra},
            headers=caretaker.headers,
        )
        assert r.status_code == expect, r.text
        return r.json()

    return _invite


@pytest.fixture
def accept(client):
    async def _accept(user, token, expect=200):
        r = await client.post("/api/invitations/accept", json={"token": token}, headers=user.headers)
        assert r.status_code == expect, r.text
        return r.json()

    return _accept


@pytest.fixture
async def team(account, make_patient):
    """A caretaker with one patient and one registered guardian."""
    ct = await account("caretaker")
    guardian = await account("guardian")
    patient = await make_patient(ct)
    return ct, guardian, patient


# ------------------------------------------------------------------ creation


async def test_create_guardian_invitation(client, team, invite):
    ct, guardian, patient = team
    body = await invite(ct, patient, guardian.email.upper(), relationship="Son",
                        permissions={"view_mood": True, "record_voice": False})
    assert body["delivery"] == "manual_link"
    assert "No email service is configured" in body["message"]
    token = body["invite_token"]
    assert len(token) >= 40
    inv = body["invitation"]
    assert inv["status"] == "pending" and inv["role"] == "guardian"
    assert inv["email"] == guardian.email
    assert inv["permissions"]["view_mood"] is True and inv["permissions"]["record_voice"] is False
    assert inv["permissions"]["manage"] is False

    stored = await Invitation.get(inv["id"])
    assert stored.token_hash == hash_token(token)
    raw = await Invitation.get_pymongo_collection().find_one({"_id": stored.id})
    assert token not in str(raw)  # only the hash is stored
    log = await AuditLog.find_one(AuditLog.action == "invitation.created")
    assert token not in str(log.model_dump()) and stored.token_hash not in str(log.model_dump())

    listed = (await client.get(f"/api/patients/{patient['id']}/invitations", headers=ct.headers)).json()
    assert [i["id"] for i in listed] == [inv["id"]]
    assert "invite_token" not in listed[0] and "token_hash" not in listed[0]


async def test_cannot_grant_manage_to_guardian(team, invite):
    ct, guardian, patient = team
    await invite(ct, patient, guardian.email, permissions={"manage": True}, expect=422)


async def test_invitee_must_be_registered(team, invite):
    ct, _, patient = team
    body = await invite(ct, patient, "nobody@example.com", expect=404)
    assert body["error"]["code"] == "invitee_not_found"


@pytest.mark.parametrize("wrong_role", ["caretaker", "patient"])
async def test_guardian_invite_requires_guardian_account(account, team, invite, wrong_role):
    ct, _, patient = team
    other = await account(wrong_role)
    body = await invite(ct, patient, other.email, expect=422)
    assert body["error"]["code"] == "wrong_account_type"


async def test_only_managers_can_invite(client, account, team, invite, accept):
    ct, guardian, patient = team
    other_ct = await account("caretaker")
    g2 = await account("guardian")
    await invite(other_ct, patient, g2.email, expect=403)
    # Even an accepted guardian cannot invite or see the invitation list
    tok = (await invite(ct, patient, guardian.email))["invite_token"]
    await accept(guardian, tok)
    await invite(guardian, patient, g2.email, expect=403)
    assert (await client.get(f"/api/patients/{patient['id']}/invitations", headers=guardian.headers)).status_code == 403


async def test_duplicate_pending_invitation_blocked_until_revoked(client, team, invite):
    ct, guardian, patient = team
    first = await invite(ct, patient, guardian.email)
    dup = await invite(ct, patient, guardian.email, expect=409)
    assert dup["error"]["code"] == "invitation_pending"
    r = await client.post(
        f"/api/patients/{patient['id']}/invitations/{first['invitation']['id']}/revoke", headers=ct.headers
    )
    assert r.status_code == 200 and r.json()["status"] == "revoked"
    await invite(ct, patient, guardian.email)


async def test_expired_pending_invitation_does_not_block_new_one(team, invite):
    ct, guardian, patient = team
    first = await invite(ct, patient, guardian.email)
    await Invitation.get_pymongo_collection().update_one(
        {"_id": (await Invitation.get(first["invitation"]["id"])).id},
        {"$set": {"expires_at": utcnow() - timedelta(minutes=1)}},
    )
    await invite(ct, patient, guardian.email)


# ------------------------------------------------------------------ acceptance


async def test_accept_by_token_links_guardian(client, team, invite, accept):
    ct, guardian, patient = team
    tok = (await invite(ct, patient, guardian.email, relationship="Son"))["invite_token"]
    result = await accept(guardian, tok)
    assert result == {"patient_id": patient["id"], "patient_name": "Radha Krishnan", "role": "guardian"}

    linked = (await client.get("/api/patients", headers=guardian.headers)).json()
    assert [p["id"] for p in linked] == [patient["id"]]
    assert linked[0]["my_access"]["role"] == "guardian"
    assert linked[0]["my_access"]["can_manage"] is False
    assert linked[0]["care_team"] is None  # counts only for managers
    r = await client.get(f"/api/patients/{patient['id']}", headers=guardian.headers)
    assert r.status_code == 200 and r.json()["my_access"]["relationship"] == "Son"

    members = (await client.get(f"/api/patients/{patient['id']}/members", headers=ct.headers)).json()
    assert {m["role"] for m in members} == {"caretaker", "guardian"}
    invs = (await client.get(f"/api/patients/{patient['id']}/invitations", headers=ct.headers)).json()
    assert invs[0]["status"] == "accepted" and invs[0]["accepted_at"]
    assert (await client.get("/api/patients", headers=ct.headers)).json()[0]["care_team"]["guardians"] == 1
    for action in ("invitation.accepted", "membership.created"):
        assert await AuditLog.find_one(AuditLog.action == action)


async def test_guardian_has_read_only_access(client, team, invite, accept):
    ct, guardian, patient = team
    await accept(guardian, (await invite(ct, patient, guardian.email))["invite_token"])
    pid = patient["id"]
    assert (await client.patch(f"/api/patients/{pid}", json={"full_name": "X"}, headers=guardian.headers)).status_code == 403
    assert (await client.get(f"/api/patients/{pid}/members", headers=guardian.headers)).status_code == 403
    assert (await client.delete(f"/api/patients/{pid}/members/{ct.id}", headers=guardian.headers)).status_code == 403


async def test_reused_token_rejected(team, invite, accept):
    ct, guardian, patient = team
    tok = (await invite(ct, patient, guardian.email))["invite_token"]
    await accept(guardian, tok)
    body = await accept(guardian, tok, expect=409)
    assert body["error"]["code"] in {"invitation_not_pending", "already_member"}


async def test_invalid_token_rejected(team, accept):
    _, guardian, _ = team
    body = await accept(guardian, "x" * 43, expect=404)
    assert body["error"]["code"] == "invalid_invitation"
    await accept(guardian, "short", expect=422)


async def test_expired_token_rejected(client, team, invite, accept):
    ct, guardian, patient = team
    body = await invite(ct, patient, guardian.email)
    await Invitation.get_pymongo_collection().update_one(
        {"token_hash": hash_token(body["invite_token"])},
        {"$set": {"expires_at": utcnow() - timedelta(seconds=1)}},
    )
    err = await accept(guardian, body["invite_token"], expect=410)
    assert err["error"]["code"] == "invitation_expired"
    assert (await client.get("/api/patients", headers=guardian.headers)).json() == []
    invs = (await client.get(f"/api/patients/{patient['id']}/invitations", headers=ct.headers)).json()
    assert invs[0]["status"] == "expired"


async def test_revoked_token_rejected(client, team, invite, accept):
    ct, guardian, patient = team
    body = await invite(ct, patient, guardian.email)
    await client.post(f"/api/patients/{patient['id']}/invitations/{body['invitation']['id']}/revoke", headers=ct.headers)
    err = await accept(guardian, body["invite_token"], expect=409)
    assert err["error"]["code"] == "invitation_not_pending"


async def test_token_cannot_be_used_by_another_account(client, account, team, invite, accept):
    ct, guardian, patient = team
    thief = await account("guardian")
    tok = (await invite(ct, patient, guardian.email))["invite_token"]
    err = await accept(thief, tok, expect=403)
    assert err["error"]["code"] == "invitation_not_yours"
    assert (await client.get(f"/api/patients/{patient['id']}", headers=thief.headers)).status_code == 403
    await accept(guardian, tok)  # still usable by the right person


async def test_concurrent_accepts_only_one_succeeds(client, team, invite):
    ct, guardian, patient = team
    tok = (await invite(ct, patient, guardian.email))["invite_token"]
    results = await asyncio.gather(
        *[client.post("/api/invitations/accept", json={"token": tok}, headers=guardian.headers) for _ in range(5)]
    )
    codes = sorted(r.status_code for r in results)
    assert codes.count(200) == 1, codes
    assert await PatientMembership.find(PatientMembership.user_id == guardian_id(guardian)).count() == 1


def guardian_id(acc):
    from beanie import PydanticObjectId

    return PydanticObjectId(acc.id)


async def test_dashboard_accept_and_decline(client, account, make_patient, team, invite):
    ct, guardian, patient = team
    second = await make_patient(ct, full_name="Anil Kumar")
    inv1 = (await invite(ct, patient, guardian.email))["invitation"]
    inv2 = (await invite(ct, second, guardian.email))["invitation"]

    mine = (await client.get("/api/invitations/mine", headers=guardian.headers)).json()
    assert {i["patient_name"] for i in mine} == {"Radha Krishnan", "Anil Kumar"}
    assert all("invite_token" not in i for i in mine)

    other = await account("guardian")
    r = await client.post(f"/api/invitations/{inv1['id']}/accept", headers=other.headers)
    assert r.status_code == 404  # someone else's invitation looks missing

    assert (await client.post(f"/api/invitations/{inv1['id']}/accept", headers=guardian.headers)).status_code == 200
    r = await client.post(f"/api/invitations/{inv2['id']}/decline", headers=guardian.headers)
    assert r.status_code == 200
    assert (await client.post(f"/api/invitations/{inv2['id']}/accept", headers=guardian.headers)).status_code == 409
    assert (await client.get("/api/invitations/mine", headers=guardian.headers)).json() == []
    assert [p["full_name"] for p in (await client.get("/api/patients", headers=guardian.headers)).json()] == ["Radha Krishnan"]


async def test_already_member_cannot_be_invited_again(team, invite, accept):
    ct, guardian, patient = team
    await accept(guardian, (await invite(ct, patient, guardian.email))["invite_token"])
    body = await invite(ct, patient, guardian.email, expect=409)
    assert body["error"]["code"] == "already_member"


# ------------------------------------------------------------------ multiple / access


async def test_multiple_guardians_and_multiple_patients(client, account, make_patient, invite, accept):
    ct = await account("caretaker")
    g1, g2 = await account("guardian"), await account("guardian")
    p1 = await make_patient(ct, full_name="Radha Krishnan")
    p2 = await make_patient(ct, full_name="Anil Kumar")
    p3 = await make_patient(ct, full_name="Meena Iyer")
    for g in (g1, g2):
        await accept(g, (await invite(ct, p1, g.email))["invite_token"])
    await accept(g1, (await invite(ct, p2, g1.email))["invite_token"])

    names = lambda acc: client.get("/api/patients", headers=acc.headers)  # noqa: E731
    assert [p["full_name"] for p in (await names(g1)).json()] == ["Anil Kumar", "Radha Krishnan"]
    assert [p["full_name"] for p in (await names(g2)).json()] == ["Radha Krishnan"]
    # g2 is denied the patients it is not linked to
    assert (await client.get(f"/api/patients/{p2['id']}", headers=g2.headers)).status_code == 403
    assert (await client.get(f"/api/patients/{p3['id']}", headers=g1.headers)).status_code == 403
    members = (await client.get(f"/api/patients/{p1['id']}/members", headers=ct.headers)).json()
    assert sorted(m["role"] for m in members) == ["caretaker", "guardian", "guardian"]


async def test_update_and_remove_guardian(client, team, invite, accept):
    ct, guardian, patient = team
    pid = patient["id"]
    await accept(guardian, (await invite(ct, patient, guardian.email))["invite_token"])

    r = await client.patch(f"/api/patients/{pid}/members/{guardian.id}",
                           json={"permissions": {"view_mood": True, "receive_alerts": False}}, headers=ct.headers)
    assert r.status_code == 200
    assert r.json()["permissions"]["view_mood"] is True and r.json()["permissions"]["receive_alerts"] is False
    r = await client.patch(f"/api/patients/{pid}/members/{guardian.id}",
                           json={"permissions": {"manage": True}}, headers=ct.headers)
    assert r.status_code == 422  # privilege escalation impossible
    r = await client.patch(f"/api/patients/{pid}/members/{ct.id}", json={"relationship": "x"}, headers=ct.headers)
    assert r.status_code == 403  # caretaker membership not editable here
    assert (await client.delete(f"/api/patients/{pid}/members/{ct.id}", headers=ct.headers)).status_code == 403

    assert (await client.delete(f"/api/patients/{pid}/members/{guardian.id}", headers=ct.headers)).status_code == 204
    assert (await client.get(f"/api/patients/{pid}", headers=guardian.headers)).status_code == 403
    assert (await client.get("/api/patients", headers=guardian.headers)).json() == []
    assert await AuditLog.find_one(AuditLog.action == "membership.revoked")

    # Re-inviting reactivates the same membership (no duplicates)
    await accept(guardian, (await invite(ct, patient, guardian.email))["invite_token"])
    assert (await client.get(f"/api/patients/{pid}", headers=guardian.headers)).status_code == 200
    assert await PatientMembership.find(PatientMembership.user_id == guardian_id(guardian)).count() == 1


async def test_other_caretaker_cannot_manage_team(client, account, team, invite, accept):
    ct, guardian, patient = team
    await accept(guardian, (await invite(ct, patient, guardian.email))["invite_token"])
    other = await account("caretaker")
    pid = patient["id"]
    assert (await client.get(f"/api/patients/{pid}/members", headers=other.headers)).status_code == 403
    assert (await client.delete(f"/api/patients/{pid}/members/{guardian.id}", headers=other.headers)).status_code == 403
    inv_id = (await Invitation.find_one()).id
    r = await client.post(f"/api/patients/{pid}/invitations/{inv_id}/revoke", headers=other.headers)
    assert r.status_code == 403


async def test_revoke_requires_matching_patient(client, account, make_patient, team, invite):
    ct, guardian, patient = team
    mine = await make_patient(ct, full_name="Anil Kumar")
    inv = (await invite(ct, patient, guardian.email))["invitation"]
    # Invitation id paired with a different (but managed) patient id is rejected
    r = await client.post(f"/api/patients/{mine['id']}/invitations/{inv['id']}/revoke", headers=ct.headers)
    assert r.status_code == 404


# ------------------------------------------------------------------ patient self-link


async def test_patient_account_self_link(client, account, team, invite, accept, make_patient):
    ct, _, patient = team
    pt = await account("patient")
    other_patient = await make_patient(ct, full_name="Anil Kumar")

    await invite(ct, patient, pt.email, role="guardian", expect=422)  # wrong account type
    tok = (await invite(ct, patient, pt.email, role="self"))["invite_token"]
    result = await accept(pt, tok)
    assert result["role"] == "self"

    mine = (await client.get("/api/patients", headers=pt.headers)).json()
    assert [p["id"] for p in mine] == [patient["id"]]
    assert mine[0]["my_access"]["role"] == "self" and mine[0]["my_access"]["can_manage"] is False
    assert (await Patient.get(patient["id"])).user_id is not None
    assert (await client.get(f"/api/patients/{patient['id']}", headers=ct.headers)).json()["has_linked_account"]

    # The patient cannot edit, see the team, or reach any other patient
    pid = patient["id"]
    assert (await client.patch(f"/api/patients/{pid}", json={"full_name": "X"}, headers=pt.headers)).status_code == 403
    assert (await client.get(f"/api/patients/{pid}/members", headers=pt.headers)).status_code == 403
    assert (await client.get(f"/api/patients/{other_patient['id']}", headers=pt.headers)).status_code == 403
    assert (await client.post("/api/patients", json={"full_name": "A", "date_of_birth": "1950-01-01"},
                              headers=pt.headers)).status_code == 403

    # One account <-> one profile
    body = await invite(ct, other_patient, pt.email, role="self", expect=409)
    assert body["error"]["code"] == "account_already_linked"
    pt2 = await account("patient")
    body = await invite(ct, patient, pt2.email, role="self", expect=409)
    assert body["error"]["code"] == "patient_already_linked"
    assert await AuditLog.find_one(AuditLog.action == "patient.account_linked")


async def test_unlinking_patient_account(client, account, team, invite, accept):
    ct, _, patient = team
    pt = await account("patient")
    await accept(pt, (await invite(ct, patient, pt.email, role="self"))["invite_token"])
    assert (await client.delete(f"/api/patients/{patient['id']}/members/{pt.id}", headers=ct.headers)).status_code == 204
    assert (await Patient.get(patient["id"])).user_id is None
    assert (await client.get("/api/patients", headers=pt.headers)).json() == []


async def test_tokens_never_logged(client, team, invite, accept, caplog):
    caplog.set_level(logging.DEBUG)
    ct, guardian, patient = team
    tok = (await invite(ct, patient, guardian.email))["invite_token"]
    await accept(guardian, tok)
    await accept(guardian, tok, expect=409)
    assert tok not in caplog.text
    assert hash_token(tok) not in caplog.text


async def test_atomic_claim_blocks_stale_pending_invitation(client, team, invite):
    """Invitation read as pending, then revoked before acceptance completes: the
    database-level claim must still refuse it (race between revoke and accept)."""
    from app.core.errors import AppError
    from app.models.user import User
    from app.services import care_team_service

    ct, guardian, patient = team
    body = await invite(ct, patient, guardian.email)
    stale = await Invitation.get(body["invitation"]["id"])  # status == pending in memory
    r = await client.post(f"/api/patients/{patient['id']}/invitations/{stale.id}/revoke", headers=ct.headers)
    assert r.status_code == 200

    user = await User.get(guardian_id(guardian))
    with pytest.raises(AppError) as exc:
        await care_team_service._accept(user, stale)
    assert exc.value.status_code == 409
    assert await PatientMembership.find(PatientMembership.user_id == user.id).count() == 0
    assert (await Invitation.get(stale.id)).status.value == "revoked"
