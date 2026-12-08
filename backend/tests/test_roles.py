"""Each role can reach only its own protected endpoints."""

import pytest

from tests.conftest import bearer

ROLES = ["caretaker", "guardian", "patient"]


@pytest.mark.parametrize("role", ROLES)
async def test_each_role_reaches_only_its_home(client, register, role):
    _, reg = await register(role)
    headers = bearer(reg["access_token"])
    for target in ROLES:
        r = await client.get(f"/api/{target}/home", headers=headers)
        if target == role:
            assert r.status_code == 200, r.text
            body = r.json()
            assert body["user"]["account_type"] == role
            assert body["active_patient_count"] == 0
            assert body["memberships"] == []
        else:
            assert r.status_code == 403, f"{role} should not reach {target}"
            assert r.json()["error"]["code"] == "forbidden"


@pytest.mark.parametrize("role", ROLES)
async def test_home_requires_authentication(client, role):
    r = await client.get(f"/api/{role}/home")
    assert r.status_code == 401


async def test_role_is_read_from_database_not_token(client, register):
    """If an account's role changes, an old token cannot keep the old role's access."""
    from app.models.user import AccountType, User

    payload, reg = await register("caretaker")
    user = await User.find_one(User.email == payload["email"])
    user.account_type = AccountType.GUARDIAN
    await user.save()
    headers = bearer(reg["access_token"])
    assert (await client.get("/api/caretaker/home", headers=headers)).status_code == 403
    assert (await client.get("/api/guardian/home", headers=headers)).status_code == 200


async def test_home_lists_real_memberships(client, register):
    from beanie import PydanticObjectId

    from app.models.patient_membership import MembershipRole, MembershipStatus, PatientMembership
    from app.models.user import User

    payload, reg = await register("guardian")
    user = await User.find_one(User.email == payload["email"])
    pid = PydanticObjectId()
    await PatientMembership(
        patient_id=pid, user_id=user.id, role=MembershipRole.GUARDIAN,
        relationship="son", status=MembershipStatus.ACTIVE,
    ).insert()
    await PatientMembership(
        patient_id=PydanticObjectId(), user_id=user.id, role=MembershipRole.GUARDIAN,
        status=MembershipStatus.REVOKED,
    ).insert()
    r = await client.get("/api/guardian/home", headers=bearer(reg["access_token"]))
    body = r.json()
    assert body["active_patient_count"] == 1
    assert [m["patient_id"] for m in body["memberships"]] == [str(pid)]
