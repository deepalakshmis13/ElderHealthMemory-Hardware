"""Medication and schedule management. All checks are server-side.

- View: `view_medications` (managing caretaker, granted guardians, the patient's own account).
- Change: `manage` only (caretakers).
- Medications are never deleted; discontinuing keeps the record and its dose history.
- The app never fills in or suggests medication details: everything is entered by a caretaker.
"""

import logging
from datetime import date

from beanie import PydanticObjectId
from fastapi import status

from app.core.errors import AppError
from app.core.permissions import require_patient_permission
from app.core.time import utcnow
from app.models.medication import DoseUnit, Medication, MedicationForm, MedicationSource, MedicationStatus, Route
from app.models.patient import Patient
from app.models.patient_membership import Permission
from app.models.schedule import Schedule, ScheduleStatus
from app.models.user import User
from app.schemas.medications import (
    MEDICATION_REQUIRED_FIELDS,
    SCHEDULE_REQUIRED_FIELDS,
    DiscontinueRequest,
    MedicationCreate,
    MedicationOut,
    MedicationUpdate,
    ScheduleCreate,
    ScheduleOut,
    ScheduleUpdate,
)
from app.services import audit, dose_service

logger = logging.getLogger(__name__)

# Medication fields that appear on planned doses: changing them rebuilds future doses.
DOSE_RELEVANT_FIELDS = frozenset(
    {"name", "strength", "dose_amount", "dose_unit", "instructions", "start_date", "end_date"}
)
SCHEDULE_TIMING_FIELDS = frozenset({"times", "days_of_week", "start_date", "end_date", "grace_minutes", "status"})


def _err(code: int, error: str, message: str) -> AppError:
    return AppError(code, error, message)


def _validation(message: str) -> AppError:
    return _err(status.HTTP_422_UNPROCESSABLE_CONTENT, "validation_error", message)


def _med_snapshot(m: Medication) -> dict:
    return m.model_dump(
        mode="json",
        include={"name", "strength", "form", "dose_amount", "dose_unit", "route", "instructions",
                 "notes", "start_date", "end_date", "status", "discontinued_reason"},
    )


def _schedule_snapshot(s: Schedule) -> dict:
    return s.model_dump(
        mode="json", include={"times", "days_of_week", "start_date", "end_date", "grace_minutes", "status"}
    )


async def _bump_config_version(patient_id: PydanticObjectId) -> None:
    """Medication/schedule changes change what a reminder device must know (Phase 4 sync)."""
    await Patient.get_pymongo_collection().update_one(
        {"_id": patient_id}, {"$inc": {"config_version": 1}, "$set": {"updated_at": utcnow()}}
    )


async def _patient(patient_id: PydanticObjectId) -> Patient:
    p = await Patient.get(patient_id)
    if p is None:
        raise _err(status.HTTP_403_FORBIDDEN, "forbidden", "You do not have access to this patient")
    return p


async def _get_med(patient_id: PydanticObjectId, medication_id: PydanticObjectId) -> Medication:
    med = await Medication.get(medication_id)
    if med is None or med.patient_id != patient_id:  # never reveal other patients' records
        raise _err(status.HTTP_404_NOT_FOUND, "medication_not_found", "Medication not found.")
    return med


async def _get_schedule(patient_id: PydanticObjectId, schedule_id: PydanticObjectId) -> Schedule:
    s = await Schedule.get(schedule_id)
    if s is None or s.patient_id != patient_id:
        raise _err(status.HTTP_404_NOT_FOUND, "schedule_not_found", "Schedule not found.")
    return s


# ---------------------------------------------------------------- medications


async def list_medications(
    user: User, patient_id: PydanticObjectId, status_filter: MedicationStatus | None = None
) -> list[MedicationOut]:
    await require_patient_permission(user, patient_id, Permission.VIEW_MEDICATIONS)
    query = [Medication.patient_id == patient_id]
    if status_filter is not None:
        query.append(Medication.status == status_filter)
    meds = await Medication.find(*query).sort("+name").to_list()
    schedules = await Schedule.find(Schedule.patient_id == patient_id).sort("+created_at").to_list()
    by_med: dict = {}
    for s in schedules:
        by_med.setdefault(s.medication_id, []).append(s)
    return [MedicationOut.build(m, by_med.get(m.id, [])) for m in meds]


