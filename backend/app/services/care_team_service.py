"""Care-team logic: invitations (guardian and patient self-link) and memberships.

Security properties:
- Only managers (caretaker + manage) can invite, list, revoke, or change members.
- An invitation is bound to one existing account at creation; only that account
  can accept or decline it, whether via the link token or from its dashboard.
- Tokens are 256-bit random, shown once, stored only as SHA-256, never logged.
- Acceptance is atomic and single-use (status pending -> accepted with a guard).
"""

import logging
import secrets
from datetime import timedelta

from beanie import PydanticObjectId
from beanie.operators import In
from fastapi import status
from pymongo.errors import DuplicateKeyError

from app.config import Settings
from app.core.errors import AppError
from app.core.permissions import require_patient_permission
from app.core.security import hash_token
from app.core.time import utcnow
from app.models.invitation import Invitation, InvitationRole, InvitationStatus
from app.models.patient import Patient
from app.models.patient_membership import (
    MembershipRole,
    MembershipStatus,
    PatientMembership,
    Permission,
    Permissions,
)
from app.models.user import AccountType, User
from app.schemas.care_team import (
    AcceptResult,
    InvitationCreate,
    InvitationCreated,
    InvitationOut,
    MemberOut,
    MemberUpdate,
    effective_status,
)
from app.services import audit

logger = logging.getLogger(__name__)

_ACCOUNT_TYPE_FOR_ROLE = {
    InvitationRole.GUARDIAN: AccountType.GUARDIAN,
    InvitationRole.SELF: AccountType.PATIENT,
}
_MEMBERSHIP_ROLE_FOR_INVITE = {
    InvitationRole.GUARDIAN: MembershipRole.GUARDIAN,
    InvitationRole.SELF: MembershipRole.SELF,
}


def _err(code: int, error: str, message: str) -> AppError:
    return AppError(code, error, message)


async def _names(user_ids: set[PydanticObjectId]) -> dict[PydanticObjectId, User]:
    if not user_ids:
        return {}
    users = await User.find(In(User.id, list(user_ids))).to_list()
    return {u.id: u for u in users}  # type: ignore[misc]


async def _invitation_out(invs: list[Invitation]) -> list[InvitationOut]:
    patients = {
        p.id: p for p in await Patient.find(In(Patient.id, list({i.patient_id for i in invs}))).to_list()
    } if invs else {}
    inviters = await _names({i.created_by for i in invs})
    return [
        InvitationOut.build(
            i,
            patient_name=patients[i.patient_id].full_name if i.patient_id in patients else "Unknown patient",
            invited_by=inviters[i.created_by].name if i.created_by in inviters else "Unknown",
        )
        for i in invs
    ]


# ---------------------------------------------------------------- invitations


