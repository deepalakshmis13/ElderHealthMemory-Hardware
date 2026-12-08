"""Dose generation, the missed-dose rule, and recording dose events.

Generation
- Each active schedule produces planned doses up to GENERATION_HORIZON ahead.
  Times are interpreted in the patient's time zone and stored in UTC.
- `dose_key` = "<schedule_id>|<local date>|<local time>" is unique in MongoDB, so a
  dose can never be generated twice (re-runs, overlapping jobs and races are safe).
- `Schedule.generated_until` is a watermark: after downtime the next run catches up
  (missed doses during an outage still get recorded as missed).
- Doses are generated only from the moment a schedule exists; no back-filling.
- Editing a schedule, medication or the patient's time zone deletes only FUTURE
  doses nobody has touched (status "scheduled") and regenerates them. Past doses
  and anything with an event are history and are never changed.

Missed rule (spec): a dose with no human response (scheduled / triggered /
snoozed) past scheduled_at + grace becomes "missed" with a system event and an
in-app alert. "Acknowledged" doses are not marked missed: someone responded, but
they are also never treated as taken.
"""

import logging
import uuid
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from beanie import PydanticObjectId
from beanie.operators import In
from fastapi import status
from pymongo.errors import DuplicateKeyError

from app.core.errors import AppError
from app.core.permissions import (
    can_manage,
    membership_allows,
    require_patient_member,
    require_patient_permission,
)
from app.core.time import utcnow
from app.models.dose import (
    ALLOWED_TRANSITIONS,
    UNANSWERED,
    AdherenceEvent,
    DoseRecord,
    DoseStatus,
    EventSource,
    EventType,
    ReportKind,
)
from app.models.medication import Medication, MedicationStatus
from app.models.patient import Patient
from app.models.patient_membership import MembershipRole, PatientMembership, Permission
from app.models.schedule import Schedule, ScheduleStatus
from app.models.user import User
from app.schemas.doses import (
    AppEventType,
    DoseListOut,
    DoseOut,
    EventCreate,
    EventOut,
    EventResult,
    LastReport,
)

logger = logging.getLogger(__name__)

GENERATION_HORIZON = timedelta(hours=48)
EARLY_WINDOW = timedelta(minutes=60)  # taken / skipped may be recorded up to 60 min early
MAX_SNOOZES = 2
SNOOZE_MINUTES = 10
MAX_RANGE_DAYS = 92

_TARGET = {
    AppEventType.TAKEN: DoseStatus.TAKEN,
    AppEventType.SKIPPED: DoseStatus.SKIPPED,
    AppEventType.ACKNOWLEDGED: DoseStatus.ACKNOWLEDGED,
    AppEventType.SNOOZED: DoseStatus.SNOOZED,
}


def _err(code: int, error: str, message: str) -> AppError:
    return AppError(code, error, message)


def dose_key(schedule_id: PydanticObjectId, d: date, t: str) -> str:
    return f"{schedule_id}|{d.isoformat()}|{t}"


def local_today(tz: str, now: datetime | None = None) -> date:
    return (now or utcnow()).astimezone(ZoneInfo(tz)).date()


def to_utc(d: date, t: str, tz: str) -> datetime:
    """Local wall-clock time -> UTC. Ambiguous times (DST fall-back) use the first
    occurrence; non-existent times (spring-forward gap) land just after the gap."""
    hh, mm = (int(x) for x in t.split(":"))
    local = datetime.combine(d, time(hh, mm), tzinfo=ZoneInfo(tz))
    return local.astimezone(ZoneInfo("UTC"))


def occurrences(
    schedule: Schedule, med: Medication, tz: str, start: datetime, end: datetime
) -> Iterable[tuple[date, str, datetime]]:
    """Planned doses with start <= scheduled_at < end (UTC), within both the
    schedule's and the medication's date ranges."""
    zone = ZoneInfo(tz)
    first = max(start.astimezone(zone).date() - timedelta(days=1), schedule.start_date, med.start_date)
    last = end.astimezone(zone).date() + timedelta(days=1)
    for limit in (schedule.end_date, med.end_date):
        if limit is not None:
            last = min(last, limit)
    days = set(schedule.days_of_week)
    d = first
    while d <= last:
        if d.weekday() in days:
            for t in schedule.times:
                at = to_utc(d, t, tz)
                if start <= at < end:
                    yield d, t, at
        d += timedelta(days=1)


# ---------------------------------------------------------------- generation