async def get_medication(user: User, patient_id: PydanticObjectId, medication_id: PydanticObjectId) -> MedicationOut:
    await require_patient_permission(user, patient_id, Permission.VIEW_MEDICATIONS)
    med = await _get_med(patient_id, medication_id)
    schedules = await Schedule.find(Schedule.medication_id == med.id).sort("+created_at").to_list()
    return MedicationOut.build(med, schedules)


async def _check_duplicate(patient_id: PydanticObjectId, name: str, strength: str | None, exclude=None) -> None:  # noqa: ANN001
    actives = await Medication.find(
        Medication.patient_id == patient_id, Medication.status == MedicationStatus.ACTIVE
    ).to_list()
    key = (name.casefold(), (strength or "").casefold())
    for m in actives:
        if m.id != exclude and (m.name.casefold(), (m.strength or "").casefold()) == key:
            raise _err(status.HTTP_409_CONFLICT, "duplicate_medication",
                       "This patient already has an active medication with this name and strength.")


async def create_medication(
    user: User, patient_id: PydanticObjectId, data: MedicationCreate,
    source: MedicationSource = MedicationSource.MANUAL,
) -> MedicationOut:
    """`source=prescription` is used only by the Phase 7 confirm step, after the caretaker
    has confirmed every field; the fields themselves are always caretaker-entered."""
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    await _patient(patient_id)
    await _check_duplicate(patient_id, data.name, data.strength)
    med = Medication(
        patient_id=patient_id, **data.model_dump(), source=source,
        created_by=user.id, updated_by=user.id,  # type: ignore[arg-type]
    )
    await med.insert()
    await audit.record(actor_id=user.id, action="medication.created", target_type="medication",  # type: ignore[arg-type]
                       target_id=med.id, patient_id=patient_id,  # type: ignore[arg-type]
                       after={**_med_snapshot(med), "source": source.value})
    await _bump_config_version(patient_id)
    return MedicationOut.build(med, [])


async def update_medication(
    user: User, patient_id: PydanticObjectId, medication_id: PydanticObjectId, data: MedicationUpdate
) -> MedicationOut:
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    med = await _get_med(patient_id, medication_id)
    if med.status == MedicationStatus.DISCONTINUED:
        raise _err(status.HTTP_409_CONFLICT, "medication_discontinued",
                   "A discontinued medication cannot be edited. Add it again as a new medication if needed.")
    changes = data.model_dump(exclude_unset=True)
    nulled = [f for f in MEDICATION_REQUIRED_FIELDS if f in changes and changes[f] is None]
    if nulled:
        raise _validation(f"{nulled[0].replace('_', ' ').capitalize()} cannot be empty")

    start = changes.get("start_date", med.start_date)
    end = changes["end_date"] if "end_date" in changes else med.end_date
    if end is not None and end < start:
        raise _validation("End date cannot be before the start date")
    if "name" in changes or "strength" in changes:
        await _check_duplicate(patient_id, changes.get("name", med.name),
                               changes["strength"] if "strength" in changes else med.strength, exclude=med.id)

    before = _med_snapshot(med)
    for field, value in changes.items():
        if field == "form" and value is not None:
            value = MedicationForm(value)
        elif field == "dose_unit" and value is not None:
            value = DoseUnit(value)
        elif field == "route" and value is not None:
            value = Route(value)
        setattr(med, field, value)
    after = _med_snapshot(med)
    changed = {k for k in after if after[k] != before[k]}
    if changed:
        med.updated_at = utcnow()
        med.updated_by = user.id  # type: ignore[assignment]
        await med.save()
        await audit.record(actor_id=user.id, action="medication.updated", target_type="medication",  # type: ignore[arg-type]
                           target_id=med.id, patient_id=patient_id,  # type: ignore[arg-type]
                           before={k: before[k] for k in changed}, after={k: after[k] for k in changed})
        if changed & DOSE_RELEVANT_FIELDS:
            ids = [s.id for s in await Schedule.find(Schedule.medication_id == med.id).to_list()]
            await dose_service.regenerate(ids)  # type: ignore[arg-type]
        await _bump_config_version(patient_id)
    return await get_medication(user, patient_id, medication_id)