async def create_invitation(
    user: User, patient_id: PydanticObjectId, data: InvitationCreate, settings: Settings
) -> InvitationCreated:
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    patient = await Patient.get(patient_id)
    if patient is None:
        raise _err(status.HTTP_403_FORBIDDEN, "forbidden", "You do not have access to this patient")

    expected_type = _ACCOUNT_TYPE_FOR_ROLE[data.role]
    invitee = await User.find_one(User.email == data.email)
    if invitee is None or not invitee.is_active:
        raise _err(
            status.HTTP_404_NOT_FOUND,
            "invitee_not_found",
            f"No {expected_type.value} account uses this email. Ask them to register as a "
            f"{expected_type.value} first, then invite them.",
        )
    if invitee.account_type != expected_type:
        raise _err(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "wrong_account_type",
            f"This email belongs to a {invitee.account_type.value} account. "
            f"Only {expected_type.value} accounts can be invited as {data.role.value}.",
        )

    existing = await PatientMembership.find_one(
        PatientMembership.patient_id == patient_id, PatientMembership.user_id == invitee.id
    )
    if existing is not None and existing.status == MembershipStatus.ACTIVE:
        raise _err(status.HTTP_409_CONFLICT, "already_member", "This person is already on the care team.")

    if data.role == InvitationRole.SELF:
        if patient.user_id is not None:
            raise _err(
                status.HTTP_409_CONFLICT, "patient_already_linked",
                "This patient profile is already linked to a patient account.",
            )
        if await Patient.find_one(Patient.user_id == invitee.id):
            raise _err(
                status.HTTP_409_CONFLICT, "account_already_linked",
                "That patient account is already linked to another patient profile.",
            )

    now = utcnow()
    # Lazily retire pending invitations that already expired, so a new one can be issued.
    await Invitation.find(
        Invitation.patient_id == patient_id,
        Invitation.invitee_user_id == invitee.id,
        Invitation.status == InvitationStatus.PENDING,
        Invitation.expires_at <= now,
    ).update_many({"$set": {"status": InvitationStatus.EXPIRED.value}})

    token = secrets.token_urlsafe(32)
    inv = Invitation(
        patient_id=patient_id,
        email=invitee.email,
        invitee_user_id=invitee.id,  # type: ignore[arg-type]
        role=data.role,
        relationship=data.relationship,
        permissions=data.permissions.to_permissions() if data.role == InvitationRole.GUARDIAN else Permissions(),
        token_hash=hash_token(token),
        expires_at=now + timedelta(days=settings.invitation_expiry_days),
        created_by=user.id,  # type: ignore[arg-type]
    )
    try:
        await inv.insert()
    except DuplicateKeyError as exc:
        raise _err(
            status.HTTP_409_CONFLICT, "invitation_pending",
            "This person already has a pending invitation for this patient. Revoke it to send a new one.",
        ) from exc

    await audit.record(
        actor_id=user.id, action="invitation.created", target_type="invitation",  # type: ignore[arg-type]
        target_id=inv.id, patient_id=patient_id,  # type: ignore[arg-type]
        after={"invitee_user_id": str(invitee.id), "role": data.role.value,
               "permissions": inv.permissions.model_dump(), "expires_at": inv.expires_at.isoformat()},
    )
    out = InvitationOut.build(inv, patient_name=patient.full_name, invited_by=user.name)
    return InvitationCreated(invitation=out, invite_token=token)


async def list_patient_invitations(user: User, patient_id: PydanticObjectId) -> list[InvitationOut]:
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    invs = await Invitation.find(Invitation.patient_id == patient_id).sort("-created_at").to_list()
    return await _invitation_out(invs)


async def revoke_invitation(user: User, patient_id: PydanticObjectId, invitation_id: PydanticObjectId) -> InvitationOut:
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    inv = await Invitation.get(invitation_id)
    if inv is None or inv.patient_id != patient_id:
        raise _err(status.HTTP_404_NOT_FOUND, "invitation_not_found", "Invitation not found.")
    if effective_status(inv) != InvitationStatus.PENDING:
        raise _err(
            status.HTTP_409_CONFLICT, "invitation_not_pending",
            f"Only pending invitations can be revoked (this one is {effective_status(inv).value}).",
        )
    inv.status = InvitationStatus.REVOKED
    inv.responded_at = utcnow()
    await inv.save()
    await audit.record(
        actor_id=user.id, action="invitation.revoked", target_type="invitation",  # type: ignore[arg-type]
        target_id=inv.id, patient_id=patient_id,  # type: ignore[arg-type]
    )
    return (await _invitation_out([inv]))[0]


async def list_my_invitations(user: User) -> list[InvitationOut]:
    invs = await Invitation.find(
        Invitation.invitee_user_id == user.id,
        Invitation.status == InvitationStatus.PENDING,
        Invitation.expires_at > utcnow(),
    ).sort("-created_at").to_list()
    return await _invitation_out(invs)


async def _get_own_invitation(user: User, invitation_id: PydanticObjectId) -> Invitation:
    inv = await Invitation.get(invitation_id)
    # Someone else's invitation looks exactly like a missing one.
    if inv is None or inv.invitee_user_id != user.id:
        raise _err(status.HTTP_404_NOT_FOUND, "invitation_not_found", "Invitation not found.")
    return inv


def _ensure_pending(inv: Invitation) -> None:
    st = effective_status(inv)
    if st == InvitationStatus.EXPIRED:
        raise _err(status.HTTP_410_GONE, "invitation_expired",
                   "This invitation has expired. Ask the caretaker to send a new one.")
    if st != InvitationStatus.PENDING:
        raise _err(status.HTTP_409_CONFLICT, "invitation_not_pending",
                   f"This invitation can no longer be used (it was {st.value}).")