async def generate_for_schedule(
    schedule: Schedule,
    *,
    now: datetime | None = None,
    patient: Patient | None = None,
    med: Medication | None = None,
) -> int:
    now = now or utcnow()
    if schedule.status != ScheduleStatus.ACTIVE:
        return 0
    med = med or await Medication.get(schedule.medication_id)
    patient = patient or await Patient.get(schedule.patient_id)
    if med is None or patient is None or med.status != MedicationStatus.ACTIVE:
        return 0

    start = max(schedule.generated_until or schedule.created_at, schedule.created_at)
    end = now + GENERATION_HORIZON
    if end <= start:
        return 0

    created = 0
    for d, t, at in occurrences(schedule, med, patient.timezone, start, end):
        dose = DoseRecord(
            dose_key=dose_key(schedule.id, d, t),  # type: ignore[arg-type]
            patient_id=schedule.patient_id,
            schedule_id=schedule.id,  # type: ignore[arg-type]
            medication_id=med.id,  # type: ignore[arg-type]
            local_date=d,
            local_time=t,
            timezone=patient.timezone,
            scheduled_at=at,
            missed_after=at + timedelta(minutes=schedule.grace_minutes),
            medication_name=med.name,
            medication_strength=med.strength,
            dose_text=med.dose_text(),
            instructions=med.instructions,
            status_at=now,
        )
        try:
            await dose.insert()
            created += 1
        except DuplicateKeyError:
            pass  # already generated: unique dose_key prevents duplicates
    await Schedule.get_pymongo_collection().update_one(
        {"_id": schedule.id}, {"$set": {"generated_until": end}}
    )
    schedule.generated_until = end
    return created


async def reset_future_doses(schedule_ids: list[PydanticObjectId], now: datetime | None = None) -> int:
    """Delete future, untouched doses and rewind the watermark to now.
    History (past doses, anything with an event) is kept."""
    now = now or utcnow()
    if not schedule_ids:
        return 0
    res = await DoseRecord.get_pymongo_collection().delete_many(
        {"schedule_id": {"$in": schedule_ids}, "scheduled_at": {"$gt": now}, "status": DoseStatus.SCHEDULED.value}
    )
    await Schedule.get_pymongo_collection().update_many(
        {"_id": {"$in": schedule_ids}}, {"$set": {"generated_until": now}}
    )
    return res.deleted_count


async def regenerate(schedule_ids: list[PydanticObjectId], now: datetime | None = None) -> None:
    now = now or utcnow()
    await reset_future_doses(schedule_ids, now)
    for s in await Schedule.find(In(Schedule.id, schedule_ids)).to_list():
        await generate_for_schedule(s, now=now)


async def regenerate_patient(patient_id: PydanticObjectId, now: datetime | None = None) -> None:
    """After a time-zone change: rebuild future doses for all of a patient's schedules."""
    ids = [s.id for s in await Schedule.find(Schedule.patient_id == patient_id).to_list()]
    await regenerate(ids, now)  # type: ignore[arg-type]


async def generate_for_patient(patient_id: PydanticObjectId, now: datetime | None = None) -> None:
    now = now or utcnow()
    patient = await Patient.get(patient_id)
    if patient is None:
        return
    schedules = await Schedule.find(
        Schedule.patient_id == patient_id, Schedule.status == ScheduleStatus.ACTIVE
    ).to_list()
    meds = {m.id: m for m in await Medication.find(In(Medication.id, [s.medication_id for s in schedules])).to_list()}
    for s in schedules:
        await generate_for_schedule(s, now=now, patient=patient, med=meds.get(s.medication_id))


# ---------------------------------------------------------------- missed rule


async def device_synced_until(patient_ids: set) -> dict:
    """patient_id -> queue_empty_at of the patient's PAIRED device (None = never synced).
    Patients without a paired device are absent (Phase 3 rule applies unchanged)."""
    from app.models.device import Device, DeviceStatus  # local import: keeps Phase 3 module light

    if not patient_ids:
        return {}
    devices = await Device.find(In(Device.patient_id, list(patient_ids)), Device.status == DeviceStatus.PAIRED).to_list()
    return {d.patient_id: d.queue_empty_at for d in devices}


def _device_caught_up(queue_empty_at: datetime | None, dose: DoseRecord) -> bool:
    """True when the device reported an empty event queue after the grace window ended,
    so any button press for this dose would already have arrived."""
    return queue_empty_at is not None and queue_empty_at >= dose.missed_after