async def discontinue_medication(
    user: User, patient_id: PydanticObjectId, medication_id: PydanticObjectId, data: DiscontinueRequest
) -> MedicationOut:
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    med = await _get_med(patient_id, medication_id)
    if med.status == MedicationStatus.DISCONTINUED:
        raise _err(status.HTTP_409_CONFLICT, "medication_discontinued", "This medication is already discontinued.")
    now = utcnow()
    med.status = MedicationStatus.DISCONTINUED
    med.discontinued_at = now
    med.discontinued_by = user.id  # type: ignore[assignment]
    med.discontinued_reason = data.reason
    med.updated_at = now
    med.updated_by = user.id  # type: ignore[assignment]
    await med.save()
    # Future planned doses that nobody touched are removed; all history stays.
    ids = [s.id for s in await Schedule.find(Schedule.medication_id == med.id).to_list()]
    removed = await dose_service.reset_future_doses(ids, now)  # type: ignore[arg-type]
    await audit.record(actor_id=user.id, action="medication.discontinued", target_type="medication",  # type: ignore[arg-type]
                       target_id=med.id, patient_id=patient_id,  # type: ignore[arg-type]
                       before={"status": "active"},
                       after={"status": "discontinued", "reason": data.reason, "future_doses_removed": removed})
    await _bump_config_version(patient_id)
    return await get_medication(user, patient_id, medication_id)


# ---------------------------------------------------------------- schedules


def _ranges_overlap(a_start: date, a_end: date | None, b_start: date, b_end: date | None) -> bool:
    return (a_end is None or b_start <= a_end) and (b_end is None or a_start <= b_end)


async def _check_schedule(
    med: Medication, times: list[str], days: list[int], start: date, end: date | None,
    active: bool, exclude: PydanticObjectId | None = None,
) -> None:
    if end is not None and end < start:
        raise _validation("End date cannot be before the start date")
    if start < med.start_date:
        raise _validation(f"The schedule cannot start before the medication's start date ({med.start_date:%d %b %Y}).")
    if med.end_date is not None:
        if start > med.end_date or (end or date.max) > med.end_date:
            raise _validation(
                f"The schedule must end on or before the medication's end date ({med.end_date:%d %b %Y}). "
                "Set a schedule end date."
            )
    if not active:
        return
    others = await Schedule.find(
        Schedule.medication_id == med.id, Schedule.status == ScheduleStatus.ACTIVE
    ).to_list()
    for o in others:
        if o.id == exclude or not _ranges_overlap(start, end, o.start_date, o.end_date):
            continue
        same_days, same_times = set(days) & set(o.days_of_week), set(times) & set(o.times)
        if same_days and same_times:
            raise _err(status.HTTP_409_CONFLICT, "duplicate_dose_time",
                       f"Another active schedule for {med.name} already has a dose at "
                       f"{', '.join(sorted(same_times))} on some of these days.")


async def list_schedules(
    user: User, patient_id: PydanticObjectId, medication_id: PydanticObjectId | None = None
) -> list[ScheduleOut]:
    await require_patient_permission(user, patient_id, Permission.VIEW_MEDICATIONS)
    patient = await _patient(patient_id)
    query = [Schedule.patient_id == patient_id]
    if medication_id is not None:
        query.append(Schedule.medication_id == medication_id)
    schedules = await Schedule.find(*query).sort("+created_at").to_list()
    meds = {m.id: m for m in await Medication.find(Medication.patient_id == patient_id).to_list()}
    return [ScheduleOut.build(s, meds[s.medication_id], patient.timezone) for s in schedules if s.medication_id in meds]