async def accept_by_token(user: User, token: str) -> AcceptResult:
    inv = await Invitation.find_one(Invitation.token_hash == hash_token(token))
    if inv is None:
        raise _err(status.HTTP_404_NOT_FOUND, "invalid_invitation", "This invitation link is not valid.")
    if inv.invitee_user_id != user.id:
        logger.warning("Invitation %s presented by a different account user=%s", inv.id, user.id)
        raise _err(status.HTTP_403_FORBIDDEN, "invitation_not_yours",
                   "This invitation was sent to a different account. Sign in with the invited account.")
    return await _accept(user, inv)


async def accept_by_id(user: User, invitation_id: PydanticObjectId) -> AcceptResult:
    return await _accept(user, await _get_own_invitation(user, invitation_id))


async def _accept(user: User, inv: Invitation) -> AcceptResult:
    _ensure_pending(inv)
    if user.account_type != _ACCOUNT_TYPE_FOR_ROLE[inv.role]:
        raise _err(status.HTTP_403_FORBIDDEN, "wrong_account_type",
                   "Your account type cannot accept this invitation.")
    patient = await Patient.get(inv.patient_id)
    if patient is None:
        raise _err(status.HTTP_404_NOT_FOUND, "invalid_invitation", "This invitation is no longer valid.")

    existing = await PatientMembership.find_one(
        PatientMembership.patient_id == inv.patient_id, PatientMembership.user_id == user.id
    )
    if existing is not None and existing.status == MembershipStatus.ACTIVE:
        raise _err(status.HTTP_409_CONFLICT, "already_member", "You are already on this patient's care team.")

    now = utcnow()
    linked_self = False
    if inv.role == InvitationRole.SELF:
        try:
            res = await Patient.get_pymongo_collection().update_one(
                {"_id": patient.id, "user_id": None},
                {"$set": {"user_id": user.id, "updated_at": now}},
            )
        except DuplicateKeyError as exc:
            raise _err(status.HTTP_409_CONFLICT, "account_already_linked",
                       "Your account is already linked to another patient profile.") from exc
        if res.modified_count != 1:
            raise _err(status.HTTP_409_CONFLICT, "patient_already_linked",
                       "This patient profile is already linked to an account.")
        linked_self = True

    # Single-use claim: only one caller can move this invitation out of "pending".
    claim = await Invitation.get_pymongo_collection().update_one(
        {"_id": inv.id, "status": InvitationStatus.PENDING.value, "expires_at": {"$gt": now}},
        {"$set": {"status": InvitationStatus.ACCEPTED.value, "accepted_at": now, "responded_at": now}},
    )
    if claim.modified_count != 1:
        if linked_self:
            await Patient.get_pymongo_collection().update_one(
                {"_id": patient.id, "user_id": user.id}, {"$set": {"user_id": None}}
            )
        raise _err(status.HTTP_409_CONFLICT, "invitation_not_pending", "This invitation has already been used.")

    role = _MEMBERSHIP_ROLE_FOR_INVITE[inv.role]
    if existing is not None:  # previously revoked: reactivate with the new grant
        before = {"status": existing.status.value, "role": existing.role.value}
        existing.role = role
        existing.permissions = inv.permissions
        existing.relationship = inv.relationship
        existing.status = MembershipStatus.ACTIVE
        existing.invitation_id = inv.id
        existing.updated_at = now
        await existing.save()
        membership, action = existing, "membership.reactivated"
    else:
        before = None
        membership = PatientMembership(
            patient_id=inv.patient_id, user_id=user.id,  # type: ignore[arg-type]
            role=role, relationship=inv.relationship, permissions=inv.permissions,
            status=MembershipStatus.ACTIVE, invitation_id=inv.id,
        )
        await membership.insert()
        action = "membership.created"

    await audit.record(actor_id=user.id, action="invitation.accepted", target_type="invitation",  # type: ignore[arg-type]
                       target_id=inv.id, patient_id=inv.patient_id)  # type: ignore[arg-type]
    await audit.record(
        actor_id=user.id, action=action, target_type="membership",  # type: ignore[arg-type]
        target_id=membership.id, patient_id=inv.patient_id, before=before,  # type: ignore[arg-type]
        after={"role": role.value, "permissions": inv.permissions.model_dump(), "status": "active"},
    )
    if linked_self:
        await audit.record(actor_id=user.id, action="patient.account_linked", target_type="patient",  # type: ignore[arg-type]
                           target_id=patient.id, patient_id=patient.id,  # type: ignore[arg-type]
                           after={"user_id": str(user.id)})
    return AcceptResult(patient_id=str(patient.id), patient_name=patient.full_name, role=role.value)


