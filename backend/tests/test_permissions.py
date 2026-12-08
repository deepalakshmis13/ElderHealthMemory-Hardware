"""Per-patient membership permission checks (app/core/permissions.py)."""

import pytest
from beanie import PydanticObjectId

from app.core.errors import AppError
from app.core.permissions import require_patient_permission
from app.core.security import hash_password
from app.models.patient_membership import (
    MembershipRole,
    MembershipStatus,
    PatientMembership,
    Permission,
    Permissions,
)
from app.models.user import AccountType, User


async def _user(account_type: AccountType) -> User:
    u = User(
        name="T",
        email=f"{account_type.value}-{PydanticObjectId()}@example.com",
        password_hash=hash_password("Secret123"),
        account_type=account_type,
    )
    await u.insert()
    return u


async def _member(user, patient_id, role, status=MembershipStatus.ACTIVE, **perms):
    m = PatientMembership(
        patient_id=patient_id, user_id=user.id, role=role, status=status, permissions=Permissions(**perms)
    )
    await m.insert()
    return m


async def test_caretaker_with_manage_has_every_permission(db):
    patient = PydanticObjectId()
    u = await _user(AccountType.CARETAKER)
    await _member(u, patient, MembershipRole.CARETAKER, manage=True)
    for perm in Permission:
        await require_patient_permission(u, patient, perm)


async def test_guardian_gets_only_granted_permissions(db):
    patient = PydanticObjectId()
    u = await _user(AccountType.GUARDIAN)
    await _member(u, patient, MembershipRole.GUARDIAN, record_voice=True, view_medications=True)
    await require_patient_permission(u, patient, Permission.RECORD_VOICE)
    await require_patient_permission(u, patient, Permission.VIEW_MEDICATIONS)
    for perm in (Permission.VIEW_MOOD, Permission.VIEW_JOURNAL, Permission.MANAGE):
        with pytest.raises(AppError) as e:
            await require_patient_permission(u, patient, perm)
        assert e.value.status_code == 403


async def test_guardian_cannot_access_other_patient(db):
    mine, other = PydanticObjectId(), PydanticObjectId()
    u = await _user(AccountType.GUARDIAN)
    await _member(u, mine, MembershipRole.GUARDIAN, view_medications=True)
    with pytest.raises(AppError):
        await require_patient_permission(u, other, Permission.VIEW_MEDICATIONS)


@pytest.mark.parametrize("status", [MembershipStatus.INVITED, MembershipStatus.REVOKED])
async def test_inactive_membership_denied(db, status):
    patient = PydanticObjectId()
    u = await _user(AccountType.CARETAKER)
    await _member(u, patient, MembershipRole.CARETAKER, status=status, manage=True)
    with pytest.raises(AppError):
        await require_patient_permission(u, patient, Permission.VIEW_MEDICATIONS)


async def test_patient_self_sees_only_own_simple_views(db):
    patient = PydanticObjectId()
    u = await _user(AccountType.PATIENT)
    # even if someone set manage=True on a self membership, it does not grant manage
    await _member(u, patient, MembershipRole.SELF, manage=True)
    await require_patient_permission(u, patient, Permission.VIEW_MEDICATIONS)
    await require_patient_permission(u, patient, Permission.VIEW_MOOD)
    for perm in (Permission.MANAGE, Permission.RECORD_VOICE, Permission.RECEIVE_ALERTS):
        with pytest.raises(AppError):
            await require_patient_permission(u, patient, perm)


async def test_caretaker_without_manage_limited_to_grants(db):
    patient = PydanticObjectId()
    u = await _user(AccountType.CARETAKER)
    await _member(u, patient, MembershipRole.CARETAKER, view_adherence=True)
    await require_patient_permission(u, patient, Permission.VIEW_ADHERENCE)
    with pytest.raises(AppError):
        await require_patient_permission(u, patient, Permission.MANAGE)


async def test_membership_unique_per_patient_and_user(db):
    from pymongo.errors import DuplicateKeyError

    patient = PydanticObjectId()
    u = await _user(AccountType.GUARDIAN)
    await _member(u, patient, MembershipRole.GUARDIAN)
    with pytest.raises(DuplicateKeyError):
        await _member(u, patient, MembershipRole.GUARDIAN)


async def test_manage_flag_on_guardian_membership_grants_nothing(db):
    """Defence in depth: only caretaker memberships held by caretaker accounts can manage."""
    patient = PydanticObjectId()
    g = await _user(AccountType.GUARDIAN)
    await _member(g, patient, MembershipRole.GUARDIAN, manage=True)
    with pytest.raises(AppError):
        await require_patient_permission(g, patient, Permission.MANAGE)
    with pytest.raises(AppError):  # and manage does not imply other grants for guardians
        await require_patient_permission(g, patient, Permission.VIEW_MOOD)


async def test_manage_requires_caretaker_account_type(db):
    patient = PydanticObjectId()
    u = await _user(AccountType.GUARDIAN)  # account type changed after the membership was made
    await _member(u, patient, MembershipRole.CARETAKER, manage=True)
    with pytest.raises(AppError):
        await require_patient_permission(u, patient, Permission.MANAGE)
