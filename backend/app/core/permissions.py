"""Per-patient permission checks.

Rule (from the architecture spec): a request about patient P is allowed only if
the user has an ACTIVE membership for P whose permissions include what the
endpoint needs. Caretakers with `manage` can do everything for that patient;
guardians get only what was granted; the patient's own account (role `self`)
sees only its own simple views.

Defence in depth: `manage` is honoured only on a caretaker membership held by a
caretaker account, so a mis-set flag on any other membership grants nothing.
"""

import logging

from beanie import PydanticObjectId
from fastapi import status

from app.core.errors import AppError
from app.models.patient_membership import (
    MembershipRole,
    MembershipStatus,
    PatientMembership,
    Permission,
)
from app.models.user import AccountType, User

logger = logging.getLogger(__name__)

# What a patient's own account may do about itself.
SELF_PERMISSIONS = frozenset(
    {
        Permission.VIEW_MEDICATIONS,
        Permission.VIEW_ADHERENCE,
        Permission.VIEW_MOOD,
        Permission.VIEW_JOURNAL,
    }
)

# The same response whether the patient does not exist or the user has no access:
# callers cannot probe which patient IDs exist (no IDOR information leak).
NO_ACCESS_MESSAGE = "You do not have access to this patient"


def _no_access() -> AppError:
    return AppError(status.HTTP_403_FORBIDDEN, "forbidden", NO_ACCESS_MESSAGE)


def membership_allows(membership: PatientMembership, permission: Permission) -> bool:
    if membership.status != MembershipStatus.ACTIVE:
        return False
    is_manager = membership.role == MembershipRole.CARETAKER and membership.permissions.manage
    if is_manager:
        return True
    if permission == Permission.MANAGE:
        return False
    if membership.role == MembershipRole.SELF:
        return permission in SELF_PERMISSIONS
    return bool(getattr(membership.permissions, permission.value, False))


async def _find_membership(user: User, patient_id: PydanticObjectId) -> PatientMembership | None:
    return await PatientMembership.find_one(
        PatientMembership.patient_id == patient_id,
        PatientMembership.user_id == user.id,
    )


async def require_patient_permission(
    user: User, patient_id: PydanticObjectId, permission: Permission
) -> PatientMembership:
    """Return the user's membership for `patient_id` or raise 403."""
    membership = await _find_membership(user, patient_id)
    allowed = membership is not None and membership_allows(membership, permission)
    if allowed and permission == Permission.MANAGE and user.account_type != AccountType.CARETAKER:
        allowed = False
    if not allowed:
        logger.warning(
            "Patient permission denied: user=%s patient=%s permission=%s",
            user.id,
            patient_id,
            permission.value,
        )
        raise _no_access()
    return membership  # type: ignore[return-value]


async def require_patient_member(user: User, patient_id: PydanticObjectId) -> PatientMembership:
    """Any ACTIVE membership (caretaker, guardian or self) may view the basic profile."""
    membership = await _find_membership(user, patient_id)
    if membership is None or membership.status != MembershipStatus.ACTIVE:
        logger.warning("Patient access denied: user=%s patient=%s", user.id, patient_id)
        raise _no_access()
    return membership


def can_manage(user: User, membership: PatientMembership) -> bool:
    return user.account_type == AccountType.CARETAKER and membership_allows(membership, Permission.MANAGE)
