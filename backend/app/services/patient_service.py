"""Patient profile business logic. Authorisation is checked here, server-side."""

import logging

from beanie import PydanticObjectId
from beanie.operators import In
from fastapi import status

from app.core.errors import AppError
from app.core.permissions import can_manage, require_patient_member, require_patient_permission
from app.core.time import utcnow
from app.models.invitation import Invitation, InvitationStatus
from app.models.patient import EmergencyContact, Patient
from app.models.patient_membership import (
    MembershipRole,
    MembershipStatus,
    PatientMembership,
    Permission,
    Permissions,
)
from app.models.user import User
from app.schemas.patients import (
    NON_NULLABLE_UPDATE_FIELDS,
    CareTeamCounts,
    PatientCreate,
    PatientListItem,
    PatientOut,
    PatientUpdate,
)
from app.services import audit

logger = logging.getLogger(__name__)

# Changing these affects what the bedside device needs (from Phase 4).
DEVICE_CONFIG_FIELDS = frozenset({"full_name", "preferred_name", "timezone", "language"})


def _snapshot(patient: Patient) -> dict:
    return patient.model_dump(
        mode="json",
        include={
            "full_name", "preferred_name", "date_of_birth", "phone", "address",
            "timezone", "language", "emergency_contact",
        },
    )


async def list_patients(user: User) -> list[PatientListItem]:
    memberships = await PatientMembership.find(
        PatientMembership.user_id == user.id,
        PatientMembership.status == MembershipStatus.ACTIVE,
    ).to_list()
    by_patient = {m.patient_id: m for m in memberships}
    if not by_patient:
        return []
    patients = await Patient.find(In(Patient.id, list(by_patient))).sort("+full_name").to_list()

    items: list[PatientListItem] = []
    for p in patients:
        m = by_patient[p.id]  # type: ignore[index]
        manage = can_manage(user, m)
        item = PatientListItem(**PatientOut.build(p, m, manage).model_dump())
        if manage:
            item.care_team = CareTeamCounts(
                guardians=await PatientMembership.find(
                    PatientMembership.patient_id == p.id,
                    PatientMembership.role == MembershipRole.GUARDIAN,
                    PatientMembership.status == MembershipStatus.ACTIVE,
                ).count(),
                pending_invitations=await Invitation.find(
                    Invitation.patient_id == p.id,
                    Invitation.status == InvitationStatus.PENDING,
                    Invitation.expires_at > utcnow(),
                ).count(),
            )
        items.append(item)
    return items


async def _find_duplicate(user: User, full_name: str, dob) -> Patient | None:  # noqa: ANN001
    managed = await PatientMembership.find(
        PatientMembership.user_id == user.id,
        PatientMembership.role == MembershipRole.CARETAKER,
        PatientMembership.status == MembershipStatus.ACTIVE,
    ).to_list()
    if not managed:
        return None
    candidates = await Patient.find(
        In(Patient.id, [m.patient_id for m in managed]), Patient.date_of_birth == dob
    ).to_list()
    wanted = full_name.casefold()
    return next((p for p in candidates if p.full_name.casefold() == wanted), None)


async def create_patient(user: User, data: PatientCreate) -> PatientOut:
    if await _find_duplicate(user, data.full_name, data.date_of_birth):
        raise AppError(
            status.HTTP_409_CONFLICT,
            "duplicate_patient",
            "You already manage a patient with this name and date of birth.",
        )
    patient = Patient(
        full_name=data.full_name,
        preferred_name=data.preferred_name,
        date_of_birth=data.date_of_birth,
        phone=data.phone,
        address=data.address,
        timezone=data.timezone,
        language=data.language,
        emergency_contact=EmergencyContact(**data.emergency_contact.model_dump()) if data.emergency_contact else None,
        created_by=user.id,  # type: ignore[arg-type]
    )
    await patient.insert()
    membership = PatientMembership(
        patient_id=patient.id,  # type: ignore[arg-type]
        user_id=user.id,  # type: ignore[arg-type]
        role=MembershipRole.CARETAKER,
        permissions=Permissions(**{p.value: True for p in Permission}),
        status=MembershipStatus.ACTIVE,
    )
    try:
        await membership.insert()
    except Exception:
        # Standalone MongoDB has no multi-document transactions: undo manually.
        await patient.delete()
        raise
    await audit.record(
        actor_id=user.id, action="patient.created", target_type="patient",  # type: ignore[arg-type]
        target_id=patient.id, patient_id=patient.id, after=_snapshot(patient),  # type: ignore[arg-type]
    )
    return PatientOut.build(patient, membership, can_manage=True)


async def _load(patient_id: PydanticObjectId) -> Patient:
    patient = await Patient.get(patient_id)
    if patient is None:  # membership exists but patient gone: same answer as no access
        raise AppError(status.HTTP_403_FORBIDDEN, "forbidden", "You do not have access to this patient")
    return patient


async def get_patient(user: User, patient_id: PydanticObjectId) -> PatientOut:
    membership = await require_patient_member(user, patient_id)
    patient = await _load(patient_id)
    return PatientOut.build(patient, membership, can_manage(user, membership))


async def update_patient(user: User, patient_id: PydanticObjectId, data: PatientUpdate) -> PatientOut:
    membership = await require_patient_permission(user, patient_id, Permission.MANAGE)
    patient = await _load(patient_id)

    changes = data.model_dump(exclude_unset=True)
    nulled = [f for f in NON_NULLABLE_UPDATE_FIELDS if f in changes and changes[f] is None]
    if nulled:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "validation_error", f"{nulled[0].replace('_', ' ').capitalize()} cannot be empty"
        )
    if not changes:
        return PatientOut.build(patient, membership, can_manage=True)

    new_name = changes.get("full_name", patient.full_name)
    new_dob = changes.get("date_of_birth", patient.date_of_birth)
    if ("full_name" in changes or "date_of_birth" in changes):
        dup = await _find_duplicate(user, new_name, new_dob)
        if dup is not None and dup.id != patient.id:
            raise AppError(
                status.HTTP_409_CONFLICT,
                "duplicate_patient",
                "You already manage another patient with this name and date of birth.",
            )

    before = _snapshot(patient)
    for field, value in changes.items():
        if field == "emergency_contact":
            value = EmergencyContact(**value) if value else None
        setattr(patient, field, value)
    after = _snapshot(patient)
    changed = {k for k in after if after[k] != before[k]}
    if not changed:
        return PatientOut.build(patient, membership, can_manage=True)

    if changed & DEVICE_CONFIG_FIELDS:
        patient.config_version += 1
    patient.updated_at = utcnow()
    await patient.save()
    await audit.record(
        actor_id=user.id, action="patient.updated", target_type="patient",  # type: ignore[arg-type]
        target_id=patient.id, patient_id=patient.id,  # type: ignore[arg-type]
        before={k: before[k] for k in changed}, after={k: after[k] for k in changed},
    )
    if "timezone" in changed:
        # Phase 3: future planned doses follow the new time zone; history is kept.
        from app.services import dose_service

        await dose_service.regenerate_patient(patient.id)  # type: ignore[arg-type]
    return PatientOut.build(patient, membership, can_manage=True)