async def mark_missed(now: datetime | None = None, patient_id: PydanticObjectId | None = None) -> int:
    from app.services import alert_service  # local import: avoids a cycle

    now = now or utcnow()
    query: dict = {"status": {"$in": [s.value for s in UNANSWERED]}, "missed_after": {"$lte": now}}
    if patient_id is not None:
        query["patient_id"] = patient_id
    count = 0
    candidates = await DoseRecord.find(query).to_list()
    synced = await device_synced_until({d.patient_id for d in candidates})
    for dose in candidates:
        if dose.patient_id in synced and not _device_caught_up(synced[dose.patient_id], dose):
            continue  # device offline: wait for its events instead of raising a false alarm
        res = await DoseRecord.get_pymongo_collection().update_one(
            {"_id": dose.id, "status": dose.status.value},
            {"$set": {"status": DoseStatus.MISSED.value, "status_at": now, "resolved_at": now}},
        )
        if res.modified_count != 1:
            continue  # someone recorded something at the same moment
        try:
            await AdherenceEvent(
                event_id=f"system-missed-{dose.id}",
                dose_id=dose.id,  # type: ignore[arg-type]
                dose_key=dose.dose_key,
                patient_id=dose.patient_id,
                type=EventType.MISSED,
                status_before=dose.status,
                status_after=DoseStatus.MISSED,
                occurred_at=now,
                source=EventSource.SYSTEM,
                report_kind=ReportKind.SYSTEM,
                actor_role="system",
                note=f"No response within {int((dose.missed_after - dose.scheduled_at).total_seconds() // 60)} minutes",
            ).insert()
        except DuplicateKeyError:
            pass
        dose.status = DoseStatus.MISSED
        await alert_service.create_missed_dose_alert(dose)
        count += 1
    if count:
        logger.info("Marked %d dose(s) missed", count)
    return count


async def refresh_patient(patient_id: PydanticObjectId, now: datetime | None = None) -> None:
    """Bring a patient's doses up to date before reading them (the background job
    does the same for everyone every minute)."""
    now = now or utcnow()
    await generate_for_patient(patient_id, now)
    await mark_missed(now, patient_id)


async def run_cycle(now: datetime | None = None) -> None:
    """One pass of the background job for all patients."""
    now = now or utcnow()
    schedules = await Schedule.find(Schedule.status == ScheduleStatus.ACTIVE).to_list()
    for s in schedules:
        try:
            await generate_for_schedule(s, now=now)
        except Exception:  # noqa: BLE001 - one bad schedule must not stop the job
            logger.exception("Dose generation failed for schedule %s", s.id)
    await mark_missed(now)


# ---------------------------------------------------------------- reading


def _actor_role_for(user: User, m: PatientMembership) -> tuple[str, ReportKind] | None:
    if can_manage(user, m):
        return "caretaker", ReportKind.CAREGIVER_REPORTED
    if m.role == MembershipRole.SELF:
        return "self", ReportKind.SELF_REPORTED
    return None


def allowed_actions(dose: DoseRecord, user: User, m: PatientMembership, now: datetime) -> list[AppEventType]:
    actions: list[AppEventType] = []
    allowed = ALLOWED_TRANSITIONS[dose.status]
    if _actor_role_for(user, m) and now >= dose.scheduled_at - EARLY_WINDOW:
        actions += [a for a in (AppEventType.TAKEN, AppEventType.SKIPPED) if _TARGET[a] in allowed]
    if m.role == MembershipRole.SELF and now >= dose.scheduled_at:
        if DoseStatus.ACKNOWLEDGED in allowed:
            actions.append(AppEventType.ACKNOWLEDGED)
        if DoseStatus.SNOOZED in allowed and dose.snooze_count < MAX_SNOOZES:
            actions.append(AppEventType.SNOOZED)
    return actions


async def _names(ids: set[PydanticObjectId]) -> dict[PydanticObjectId, str]:
    if not ids:
        return {}
    return {u.id: u.name for u in await User.find(In(User.id, list(ids))).to_list()}  # type: ignore[misc]