async def decline_invitation(user: User, invitation_id: PydanticObjectId) -> None:
    inv = await _get_own_invitation(user, invitation_id)
    _ensure_pending(inv)
    res = await Invitation.get_pymongo_collection().update_one(
        {"_id": inv.id, "status": InvitationStatus.PENDING.value},
        {"$set": {"status": InvitationStatus.DECLINED.value, "responded_at": utcnow()}},
    )
    if res.modified_count != 1:
        raise _err(status.HTTP_409_CONFLICT, "invitation_not_pending", "This invitation can no longer be used.")
    await audit.record(actor_id=user.id, action="invitation.declined", target_type="invitation",  # type: ignore[arg-type]
                       target_id=inv.id, patient_id=inv.patient_id)  # type: ignore[arg-type]


# ---------------------------------------------------------------- members


def _member_out(m: PatientMembership, u: User | None) -> MemberOut:
    return MemberOut(
        user_id=str(m.user_id),
        name=u.name if u else "Unknown",
        email=u.email if u else "unknown@invalid.local",
        role=m.role.value,
        relationship=m.relationship,
        permissions=m.permissions,
        status=m.status.value,
        joined_at=m.created_at,
    )


async def list_members(user: User, patient_id: PydanticObjectId) -> list[MemberOut]:
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    members = await PatientMembership.find(
        PatientMembership.patient_id == patient_id,
        PatientMembership.status == MembershipStatus.ACTIVE,
    ).sort("+created_at").to_list()
    users = await _names({m.user_id for m in members})
    return [_member_out(m, users.get(m.user_id)) for m in members]


async def _get_active_member(patient_id: PydanticObjectId, member_user_id: PydanticObjectId) -> PatientMembership:
    m = await PatientMembership.find_one(
        PatientMembership.patient_id == patient_id, PatientMembership.user_id == member_user_id
    )
    if m is None or m.status != MembershipStatus.ACTIVE:
        raise _err(status.HTTP_404_NOT_FOUND, "member_not_found", "This person is not on the care team.")
    return m


async def update_member(
    user: User, patient_id: PydanticObjectId, member_user_id: PydanticObjectId, data: MemberUpdate
) -> MemberOut:
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    m = await _get_active_member(patient_id, member_user_id)
    if m.role != MembershipRole.GUARDIAN:
        raise _err(status.HTTP_403_FORBIDDEN, "forbidden", "Only guardian access can be changed here.")
    before = {"permissions": m.permissions.model_dump(), "relationship": m.relationship}
    fields = data.model_dump(exclude_unset=True)
    if "permissions" in fields and data.permissions is not None:
        m.permissions = data.permissions.to_permissions()
    if "relationship" in fields:
        m.relationship = data.relationship
    m.updated_at = utcnow()
    await m.save()
    after = {"permissions": m.permissions.model_dump(), "relationship": m.relationship}
    await audit.record(actor_id=user.id, action="membership.updated", target_type="membership",  # type: ignore[arg-type]
                       target_id=m.id, patient_id=patient_id, before=before, after=after)  # type: ignore[arg-type]
    return _member_out(m, await User.get(m.user_id))


async def remove_member(user: User, patient_id: PydanticObjectId, member_user_id: PydanticObjectId) -> None:
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    m = await _get_active_member(patient_id, member_user_id)
    if m.role == MembershipRole.CARETAKER:
        raise _err(status.HTTP_403_FORBIDDEN, "forbidden", "Caretaker access cannot be removed here.")
    m.status = MembershipStatus.REVOKED
    m.updated_at = utcnow()
    await m.save()
    if m.role == MembershipRole.SELF:
        await Patient.get_pymongo_collection().update_one(
            {"_id": patient_id, "user_id": member_user_id}, {"$set": {"user_id": None, "updated_at": utcnow()}}
        )
    await audit.record(actor_id=user.id, action="membership.revoked", target_type="membership",  # type: ignore[arg-type]
                       target_id=m.id, patient_id=patient_id,  # type: ignore[arg-type]
                       before={"status": "active", "role": m.role.value}, after={"status": "revoked"})