async def create_schedule(user: User, patient_id: PydanticObjectId, data: ScheduleCreate) -> ScheduleOut:
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    patient = await _patient(patient_id)
    try:
        med_id = PydanticObjectId(data.medication_id)
    except Exception as exc:
        raise _validation("Invalid medication id") from exc
    med = await _get_med(patient_id, med_id)
    if med.status != MedicationStatus.ACTIVE:
        raise _err(status.HTTP_409_CONFLICT, "medication_discontinued", "Cannot schedule a discontinued medication.")
    await _check_schedule(med, data.times, data.days_of_week, data.start_date, data.end_date, active=True)
    s = Schedule(
        patient_id=patient_id, medication_id=med.id,  # type: ignore[arg-type]
        times=data.times, days_of_week=data.days_of_week, start_date=data.start_date, end_date=data.end_date,
        grace_minutes=data.grace_minutes, created_by=user.id, updated_by=user.id,  # type: ignore[arg-type]
    )
    await s.insert()
    await audit.record(actor_id=user.id, action="schedule.created", target_type="schedule",  # type: ignore[arg-type]
                       target_id=s.id, patient_id=patient_id,  # type: ignore[arg-type]
                       after={**_schedule_snapshot(s), "medication_id": str(med.id)})
    await dose_service.generate_for_schedule(s, patient=patient, med=med)
    await _bump_config_version(patient_id)
    return ScheduleOut.build(s, med, patient.timezone)


async def update_schedule(
    user: User, patient_id: PydanticObjectId, schedule_id: PydanticObjectId, data: ScheduleUpdate
) -> ScheduleOut:
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    patient = await _patient(patient_id)
    s = await _get_schedule(patient_id, schedule_id)
    med = await _get_med(patient_id, s.medication_id)
    changes = data.model_dump(exclude_unset=True)
    nulled = [f for f in SCHEDULE_REQUIRED_FIELDS if f in changes and changes[f] is None]
    if nulled:
        raise _validation(f"{nulled[0].replace('_', ' ').capitalize()} cannot be empty")
    new_status = ScheduleStatus(changes.get("status", s.status))
    if med.status != MedicationStatus.ACTIVE and (set(changes) - {"status"} or new_status == ScheduleStatus.ACTIVE):
        raise _err(status.HTTP_409_CONFLICT, "medication_discontinued",
                   "This medication is discontinued; its schedules cannot be changed or resumed.")

    times = changes.get("times", s.times)
    days = changes.get("days_of_week", s.days_of_week)
    start = changes.get("start_date", s.start_date)
    end = changes["end_date"] if "end_date" in changes else s.end_date
    await _check_schedule(med, times, days, start, end, active=new_status == ScheduleStatus.ACTIVE, exclude=s.id)

    before = _schedule_snapshot(s)
    s.times, s.days_of_week, s.start_date, s.end_date = times, days, start, end
    s.grace_minutes = changes.get("grace_minutes", s.grace_minutes)
    s.status = new_status
    after = _schedule_snapshot(s)
    changed = {k for k in after if after[k] != before[k]}
    if changed:
        now = utcnow()
        s.updated_at = now
        s.updated_by = user.id  # type: ignore[assignment]
        await s.save()
        action = "schedule.updated"
        if changed == {"status"}:
            action = "schedule.paused" if new_status == ScheduleStatus.PAUSED else "schedule.resumed"
        await audit.record(actor_id=user.id, action=action, target_type="schedule",  # type: ignore[arg-type]
                           target_id=s.id, patient_id=patient_id,  # type: ignore[arg-type]
                           before={k: before[k] for k in changed}, after={k: after[k] for k in changed})
        if changed & SCHEDULE_TIMING_FIELDS:
            await dose_service.regenerate([s.id], now)  # type: ignore[list-item]
        await _bump_config_version(patient_id)
    return ScheduleOut.build(s, med, patient.timezone)