async def _dose_outs(
    doses: list[DoseRecord], user: User, m: PatientMembership, now: datetime
) -> list[DoseOut]:
    show_med = membership_allows(m, Permission.VIEW_MEDICATIONS)
    last: dict[PydanticObjectId, AdherenceEvent] = {}
    if doses:
        events = await AdherenceEvent.find(In(AdherenceEvent.dose_id, [d.id for d in doses])).sort(
            "+occurred_at"
        ).to_list()
        status_of = {d.id: d.status for d in doses}
        for e in events:  # ascending: the latest event that produced the current status wins
            cur = last.get(e.dose_id)
            if cur is None or e.status_after == status_of.get(e.dose_id) or cur.status_after != status_of.get(e.dose_id):
                last[e.dose_id] = e
    synced = await device_synced_until({d.patient_id for d in doses})
    names = await _names({e.actor_user_id for e in last.values() if e.actor_user_id})
    out = []
    for d in doses:
        e = last.get(d.id)  # type: ignore[arg-type]
        out.append(DoseOut(
            id=str(d.id), dose_key=d.dose_key, patient_id=str(d.patient_id), schedule_id=str(d.schedule_id),
            medication_id=str(d.medication_id),
            medication_name=d.medication_name if show_med else None,
            medication_strength=d.medication_strength if show_med else None,
            dose_text=d.dose_text if show_med else None,
            instructions=d.instructions if show_med else None,
            local_date=d.local_date, local_time=d.local_time, timezone=d.timezone, scheduled_at=d.scheduled_at,
            status=d.status, status_at=d.status_at, snooze_count=d.snooze_count, snoozed_until=d.snoozed_until,
            last_report=LastReport(
                type=e.type, occurred_at=e.occurred_at,
                actor_name=names.get(e.actor_user_id) if e.actor_user_id else None,  # type: ignore[arg-type]
                actor_role=e.actor_role, report_kind=e.report_kind.value,
            ) if e else None,
            allowed_actions=allowed_actions(d, user, m, now),
            awaiting_device=(
                d.status in UNANSWERED and now >= d.missed_after and d.patient_id in synced
                and not _device_caught_up(synced[d.patient_id], d)
            ),
        ))
    return out


async def list_doses(
    user: User,
    patient_id: PydanticObjectId,
    date_from: date | None,
    date_to: date | None,
    now: datetime | None = None,
) -> DoseListOut:
    now = now or utcnow()
    m = await require_patient_permission(user, patient_id, Permission.VIEW_ADHERENCE)
    patient = await Patient.get(patient_id)
    if patient is None:
        raise _err(status.HTTP_403_FORBIDDEN, "forbidden", "You do not have access to this patient")
    today = local_today(patient.timezone, now)
    date_from = date_from or today
    date_to = date_to or date_from
    if date_to < date_from:
        raise _err(status.HTTP_422_UNPROCESSABLE_CONTENT, "validation_error", "'to' date cannot be before 'from' date")
    if (date_to - date_from).days >= MAX_RANGE_DAYS:
        raise _err(status.HTTP_422_UNPROCESSABLE_CONTENT, "validation_error", f"Choose a range of at most {MAX_RANGE_DAYS} days")

    await refresh_patient(patient_id, now)
    doses = await DoseRecord.find(
        DoseRecord.patient_id == patient_id,
        DoseRecord.local_date >= date_from,
        DoseRecord.local_date <= date_to,
    ).sort("+scheduled_at").to_list()
    return DoseListOut(
        timezone=patient.timezone, today=today, date_from=date_from, date_to=date_to,
        doses=await _dose_outs(doses, user, m, now),
    )


async def upcoming_doses(
    user: User, patient_id: PydanticObjectId, limit: int = 10, now: datetime | None = None
) -> list[DoseOut]:
    now = now or utcnow()
    m = await require_patient_permission(user, patient_id, Permission.VIEW_ADHERENCE)
    await refresh_patient(patient_id, now)
    doses = await DoseRecord.find(
        DoseRecord.patient_id == patient_id,
        DoseRecord.scheduled_at > now,
        In(DoseRecord.status, [s.value for s in UNANSWERED]),
    ).sort("+scheduled_at").limit(limit).to_list()
    return await _dose_outs(doses, user, m, now)


async def _get_dose(patient_id: PydanticObjectId, dose_id: PydanticObjectId) -> DoseRecord:
    dose = await DoseRecord.get(dose_id)
    if dose is None or dose.patient_id != patient_id:
        raise _err(status.HTTP_404_NOT_FOUND, "dose_not_found", "Dose not found.")
    return dose


def _event_out(e: AdherenceEvent, names: dict) -> EventOut:
    return EventOut(
        event_id=e.event_id, type=e.type, status_before=e.status_before, status_after=e.status_after,
        occurred_at=e.occurred_at, received_at=e.received_at, source=e.source.value,
        report_kind=e.report_kind.value,
        actor_name=names.get(e.actor_user_id) if e.actor_user_id else None,
        actor_role=e.actor_role, note=e.note, sync_status=e.sync_status.value,
    )


async def list_events(user: User, patient_id: PydanticObjectId, dose_id: PydanticObjectId) -> list[EventOut]:
    await require_patient_permission(user, patient_id, Permission.VIEW_ADHERENCE)
    dose = await _get_dose(patient_id, dose_id)
    events = await AdherenceEvent.find(AdherenceEvent.dose_id == dose.id).sort("+occurred_at").to_list()
    names = await _names({e.actor_user_id for e in events if e.actor_user_id})
    return [_event_out(e, names) for e in events]


# ---------------------------------------------------------------- recording


async def record_event(
    user: User,
    patient_id: PydanticObjectId,
    dose_id: PydanticObjectId,
    data: EventCreate,
    now: datetime | None = None,
) -> EventResult:
    now = now or utcnow()
    m = await require_patient_member(user, patient_id)
    dose = await _get_dose(patient_id, dose_id)

    # Who may record what
    if data.type in (AppEventType.TAKEN, AppEventType.SKIPPED):
        who = _actor_role_for(user, m)
        if who is None:
            raise _err(status.HTTP_403_FORBIDDEN, "forbidden",
                       "Only the caretaker or the patient can record whether a dose was taken.")
    else:
        if m.role != MembershipRole.SELF:
            raise _err(status.HTTP_403_FORBIDDEN, "forbidden", "Only the patient can acknowledge or snooze a reminder.")
        who = ("self", ReportKind.SELF_REPORTED)
    actor_role, report_kind = who

    # Idempotent retries: event ids are namespaced per user so they cannot collide or be probed.
    event_id = f"app-{user.id}-{data.event_id}" if data.event_id else f"app-{uuid.uuid4().hex}"
    if data.event_id:
        existing = await AdherenceEvent.find_one(AdherenceEvent.event_id == event_id)
        if existing is not None:
            if existing.dose_id != dose.id:
                raise _err(status.HTTP_409_CONFLICT, "event_id_reused", "This event id was already used for another dose.")
            dose = await _get_dose(patient_id, dose_id)
            names = await _names({user.id})  # type: ignore[arg-type]
            return EventResult(
                dose=(await _dose_outs([dose], user, m, now))[0], event=_event_out(existing, names), duplicate=True
            )

    await mark_missed(now, patient_id)  # make sure the status is current
    dose = await _get_dose(patient_id, dose_id)

    target = _TARGET[data.type]
    earliest = dose.scheduled_at - EARLY_WINDOW if data.type in (AppEventType.TAKEN, AppEventType.SKIPPED) else dose.scheduled_at
    if now < earliest:
        local = earliest.astimezone(ZoneInfo(dose.timezone)).strftime("%H:%M")
        raise _err(status.HTTP_422_UNPROCESSABLE_CONTENT, "dose_not_due",
                   f"This dose is not due yet. It can be recorded from {local} on {earliest.astimezone(ZoneInfo(dose.timezone)).date():%d %b}.")
    if target not in ALLOWED_TRANSITIONS[dose.status]:
        raise _err(status.HTTP_409_CONFLICT, "invalid_transition",
                   f"This dose is already marked {dose.status.value}; it cannot be changed to {target.value}.")

    update: dict = {"status": target.value, "status_at": now}
    if target == DoseStatus.SNOOZED:
        if dose.snooze_count >= MAX_SNOOZES:
            raise _err(status.HTTP_409_CONFLICT, "snooze_limit", f"A reminder can be snoozed at most {MAX_SNOOZES} times.")
        update["snooze_count"] = dose.snooze_count + 1
        update["snoozed_until"] = now + timedelta(minutes=SNOOZE_MINUTES)
    if target in (DoseStatus.TAKEN, DoseStatus.SKIPPED):
        update["resolved_at"] = now

    res = await DoseRecord.get_pymongo_collection().update_one(
        {"_id": dose.id, "status": dose.status.value, "snooze_count": dose.snooze_count}, {"$set": update}
    )
    if res.modified_count != 1:
        raise _err(status.HTTP_409_CONFLICT, "dose_changed", "This dose was just updated by someone else. Please refresh.")

    event = AdherenceEvent(
        event_id=event_id, dose_id=dose.id, dose_key=dose.dose_key, patient_id=patient_id,  # type: ignore[arg-type]
        type=EventType(target.value), status_before=dose.status, status_after=target,
        occurred_at=now, received_at=now, source=EventSource.APP, report_kind=report_kind,
        actor_user_id=user.id, actor_role=actor_role, note=data.note,
    )
    await event.insert()
    logger.info("Dose event %s on dose=%s by user=%s (%s)", target.value, dose.id, user.id, report_kind.value)

    dose = await _get_dose(patient_id, dose_id)
    return EventResult(
        dose=(await _dose_outs([dose], user, m, now))[0],
        event=_event_out(event, {user.id: user.name}),
    )
